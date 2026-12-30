// Praveen Kumar Jayswal
/**
 * Server-side proxy for every /api/* call.
 *
 * This replaces the old next.config.ts rewrite for one reason: a rewrite
 * cannot add a header. When the backend is deployed publicly with
 * AURORA_ACCESS_TOKEN set, it rejects API calls without that token; this
 * route injects it from the frontend server's own environment, so the token
 * never reaches the browser (never make it a NEXT_PUBLIC_ variable).
 * With no token configured the proxy is a plain pass-through.
 */

const BACKEND_ORIGIN = (process.env.BACKEND_ORIGIN || 'http://127.0.0.1:8000').replace(
  /(?<!\/)\/+$/,
  ''
);

// Hop-by-hop headers must not be forwarded in either direction.
const REQUEST_DROP = new Set(['host', 'connection', 'content-length', 'transfer-encoding']);
const RESPONSE_DROP = new Set(['connection', 'content-length', 'transfer-encoding', 'keep-alive']);

async function proxy(request: Request, path: string[]): Promise<Response> {
  // CSRF guard: a cross-site page must not drive mutations through this proxy
  // (it would otherwise inherit the injected access token / Basic session).
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    const origin = request.headers.get('origin');
    const host = request.headers.get('host');
    if (origin && host) {
      let originHost = '';
      try {
        originHost = new URL(origin).host;
      } catch {
        originHost = '';
      }
      if (originHost !== host) {
        return new Response('Cross-origin request rejected.', { status: 403 });
      }
    }
    const fetchSite = request.headers.get('sec-fetch-site');
    if (fetchSite === 'cross-site') {
      return new Response('Cross-site request rejected.', { status: 403 });
    }
  }
  const target = new URL(`${BACKEND_ORIGIN}/api/${path.map(encodeURIComponent).join('/')}`);
  target.search = new URL(request.url).search;

  const headers = new Headers();
  request.headers.forEach((value, name) => {
    if (!REQUEST_DROP.has(name.toLowerCase())) headers.set(name, value);
  });
  const token = process.env.AURORA_ACCESS_TOKEN;
  if (token) headers.set('x-aurora-access-token', token);
  // The backend's host guard reads the browser's host from this header; the
  // old rewrite set it, so keep setting it (replacing any client-sent value).
  const browserHost = request.headers.get('host');
  if (browserHost) headers.set('x-forwarded-host', browserHost);

  const hasBody = request.method !== 'GET' && request.method !== 'HEAD';
  const upstream = await fetch(target, {
    method: request.method,
    headers,
    body: hasBody ? request.body : undefined,
    // Streaming a request body needs duplex in Node's fetch.
    ...(hasBody ? { duplex: 'half' } : {}),
    redirect: 'manual',
    signal: request.signal,
  } as RequestInit);

  const responseHeaders = new Headers();
  upstream.headers.forEach((value, name) => {
    if (!RESPONSE_DROP.has(name.toLowerCase())) responseHeaders.set(name, value);
  });
  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: responseHeaders,
  });
}

type Context = { params: Promise<{ path: string[] }> };

export async function GET(request: Request, context: Context) {
  return proxy(request, (await context.params).path);
}
export async function POST(request: Request, context: Context) {
  return proxy(request, (await context.params).path);
}
export async function PUT(request: Request, context: Context) {
  return proxy(request, (await context.params).path);
}
export async function PATCH(request: Request, context: Context) {
  return proxy(request, (await context.params).path);
}
export async function DELETE(request: Request, context: Context) {
  return proxy(request, (await context.params).path);
}
