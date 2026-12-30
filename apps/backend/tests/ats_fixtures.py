# Praveen Kumar Jayswal
"""Deterministic synthetic ATS PDFs and the resume data they show.

These are generated in code with the standard library only. They are not
Chromium or template renders: each layout is a plain Courier-metric text
layout that reproduces the geometry, extracted text and reading order the
ATS tests assert (single vs two columns, a sparse sidebar, three-page
academic CVs with right-aligned years, vivid/deedy field order, header
links, and small-caps titles whose "e" extracts as private-use U+F765).

The binary PDFs under ``fixtures/ats/`` are no longer read. Their text
layers were corrupted in transfer, so nothing here may depend on them;
they remain on disk only because this workspace cannot delete them.
"""

import io
import textwrap
from functools import lru_cache
from typing import Any, NamedTuple

from app.schemas import normalize_resume_data

PAGE_WIDTH = 612.0
PAGE_HEIGHT = 792.0
MARGIN = 48.0
RIGHT_EDGE = PAGE_WIDTH - MARGIN
# Every glyph, including the private-use small-caps "e", is 600/1000 em
# wide, so a line's width is exactly len(text) * 0.6 * size.
_CHAR_WIDTH = 0.6
_PRIVATE_USE_E = "\uf765"
# Byte that carries the private-use glyph in the content stream. It is
# mapped to the /e glyph for display and to U+F765 by the ToUnicode CMap,
# which is how a small-caps font's text layer reaches an ATS.
_PRIVATE_USE_BYTE = 0xA1


class _Line(NamedTuple):
    x: float
    y: float
    size: float
    text: str


def _escape(text: str) -> bytes:
    raw = text.replace(_PRIVATE_USE_E, chr(_PRIVATE_USE_BYTE)).encode("latin-1")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _stream(data: bytes) -> bytes:
    return b"<< /Length %d >>\nstream\n" % len(data) + data + b"\nendstream"


def _pdf(pages: list[list[_Line]], title: str) -> bytes:
    """Assemble a deterministic, uncompressed PDF from positioned lines."""
    to_unicode = (
        b"/CIDInit /ProcSet findresource begin\n"
        b"12 dict begin\nbegincmap\n"
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        b"/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
        b"1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
        b"1 beginbfchar\n<%02X> <F765>\nendbfchar\n"
        b"endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend"
        % _PRIVATE_USE_BYTE
    )
    # A synthetic font name, not "Courier": pdfminer takes a known base
    # font's AFM widths (keyed by unicode, so the private-use glyph gets
    # zero width and breaks the line) and ignores /Widths. Declaring the
    # widths explicitly gives every glyph, private-use included, the same
    # 600-unit Courier advance.
    widths = b" ".join([b"600"] * (_PRIVATE_USE_BYTE - 32 + 1))
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",  # pages root, filled in below once page ids are known
        b"<< /Type /Font /Subtype /Type1 /BaseFont /SyntheticCourier "
        b"/FirstChar 32 /LastChar %d /Widths [%s] /FontDescriptor 4 0 R "
        b"/Encoding << /Type /Encoding /BaseEncoding /WinAnsiEncoding "
        b"/Differences [%d /e] >> /ToUnicode 5 0 R >>"
        % (_PRIVATE_USE_BYTE, widths, _PRIVATE_USE_BYTE),
        b"<< /Type /FontDescriptor /FontName /SyntheticCourier /Flags 64 "
        b"/FontBBox [-6 -249 639 803] /Ascent 627 /Descent -194 "
        b"/CapHeight 572 /StemV 51 /ItalicAngle 0 /MissingWidth 600 >>",
        _stream(to_unicode),
        b"<< /Title (%s) /Producer (tests.ats_fixtures synthetic fixture) >>"
        % _escape(title),
    ]
    page_ids = []
    for lines in pages:
        content = b"\n".join(
            b"BT /F1 %g Tf 1 0 0 1 %g %g Tm (" % (line.size, line.x, line.y)
            + _escape(line.text)
            + b") Tj ET"
            for line in lines
        )
        page_ids.append(len(objects) + 1)
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %g %g] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>"
            % (PAGE_WIDTH, PAGE_HEIGHT, len(objects) + 2)
        )
        objects.append(_stream(content))
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % page_id for page_id in page_ids),
        len(page_ids),
    )

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(
        b"trailer << /Size %d /Root 1 0 R /Info 6 0 R >>\n"
        b"startxref\n%d\n%%%%EOF" % (len(objects) + 1, xref)
    )
    return out.getvalue()


class _Layout:
    """A top-down column of lines on one page."""

    def __init__(self, x: float = MARGIN, y: float = 724.0) -> None:
        self.x = x
        self.y = y
        self.lines: list[_Line] = []

    def line(
        self,
        text: str,
        *,
        x: float | None = None,
        size: float = 10.0,
        advance: float = 13.0,
    ) -> None:
        left = self.x if x is None else x
        if left + len(text) * _CHAR_WIDTH * size > RIGHT_EDGE + 0.01:
            raise ValueError(f"fixture line overflows the page: {text!r}")
        self.lines.append(_Line(left, self.y, size, text))
        self.y -= advance

    def right_aligned(self, text: str, *, size: float = 10.0) -> None:
        """A line ending flush at the right margin, on the current row."""
        x = RIGHT_EDGE - len(text) * _CHAR_WIDTH * size
        self.lines.append(_Line(x, self.y, size, text))

    def wrapped(self, text: str, width: int, *, bullet: bool = False) -> None:
        wrapped = textwrap.wrap(
            text,
            width=width,
            initial_indent="- " if bullet else "",
            subsequent_indent="  " if bullet else "",
            break_long_words=False,
            break_on_hyphens=False,
        )
        for part in wrapped:
            self.line(part)

    def heading(self, text: str, advance: float = 15.0) -> None:
        self.y -= 7.0
        self.line(text, size=11.0, advance=advance)


def _small_caps(text: str) -> str:
    """Small-caps title text: every "e" extracts as private-use U+F765."""
    return text.replace("e", _PRIVATE_USE_E).replace("E", _PRIVATE_USE_E)


def _header(layout: _Layout, name: str, title: str, contact: list[str]) -> None:
    layout.line(name, size=16.0, advance=22.0)
    layout.line(title, size=11.0, advance=17.0)
    for part in contact:
        layout.line(part)


def _john_header(layout: _Layout, contact: list[str], *, upper: bool = False) -> None:
    info = john_doe()["personalInfo"]
    name = info["name"].upper() if upper else info["name"]
    title = info["title"].upper() if upper else info["title"]
    _header(layout, name, title, contact)


_CONTACT = "john.doe@email.com, +1 (415) 555-0142, San Francisco, CA"
# The clean template's header order: location, phone, then email.
_CONTACT_CLEAN = "San Francisco, CA, +1 (415) 555-0142, john.doe@email.com"


def _summary(layout: _Layout, width: int, heading: str = "SUMMARY") -> None:
    layout.heading(heading)
    layout.wrapped(john_doe()["summary"], width)


def _experience(
    layout: _Layout, width: int, style: str, heading: str = "EXPERIENCE"
) -> None:
    layout.heading(heading)
    for entry in john_doe()["workExperience"]:
        if style == "stacked":
            # Field order as the round trip reads a single-column entry:
            # title, company, years, location, then the bullets.
            layout.line(entry["title"])
            layout.line(entry["company"])
            layout.line(entry["years"])
            layout.line("San Francisco, CA")
        elif style in ("vivid", "deedy"):
            company = entry["company"].upper() if style == "deedy" else entry["company"]
            layout.line(f"{company} | {entry['title'].upper()}")
            layout.line(entry["years"])
        elif style == "small-caps":
            # Clean entry order: company, title, location, years.
            layout.line(f"{entry['company']} | {_small_caps(entry['title'])}")
            layout.line(entry["years"])
        else:  # pragma: no cover - internal styles only
            raise ValueError(style)
        for bullet in entry["description"]:
            layout.wrapped(bullet, width, bullet=True)
        layout.y -= 5.0


def _education(layout: _Layout, width: int, style: str = "stacked") -> None:
    layout.heading("EDUCATION")
    entry = john_doe()["education"][0]
    if style == "stacked":
        layout.line(entry["institution"])
        layout.wrapped(entry["degree"], width)
        layout.line(entry["years"])
    elif style == "degree-first":  # modern-deedy entry order
        layout.line(entry["degree"])
        layout.line(entry["institution"])
        layout.line(entry["years"])
    elif style == "inline-upper":  # vivid-single entry row
        layout.line(f"{entry['institution']} | {entry['degree'].upper()}")
        layout.line(entry["years"])
    elif style == "small-caps":
        layout.line(_small_caps(entry["institution"]))
        layout.line(_small_caps(entry["degree"]))
        layout.line(entry["years"])
    else:  # pragma: no cover - internal styles only
        raise ValueError(style)


def _skills(layout: _Layout, style: str = "line") -> None:
    skills = john_doe()["additional"]["technicalSkills"]
    if style == "deedy":
        # The label line doubles as the skills heading.
        layout.y -= 7.0
        layout.line("Technical Skills: " + ", ".join(skills[:3]))
        layout.line(", ".join(skills[3:]))
        return
    layout.heading("SKILLS")
    if style == "line":
        layout.line(", ".join(skills))
    elif style == "sidebar":
        for skill in skills:
            layout.line(skill)
    elif style == "sparse":
        layout.line(", ".join(skills[:3]))
        layout.line(", ".join(skills[3:]))
    else:  # pragma: no cover - internal styles only
        raise ValueError(style)


def _links(layout: _Layout) -> None:
    layout.heading("LINKS")
    layout.line("linkedin.com/in/johndoe")
    layout.line("github.com/johndoe")


def _single_column() -> bytes:
    layout = _Layout()
    # Header links as the template shows them, after the contact line.
    _john_header(layout, [_CONTACT, "linkedin.com/in/johndoe , github.com/johndoe"])
    _summary(layout, 80)
    _experience(layout, 80, "stacked")
    _education(layout, 80)
    _skills(layout)
    return _pdf([layout.lines], "Synthetic single-column ATS fixture")


def _modern_single_column() -> bytes:
    layout = _Layout()
    _john_header(layout, [_CONTACT])
    _summary(layout, 80, "PROFESSIONAL SUMMARY")
    _experience(layout, 80, "stacked", "WORK EXPERIENCE")
    _education(layout, 80)
    _skills(layout)
    return _pdf([layout.lines], "Synthetic modern single-column ATS fixture")


def _two_column() -> bytes:
    """Education/skills sidebar left of the summary/experience main column.

    Extraction reads the sidebar first, so education and skills arrive
    before the summary and experience they follow in the resume data:
    the reading-order scramble the two-column tests assert.
    """
    header = _Layout()
    _john_header(header, [_CONTACT], upper=True)
    sidebar = _Layout(y=header.y - 7.0)
    _education(sidebar, 28)
    _skills(sidebar, "sidebar")
    _links(sidebar)
    main = _Layout(x=240.0, y=header.y - 7.0)
    _summary(main, 54)
    _experience(main, 54, "stacked")
    return _pdf(
        [header.lines + sidebar.lines + main.lines], "Synthetic two-column ATS fixture"
    )


def _modern_two_column() -> bytes:
    header = _Layout()
    _john_header(header, [_CONTACT])
    main = _Layout(y=header.y - 7.0)
    _summary(main, 50)
    _experience(main, 50, "stacked")
    sidebar = _Layout(x=384.0, y=header.y - 7.0)
    _education(sidebar, 30)
    _skills(sidebar, "sidebar")
    _links(sidebar)
    return _pdf(
        [header.lines + main.lines + sidebar.lines],
        "Synthetic modern two-column ATS fixture",
    )


def _modern_deedy() -> bytes:
    layout = _Layout()
    _john_header(layout, [_CONTACT])
    _summary(layout, 80)
    _experience(layout, 80, "deedy")
    _education(layout, 80, "degree-first")
    _skills(layout, "deedy")
    return _pdf([layout.lines], "Synthetic modern-deedy ATS fixture")


def _vivid() -> bytes:
    """Two columns: summary/experience main, skills/education sidebar."""
    header = _Layout()
    _john_header(header, [_CONTACT])
    main = _Layout(y=header.y - 7.0)
    _summary(main, 50)
    _experience(main, 50, "vivid")
    sidebar = _Layout(x=384.0, y=header.y - 7.0)
    _skills(sidebar, "sidebar")
    _education(sidebar, 30)
    _links(sidebar)
    return _pdf(
        [header.lines + main.lines + sidebar.lines], "Synthetic vivid ATS fixture"
    )


def _vivid_single() -> bytes:
    layout = _Layout()
    _john_header(layout, [_CONTACT])
    _summary(layout, 80)
    _experience(layout, 80, "vivid")
    _education(layout, 80, "inline-upper")
    _skills(layout)
    return _pdf([layout.lines], "Synthetic vivid-single ATS fixture")


def _clean_small_caps() -> bytes:
    layout = _Layout()
    _john_header(layout, [_CONTACT_CLEAN])
    _summary(layout, 80)
    _experience(layout, 80, "small-caps")
    _education(layout, 80, "small-caps")
    _skills(layout)
    return _pdf([layout.lines], "Synthetic clean small-caps ATS fixture")


def _sparse_two_column() -> bytes:
    """A short education/skills sidebar beside the main column.

    The sidebar covers little of the page but still interleaves with the
    main column in extraction order.
    """
    header = _Layout()
    _john_header(header, [_CONTACT])
    sidebar = _Layout(y=header.y - 7.0)
    _education(sidebar, 28)
    _skills(sidebar, "sparse")
    _links(sidebar)
    main = _Layout(x=240.0, y=header.y - 7.0)
    _summary(main, 54)
    _experience(main, 54, "stacked")
    return _pdf(
        [header.lines + sidebar.lines + main.lines],
        "Synthetic sparse two-column ATS fixture",
    )


# A three-page academic CV: entries are a title with a right-aligned year
# and no body text, the layout that must not read as two columns.
_ACADEMIC_PAGES: list[list[tuple[str, list[tuple[str, str]]]]] = [
    [
        (
            "ACADEMIC APPOINTMENTS",
            [
                ("Professor of Computer Science, Example University", "2021 - Present"),
                ("Associate Professor, Example University", "2017 - 2021"),
                ("Assistant Professor, Example Institute", "2013 - 2017"),
                ("Postdoctoral Fellow, Example Laboratory", "2011 - 2013"),
                ("Visiting Scholar, Example College", "2010 - 2011"),
                ("Research Scientist, Example Systems", "2008 - 2010"),
                ("Lecturer, Example University", "2006 - 2008"),
                ("Teaching Assistant, Example University", "2004 - 2006"),
            ],
        ),
        (
            "EDUCATION",
            [
                ("PhD, Computer Science, Example University", "2011"),
                ("MS, Computer Science, Example University", "2007"),
                ("BS, Mathematics, Example College", "2004"),
            ],
        ),
    ],
    [
        (
            "PUBLICATIONS",
            [
                ("Deterministic Parsing for Structured Documents", "2024"),
                ("Layout Analysis Without Learned Models", "2023"),
                ("Reading Order in Two-Column Documents", "2022"),
                ("Glyph Mapping Failures in Small-Caps Fonts", "2021"),
                ("Bounded Extraction Budgets for Uploads", "2020"),
                ("Section Headings Across Locales", "2019"),
                ("Round-Trip Fidelity Metrics for Resumes", "2018"),
                ("Right-Aligned Dates Are Not Columns", "2017"),
            ],
        ),
        (
            "GRANTS",
            [
                ("Document Understanding Grant, Example Foundation", "2023 - 2026"),
                ("Open Tools Award, Example Trust", "2020 - 2023"),
                ("Teaching Innovation Grant, Example University", "2018 - 2020"),
            ],
        ),
    ],
    [
        (
            "TEACHING",
            [
                ("Document Systems, Example University", "2019 - Present"),
                ("Compilers, Example University", "2015 - 2019"),
                ("Algorithms, Example Institute", "2013 - 2015"),
            ],
        ),
        (
            "INVITED TALKS",
            [
                ("Parsing Resumes Deterministically, Example Summit", "2024"),
                ("Text Layers That Lie, Example Conference", "2022"),
                ("Columns, Gutters and Reading Order, Example Forum", "2021"),
            ],
        ),
        (
            "SERVICE",
            [
                ("Program Committee, Example Document Conference", "2020 - Present"),
                ("Reviewer, Example Computing Journal", "2016 - Present"),
                ("Mentor, Example Graduate Society", "2014 - 2018"),
            ],
        ),
        (
            "SKILLS",
            [
                ("Python, document parsing, layout analysis", "2011 - Present"),
            ],
        ),
    ],
]


def _academic_page(
    sections: list[tuple[str, list[tuple[str, str]]]],
    *,
    header: bool = False,
    clean: bool = False,
) -> list[_Line]:
    layout = _Layout()
    if header:
        _header(
            layout,
            "Jordan Example",
            "Professor of Computer Science",
            ["jordan.example@example.edu, +1 (415) 555-0100, Pittsburgh, PA"],
        )
    for heading, entries in sections:
        layout.heading(heading, advance=18.0)
        for title, years in entries:
            if clean and heading == "ACADEMIC APPOINTMENTS":
                title = f"{title}, Pittsburgh, PA"
                years = "Jul 2021 - Present" if years.endswith("Present") else years
            layout.right_aligned(years)
            layout.line(title, advance=17.0)
    return layout.lines


def _academic_three_pages(clean: bool) -> bytes:
    pages = [
        _academic_page(sections, header=index == 0, clean=clean)
        for index, sections in enumerate(_ACADEMIC_PAGES)
    ]
    name = "clean" if clean else "swiss-single"
    return _pdf(pages, f"Synthetic {name} academic three-page ATS fixture")


def _two_column_academic_three_pages() -> bytes:
    """Page one is two columns; pages two and three are single-column."""
    header = _Layout()
    _header(
        header,
        "Jordan Example",
        "Professor of Computer Science",
        ["jordan.example@example.edu, +1 (415) 555-0100, Pittsburgh, PA"],
    )
    sidebar = _Layout(y=header.y - 7.0)
    sidebar.heading("EDUCATION")
    for part in (
        "PhD, Computer Science",
        "Example University",
        "2011",
        "MS, Computer Science",
        "Example University",
        "2007",
    ):
        sidebar.line(part)
    sidebar.heading("SKILLS")
    for part in ("Python", "Document parsing", "Layout analysis"):
        sidebar.line(part)
    sidebar.heading("LINKS")
    sidebar.line("example.edu/jordan")
    sidebar.line("github.com/jordanexample")
    main = _Layout(x=240.0, y=header.y - 7.0)
    for heading, entries in _ACADEMIC_PAGES[0][:1]:
        main.heading(heading)
        for title, years in entries:
            main.wrapped(title, 54)
            main.line(years)
            main.y -= 7.0
    first = header.lines + sidebar.lines + main.lines
    rest = [_academic_page(sections) for sections in _ACADEMIC_PAGES[1:]]
    return _pdf(
        [first, *rest], "Synthetic swiss two-column academic three-page ATS fixture"
    )


_RENDERS = {
    "single-column": _single_column,
    "modern-single-column": _modern_single_column,
    "two-column": _two_column,
    "modern-two-column": _modern_two_column,
    "modern-deedy": _modern_deedy,
    "vivid": _vivid,
}

_FIXTURES = {
    "swiss-single-academic-3p": lambda: _academic_three_pages(clean=False),
    "clean-academic-3p": lambda: _academic_three_pages(clean=True),
    "swiss-two-column-academic-3p": _two_column_academic_three_pages,
    "swiss-two-column-sparse": _sparse_two_column,
    "clean-small-caps": _clean_small_caps,
    "vivid-single": _vivid_single,
}


@lru_cache(maxsize=None)
def render(name: str) -> bytes:
    """A generated layout in the shape of the named template render."""
    try:
        return _RENDERS[name]()
    except KeyError:
        raise ValueError(f"unknown ATS render fixture: {name!r}") from None


@lru_cache(maxsize=None)
def fixture(name: str) -> bytes:
    """A generated layout for a parse problem a template once exposed."""
    try:
        return _FIXTURES[name]()
    except KeyError:
        raise ValueError(f"unknown ATS fixture: {name!r}") from None


def john_doe() -> dict[str, Any]:
    return normalize_resume_data(
        {
            "personalInfo": {
                "name": "John Doe",
                "title": "Senior Software Engineer",
                "email": "john.doe@email.com",
                "phone": "+1 (415) 555-0142",
                "location": "San Francisco, CA",
            },
            "summary": (
                "Senior Software Engineer with 5+ years of proven expertise designing "
                "and building scalable backend systems, distributed architectures, and "
                "cloud-native infrastructure."
            ),
            "workExperience": [
                {
                    "id": 1,
                    "title": "Senior Software Engineer",
                    "company": "Stripe",
                    "years": "Jan 2023 - Present",
                    "description": [
                        "Designed and implemented real-time fraud detection pipeline "
                        "processing 50K+ transactions per second using Kafka and Go, "
                        "reducing fraudulent charges by 18% through optimized "
                        "distributed system architecture",
                        "Mentored 3 junior engineers and established code review "
                        "standards adopted across payments platform team, ensuring "
                        "clean, testable code practices",
                    ],
                },
                {
                    "id": 2,
                    "title": "Software Engineer",
                    "company": "Figma",
                    "years": "Jun 2021 - Dec 2022",
                    "description": [
                        "Optimized canvas rendering performance, reducing frame drop "
                        "rate by 40% on large design files through WebGL batching and "
                        "database query optimization",
                    ],
                },
            ],
            "education": [
                {
                    "id": 1,
                    "institution": "UC Berkeley",
                    "degree": "Bachelor of Science, Computer Science",
                    "years": "2019",
                }
            ],
            "additional": {
                "technicalSkills": ["Go", "Python", "Kafka", "Docker", "Kubernetes"]
            },
        }
    )
