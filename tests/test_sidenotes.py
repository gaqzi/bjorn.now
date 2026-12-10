"""
Black-box tests for the sidenote shortcode, built from fixture content only.

The markup tests pin what the behaviour relies on: every number controls
its own note (ids stay unique when several posts share a list page), notes
render Markdown, and feeds get a plain parenthetical. The browser tests
drive the real page for the interaction paths: margin notes on desktop,
and notes expanded inline on a phone, several at once.
"""

import subprocess
import tempfile
import threading
from dataclasses import dataclass, replace
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).parent.parent
FIXTURE_CONTENT = Path(__file__).parent / "fixtures" / "sidenotes" / "content"


@pytest.fixture(scope="module")
def sidenote_site():
    with tempfile.TemporaryDirectory() as temp_dir:
        output_dir = Path(temp_dir) / "public"
        result = subprocess.run(
            [
                "hugo",
                "--contentDir",
                str(FIXTURE_CONTENT),
                "--destination",
                str(output_dir),
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Hugo build failed: {result.stderr}")

        yield output_dir


@dataclass(frozen=True)
class Sidenote:
    html: str
    number_controls_it: bool
    starts_hidden: bool
    links_to_itself: bool


def sidenote(**overrides) -> Sidenote:
    clean = Sidenote(
        html="Its own note.",
        number_controls_it=True,
        starts_hidden=True,
        links_to_itself=True,
    )
    return replace(clean, **overrides)


def markdown_note(**overrides) -> Sidenote:
    return sidenote(
        html='A <em>short</em> note with a <a href="https://example.com">link</a>.',
        **overrides,
    )


def sidenotes_on(page: Path) -> list[Sidenote]:
    soup = BeautifulSoup(page.read_text(encoding="utf-8"), "lxml")
    found = []
    for number in soup.select(".sidenote-number"):
        toggle = number.select_one(".sidenote-toggle")
        note = number.find_next_sibling(class_="sidenote")
        link = note.select_one(".sidenote-link").extract()
        found.append(
            Sidenote(
                html=note.decode_contents().strip(),
                number_controls_it=soup.find(id=toggle["aria-controls"]) is note,
                starts_hidden=note.has_attr("hidden"),
                links_to_itself=link["href"] == f"#{note['id']}",
            )
        )
    return found


def feed_content(feed: Path) -> dict[str, str]:
    soup = BeautifulSoup(feed.read_text(encoding="utf-8"), "xml")
    return {
        item.title.string: item.find("encoded").string.strip()
        for item in soup.find_all("item")
    }


def test_a_note_starts_hidden_behind_a_number_that_controls_it(
    sidenote_site,
):
    got = sidenotes_on(sidenote_site / "crumb/another-with-sidenote/index.html")

    assert got == [sidenote()]


def test_notes_render_markdown_and_keep_their_order(sidenote_site):
    got = sidenotes_on(sidenote_site / "crumb/with-sidenotes/index.html")

    assert got == [
        markdown_note(),
        sidenote(html="Second note."),
    ]


def test_each_number_controls_its_own_note_when_posts_share_a_list_page(
    sidenote_site,
):
    got = sidenotes_on(sidenote_site / "crumb/index.html")

    assert got == [
        markdown_note(),
        sidenote(html="Second note."),
        sidenote(),
    ]


def test_feeds_show_notes_as_parentheticals(sidenote_site):
    got = feed_content(sidenote_site / "crumb/feed.xml")

    assert got == {
        "With sidenotes": '<p>A sentence with a note. <small>(A <em>short</em> note with a <a href="https://example.com">link</a>.)</small> And another. <small>(Second note.)</small></p>',
        "Another with a sidenote": "<p>A different post. <small>(Its own note.)</small></p>",
    }


@pytest.fixture(scope="module")
def site_url(sidenote_site):
    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(QuietHandler, directory=str(sidenote_site))
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


PHONE = {"width": 390, "height": 800}
DESKTOP = {"width": 1280, "height": 800}


@dataclass(frozen=True)
class NoteOnScreen:
    shown: bool
    announced_open: bool


def note_on_screen(**overrides) -> NoteOnScreen:
    clean = NoteOnScreen(shown=False, announced_open=False)
    return replace(clean, **overrides)


def open_note(**overrides) -> NoteOnScreen:
    return note_on_screen(shown=True, announced_open=True, **overrides)


def notes_after_tapping(
    browser, site_url, viewport, taps, javascript=True
) -> list[NoteOnScreen]:
    page = browser.new_page(viewport=viewport, java_script_enabled=javascript)
    page.goto(f"{site_url}/crumb/with-sidenotes/")
    for index in taps:
        page.locator(".sidenote-toggle").nth(index).click()

    notes = [
        NoteOnScreen(
            shown=page.locator(".sidenote").nth(index).is_visible(),
            announced_open=toggle.get_attribute("aria-expanded") == "true",
        )
        for index, toggle in enumerate(page.locator(".sidenote-toggle").all())
    ]
    page.close()
    return notes


def test_notes_start_closed_on_a_phone(browser, site_url):
    got = notes_after_tapping(browser, site_url, PHONE, taps=[])

    assert got == [note_on_screen(), note_on_screen()]


def test_tapping_two_numbers_on_a_phone_keeps_both_notes_open(browser, site_url):
    got = notes_after_tapping(browser, site_url, PHONE, taps=[0, 1])

    assert got == [open_note(), open_note()]


def test_tapping_an_open_number_again_closes_only_its_note(browser, site_url):
    got = notes_after_tapping(browser, site_url, PHONE, taps=[0, 1, 0])

    assert got == [note_on_screen(), open_note()]


def test_a_phone_without_javascript_shows_every_note_expanded(browser, site_url):
    got = notes_after_tapping(browser, site_url, PHONE, taps=[], javascript=False)

    assert got == [note_on_screen(shown=True), note_on_screen(shown=True)]


def test_notes_show_in_the_margin_on_desktop_without_tapping(browser, site_url):
    got = notes_after_tapping(browser, site_url, DESKTOP, taps=[])

    assert got == [note_on_screen(shown=True), note_on_screen(shown=True)]
