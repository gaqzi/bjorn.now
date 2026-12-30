#!/usr/bin/env -S uv run python3
"""
OG Image Generator using Playwright screenshots.

Two kinds of banner:
- title: screenshots the banner template at /{path}/banner.html
- screenshot: screenshots the rendered page with injected CSS to hide chrome

A post picks one with `banner` in its front matter. Otherwise its section's
bannerDefault in hugo.toml's cascade applies, and then screenshot. Posts with
their own `image` or `images` only get a banner when they set `banner`.

Discovers content from markdown files, caches via MD5 of file content, and only
regenerates when source changes.

Usage:
  script/genscreenshots.py              # Generate all missing/changed banners
  script/genscreenshots.py --staged-only # Only process git-staged content files
"""

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from enum import Enum
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import frontmatter

from blog.optimize_png import optimize_files

# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------


class ScreenshotMode(Enum):
    """The values are what `banner` and `bannerDefault` accept."""

    TEMPLATE = "title"
    PAGE = "screenshot"


@dataclass
class ContentFile:
    path: Path
    section: str


# ---------------------------------------------------------------------------
# Pure functions (tested without Hugo/Playwright)
# ---------------------------------------------------------------------------

# CSS injected into page-mode screenshots to hide site chrome and add branding
HIDE_CHROME_CSS = """
header, nav, footer, .mobile-menu-toggle, .sidebar, .menu,
.prev-next-nav, .post-meta, .page-header { display: none !important; }
main { margin: 0 !important; padding: 1.5rem !important; padding-top: 4rem !important; }
body { overflow: hidden !important; }
"""

# JS injected into page-mode screenshots to add "bjorn.now" branding
# Matches the masthead style from single.banner.html
BRANDING_JS = """
(() => {
    const el = document.createElement('div');
    el.id = 'og-branding';
    el.textContent = 'bjorn.now';
    el.style.cssText = `
        position: fixed; top: 0; left: 0; right: 0;
        padding: 0.6rem 1.5rem;
        font-size: 24px; font-weight: 800;
        font-family: Avenir, Montserrat, Corbel, 'URW Gothic', source-sans-pro, sans-serif;
        letter-spacing: -0.02em;
        color: white;
        text-decoration: underline;
        text-decoration-color: #9E9EFF;
        text-decoration-thickness: 3px;
        text-underline-offset: 5px;
        z-index: 99999;
    `;
    document.body.prepend(el);
})();
"""


def parse_hugo_list(csv_text: str) -> dict[str, str]:
    """Parse `hugo list all` CSV output into {content_path: url_path} mapping.

    Only includes regular pages (kind=page), excludes drafts.
    """
    result = {}
    reader = csv.DictReader(csv_text.strip().splitlines())
    for row in reader:
        if row.get("kind") != "page":
            continue
        if row.get("draft") == "true":
            continue
        path = row.get("path", "")
        permalink = row.get("permalink", "")
        if path and permalink:
            url_path = urlparse(permalink).path
            result[path] = url_path
    return result


class BannerPath:
    @staticmethod
    def for_content(cf: ContentFile) -> Path:
        """Derive banner image path from content file. Uses ContentBaseName (filename without .md)."""
        return Path("assets/img/banners") / f"{cf.path.stem}.png"


def section_banner_default(config: dict, section: str) -> Optional[str]:
    """The bannerDefault that hugo.toml's cascade sets for a section, if any."""
    for entry in config.get("cascade", []):
        pattern = entry.get("_target", {}).get("path", "")
        if "bannerDefault" in entry and fnmatchcase(f"/{section}/post", pattern):
            return entry["bannerDefault"]
    return None


def banner_mode(front_matter: dict, section_default: Optional[str]) -> ScreenshotMode:
    """Pick the banner: the post's own, the section default, then screenshot."""
    banner = front_matter.get("banner") or section_default or ScreenshotMode.PAGE.value
    try:
        return ScreenshotMode(banner)
    except ValueError:
        valid = " or ".join(mode.value for mode in ScreenshotMode)
        raise ValueError(f"banner must be {valid}, got {banner!r}") from None


def should_skip(front_matter: dict) -> bool:
    """Check if a post should be skipped (has custom image or is a draft)."""
    if front_matter.get("draft"):
        return True

    # A banner set on the post itself beats its images (keep in sync with
    # partials/head/banner-image.html)
    if front_matter.get("banner"):
        return False

    # Skip if post has a custom image
    if front_matter.get("image"):
        return True

    # Skip if post has a non-empty images array
    images = front_matter.get("images")
    if images and len(images) > 0:
        return True

    return False


def check_cache(
    cache: dict,
    banner_path: Path,
    content_hash: str,
    check_file: bool = False,
) -> bool:
    """Check if a banner is up-to-date in the cache.

    Returns True if the cached hash (see banner_hash) matches and
    (optionally) the file exists.
    """
    key = str(banner_path)
    entry = cache.get(key, {})
    if entry.get("banner_hash") != content_hash:
        return False
    if check_file and not banner_path.exists():
        return False
    return True


# Front matter fields the banner template renders. Only these change a
# template-mode banner, so a body edit doesn't regenerate it.
TEMPLATE_FIELDS = ("title", "subtitle", "language")


def banner_hash(mode: ScreenshotMode, front_matter: dict, file_text: str) -> str:
    """Hash of what a banner shows: its front matter fields in template
    mode, the whole file in page mode (the screenshot is of the page)."""
    if mode == ScreenshotMode.PAGE:
        return hashlib.md5(file_text.encode()).hexdigest()
    shown = {k: front_matter.get(k) for k in TEMPLATE_FIELDS}
    return hashlib.md5(
        json.dumps(shown, sort_keys=True, default=str).encode()
    ).hexdigest()


# The fonts each mode is designed around, as {selector: family}. A banner
# rendered without them (missing fonts on Linux) looks completely different.
EXPECTED_FONTS = {
    ScreenshotMode.TEMPLATE: {
        "h1.title": "Avenir",
        "p.subtitle": "Charter",
    },
    ScreenshotMode.PAGE: {
        "#og-branding": "Avenir",
        "main .content p": "Charter",
    },
}


def font_mismatches(
    expected: dict[str, str], rendered: dict[str, list[str]]
) -> list[str]:
    """Describe each selector whose rendered fonts lack the expected family.

    `rendered` maps a selector to the families Chromium used for it; a
    selector absent from `rendered` matched no element and is not checked.
    """
    problems = []
    for selector, family in expected.items():
        if selector not in rendered:
            continue
        used = rendered[selector]
        # Prefix match: some systems report a weight in the family name
        if not any(name.startswith(family) for name in used):
            problems.append(
                f"{selector} wants {family}, rendered with {', '.join(used) or 'nothing'}"
            )
    return problems


def discover_sections(content_dir: Path) -> list[str]:
    """Auto-discover content sections from the filesystem.

    A section is a subdirectory of content/ that contains at least one .md file
    (excluding _index.md).
    """
    sections = []
    for entry in sorted(content_dir.iterdir()):
        if not entry.is_dir():
            continue
        # Check for at least one non-index markdown file
        has_content = any(
            f.suffix == ".md" and f.name != "_index.md" for f in entry.iterdir()
        )
        if has_content:
            sections.append(entry.name)
    return sections


def parse_staged_files(git_output: str) -> list[Path]:
    """Parse git diff output to find staged content files."""
    result = []
    for line in git_output.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("content/") and line.endswith(".md"):
            p = Path(line)
            if p.name != "_index.md":
                result.append(p)
    return result


# ---------------------------------------------------------------------------
# I/O and orchestration (not unit-tested)
# ---------------------------------------------------------------------------


def load_hugo_config(project_root: Path) -> dict:
    """Load hugo.toml and return the parsed config."""
    config_path = project_root / "hugo.toml"
    with open(config_path, "rb") as f:
        return tomllib.load(f)


def get_url_map(project_root: Path) -> dict[str, str]:
    """Run `hugo list all` and return {content_path: url_path} mapping."""
    result = subprocess.run(
        ["hugo", "list", "all"],
        capture_output=True,
        text=True,
        cwd=project_root,
    )
    if result.returncode != 0:
        raise RuntimeError(f"hugo list all failed:\n{result.stderr}")
    return parse_hugo_list(result.stdout)


def collect_content_files(
    project_root: Path,
    sections: list[str],
    url_map: dict[str, str],
    staged_only: Optional[list[Path]] = None,
) -> list[ContentFile]:
    """Scan content directories and return ContentFile objects for eligible posts."""
    content_dir = project_root / "content"
    results = []

    for section in sections:
        section_dir = content_dir / section
        if not section_dir.is_dir():
            continue

        for md_file in sorted(section_dir.glob("*.md")):
            if md_file.name == "_index.md":
                continue

            # If --staged-only, skip files not in the staged list
            rel_path = md_file.relative_to(project_root)
            if staged_only is not None and rel_path not in staged_only:
                continue

            # Skip files not in the URL map (e.g. drafts that Hugo excluded)
            if str(rel_path) not in url_map:
                continue

            try:
                post = frontmatter.load(str(md_file))
            except Exception as e:
                print(f"Warning: could not parse {md_file}: {e}")
                continue

            fm = post.metadata
            if should_skip(fm):
                continue

            results.append(
                ContentFile(
                    path=rel_path,
                    section=section,
                )
            )

    return results


def start_hugo(project_root: Path, port: int) -> subprocess.Popen:
    """Start hugo server and wait until it's ready."""
    proc = subprocess.Popen(
        [
            "hugo",
            "server",
            "--disableLiveReload",
            "--port",
            str(port),
            "--bind",
            "127.0.0.1",
        ],
        cwd=project_root,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    # Poll until Hugo is serving
    import urllib.request

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1)
            return proc
        except Exception:
            if proc.poll() is not None:
                output = proc.stdout.read().decode() if proc.stdout else ""
                raise RuntimeError(f"Hugo exited early:\n{output}")
            time.sleep(0.3)

    proc.terminate()
    raise RuntimeError("Hugo did not become ready within 30 seconds")


def rendered_fonts(page, selectors) -> dict[str, list[str]]:
    """Ask Chromium which font families it used for the first element
    matching each selector. Selectors matching nothing are left out."""
    cdp = page.context.new_cdp_session(page)
    try:
        cdp.send("DOM.enable")
        cdp.send("CSS.enable")
        root = cdp.send("DOM.getDocument")["root"]["nodeId"]
        result = {}
        for selector in selectors:
            node = cdp.send("DOM.querySelector", {"nodeId": root, "selector": selector})
            if not node.get("nodeId"):
                continue
            fonts = cdp.send("CSS.getPlatformFontsForNode", {"nodeId": node["nodeId"]})
            result[selector] = [f["familyName"] for f in fonts["fonts"]]
        return result
    finally:
        cdp.detach()


def take_screenshot(
    page,
    url: str,
    output_path: Path,
    mode: ScreenshotMode,
) -> list[str]:
    """Navigate to URL and take a screenshot with Playwright.

    Returns the font mismatches found. When there are any, no screenshot
    is written.
    """
    page.goto(url, wait_until="networkidle")

    if mode == ScreenshotMode.TEMPLATE:
        # Template mode: screenshot the banner template as-is
        pass
    else:
        # Page mode: inject CSS to hide site chrome, add branding
        page.add_style_tag(content=HIDE_CHROME_CSS)
        page.evaluate(BRANDING_JS)
        page.wait_for_timeout(100)

    expected = EXPECTED_FONTS[mode]
    problems = font_mismatches(expected, rendered_fonts(page, expected))
    if problems:
        return problems

    output_path.parent.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(output_path))
    return []


def generate_all(args):
    """Main generation pipeline."""
    project_root = Path(args.project_root)
    config = load_hugo_config(project_root)
    content_dir = project_root / "content"

    # Discover sections
    sections = discover_sections(content_dir)
    print(f"Discovered sections: {', '.join(sections)}")

    # Get URL map from Hugo
    print("Getting URL map from Hugo...")
    url_map = get_url_map(project_root)
    print(f"Found {len(url_map)} pages in Hugo.")

    # Handle --staged-only
    staged_paths = None
    if args.staged_only:
        result = subprocess.run(
            ["git", "diff", "--cached", "--name-only"],
            capture_output=True,
            text=True,
            cwd=project_root,
        )
        staged_paths = parse_staged_files(result.stdout)
        if not staged_paths:
            print("No staged content files found, nothing to do.")
            return 0
        print(f"Staged content files: {len(staged_paths)}")

    # Collect eligible content files
    content_files = collect_content_files(project_root, sections, url_map, staged_paths)
    if not content_files:
        print("No content files need processing.")
        return 0

    # Load cache
    cache_path = project_root / args.cache_file
    cache = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text())
        except json.JSONDecodeError:
            print("Warning: cache file corrupted, starting fresh.")

    # Determine which files need regeneration
    to_generate = []
    for cf in content_files:
        source_path = project_root / cf.path
        if not source_path.exists():
            continue

        post = frontmatter.load(str(source_path))
        try:
            mode = banner_mode(
                post.metadata, section_banner_default(config, cf.section)
            )
        except ValueError as e:
            print(f"Error: {cf.path}: {e}", file=sys.stderr)
            return 1
        content_hash = banner_hash(mode, post.metadata, source_path.read_text())
        banner_path = BannerPath.for_content(cf)
        abs_banner = project_root / banner_path

        if check_cache(cache, banner_path, content_hash, check_file=True):
            continue

        to_generate.append((cf, mode, content_hash, banner_path))

    if not to_generate:
        print("All banners are up-to-date.")
        return 0

    print(f"Need to generate {len(to_generate)} banner(s).")

    # Start Hugo server
    port = args.port
    print(f"Starting Hugo server on port {port}...")
    hugo_proc = start_hugo(project_root, port)
    base_url = f"http://127.0.0.1:{port}"

    try:
        # Launch Playwright
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(
                viewport={"width": 1200, "height": 630},
                device_scale_factor=1,
                color_scheme="dark",
            )
            page = context.new_page()

            generated_banners = []
            font_skipped = []
            for cf, mode, content_hash, banner_path in to_generate:
                url_path = url_map.get(str(cf.path))
                if not url_path:
                    print(f"  Warning: no URL found for {cf.path}, skipping")
                    continue

                if mode == ScreenshotMode.TEMPLATE:
                    full_url = f"{base_url}{url_path}banner.html"
                else:
                    full_url = f"{base_url}{url_path}"

                abs_banner = project_root / banner_path
                print(f"  [{mode.value}] {cf.path} -> {banner_path}")

                try:
                    problems = take_screenshot(page, full_url, abs_banner, mode)
                except Exception as e:
                    print(f"  Error screenshotting {cf.path}: {e}")
                    continue

                if problems:
                    print(f"  Skipped {banner_path}, the banner fonts are missing:")
                    for problem in problems:
                        print(f"    {problem}")
                    font_skipped.append(banner_path)
                    continue

                # Update cache
                cache[str(banner_path)] = {"banner_hash": content_hash}
                generated_banners.append(abs_banner)

            browser.close()

        # Optimize PNGs losslessly
        if generated_banners:
            count, total_before, total_after = optimize_files(generated_banners)
            saved = total_before - total_after
            pct = (saved / total_before * 100) if total_before else 0
            print(f"Optimized {count} PNG(s): saved {saved // 1024}K ({pct:.0f}%)")

        # Save cache
        cache_path.write_text(json.dumps(cache, indent=2) + "\n")
        print(f"Cache saved to {cache_path}")

        # Auto-stage generated banners if --staged-only
        if args.staged_only and generated_banners:
            git_add_cmd = ["git", "add"] + [str(b) for b in generated_banners]
            subprocess.run(git_add_cmd, cwd=project_root, check=True)
            # Also stage the cache file
            subprocess.run(
                ["git", "add", str(cache_path)],
                cwd=project_root,
                check=True,
            )
            print(f"Auto-staged {len(generated_banners)} banner(s) and cache file.")

        if font_skipped:
            print(
                f"\nWARNING: left {len(font_skipped)} banner(s) out of date because\n"
                "this machine lacks the banner fonts. Install them with\n"
                "script/banner-fonts, or regenerate them on the Mac with\n"
                "script/genscreenshots.py."
            )

        print(f"Done. Generated {len(generated_banners)} banner(s).")
        return 0

    finally:
        hugo_proc.terminate()
        try:
            hugo_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            hugo_proc.kill()


def parse_args():
    parser = argparse.ArgumentParser(
        description="Generate OG images via Playwright screenshots",
        epilog="A post's `banner` front matter picks title (the title banner) or "
        "screenshot (a picture of the page). Without it, the section's "
        "bannerDefault in hugo.toml applies, then screenshot. Posts with their "
        "own `image` or `images` only get a banner when they set `banner`.",
    )
    parser.add_argument(
        "--staged-only",
        action="store_true",
        help="Only process git-staged content files, auto-stage generated PNGs",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=1314,
        help="Hugo server port (default: 1314, avoids conflict with dev server on 1313)",
    )
    parser.add_argument(
        "--cache-file",
        default=".banner-cache",
        help="Path to cache file (default: .banner-cache)",
    )
    parser.add_argument(
        "--project-root",
        default=".",
        help="Project root directory (default: current directory)",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    try:
        sys.exit(generate_all(args))
    except KeyboardInterrupt:
        sys.exit(1)


if __name__ == "__main__":
    main()
