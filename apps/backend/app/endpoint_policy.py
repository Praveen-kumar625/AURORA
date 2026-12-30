# Praveen Kumar Jayswal
"""SSRF policy for the user-configured LLM ``api_base``.

AURORA is a single-user app with two deployment shapes:

* **Local/dev** (the default): no ``AURORA_ACCESS_TOKEN`` and no
  ``AURORA_HOSTED_MODE``. The operator is the only user, and a model server on
  loopback or the LAN (Ollama, LM Studio, llama.cpp) is a headline feature, so
  private endpoints are allowed.
* **Hosted**: ``AURORA_ACCESS_TOKEN`` is set (the existing hosted signal, see
  ``app/access_guard.py``), ``AURORA_HOSTED_MODE=1``, or public guest mode
  (``AURORA_GUEST_MODE=1``). Whoever can reach the API must not be able to aim
  the backend at loopback, private-network or cloud-metadata addresses
  through a saved/tested Base URL, so only globally routable endpoints are
  allowed. An operator who deliberately runs a private model server for a
  hosted deployment opts back in explicitly with
  ``AURORA_ALLOW_PRIVATE_LLM_ENDPOINTS=1`` — except in guest mode, where the
  Base URL is caller-supplied per request and private endpoints stay blocked.

Known limits: the hostname is resolved and checked here, but LiteLLM resolves
it again when connecting, so a DNS-rebinding race between the two lookups (and
an upstream redirect to a private address) cannot be fully closed at this
layer. Resolution results are cached briefly, which also keeps ``GET /status``
from doing a DNS lookup per poll.
"""

import ipaddress
import logging
import socket
import threading
import time
from urllib.parse import urlsplit

from app.config import settings

logger = logging.getLogger(__name__)

#: Providers that never send a request to ``api_base``: the ChatGPT plan route
#: uses a fixed OpenAI URL, claude_cli spawns a local binary, agent mode makes
#: no model calls at all.
_PROVIDERS_IGNORING_API_BASE = frozenset({"agent", "chatgpt", "claude_cli"})

#: Hostnames that name this machine, the LAN, or a cloud metadata service
#: regardless of what DNS would say.
_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "metadata",
        "metadata.google.internal",
        "instance-data",
        "host.docker.internal",
        "gateway.docker.internal",
    }
)
_BLOCKED_SUFFIXES = (".localhost", ".internal", ".local", ".lan", ".home", ".corp")

#: LiteLLM's default Ollama server when no Base URL is configured.
_OLLAMA_DEFAULT_BASE = "http://localhost:11434"

_RESOLUTION_CACHE_TTL_SECONDS = 60.0
_RESOLUTION_FAILURE_TTL_SECONDS = 10.0
_resolution_cache: dict[tuple[str, int], tuple[float, tuple[str, ...] | None]] = {}
_resolution_lock = threading.Lock()


class EndpointBlockedError(RuntimeError):
    """The configured LLM endpoint is not allowed by the SSRF policy."""

    code = "endpoint_blocked"


def hosted_mode() -> bool:
    """Whether this deployment is hosted rather than local/dev.

    Guest mode is hosted by definition: the public can reach it and the
    Base URL arrives per request from the caller.
    """
    return bool(
        settings.aurora_guest_mode
        or settings.aurora_hosted_mode
        or settings.aurora_access_token.strip()
    )


def private_endpoints_allowed() -> bool:
    """Whether private/loopback LLM endpoints may be contacted.

    Never in guest mode: there the Base URL is caller-supplied, so the
    operator's private-endpoint opt-in (meant for their own saved model
    server) must not become a public SSRF route into the deployment's
    network.
    """
    if settings.aurora_guest_mode:
        return False
    return bool(settings.aurora_allow_private_llm_endpoints) or not hosted_mode()


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """The IPv4 address embedded in a mapped/transition IPv6 address, if any."""
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    if ip.sixtofour is not None:
        return ip.sixtofour
    if ip.teredo is not None:
        return ip.teredo[1]
    # NAT64 well-known prefix 64:ff9b::/96 and local-use 64:ff9b:1::/48 embed
    # the IPv4 address in the low 32 bits (64:ff9b::a9fe:a9fe is the metadata
    # address 169.254.169.254, and ipaddress calls it global).
    if ip in ipaddress.ip_network("64:ff9b::/96") or ip in ipaddress.ip_network(
        "64:ff9b:1::/48"
    ):
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return None


def _is_public_ip(value: str) -> bool:
    """Whether ``value`` is a globally routable unicast IP address."""
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = _embedded_ipv4(ip)
        if embedded is not None:
            return _is_public_ip(str(embedded))
    # is_global excludes private, loopback, link-local (incl. the metadata
    # 169.254.169.254), CGNAT, documentation and reserved ranges; multicast
    # is reported global, so it is excluded explicitly.
    return bool(ip.is_global) and not ip.is_multicast and not ip.is_unspecified


def _resolve_host(host: str, port: int) -> tuple[str, ...]:
    """All IP addresses ``host`` resolves to (cached briefly)."""
    key = (host, port)
    now = time.monotonic()
    with _resolution_lock:
        cached = _resolution_cache.get(key)
        if cached is not None and cached[0] > now:
            if cached[1] is None:
                raise EndpointBlockedError(
                    f"LLM endpoint host {host!r} could not be resolved"
                )
            return cached[1]
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError) as error:
        with _resolution_lock:
            _resolution_cache[key] = (
                now + _RESOLUTION_FAILURE_TTL_SECONDS,
                None,
            )
        raise EndpointBlockedError(
            f"LLM endpoint host {host!r} could not be resolved"
        ) from error
    addresses = tuple(sorted({str(info[4][0]) for info in infos}))
    with _resolution_lock:
        _resolution_cache[key] = (now + _RESOLUTION_CACHE_TTL_SECONDS, addresses)
    return addresses


def reset_resolution_cache() -> None:
    """Forget cached DNS answers (tests, and after a policy change)."""
    with _resolution_lock:
        _resolution_cache.clear()


def validate_api_base(provider: str, api_base: str | None) -> None:
    """Raise :class:`EndpointBlockedError` if the endpoint must not be called.

    Called before every model request (``app.llm._route_acompletion``), before
    saving a Base URL, and before the auxiliary model-list lookups, so a
    blocked endpoint is never contacted even if it was saved before hosted
    mode was switched on.
    """
    if provider in _PROVIDERS_IGNORING_API_BASE:
        return
    raw = api_base.strip() if isinstance(api_base, str) else ""
    if not raw:
        if provider != "ollama":
            return  # the provider's own public endpoint
        raw = _OLLAMA_DEFAULT_BASE  # blank Ollama means LiteLLM's loopback

    if "://" in raw and raw.split("://", 1)[0].lower() not in ("http", "https"):
        raise EndpointBlockedError("LLM endpoint must use http or https")
    try:
        parsed = urlsplit(raw)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError as error:
        if private_endpoints_allowed():
            return  # legacy local value; downstream reports the real error
        raise EndpointBlockedError("LLM endpoint URL is not valid") from error

    if private_endpoints_allowed():
        return

    # Hosted mode from here: only globally routable endpoints.
    if parsed.scheme.lower() not in ("http", "https") or not host:
        raise EndpointBlockedError(
            "LLM endpoint must be an http(s) URL with a host in hosted mode"
        )
    if parsed.username or parsed.password:
        raise EndpointBlockedError(
            "LLM endpoint must not embed credentials in hosted mode"
        )
    if host in _BLOCKED_HOSTNAMES or host.endswith(_BLOCKED_SUFFIXES):
        raise EndpointBlockedError(
            f"LLM endpoint host {host!r} is not allowed in hosted mode"
        )
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not _is_public_ip(host):
            raise EndpointBlockedError(
                "LLM endpoint must not be a private, loopback or metadata "
                "address in hosted mode"
            )
        return
    if "." not in host:
        # A single-label name only resolves inside a private network.
        raise EndpointBlockedError(
            f"LLM endpoint host {host!r} is not allowed in hosted mode"
        )
    addresses = _resolve_host(host, port or (443 if parsed.scheme == "https" else 80))
    if not addresses or not all(_is_public_ip(address) for address in addresses):
        raise EndpointBlockedError(
            "LLM endpoint resolves to a private, loopback or metadata "
            "address in hosted mode"
        )


def api_base_blocked(provider: str, api_base: str | None) -> bool:
    """Whether :func:`validate_api_base` would reject this endpoint."""
    try:
        validate_api_base(provider, api_base)
    except EndpointBlockedError:
        return True
    return False
