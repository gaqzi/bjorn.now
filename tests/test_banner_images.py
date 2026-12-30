"""
Test banner image detection and meta tag generation for the "which-hat-are-you-wearing" post.

Tests verify:
1. Banner path resolution and meta tag generation
2. Banner image file existence in static files
3. Which image wins when a post has its own images and a generated banner
"""

import subprocess
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

PROJECT_ROOT = Path(__file__).parent.parent

# Named after a post whose generated banner is in the repo, so it has one
WITH_BANNER = "2025-07-which-hats-are-you-wearing"
WITHOUT_BANNER = "no-generated-banner"
GENERATED = f"/img/banners/{WITH_BANNER}.png"
OWN = "/img/banners/default.png"


class TestBannerImages:
    """Test suite for banner image functionality for the which-hat-are-you-wearing post."""

    def test_which_hat_are_you_wearing_banner(self, hugo_site, get_post_html_fixture):
        soup = get_post_html_fixture("blog/2025/07/12/which-hat-are-you-wearing")

        og_image = soup.find("meta", attrs={"property": "og:image"})
        assert (
            og_image is not None
        ), "which-hat-are-you-wearing post should have og:image"

        image_url = og_image.get("content", "")
        assert (
            "/img/banners/2025-07-which-hats-are-you-wearing.png" in image_url
        ), f"which-hat-are-you-wearing should use specific banner, got: {image_url}"

        og_width = soup.find("meta", attrs={"property": "og:image:width"})
        og_height = soup.find("meta", attrs={"property": "og:image:height"})

        assert og_width is not None, "Should have og:image:width"
        assert og_height is not None, "Should have og:image:height"
        assert og_width.get("content") == "1200", "og:image:width should be 1200"
        assert og_height.get("content") == "630", "og:image:height should be 630"

        assert image_url.startswith(
            "http"
        ), f"og:image should be absolute URL, got: {image_url}"

        twitter_card = soup.find("meta", attrs={"name": "twitter:card"})
        assert twitter_card is not None, "Should have twitter:card meta tag"
        card_type = twitter_card.get("content", "")
        assert (
            card_type == "summary_large_image"
        ), f"Posts with banner images should use summary_large_image, got: {card_type}"


@pytest.mark.parametrize("own_image", [f"image: {OWN}", f"images: [{{src: {OWN}}}]"])
@pytest.mark.parametrize(
    "name, banner, want",
    [
        pytest.param(WITH_BANNER, "", OWN, id="section default loses"),
        pytest.param(WITH_BANNER, "banner: screenshot", GENERATED, id="own banner"),
        pytest.param(
            WITHOUT_BANNER, "banner: screenshot", OWN, id="banner not generated yet"
        ),
    ],
)
def test_only_the_pages_own_banner_beats_its_images(
    tmp_path, own_image, name, banner, want
):
    post = tmp_path / "content" / "crumb" / f"{name}.md"
    post.parent.mkdir(parents=True)
    post.write_text(
        f"---\ntitle: A post\ndate: 2025-01-01\n{own_image}\n{banner}\n---\nText.\n"
    )
    result = subprocess.run(
        [
            "hugo",
            "--contentDir",
            str(tmp_path / "content"),
            "--destination",
            str(tmp_path / "public"),
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    html = (tmp_path / "public" / "crumb" / name / "index.html").read_text()
    og_image = BeautifulSoup(html, "lxml").find("meta", property="og:image")

    assert og_image["content"] == f"https://bjorn.now{want}"
