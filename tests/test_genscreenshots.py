"""
Tests for the screenshot-based OG image generator.

Tests pure logic without requiring Hugo or Playwright:
- Hugo list output parsing (URL mapping)
- Banner choice (page, section default, fallback)
- Banner path derivation
- Cache hit/miss logic and what a banner hash covers
- Font checks (designed vs fallback fonts)
- Front matter filtering (custom images, own banner, drafts)
- Section auto-discovery
- Staged file parsing
"""

import hashlib
import textwrap
from pathlib import Path

import pytest
from genscreenshots import (
    EXPECTED_FONTS,
    HIDE_CHROME_CSS,
    BannerPath,
    ContentFile,
    ScreenshotMode,
    banner_hash,
    banner_mode,
    check_cache,
    discover_sections,
    font_mismatches,
    load_hugo_config,
    parse_hugo_list,
    parse_staged_files,
    rendered_fonts,
    section_banner_default,
    should_skip,
)
from playwright.sync_api import sync_playwright


class TestParseHugoList:
    """Test parsing of `hugo list all` CSV output into URL map."""

    SAMPLE_CSV = textwrap.dedent(
        """\
        path,slug,title,date,expiryDate,publishDate,draft,permalink,kind,section
        content/blog/2025-07-which-hats-are-you-wearing.md,,Which hat are you wearing?,2025-07-12T15:06:00+08:00,0001-01-01T00:00:00Z,2025-07-12T15:06:00+08:00,false,https://bjorn.now/blog/2025/07/12/which-hat-are-you-wearing/,page,blog
        content/til/2025-08-01-macos-fingerprint-reader-sudo.md,,Enabling macOS fingerprint reader for sudo,2025-08-01T23:15:00+08:00,0001-01-01T00:00:00Z,2025-08-01T23:15:00+08:00,false,https://bjorn.now/til/2025-08-01-macos-fingerprint-reader-sudo/,page,til
        content/scrap/2025-09-03T132628.md,,,2025-09-03T13:26:28+02:00,0001-01-01T00:00:00Z,2025-09-03T13:26:28+02:00,false,https://bjorn.now/scrap/2025-09-03t132628/,page,scrap
        content/blog/_index.md,,Posts,2024-05-04T00:00:00Z,0001-01-01T00:00:00Z,2024-05-04T00:00:00Z,false,https://bjorn.now/blog/,section,blog
        content/blog/2025-09-12-unique-ids-when-testing.md,,Draft Post,2025-09-12T10:06:50+02:00,0001-01-01T00:00:00Z,2025-09-12T10:06:50+02:00,true,https://bjorn.now/blog/2025/09/12/draft-post/,page,blog
    """
    )

    def test_extracts_page_urls(self):
        url_map = parse_hugo_list(self.SAMPLE_CSV)
        assert (
            url_map["content/blog/2025-07-which-hats-are-you-wearing.md"]
            == "/blog/2025/07/12/which-hat-are-you-wearing/"
        )

    def test_handles_non_blog_sections(self):
        url_map = parse_hugo_list(self.SAMPLE_CSV)
        assert (
            url_map["content/til/2025-08-01-macos-fingerprint-reader-sudo.md"]
            == "/til/2025-08-01-macos-fingerprint-reader-sudo/"
        )

    def test_lowercases_scrap_urls(self):
        url_map = parse_hugo_list(self.SAMPLE_CSV)
        assert (
            url_map["content/scrap/2025-09-03T132628.md"] == "/scrap/2025-09-03t132628/"
        )

    def test_excludes_section_pages(self):
        url_map = parse_hugo_list(self.SAMPLE_CSV)
        assert "content/blog/_index.md" not in url_map

    def test_excludes_drafts(self):
        url_map = parse_hugo_list(self.SAMPLE_CSV)
        assert "content/blog/2025-09-12-unique-ids-when-testing.md" not in url_map

    def test_empty_input(self):
        url_map = parse_hugo_list(
            "path,slug,title,date,expiryDate,publishDate,draft,permalink,kind,section\n"
        )
        assert url_map == {}

    def test_returns_only_path_component(self):
        """Strips the scheme and host from the permalink, keeping only the path."""
        url_map = parse_hugo_list(self.SAMPLE_CSV)
        for url in url_map.values():
            assert url.startswith("/")
            assert "://" not in url


def site_config() -> dict:
    return {
        "cascade": [
            {"_target": {"path": "/link/**"}, "full": True},
            {"_target": {"path": "/crumb/**"}, "bannerDefault": "title"},
        ]
    }


class TestSectionBannerDefault:
    """Section defaults come from the cascade in hugo.toml."""

    @pytest.mark.parametrize(
        "section, want",
        [
            pytest.param("crumb", "title", id="section with a default"),
            pytest.param("link", None, id="section in the cascade without one"),
            pytest.param("til", None, id="section not in the cascade"),
        ],
    )
    def test_reads_the_sections_own_entry(self, section, want):
        assert section_banner_default(site_config(), section) == want

    def test_a_config_without_a_cascade_has_no_defaults(self):
        assert section_banner_default({}, "crumb") is None

    @pytest.mark.parametrize(
        "section, want",
        [
            ("blog", ScreenshotMode.TEMPLATE),
            ("crumb", ScreenshotMode.TEMPLATE),
            ("til", ScreenshotMode.PAGE),
            ("scrap", ScreenshotMode.PAGE),
            ("link", ScreenshotMode.PAGE),
            ("devlog", ScreenshotMode.PAGE),
            ("archive", ScreenshotMode.PAGE),
        ],
    )
    def test_defaults_of_this_site(self, section, want):
        config = load_hugo_config(Path(__file__).parent.parent)

        assert banner_mode({}, section_banner_default(config, section)) == want


class TestBannerMode:
    """The page's own banner wins, then the section default, then screenshot."""

    @pytest.mark.parametrize(
        "front_matter, section_default, want",
        [
            pytest.param({}, None, ScreenshotMode.PAGE, id="nothing set"),
            pytest.param({}, "title", ScreenshotMode.TEMPLATE, id="section default"),
            pytest.param(
                {"banner": "screenshot"},
                "title",
                ScreenshotMode.PAGE,
                id="page beats section",
            ),
            pytest.param(
                {"banner": "title"}, None, ScreenshotMode.TEMPLATE, id="page only"
            ),
            pytest.param(
                {"banner": None},
                "title",
                ScreenshotMode.TEMPLATE,
                id="left empty on the page",
            ),
        ],
    )
    def test_precedence(self, front_matter, section_default, want):
        assert banner_mode(front_matter, section_default) == want

    @pytest.mark.parametrize(
        "front_matter, section_default",
        [
            pytest.param({"banner": "page"}, "title", id="on the page"),
            pytest.param({}, "page", id="as a section default"),
        ],
    )
    def test_an_unknown_banner_names_the_valid_ones(
        self, front_matter, section_default
    ):
        with pytest.raises(
            ValueError, match="banner must be title or screenshot, got 'page'"
        ):
            banner_mode(front_matter, section_default)


class TestBannerPath:
    """Test banner image path derivation from content file paths."""

    def test_uses_content_basename_as_filename(self):
        cf = ContentFile(
            path=Path("content/blog/2025-07-which-hats-are-you-wearing.md"),
            section="blog",
        )
        assert BannerPath.for_content(cf) == Path(
            "assets/img/banners/2025-07-which-hats-are-you-wearing.png"
        )

    def test_til_section(self):
        cf = ContentFile(
            path=Path("content/til/2025-08-01-macos-fingerprint-reader-sudo.md"),
            section="til",
        )
        assert BannerPath.for_content(cf) == Path(
            "assets/img/banners/2025-08-01-macos-fingerprint-reader-sudo.png"
        )

    def test_scrap_with_timestamp_name(self):
        cf = ContentFile(
            path=Path("content/scrap/2025-09-03T132628.md"),
            section="scrap",
        )
        assert BannerPath.for_content(cf) == Path(
            "assets/img/banners/2025-09-03T132628.png"
        )

    def test_output_dir_is_assets_img_banners(self):
        cf = ContentFile(
            path=Path("content/link/2025-08-10-something.md"),
            section="link",
        )
        result = BannerPath.for_content(cf)
        assert result.parent == Path("assets/img/banners")

    def test_extension_is_png(self):
        cf = ContentFile(
            path=Path("content/crumb/2025-08-12-anthropic.md"),
            section="crumb",
        )
        result = BannerPath.for_content(cf)
        assert result.suffix == ".png"


class TestShouldSkip:
    """Test filtering logic for posts that should not get generated banners."""

    def test_skip_post_with_image_field(self):
        front_matter = {"image": "/img/2025/09-pizza.jpeg"}
        assert should_skip(front_matter) is True

    def test_skip_post_with_images_array(self):
        front_matter = {"images": [{"src": "/img/photo.jpg", "alt": "A photo"}]}
        assert should_skip(front_matter) is True

    def test_skip_draft(self):
        front_matter = {"draft": True}
        assert should_skip(front_matter) is True

    def test_dont_skip_regular_post(self):
        front_matter = {"title": "Hello", "date": "2025-01-01"}
        assert should_skip(front_matter) is False

    def test_dont_skip_post_with_empty_images(self):
        front_matter = {"images": []}
        assert should_skip(front_matter) is False

    def test_dont_skip_post_with_draft_false(self):
        front_matter = {"draft": False}
        assert should_skip(front_matter) is False

    def test_skip_post_with_image_map(self):
        front_matter = {"image": {"path": "/img/photo.jpg"}}
        assert should_skip(front_matter) is True

    @pytest.mark.parametrize("banner", ["title", "screenshot"])
    @pytest.mark.parametrize(
        "own_image", [{"image": "/img/a.jpg"}, {"images": [{"src": "/img/a.jpg"}]}]
    )
    def test_the_pages_own_banner_beats_its_images(self, own_image, banner):
        assert should_skip({**own_image, "banner": banner}) is False

    def test_skip_draft_with_its_own_banner(self):
        assert should_skip({"draft": True, "banner": "screenshot"}) is True


class TestCacheLogic:
    """Test cache hit/miss determination."""

    def test_cache_hit_when_hash_matches(self):
        content_hash = "abc123"
        cache = {"assets/img/banners/my-post.png": {"banner_hash": "abc123"}}
        banner_path = Path("assets/img/banners/my-post.png")
        assert check_cache(cache, banner_path, content_hash) is True

    def test_cache_miss_when_hash_differs(self):
        content_hash = "new_hash"
        cache = {"assets/img/banners/my-post.png": {"banner_hash": "old_hash"}}
        banner_path = Path("assets/img/banners/my-post.png")
        assert check_cache(cache, banner_path, content_hash) is False

    def test_cache_miss_when_not_in_cache(self):
        content_hash = "abc123"
        cache = {}
        banner_path = Path("assets/img/banners/my-post.png")
        assert check_cache(cache, banner_path, content_hash) is False

    def test_cache_miss_when_banner_file_missing(self, tmp_path):
        """Even if cache says hit, if the PNG file doesn't exist, it's a miss."""
        content_hash = "abc123"
        banner_path = tmp_path / "assets/img/banners/my-post.png"
        cache = {str(banner_path): {"banner_hash": "abc123"}}
        assert check_cache(cache, banner_path, content_hash, check_file=True) is False

    def test_cache_hit_when_banner_file_exists(self, tmp_path):
        """Cache hit when hash matches AND file exists."""
        banner_path = tmp_path / "assets/img/banners/my-post.png"
        banner_path.parent.mkdir(parents=True, exist_ok=True)
        banner_path.write_bytes(b"fake png")
        content_hash = "abc123"
        cache = {str(banner_path): {"banner_hash": "abc123"}}
        assert check_cache(cache, banner_path, content_hash, check_file=True) is True


def post(**overrides) -> dict:
    return {
        "title": "Slow looking",
        "subtitle": "Day 7",
        "date": "2026-12-07",
        **overrides,
    }


class TestBannerHash:
    """A banner is regenerated only when what it shows changes."""

    def test_template_banner_ignores_body_edits(self):
        before = banner_hash(ScreenshotMode.TEMPLATE, post(), "body")

        after = banner_hash(ScreenshotMode.TEMPLATE, post(), "edited body")

        assert after == before

    def test_template_banner_ignores_fields_it_does_not_show(self):
        before = banner_hash(ScreenshotMode.TEMPLATE, post(), "body")

        after = banner_hash(ScreenshotMode.TEMPLATE, post(date="2026-12-10"), "body")

        assert after == before

    @pytest.mark.parametrize(
        "changed",
        [
            pytest.param(post(title="Fast looking"), id="title changed"),
            pytest.param(post(subtitle="Day 8"), id="subtitle changed"),
            pytest.param(post(language="sv"), id="language added"),
        ],
    )
    def test_template_banner_changes_with_shown_fields(self, changed):
        before = banner_hash(ScreenshotMode.TEMPLATE, post(), "body")

        after = banner_hash(ScreenshotMode.TEMPLATE, changed, "body")

        assert after != before

    def test_page_banner_is_md5_of_whole_file(self):
        assert (
            banner_hash(ScreenshotMode.PAGE, post(), "body")
            == hashlib.md5(b"body").hexdigest()
        )

    def test_page_banner_changes_with_body_edits(self):
        before = banner_hash(ScreenshotMode.PAGE, post(), "body")

        after = banner_hash(ScreenshotMode.PAGE, post(), "edited body")

        assert after != before


def wanted_fonts() -> dict[str, str]:
    return {"h1.title": "Avenir", "p.subtitle": "Charter"}


def rendered(**overrides) -> dict[str, list[str]]:
    return {"h1.title": ["Avenir"], "p.subtitle": ["Charter"], **overrides}


class TestFontMismatches:
    """A banner is only written when it renders with its designed fonts."""

    def test_no_mismatches_when_rendered_with_designed_fonts(self):
        assert font_mismatches(wanted_fonts(), rendered()) == []

    @pytest.mark.parametrize(
        "fonts, want",
        [
            pytest.param(
                rendered(**{"h1.title": ["DejaVu Sans"]}),
                ["h1.title wants Avenir, rendered with DejaVu Sans"],
                id="fallback sans for the title",
            ),
            pytest.param(
                rendered(**{"p.subtitle": ["Bitstream Charter"]}),
                ["p.subtitle wants Charter, rendered with Bitstream Charter"],
                id="similar but different family is a mismatch",
            ),
            pytest.param(
                rendered(**{"h1.title": []}),
                ["h1.title wants Avenir, rendered with nothing"],
                id="no fonts reported",
            ),
        ],
    )
    def test_reports_each_selector_without_its_font(self, fonts, want):
        assert font_mismatches(wanted_fonts(), fonts) == want

    def test_family_name_with_weight_suffix_matches(self):
        assert (
            font_mismatches(wanted_fonts(), rendered(**{"h1.title": ["Avenir Heavy"]}))
            == []
        )

    def test_fallback_for_some_glyphs_still_matches(self):
        fonts = rendered(**{"h1.title": ["Avenir", "Noto Color Emoji"]})

        assert font_mismatches(wanted_fonts(), fonts) == []

    def test_selector_matching_no_element_is_not_checked(self):
        fonts = {"h1.title": ["Avenir"]}

        assert font_mismatches(wanted_fonts(), fonts) == []


class TestDiscoverSections:
    """Test section auto-discovery from filesystem."""

    def test_finds_sections_with_md_files(self, tmp_path):
        content_dir = tmp_path / "content"
        (content_dir / "blog").mkdir(parents=True)
        (content_dir / "blog" / "post.md").write_text("---\ntitle: hi\n---")
        (content_dir / "til").mkdir()
        (content_dir / "til" / "thing.md").write_text("---\ntitle: thing\n---")

        sections = discover_sections(content_dir)
        assert set(sections) == {"blog", "til"}

    def test_ignores_directories_without_md_files(self, tmp_path):
        content_dir = tmp_path / "content"
        (content_dir / "blog").mkdir(parents=True)
        (content_dir / "blog" / "post.md").write_text("content")
        (content_dir / "empty_dir").mkdir()

        sections = discover_sections(content_dir)
        assert sections == ["blog"]

    def test_ignores_non_directory_entries(self, tmp_path):
        content_dir = tmp_path / "content"
        content_dir.mkdir(parents=True)
        (content_dir / "about.md").write_text("about page")
        (content_dir / "blog").mkdir()
        (content_dir / "blog" / "post.md").write_text("content")

        sections = discover_sections(content_dir)
        assert sections == ["blog"]

    def test_ignores_index_only_sections(self, tmp_path):
        """A section with only _index.md and no regular content should not be discovered."""
        content_dir = tmp_path / "content"
        (content_dir / "empty_section").mkdir(parents=True)
        (content_dir / "empty_section" / "_index.md").write_text(
            "---\ntitle: Index\n---"
        )

        sections = discover_sections(content_dir)
        assert sections == []

    def test_sections_with_regular_content_discovered(self, tmp_path):
        content_dir = tmp_path / "content"
        (content_dir / "til").mkdir(parents=True)
        (content_dir / "til" / "_index.md").write_text("---\ntitle: TIL\n---")
        (content_dir / "til" / "2025-something.md").write_text("content")

        sections = discover_sections(content_dir)
        assert sections == ["til"]


class TestParseStagedFiles:
    """Test parsing of git diff output for --staged-only mode."""

    def test_parses_content_files(self):
        git_output = textwrap.dedent(
            """\
            content/blog/2025-07-my-post.md
            content/til/2025-08-something.md
            README.md
            script/build
        """
        )
        result = parse_staged_files(git_output)
        assert result == [
            Path("content/blog/2025-07-my-post.md"),
            Path("content/til/2025-08-something.md"),
        ]

    def test_ignores_non_content_files(self):
        git_output = "README.md\nscript/build\n"
        result = parse_staged_files(git_output)
        assert result == []

    def test_ignores_index_files(self):
        git_output = "content/blog/_index.md\ncontent/blog/real-post.md\n"
        result = parse_staged_files(git_output)
        assert result == [Path("content/blog/real-post.md")]

    def test_handles_empty_input(self):
        result = parse_staged_files("")
        assert result == []

    def test_handles_deleted_files_gracefully(self):
        """Deleted files show up in git diff but don't exist — should still be parsed."""
        git_output = "content/blog/deleted-post.md\n"
        result = parse_staged_files(git_output)
        assert result == [Path("content/blog/deleted-post.md")]


def test_a_hidden_subtitle_is_not_taken_for_a_missing_font():
    """Screenshots hide the header, so its subtitle renders no fonts."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.set_content(
            f"<style>{HIDE_CHROME_CSS}</style>"
            "<main><header><p class='subtitle'>Hidden</p></header>"
            "<div class='content'><p>Shown</p></div></main>"
        )
        fonts = rendered_fonts(page, EXPECTED_FONTS[ScreenshotMode.PAGE])
        browser.close()

    assert fonts and all(fonts.values())
