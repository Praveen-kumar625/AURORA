# Praveen Kumar Jayswal
"""Selectable-text PDF fallback built only on the standard library.

The primary PDF path (``app.pdf``) renders the frontend print page in
headless Chromium, which gives the exact template layout. Some hosts have
no Chromium and cannot install one -- notably Render's native Python
runtime, where there is no apt and no browser download step that survives
deploys. On those hosts PDF export used to fail outright.

This module is the deployable alternative: it turns the stored resume data
(or cover-letter text) directly into a clean single-column PDF with a real,
selectable, ATS-extractable text layer. It deliberately does not try to
reproduce the frontend templates, photos, or colours; it is a plain,
honest document. Callers say which renderer produced a download (the
``X-Aurora-PDF-Renderer`` header) so the plainer layout is never silent.

Only the standard library is used (``zlib`` for stream compression), so
this path works anywhere Python runs, with no extra dependency to pin.

Text is encoded as WinAnsi (cp1252) with the PDF base-14 Helvetica family,
which every reader renders without an embedded font. Common punctuation
outside WinAnsi is mapped to an ASCII equivalent (em dash, curly quotes,
bullets, the rupee sign, arrows). Characters with no WinAnsi glyph at all
(CJK, Arabic, Devanagari, emoji, ...) cannot be shown by a base-14 font
and are dropped; use the Chromium path (Docker) for those resumes.
"""

from __future__ import annotations

import html
import json
import re
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

__all__ = [
    "extract_resume_data",
    "render_cover_letter_pdf_fallback",
    "render_resume_pdf_fallback",
]

# Page geometry in PDF points (1/72 inch), matching Chromium's formats.
_PAGE_SIZES = {
    "A4": (595.28, 841.89),
    "LETTER": (612.0, 792.0),
}
_MM_TO_PT = 72.0 / 25.4
_DEFAULT_MARGIN_MM = 14.0

# Font resource names written into every page.
_REGULAR = "F1"  # Helvetica
_BOLD = "F2"  # Helvetica-Bold
_ITALIC = "F3"  # Helvetica-Oblique
_FONTS = {
    _REGULAR: "Helvetica",
    _BOLD: "Helvetica-Bold",
    _ITALIC: "Helvetica-Oblique",
}

# Unicode punctuation with a faithful ASCII/WinAnsi equivalent.
_CHAR_MAP = {
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2022": "-",
    "\u00b7": "-",
    "\u2026": "...",
    "\u2192": "->",
    "\u2190": "<-",
    "\u2713": "",
    "\u2714": "",
    "\u2605": "",
    "\u20b9": "Rs. ",
    "\u00a0": " ",
    "\u200b": "",
    "\ufeff": "",
}
_TAG_RE = re.compile(r"<[^>]+>")
_MD_BOLD_RE = re.compile(r"(\*\*|__)(.+?)\1")
_MD_HEADING_RE = re.compile(r"^#{1,6}\s+")
_WS_RE = re.compile(r"[ \t]+")


def _clean_text(value: Any) -> str:
    """One stored field as plain text: HTML/markdown stripped, entities decoded."""
    if value is None:
        return ""
    text = str(value)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _MD_BOLD_RE.sub(r"\2", text)
    text = text.replace("`", "")
    return _WS_RE.sub(" ", text).strip()


def _encode_winansi(text: str) -> bytes:
    """Encode for a WinAnsi base-14 font, mapping what it cannot show."""
    mapped = "".join(_CHAR_MAP.get(char, char) for char in text)
    # Anything still outside cp1252 has no glyph in Helvetica; dropping it
    # keeps the rest of the line readable instead of showing black boxes.
    return mapped.encode("cp1252", errors="ignore")


def _escape_pdf_string(raw: bytes) -> bytes:
    return raw.replace(b"\\", b"\\\\").replace(b"(", rb"\(").replace(b")", rb"\)")


# Approximate Helvetica advance widths, as a fraction of the font size.
# Only used to wrap lines before they reach the page edge, so a close
# estimate with a safety factor is enough.
_NARROW = set("iljtf.,:;'|!()[]{}")
_WIDE = set("mwMW@")


def _text_width(text: str, size: float) -> float:
    width = 0.0
    for char in text:
        if char == " ":
            width += 0.278
        elif char in _NARROW:
            width += 0.30
        elif char in _WIDE:
            width += 0.88
        elif char.isupper() or char.isdigit():
            width += 0.64
        elif char == "-":
            width += 0.36
        else:
            width += 0.52
    return width * size


def _wrap(text: str, size: float, max_width: float) -> list[str]:
    """Greedy word wrap; a single over-long word is hard-split, never clipped."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and _text_width(candidate, size) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
        while _text_width(current, size) > max_width and len(current) > 1:
            cut = len(current)
            while cut > 1 and _text_width(current[:cut], size) > max_width:
                cut -= 1
            lines.append(current[:cut])
            current = current[cut:]
    if current:
        lines.append(current)
    return lines


@dataclass
class _Line:
    text: str
    font: str = _REGULAR
    size: float = 10.0
    leading: float = 13.5
    space_before: float = 0.0
    indent: float = 0.0
    # Keep with the next line (section headings must not orphan at a break).
    keep_with_next: bool = False
    rule_below: bool = False


class _Document:
    """Collect styled lines, paginate them, and serialise a minimal PDF."""

    def __init__(self, page_size: str, margins: Mapping[str, Any] | None) -> None:
        self.width, self.height = _PAGE_SIZES.get(
            str(page_size).upper(), _PAGE_SIZES["A4"]
        )
        margins = margins or {}

        def margin_pt(side: str) -> float:
            try:
                mm = float(margins.get(side, _DEFAULT_MARGIN_MM))
            except (TypeError, ValueError):
                mm = _DEFAULT_MARGIN_MM
            # Clamp to something printable whatever the caller passed.
            return max(24.0, min(72.0, mm * _MM_TO_PT))

        self.left = margin_pt("left")
        self.right = margin_pt("right")
        self.top = margin_pt("top")
        self.bottom = margin_pt("bottom")
        self.lines: list[_Line] = []

    @property
    def text_width(self) -> float:
        return self.width - self.left - self.right

    def add(
        self,
        text: str,
        *,
        font: str = _REGULAR,
        size: float = 10.0,
        leading: float | None = None,
        space_before: float = 0.0,
        indent: float = 0.0,
        keep_with_next: bool = False,
        rule_below: bool = False,
    ) -> None:
        text = _clean_text(text)
        if not text:
            return
        wrapped = _wrap(text, size, (self.text_width - indent) * 0.99)
        for index, part in enumerate(wrapped):
            self.lines.append(
                _Line(
                    text=part,
                    font=font,
                    size=size,
                    leading=leading or size * 1.35,
                    space_before=space_before if index == 0 else 0.0,
                    indent=indent,
                    keep_with_next=keep_with_next and index == len(wrapped) - 1,
                    rule_below=rule_below and index == len(wrapped) - 1,
                )
            )

    def add_blank(self, height: float = 6.0) -> None:
        self.lines.append(_Line(text="", size=height, leading=height))

    def _paginate(self) -> list[list[_Line]]:
        pages: list[list[_Line]] = []
        page: list[_Line] = []
        y = self.height - self.top
        for index, line in enumerate(self.lines):
            needed = line.space_before + line.leading
            if line.keep_with_next and index + 1 < len(self.lines):
                needed += (
                    self.lines[index + 1].space_before + self.lines[index + 1].leading
                )
            if page and y - needed < self.bottom:
                pages.append(page)
                page = []
                y = self.height - self.top
                line = _Line(
                    text=line.text,
                    font=line.font,
                    size=line.size,
                    leading=line.leading,
                    space_before=0.0,
                    indent=line.indent,
                    keep_with_next=line.keep_with_next,
                    rule_below=line.rule_below,
                )
            page.append(line)
            y -= line.space_before + line.leading
        if page or not pages:
            pages.append(page)
        return pages

    def _page_stream(self, lines: list[_Line]) -> bytes:
        ops: list[bytes] = []
        y = self.height - self.top
        for line in lines:
            y -= line.space_before
            baseline = y - line.size
            if line.text:
                ops.append(
                    b"BT /%s %.1f Tf %.2f %.2f Td (%s) Tj ET"
                    % (
                        line.font.encode(),
                        line.size,
                        self.left + line.indent,
                        baseline,
                        _escape_pdf_string(_encode_winansi(line.text)),
                    )
                )
            if line.rule_below:
                rule_y = baseline - 3.0
                ops.append(
                    b"0.6 w %.2f %.2f m %.2f %.2f l S"
                    % (self.left, rule_y, self.width - self.right, rule_y)
                )
            y -= line.leading
        return b"\n".join(ops)

    def render(self, title: str) -> bytes:
        pages = self._paginate()
        # Object plan: 1 catalog, 2 pages, 3..5 fonts, then page/content
        # pairs, finally the info dictionary.
        font_ids = {name: 3 + i for i, name in enumerate(sorted(_FONTS))}
        first_page_id = 3 + len(_FONTS)
        page_ids = [first_page_id + 2 * i for i in range(len(pages))]
        info_id = first_page_id + 2 * len(pages)

        objects: dict[int, bytes] = {}
        objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
        kids = b" ".join(b"%d 0 R" % page_id for page_id in page_ids)
        objects[2] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
            kids,
            len(pages),
        )
        for name, base_font in _FONTS.items():
            objects[font_ids[name]] = (
                b"<< /Type /Font /Subtype /Type1 /BaseFont /%s "
                b"/Encoding /WinAnsiEncoding >>" % base_font.encode()
            )
        font_resources = b" ".join(
            b"/%s %d 0 R" % (name.encode(), font_ids[name]) for name in sorted(_FONTS)
        )
        for page_id, lines in zip(page_ids, pages):
            stream = zlib.compress(self._page_stream(lines))
            objects[page_id] = (
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] "
                b"/Resources << /Font << %s >> >> /Contents %d 0 R >>"
                % (self.width, self.height, font_resources, page_id + 1)
            )
            objects[page_id + 1] = (
                b"<< /Length %d /Filter /FlateDecode >>\nstream\n%s\nendstream"
                % (
                    len(stream),
                    stream,
                )
            )
        objects[info_id] = b"<< /Title (%s) /Producer (AURORA PDF fallback) >>" % (
            _escape_pdf_string(_encode_winansi(_clean_text(title) or "Resume"))
        )

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets: dict[int, int] = {}
        for object_id in sorted(objects):
            offsets[object_id] = len(out)
            out += b"%d 0 obj\n%s\nendobj\n" % (object_id, objects[object_id])
        xref_at = len(out)
        count = info_id + 1
        out += b"xref\n0 %d\n" % count
        out += b"0000000000 65535 f \n"
        for object_id in range(1, count):
            out += b"%010d 00000 n \n" % offsets[object_id]
        out += (
            b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\n"
            b"startxref\n%d\n%%%%EOF\n" % (count, info_id, xref_at)
        )
        return bytes(out)


def extract_resume_data(resume: Mapping[str, Any]) -> dict[str, Any] | None:
    """Structured resume data from a stored row, mirroring the print page.

    ``processed_data`` is the parsed resume; builder saves instead store the
    same structure as JSON in ``content``. Returns ``None`` when neither is
    a usable object, so the caller can keep the original render error.
    """
    processed = resume.get("processed_data")
    if isinstance(processed, Mapping) and processed:
        return dict(processed)
    content = resume.get("content")
    if isinstance(content, str) and content.strip():
        try:
            parsed = json.loads(content)
        except ValueError:
            return None
        if isinstance(parsed, Mapping) and parsed:
            return dict(parsed)
    return None


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if value in (None, ""):
        return []
    return [value]


def _join_parts(parts: list[Any], separator: str = " | ") -> str:
    return separator.join(cleaned for part in parts if (cleaned := _clean_text(part)))


def _add_header(doc: _Document, data: Mapping[str, Any]) -> str:
    """Name/title/contact block. Returns the name (for the PDF title)."""
    info = data.get("personalInfo")
    info = info if isinstance(info, Mapping) else {}
    name = _clean_text(info.get("name"))
    doc.add(name or "Resume", font=_BOLD, size=20.0, leading=24.0)
    doc.add(info.get("title"), font=_ITALIC, size=11.5, space_before=2.0)
    contact = _join_parts(
        [
            info.get("email"),
            info.get("phone"),
            info.get("location"),
            info.get("website"),
            info.get("linkedin"),
            info.get("github"),
        ]
    )
    doc.add(contact, size=9.5, space_before=4.0, rule_below=True)
    return name


def _add_section_heading(doc: _Document, title: str) -> None:
    doc.add(
        _clean_text(title).upper(),
        font=_BOLD,
        size=11.5,
        leading=14.0,
        space_before=12.0,
        keep_with_next=True,
        rule_below=True,
    )


def _add_bullets(doc: _Document, items: Any, styles: Any = None) -> None:
    style_list = styles if isinstance(styles, list) else []
    for index, item in enumerate(_as_list(items)):
        text = _clean_text(item)
        if not text:
            continue
        plain = index < len(style_list) and style_list[index] == "plain"
        if plain:
            doc.add(text, size=10.0, indent=12.0)
        else:
            # Hanging indent: bullet on the first line, text aligned after it.
            before = len(doc.lines)
            doc.add(text, size=10.0, indent=12.0)
            if len(doc.lines) > before:
                first = doc.lines[before]
                first.text = f"- {first.text}"
                first.indent = 0.0


def _add_item(
    doc: _Document,
    heading: str,
    subheading: str = "",
    years: Any = "",
    bullets: Any = None,
    styles: Any = None,
    body: Any = "",
) -> None:
    heading = _clean_text(heading)
    years_text = _clean_text(years)
    title_line = _join_parts([heading, years_text], "  |  ") if heading else years_text
    doc.add(title_line, font=_BOLD, size=10.5, space_before=7.0, keep_with_next=True)
    doc.add(subheading, font=_ITALIC, size=10.0)
    if _clean_text(body):
        doc.add(body, size=10.0)
    _add_bullets(doc, bullets, styles)


def _render_experience(doc: _Document, entries: Any) -> None:
    for entry in _as_list(entries):
        if not isinstance(entry, Mapping):
            continue
        if entry.get("condensed"):
            # Mirrors the templates: one line, description not shown.
            doc.add(
                _join_parts(
                    [entry.get("title"), entry.get("company"), entry.get("years")],
                    ", ",
                ),
                size=10.0,
                space_before=4.0,
            )
            continue
        _add_item(
            doc,
            _join_parts([entry.get("title"), entry.get("company")], ", "),
            _clean_text(entry.get("location")),
            entry.get("years"),
            entry.get("description"),
            entry.get("descriptionStyles"),
        )


def _render_education(doc: _Document, entries: Any) -> None:
    for entry in _as_list(entries):
        if not isinstance(entry, Mapping):
            continue
        _add_item(
            doc,
            _join_parts([entry.get("degree"), entry.get("institution")], ", "),
            "",
            entry.get("years"),
            body=entry.get("description"),
        )


def _render_projects(doc: _Document, entries: Any) -> None:
    for entry in _as_list(entries):
        if not isinstance(entry, Mapping):
            continue
        _add_item(
            doc,
            _join_parts([entry.get("name"), entry.get("role")], ", "),
            _join_parts([entry.get("github"), entry.get("website")]),
            entry.get("years"),
            entry.get("description"),
            entry.get("descriptionStyles"),
        )


def _render_additional(doc: _Document, additional: Any) -> None:
    if not isinstance(additional, Mapping):
        return
    groups = [
        ("Technical Skills", additional.get("technicalSkills")),
        ("Languages", additional.get("languages")),
        ("Certifications & Training", additional.get("certificationsTraining")),
        ("Awards", additional.get("awards")),
    ]
    for label, values in groups:
        items = [_clean_text(v) for v in _as_list(values)]
        items = [item for item in items if item]
        if items:
            doc.add(
                f"{label}: {', '.join(items)}",
                size=10.0,
                space_before=4.0,
            )


def _render_custom_section(doc: _Document, section: Any) -> None:
    if not isinstance(section, Mapping):
        return
    if _clean_text(section.get("text")):
        doc.add(section.get("text"), size=10.0, space_before=4.0)
    strings = [_clean_text(v) for v in _as_list(section.get("strings"))]
    strings = [value for value in strings if value]
    if strings:
        doc.add(", ".join(strings), size=10.0, space_before=4.0)
    for item in _as_list(section.get("items")):
        if isinstance(item, Mapping):
            _add_item(
                doc,
                _join_parts([item.get("title"), item.get("subtitle")], ", "),
                _clean_text(item.get("location")),
                item.get("years"),
                item.get("description"),
                item.get("descriptionStyles"),
            )
        elif _clean_text(item):
            doc.add(item, size=10.0, space_before=4.0)


_DEFAULT_SECTIONS = [
    ("summary", "Summary"),
    ("workExperience", "Experience"),
    ("education", "Education"),
    ("personalProjects", "Projects"),
    ("additional", "Skills & Awards"),
]


def _section_plan(data: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(key, display name) in the resume's own order, hidden sections out."""
    meta = data.get("sectionMeta")
    if isinstance(meta, list) and meta:
        entries = [entry for entry in meta if isinstance(entry, Mapping)]
        entries.sort(
            key=lambda entry: (
                entry.get("order", 0)
                if isinstance(entry.get("order", 0), (int, float))
                else 0
            )
        )
        plan: list[tuple[str, str]] = []
        seen: set[str] = set()
        for entry in entries:
            key = entry.get("key") or entry.get("id")
            if not isinstance(key, str) or key == "personalInfo" or key in seen:
                continue
            if entry.get("isVisible") is False:
                continue
            seen.add(key)
            plan.append((key, _clean_text(entry.get("displayName")) or key))
        if plan:
            # Custom sections the metadata forgot still belong in the export.
            custom = data.get("customSections")
            if isinstance(custom, Mapping):
                for key in custom:
                    if isinstance(key, str) and key not in seen:
                        plan.append((key, key))
            return plan
    plan = list(_DEFAULT_SECTIONS)
    custom = data.get("customSections")
    if isinstance(custom, Mapping):
        plan.extend((key, key) for key in custom if isinstance(key, str))
    return plan


def _section_has_content(data: Mapping[str, Any], key: str) -> bool:
    if key == "summary":
        return bool(_clean_text(data.get("summary")))
    if key in ("workExperience", "education", "personalProjects"):
        return any(isinstance(e, Mapping) for e in _as_list(data.get(key)))
    if key == "additional":
        additional = data.get("additional")
        return isinstance(additional, Mapping) and any(
            _as_list(additional.get(field))
            for field in (
                "technicalSkills",
                "languages",
                "certificationsTraining",
                "awards",
            )
        )
    custom = data.get("customSections")
    return isinstance(custom, Mapping) and key in custom


def render_resume_pdf_fallback(
    data: Mapping[str, Any],
    *,
    page_size: str = "A4",
    margins: Mapping[str, Any] | None = None,
) -> bytes:
    """Plain single-column resume PDF from structured data. No Chromium."""
    doc = _Document(page_size, margins)
    name = _add_header(doc, data)
    for key, display_name in _section_plan(data):
        if not _section_has_content(data, key):
            continue
        _add_section_heading(doc, display_name)
        if key == "summary":
            doc.add(data.get("summary"), size=10.0, space_before=4.0)
        elif key == "workExperience":
            _render_experience(doc, data.get("workExperience"))
        elif key == "education":
            _render_education(doc, data.get("education"))
        elif key == "personalProjects":
            _render_projects(doc, data.get("personalProjects"))
        elif key == "additional":
            _render_additional(doc, data.get("additional"))
        else:
            custom = data.get("customSections")
            _render_custom_section(
                doc, custom.get(key) if isinstance(custom, Mapping) else None
            )
    return doc.render(f"{name} - Resume" if name else "Resume")


def render_cover_letter_pdf_fallback(
    cover_letter: str,
    data: Mapping[str, Any] | None = None,
    *,
    page_size: str = "A4",
    margins: Mapping[str, Any] | None = None,
) -> bytes:
    """Plain cover-letter PDF: sender header (when known) + letter text."""
    doc = _Document(page_size, margins)
    name = _add_header(doc, data) if data else ""
    if data:
        doc.add_blank(10.0)
    paragraphs = re.split(r"\n\s*\n", str(cover_letter or ""))
    for paragraph in paragraphs:
        lines = [
            _MD_HEADING_RE.sub("", line).strip() for line in paragraph.splitlines()
        ]
        text = " ".join(line for line in lines if line)
        if text:
            doc.add(text, size=10.5, leading=15.0, space_before=8.0)
    if not doc.lines:
        doc.add("Cover Letter", font=_BOLD, size=14.0)
    return doc.render(f"{name} - Cover Letter" if name else "Cover Letter")
