"""
Black-box tests for the image slideshow, built from fixture content only.

The markup tests pin the optional captions (escaped, left out when empty),
the feed's plain figures, and that every page showing a slideshow loads
what it needs. The browser tests drive the real page: the caption follows
the photo, the pills sit between the two without covering either, in the
page and in the lightbox, and slideshows sharing a list page don't affect
each other.
"""

import subprocess
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).parent.parent
FIXTURE_CONTENT = Path(__file__).parent / "fixtures" / "slideshow" / "content"

FIRST_CAPTION = 'Fish & "chips" <b>5 > 4</b> ]]>'
LAST_CAPTION = "The last one"


@pytest.fixture(scope="module")
def slideshow_site():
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


def soup_of(page: Path) -> BeautifulSoup:
    return BeautifulSoup(page.read_text(encoding="utf-8"), "lxml")


def test_captions_are_escaped_and_tied_to_their_slide(slideshow_site):
    soup = soup_of(slideshow_site / "crumb/captioned/index.html")

    got = [(c["data-slide"], c.string) for c in soup.select(".slideshow-caption")]

    assert got == [("0", FIRST_CAPTION), ("2", LAST_CAPTION)]


def test_no_caption_area_when_every_caption_is_empty(slideshow_site):
    soup = soup_of(slideshow_site / "crumb/uncaptioned/index.html")

    assert len(soup.select(".slideshow-slide")) == 2
    assert soup.select(".slideshow-captions") == []


def test_feed_shows_captioned_images_as_figures(slideshow_site):
    soup = BeautifulSoup(
        (slideshow_site / "crumb/feed.xml").read_text(encoding="utf-8"), "xml"
    )
    got = {}
    for item in soup.find_all("item"):
        content = BeautifulSoup(item.find("encoded").string, "html.parser")
        got[item.title.string] = [
            (
                image["alt"],
                image.parent.figcaption.string if image.parent.name == "figure" else "",
            )
            for image in content.find_all("img")
        ]

    assert got == {
        "Captioned": [
            ("First", FIRST_CAPTION),
            ("Second", ""),
            ("Third", LAST_CAPTION),
        ],
        "Single": [("Only", "")],
        "Uncaptioned": [("Empty caption", ""), ("No caption", "")],
    }


@pytest.mark.parametrize(
    "page, has_slideshow",
    [
        ("index.html", True),
        ("crumb/index.html", True),
        ("crumb/captioned/index.html", True),
        ("til/index.html", False),
        ("til/no-slideshow/index.html", False),
    ],
)
def test_slideshow_assets_load_only_where_one_is_shown(
    slideshow_site, page, has_slideshow
):
    soup = soup_of(slideshow_site / page)

    got = {
        "css": bool(soup.select('link[rel="stylesheet"][href*="/css/slideshow"]')),
        "js": bool(soup.select('script[src*="/js/slideshow"]')),
    }

    assert got == {"css": has_slideshow, "js": has_slideshow}


@pytest.fixture(scope="module")
def site_url(slideshow_site):
    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(QuietHandler, directory=str(slideshow_site))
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


@pytest.fixture
def open_page(browser, site_url):
    page = browser.new_page(viewport={"width": 1280, "height": 800})

    def _open(path):
        page.goto(f"{site_url}{path}")
        return page

    yield _open
    page.close()


PHONE = {
    "viewport": {"width": 390, "height": 800},
    "has_touch": True,
    "is_mobile": True,
}
DESKTOP = {"viewport": {"width": 1280, "height": 800}}


def shown_captions(slideshow) -> list[str]:
    captions = slideshow.locator(".slideshow-caption").all()
    return [c.text_content() for c in captions if c.is_visible()]


def test_the_caption_follows_the_photo(open_page):
    slideshow = open_page("/crumb/captioned/").locator(".image-slideshow")

    got = [shown_captions(slideshow)]
    for _ in range(3):
        slideshow.locator(".slideshow-nav-next").click()
        got.append(shown_captions(slideshow))

    assert got == [[FIRST_CAPTION], [], [LAST_CAPTION], [FIRST_CAPTION]]


def test_the_page_does_not_jump_between_captions(open_page):
    slideshow = open_page("/crumb/captioned/").locator(".image-slideshow")

    heights = set()
    for _ in range(3):
        heights.add(slideshow.bounding_box()["height"])
        slideshow.locator(".slideshow-nav-next").click()

    assert len(heights) == 1


def test_the_lightbox_shows_the_current_caption_as_text(open_page):
    page = open_page("/crumb/captioned/")
    page.locator(".slideshow-slide img").first.click()
    lightbox = page.locator(".slideshow-lightbox.active")

    got = [shown_captions(lightbox)]
    for _ in range(2):
        lightbox.locator(".lightbox-nav-next").click()
        got.append(shown_captions(lightbox))

    assert got == [[FIRST_CAPTION], [], [LAST_CAPTION]]


def open_lightbox(page):
    """Open it and wait for its photos, whose sizes settle the layout."""
    page.locator(".slideshow-slide img").first.click()
    page.wait_for_function(
        "() => { const photos = [...document.querySelectorAll('.lightbox-slide img')];"
        " return photos.length && photos.every(p => p.complete && p.naturalWidth); }"
    )


def stacking(page, *selectors) -> list[bool]:
    """Whether each visible element ends before the next one starts."""
    boxes = [page.locator(selector).bounding_box() for selector in selectors]
    return [
        above["y"] + above["height"] <= below["y"] + 0.5
        for above, below in zip(boxes, boxes[1:])
    ]


@pytest.mark.parametrize(
    "device", [pytest.param(PHONE, id="phone"), pytest.param(DESKTOP, id="desktop")]
)
def test_pills_sit_between_the_photo_and_its_caption(browser, site_url, device):
    page = browser.new_page(**device)
    page.goto(f"{site_url}/crumb/captioned/")
    caption = ".slideshow-caption.active"

    in_page = stacking(
        page,
        ".slideshow-images",
        ".slideshow-indicators",
        f".image-slideshow {caption}",
    )
    open_lightbox(page)
    in_lightbox = stacking(
        page, ".lightbox-images", ".lightbox-indicators", f".lightbox-content {caption}"
    )
    controls = page.locator(".lightbox-nav-next").bounding_box()
    pills = page.locator(".lightbox-indicators").bounding_box()
    captions = page.locator(".lightbox-content .slideshow-captions").bounding_box()
    arrows_clear_of_text = (
        controls["y"] + controls["height"] <= pills["y"]
        or captions["y"] + captions["height"] <= controls["y"]
    )
    page.close()

    assert in_page == [True, True]
    assert in_lightbox == [True, True]
    assert arrows_clear_of_text


@pytest.mark.parametrize(
    "device", [pytest.param(PHONE, id="phone"), pytest.param(DESKTOP, id="desktop")]
)
def test_the_lightbox_fits_a_tall_photo_on_the_screen(browser, site_url, device):
    page = browser.new_page(**device)
    page.goto(f"{site_url}/crumb/captioned/")
    open_lightbox(page)
    page.locator(".lightbox-indicator").nth(1).click()

    frame = page.locator(".lightbox-images").bounding_box()
    photo = page.locator(".lightbox-slide img").nth(1).bounding_box()
    caption_area = page.locator(".lightbox-content .slideshow-captions").bounding_box()
    page.close()

    assert photo["y"] >= frame["y"] - 0.5
    assert photo["y"] + photo["height"] <= frame["y"] + frame["height"] + 0.5
    assert caption_area["y"] + caption_area["height"] <= device["viewport"]["height"]


@pytest.mark.parametrize(
    "viewport, limit",
    [
        pytest.param((1280, 800), "screen", id="fills the screen's height"),
        pytest.param((2560, 1800), "photo", id="never beyond its own pixels"),
    ],
)
def test_the_lightbox_shows_the_photo_as_large_as_it_can(
    browser, site_url, viewport, limit
):
    width, height = viewport
    page = browser.new_page(viewport={"width": width, "height": height})
    page.goto(f"{site_url}/crumb/captioned/")
    open_lightbox(page)
    page.locator(".lightbox-indicator").nth(1).click()

    photo = page.locator(".lightbox-slide img").nth(1)
    pills = page.locator(".lightbox-indicators").bounding_box()["height"]
    captions = page.locator(".lightbox-content .slideshow-captions").bounding_box()
    natural = photo.evaluate("photo => photo.naturalHeight")
    got = photo.bounding_box()["height"]
    page.close()

    margin = 24
    room = height - pills - captions["height"] - margin
    assert {"screen": room <= got < natural, "photo": got == natural}[limit]


def test_a_single_photo_has_no_pills_or_arrows(slideshow_site):
    soup = soup_of(slideshow_site / "crumb/single/index.html")

    assert len(soup.select(".slideshow-slide")) == 1
    assert (
        soup.select(".slideshow-wrapper :is([class*=indicators], [class*=-nav-])") == []
    )


def test_slideshows_on_a_list_page_move_independently(open_page):
    page = open_page("/crumb/")
    captioned, uncaptioned = page.locator(".image-slideshow").all()[:2]

    uncaptioned.locator(".slideshow-nav-next").click()

    active = [
        s.locator(".slideshow-slide.active").get_attribute("data-slide")
        for s in (captioned, uncaptioned)
    ]
    assert active == ["0", "1"]
    assert shown_captions(captioned) == [FIRST_CAPTION]
