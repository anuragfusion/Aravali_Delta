"""Server-rendered HTML -> ParsedDocument -> the existing chunker (core/parsing/html.py).

The two fixtures are real pages saved unedited from public carrier sites (probe 2026-12-09, fetched
as Aravali-fetcher/0.1 after robots.txt). The inline snippets are markup shapes with placeholder
words, no appetite content. No network: fetch_pdf runs over httpx.MockTransport on fictitious hosts.
"""

from collections import Counter
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from core.chunking.chunk import ChunkConfig, chunk_document
from core.chunking.document import boilerplate
from core.chunking.pipeline import read_pdf
from core.config.settings import Settings
from core.ingest_trigger import store_global_pdf
from core.models.runs import TriggerError
from core.parsing.html import BODY_H, HEADING_H, is_html, parse_html
from core.sources.fetch import Bucket, FetchLimits, Robots, fetch_pdf

FIXTURES = Path(__file__).parent.parent / "fixtures" / "html"
AXIS = FIXTURES / "axis-allied-health-appetite.html"
COTERIE = FIXTURES / "coterie-small-business-eligibility-guide.html"
PAGE = b"""<!doctype html><html><head><title>t</title><style>.x{}</style>
<script>var hidden = "script text";</script></head><body>
<header>header text</header><nav><ul><li>nav text</li></ul></nav>
<h2>Heading one</h2><ul><li>item a</li><li>item <b>b</b></li></ul><p>para text</p>
<table><tr><th>col 1</th><th>col 2</th></tr><tr><td>cell a</td><td>cell b</td></tr></table>
<footer>footer text</footer><noscript>noscript text</noscript></body></html>"""


def lines(data: bytes) -> list[tuple[str, float]]:
    return [(w.text, w.box.h) for w in parse_html(data).pages[0].words]


def test_a_heading_tag_is_a_heading_line_and_text_is_body() -> None:
    got = dict(lines(PAGE))
    assert got["Heading one"] == HEADING_H and HEADING_H >= 1.25 * BODY_H
    assert got["item a"] == got["para text"] == BODY_H


def test_a_list_stays_under_its_heading_in_document_order() -> None:
    texts = [t for t, _ in lines(PAGE)]
    i = texts.index("Heading one")
    assert texts[i : i + 4] == ["Heading one", "item a", "item b", "para text"]


def test_script_style_nav_header_footer_and_noscript_text_is_dropped() -> None:
    text = " ".join(t for t, _ in lines(PAGE))
    for gone in ("script text", ".x{}", "nav text", "header text", "footer text", "noscript"):
        assert gone not in text


def test_a_table_row_is_one_line_with_its_cells_joined() -> None:
    texts = [t for t, _ in lines(PAGE)]
    assert "col 1 | col 2" in texts and "cell a | cell b" in texts
    real = [t for t, _ in lines(COTERIE.read_bytes())]
    assert "Office-Based | Yes | Yes | Recommended" in real


def test_the_parser_records_its_name_and_version() -> None:
    doc = parse_html(PAGE)
    assert doc.parser == "html.parser" and doc.parser_version.endswith("+h1")


def test_html_is_sniffed_from_the_bytes_and_a_pdf_is_not_html() -> None:
    assert is_html(AXIS.read_bytes()) and is_html(b"\n  <!DOCTYPE html><html></html>")
    assert not is_html(b"%PDF-1.7\n") and not is_html(b"log in")


def test_the_axis_target_classes_heading_keeps_its_list_in_the_chunks() -> None:
    doc, analysis = read_pdf(AXIS.read_bytes())  # the ingest path: html bytes go to parse_html
    chunks = chunk_document(doc, analysis, ChunkConfig("carrier_published"), boilerplate(doc))
    (target,) = [c for c in chunks if c.display_path == "Target classes"]
    assert target.text.splitlines()[:3] == [
        "Allied training schools",
        "Ambulance",
        "Blood, organ, and tissue services",
    ]
    assert target.page_start == 1 and Counter(c.chunk_kind for c in chunks) == {"prose": 8}


class Store:
    def __init__(self) -> None:
        self.put_keys: list[str] = []

    async def put(self, tenant_id: str, key: str, data: bytes) -> None:
        self.put_keys.append(key)


async def test_the_upload_trigger_still_refuses_html_bytes() -> None:
    """The ingest API takes PDFs only until the owner rules on html (docs/03-api.md): an html page
    comes in through the crawler, never through an upload."""
    store = Store()
    with pytest.raises(TriggerError) as refused:
        await store_global_pdf(store, Settings(), uuid4(), AXIS.read_bytes())  # type: ignore[arg-type]
    assert refused.value.code == "not_pdf" and store.put_keys == []


async def test_html_bytes_pass_the_trigger_only_from_the_fetcher_and_only_when_enabled() -> None:
    """Three locks: the format switch, the fetcher's own flag, and the bytes being html. An upload
    (html=False) is refused even with the switch on; with the switch off nothing gets in."""
    on, off, page = Settings(html_enabled=True), Settings(html_enabled=False), AXIS.read_bytes()
    store = Store()
    key = await store_global_pdf(store, on, uuid4(), page, html=True)  # type: ignore[arg-type]
    assert store.put_keys == [key]
    for settings, html in ((on, False), (off, True), (off, False)):
        with pytest.raises(TriggerError) as refused:
            await store_global_pdf(store, settings, uuid4(), page, html=html)  # type: ignore[arg-type]
        assert refused.value.code == "not_pdf"
    assert len(store.put_keys) == 1
    with pytest.raises(TriggerError):  # html=True does not excuse bytes that are not html
        await store_global_pdf(store, on, uuid4(), b"not a page", html=True)  # type: ignore[arg-type]


LIMITS = FetchLimits(max_bytes=10_000, timeout_seconds=5.0, user_agent="Aravali-fetcher/0.1")


def site(robots: str = "") -> tuple[httpx.AsyncClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text=robots) if robots else httpx.Response(404)
        return httpx.Response(200, content=PAGE)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


async def test_an_html_source_is_fetched_as_html_with_the_same_identity() -> None:
    c, seen = site()
    async with c:
        got = await fetch_pdf(c, "https://carrier.example/guide", LIMITS, Robots(), html=True)
    assert got.bucket is Bucket.FETCHED and got.body == PAGE
    assert {r.headers["user-agent"] for r in seen} == {"Aravali-fetcher/0.1"}


async def test_html_from_a_pdf_source_is_still_not_pdf() -> None:
    c, _ = site()
    async with c:
        got = await fetch_pdf(c, "https://carrier.example/guide.pdf", LIMITS, Robots())
    assert got.bucket is Bucket.NOT_PDF and got.body is None


async def test_a_robots_disallowed_html_source_is_still_never_requested() -> None:
    c, seen = site(robots="User-agent: *\nDisallow: /guide\n")
    async with c:
        got = await fetch_pdf(c, "https://carrier.example/guide", LIMITS, Robots(), html=True)
    assert got.bucket is Bucket.ROBOTS_DISALLOWED and got.robots_allowed is False
    assert [r.url.path for r in seen] == ["/robots.txt"]
