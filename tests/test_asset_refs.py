"""
Tests for the pre-commit check that staged content only references assets
that will be in the commit.

Most cases are solitary tests of the pure functions in blog.asset_refs:
added line numbers from a file's diff, reference extraction from a staged
file, path candidates, the outcome per reference, and the report text. The
black-box class at the end runs the real hook script,
script/hooks/commit-assets-when-introduced, in a throwaway git repo, one
case per git input, plus one real `git commit` with the script installed as
the pre-commit hook, to prove the wiring; the rules themselves are pinned by
the solitary tests above it.
"""

import os
import subprocess
import textwrap
from dataclasses import replace
from pathlib import Path

import pytest

from blog.asset_refs import (
    Problem,
    Reference,
    RepoFiles,
    Scan,
    added_line_numbers,
    candidates,
    check,
    format_report,
    scan_file,
)

POST = "content/crumb/2026-12-04-post.md"
BUNDLE = "content/blog/my-bundle/index.md"
AUTHOR = "data/authors/björn.yaml"
HOOK = Path(__file__).parent.parent / "script/hooks/commit-assets-when-introduced"


def repo(**overrides) -> RepoFiles:
    return replace(RepoFiles(), **overrides)


def ref(
    value: str, content_file: str = POST, base: str = "", key: str = ""
) -> Reference:
    return Reference(ref=value, content_file=content_file, base=base, key=key)


def found(*references: Reference) -> Scan:
    return Scan(references=references)


def problem(**overrides) -> Problem:
    clean = Problem(
        kind="unstaged",
        ref="img/x.png",
        content_file=POST,
        path="assets/img/x.png",
    )
    return replace(clean, **overrides)


def missing(**overrides) -> Problem:
    return problem(kind="missing", path="", **overrides)


def ignored(**overrides) -> Problem:
    return problem(kind="ignored", **overrides)


def malformed(**overrides) -> Problem:
    return problem(kind="malformed", ref="", path="", **overrides)


def page(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def every_line(text: str) -> frozenset[int]:
    return frozenset(range(1, text.count("\n") + 2))


class TestAddedLineNumbers:
    def test_empty_diff_adds_no_lines(self):
        assert added_line_numbers("") == frozenset()

    def test_hunk_headers_give_the_added_line_numbers(self):
        diff = textwrap.dedent(
            """\
            @@ -0,0 +1,2 @@
            +first
            +second
            @@ -9 +10 @@
            -old
            +new
            """
        )

        assert added_line_numbers(diff) == frozenset({1, 2, 10})

    def test_a_hunk_that_only_removes_lines_adds_nothing(self):
        diff = textwrap.dedent(
            """\
            @@ -3 +2,0 @@
            -![old](/img/old.png)
            """
        )

        assert added_line_numbers(diff) == frozenset()

    def test_file_headers_are_not_hunks(self):
        diff = textwrap.dedent(
            f"""\
            diff --git a/{POST} b/{POST}
            --- a/{POST}
            +++ b/{POST}
            @@ -1,2 +0,0 @@
            -gone
            -also gone
            """
        )

        assert added_line_numbers(diff) == frozenset()


class TestBodyReferences:
    def test_plain_prose_has_no_references(self):
        text = page("Just some prose.")

        assert scan_file(POST, text, every_line(text)) == found()

    @pytest.mark.parametrize(
        "line, want",
        [
            pytest.param(
                "I struggle when it's in video/audio form.",
                found(),
                id="a slash in prose is not a reference",
            ),
            pytest.param(
                '{{< figure src="img/2026/12-04-sketchnote.jpeg" alt="Notes" >}}',
                found(ref("img/2026/12-04-sketchnote.jpeg")),
                id="figure with a relative src",
            ),
            pytest.param(
                '{{< figure src="/img/2015/10/snap-console.png" >}}',
                found(ref("/img/2015/10/snap-console.png")),
                id="figure with a leading-slash src",
            ),
            pytest.param(
                "![Min fråga](/files/uploads/2010/07/shot.png)",
                found(ref("/files/uploads/2010/07/shot.png")),
                id="markdown image",
            ),
            pytest.param(
                "![x](<img/my photo.png>)",
                found(ref("img/my photo.png")),
                id="markdown image in angle brackets keeps its spaces",
            ),
            pytest.param(
                "![x](img/my%20photo.png)",
                found(ref("img/my photo.png")),
                id="percent-encoding is decoded",
            ),
            pytest.param(
                '<source src="/video/x.webm" type="video/webm">',
                found(ref("/video/x.webm")),
                id="html source tag",
            ),
            pytest.param(
                '<video src="/video/a.mp4" poster="/img/a.jpg"></video>',
                found(ref("/video/a.mp4"), ref("/img/a.jpg")),
                id="html video src and poster",
            ),
            pytest.param(
                '<img srcset="/img/a-1x.png 1x, /img/a-2x.png 2x">',
                found(ref("/img/a-1x.png"), ref("/img/a-2x.png")),
                id="every srcset entry",
            ),
            pytest.param(
                "<img src=/img/u.png alt=x>",
                found(ref("/img/u.png")),
                id="unquoted attribute value",
            ),
            pytest.param(
                '<img data-src="/img/lazy.png">',
                found(),
                id="data-src is not src",
            ),
            pytest.param(
                '<a href="/files/talk.pdf">slides</a>',
                found(ref("/files/talk.pdf")),
                id="html link to a file",
            ),
            pytest.param(
                '<a href="/blog/2025/07/12/which-hat/">post</a>',
                found(),
                id="html link to a page is not an asset",
            ),
            pytest.param(
                '<img src="https://upload.wikimedia.org/x.png">',
                found(),
                id="https url is skipped",
            ),
            pytest.param(
                "![x](http://sanitarium.se/files/uploads/a.jpg)",
                found(),
                id="http url is skipped",
            ),
            pytest.param(
                '<script src="//www.instagram.com/embed.js"></script><img src="//cdn.x/a.png">',
                found(),
                id="protocol-relative url is skipped",
            ),
            pytest.param(
                '<a href="mailto:me@example.com">mail</a>',
                found(),
                id="mailto is skipped",
            ),
            pytest.param(
                '<img src="{{ .RelPermalink }}" alt="me">',
                found(),
                id="template expression is skipped",
            ),
            pytest.param(
                "![x](/img/a.png?v=2#top)",
                found(ref("/img/a.png")),
                id="query and fragment are stripped",
            ),
            pytest.param(
                "image: /img/not-front-matter.png",
                found(),
                id="an image key in the body is not a reference",
            ),
            pytest.param(
                'Use `<img src="photo.jpg">` to embed it.',
                found(),
                id="an html tag in a code span",
            ),
            pytest.param(
                "Write `![x](foo.png)` for an image.",
                found(),
                id="a markdown image in a code span",
            ),
            pytest.param(
                "Write ``![x](`a`.png)`` but ![real](/img/real.png)",
                found(ref("/img/real.png")),
                id="a reference after a double-backtick code span counts",
            ),
        ],
    )
    def test_body_references(self, line, want):
        text = page(line)

        assert scan_file(POST, text, every_line(text)) == want

    @pytest.mark.parametrize(
        "text, want",
        [
            pytest.param(
                page("```html", '<img src="/img/example.png">', "```"),
                found(),
                id="backtick fence",
            ),
            pytest.param(
                page("~~~", "![x](/img/example.png)", "~~~"),
                found(),
                id="tilde fence",
            ),
            pytest.param(
                page(
                    "- item", "  ```yaml", "  images:", "    - src: /img/x.jpg", "  ```"
                ),
                found(),
                id="indented fence in a list",
            ),
            pytest.param(
                page("```", "code", "```", "![x](/img/after.png)"),
                found(ref("/img/after.png")),
                id="a reference after the fence closes counts",
            ),
            pytest.param(
                page("````", "```", "![x](/img/inner.png)", "```", "````"),
                found(),
                id="a shorter fence does not close a longer one",
            ),
        ],
    )
    def test_fenced_code_is_ignored(self, text, want):
        assert scan_file(POST, text, every_line(text)) == want

    def test_lines_that_were_not_added_are_ignored(self):
        text = page("![old](/img/old.png)", "![new](/img/new.png)")

        assert scan_file(POST, text, frozenset({2})) == found(ref("/img/new.png"))

    @pytest.mark.parametrize(
        "added",
        [
            pytest.param(frozenset({2}), id="only the src line was added"),
            pytest.param(frozenset({1}), id="only the opening line was added"),
        ],
    )
    def test_a_tag_over_several_lines_is_found(self, added):
        text = page(
            "<video controls", '  src="/video/x.webm"', '  poster="/img/p.jpg">'
        )

        got = scan_file(POST, text, added)

        assert got == found(ref("/video/x.webm"), ref("/img/p.jpg"))

    def test_a_figure_over_several_lines_is_found(self):
        text = page("{{< figure", '  src="img/multi.png"', '  alt="x" >}}')

        assert scan_file(POST, text, frozenset({2})) == found(ref("img/multi.png"))

    @pytest.mark.parametrize(
        "path, want",
        [
            pytest.param("content/blog/b/i.svg", found(), id="an svg in a bundle"),
            pytest.param("content/robots.txt", found(), id="a text file"),
            pytest.param(
                "content/presentation/_index.html",
                found(ref("x.pdf", "content/presentation/_index.html")),
                id="an html page",
            ),
        ],
    )
    def test_only_markdown_and_html_content_is_scanned(self, path, want):
        text = page('<a href="x.pdf"/>')

        assert scan_file(path, text, every_line(text)) == want

    def test_crlf_line_endings_are_handled(self):
        text = "---\r\nimage: /img/banner.png\r\n---\r\n![x](/img/body.png)\r\n"

        got = scan_file(POST, text, every_line(text))

        assert got == found(
            ref("/img/banner.png", key="image"),
            ref("/img/body.png"),
        )


class TestFrontMatterReferences:
    @pytest.mark.parametrize(
        "front_matter, want",
        [
            pytest.param(
                ("images:", "  - src: /img/banners/my-photo.jpg", "    alt: x"),
                found(ref("/img/banners/my-photo.jpg", key="src")),
                id="images list src",
            ),
            pytest.param(
                ("images: [{src: /img/a.jpg, alt: a}, {src: /img/b.jpg}]",),
                found(ref("/img/a.jpg", key="src"), ref("/img/b.jpg", key="src")),
                id="flow-style images list",
            ),
            pytest.param(
                ("image: /img/2025/09-arvid-nordquist.jpeg",),
                found(ref("/img/2025/09-arvid-nordquist.jpeg", key="image")),
                id="image as a string",
            ),
            pytest.param(
                ("image:", "  path: /img/map.png", "  alt: x"),
                found(ref("/img/map.png", key="image.path")),
                id="image map path",
            ),
            pytest.param(
                ("image: >-", "  /img/folded.png"),
                found(ref("/img/folded.png", key="image")),
                id="image as a block scalar",
            ),
            pytest.param(
                ('image: "/img/my photo.png"',),
                found(ref("/img/my photo.png", key="image")),
                id="quoted image with a space",
            ),
            pytest.param(
                ('avatar: "me.jpg"',),
                found(ref("me.jpg", base="authors/", key="avatar")),
                id="avatar resolves under authors",
            ),
            pytest.param(
                ("image: https://example.com/x.png", "title: x"),
                found(),
                id="an external image is skipped",
            ),
        ],
    )
    def test_front_matter_references(self, front_matter, want):
        text = page("---", *front_matter, "---", "Body.")

        assert scan_file(POST, text, every_line(text)) == want

    def test_any_added_front_matter_line_checks_the_whole_front_matter(self):
        text = page("---", "image: /img/old.png", "title: new", "---", "Body.")

        got = scan_file(POST, text, frozenset({3}))

        assert got == found(ref("/img/old.png", key="image"))

    def test_front_matter_is_skipped_when_no_line_in_it_was_added(self):
        text = page("---", "image: /img/old.png", "---", "Body.")

        assert scan_file(POST, text, frozenset({4})) == found()

    def test_malformed_front_matter_blocks(self):
        text = page("---", "title: x", " image: y", "---", "Body.")

        got = scan_file(POST, text, every_line(text))

        assert got == Scan(
            errors=(malformed(detail="mapping values are not allowed here"),)
        )


class TestDataReferences:
    @pytest.mark.parametrize(
        "line, want",
        [
            pytest.param(
                'avatar: "björn-2.jpg"',
                found(ref("björn-2.jpg", AUTHOR, base="authors/", key="avatar")),
                id="avatar resolves under authors",
            ),
            pytest.param(
                "image: /img/x.png",
                found(ref("/img/x.png", AUTHOR, key="image")),
                id="image key",
            ),
            pytest.param(
                'bio: <a href="/files/cv.pdf">cv</a>',
                found(),
                id="html inside a value is not scanned",
            ),
        ],
    )
    def test_data_files_are_yaml_throughout(self, line, want):
        text = page('name: "björn"', line)

        assert scan_file(AUTHOR, text, frozenset({1})) == want

    def test_malformed_data_blocks(self):
        text = page("name: x", " avatar: y")

        got = scan_file(AUTHOR, text, every_line(text))

        assert got == Scan(
            errors=(
                malformed(
                    content_file=AUTHOR, detail="mapping values are not allowed here"
                ),
            )
        )


class TestCandidates:
    @pytest.mark.parametrize(
        "reference, want",
        [
            pytest.param(
                ref("/img/a.png"),
                ("assets/img/a.png", "static/img/a.png"),
                id="leading slash resolves under assets and static",
            ),
            pytest.param(
                ref("img/a.png"),
                ("assets/img/a.png", "static/img/a.png"),
                id="relative ref in a plain page resolves under assets and static",
            ),
            pytest.param(
                ref("photo.jpg", BUNDLE),
                (
                    "content/blog/my-bundle/photo.jpg",
                    "assets/photo.jpg",
                    "static/photo.jpg",
                ),
                id="relative ref in a bundle also resolves in the bundle",
            ),
            pytest.param(
                ref("../shared/photo.jpg", "content/blog/_index.md"),
                (
                    "content/shared/photo.jpg",
                    "assets/../shared/photo.jpg",
                    "static/../shared/photo.jpg",
                ),
                id="branch bundle ref is normalised",
            ),
            pytest.param(
                ref("/photo.jpg", BUNDLE),
                ("assets/photo.jpg", "static/photo.jpg"),
                id="leading slash in a bundle does not resolve in the bundle",
            ),
            pytest.param(
                ref("me.jpg", AUTHOR, base="authors/"),
                ("assets/authors/me.jpg",),
                id="a base directory is the only place looked",
            ),
        ],
    )
    def test_candidates(self, reference, want):
        assert candidates(reference) == want


class TestCheck:
    def test_no_references_has_no_problems(self):
        assert check((), repo()) == ()

    @pytest.mark.parametrize(
        "reference, files, want",
        [
            pytest.param(
                ref("img/x.png"),
                repo(tracked=frozenset({"assets/img/x.png"})),
                (),
                id="a tracked asset is fine",
            ),
            pytest.param(
                ref("/files/uploads/a.png"),
                repo(tracked=frozenset({"static/files/uploads/a.png"})),
                (),
                id="an asset tracked under static is fine",
            ),
            pytest.param(
                ref("/video/x.webm"),
                repo(
                    unstaged=frozenset({"assets/video/x.webm"}),
                    on_disk=frozenset({"assets/video/x.webm"}),
                ),
                (problem(ref="/video/x.webm", path="assets/video/x.webm"),),
                id="a file inside an untracked dir blocks",
            ),
            pytest.param(
                ref("img/x.png"),
                repo(
                    tracked=frozenset({"assets/img/x.png"}),
                    unstaged=frozenset({"assets/img/x.png"}),
                    on_disk=frozenset({"assets/img/x.png"}),
                ),
                (problem(),),
                id="a tracked asset with unstaged changes blocks",
            ),
            pytest.param(
                ref("img/x.png"),
                repo(
                    ignored=frozenset({"assets/img/x.png"}),
                    on_disk=frozenset({"assets/img/x.png"}),
                ),
                (ignored(),),
                id="an ignored asset blocks as ignored",
            ),
            pytest.param(
                ref("img/x.png"),
                repo(),
                (missing(),),
                id="a missing asset blocks",
            ),
            pytest.param(
                ref("/img/x.png", key="image"),
                repo(),
                (missing(ref="/img/x.png", key="image"),),
                id="a missing front matter asset keeps its key",
            ),
            pytest.param(
                ref("photo.jpg", BUNDLE),
                repo(tracked=frozenset({"content/blog/my-bundle/photo.jpg"})),
                (),
                id="a relative ref in a bundle is found in the bundle",
            ),
            pytest.param(
                ref("björn-2.jpg", AUTHOR, base="authors/"),
                repo(tracked=frozenset({"assets/authors/björn-2.jpg"})),
                (),
                id="an avatar tracked under assets authors is fine",
            ),
        ],
    )
    def test_outcome(self, reference, files, want):
        assert check((reference,), files) == want

    def test_every_problem_is_listed_once(self):
        references = (
            ref("img/x.png"),
            ref("/img/x.png"),
            ref("/img/gone.png"),
        )

        got = check(references, repo(on_disk=frozenset({"assets/img/x.png"})))

        assert got == (problem(), missing(ref="/img/gone.png"))


class TestFormatReport:
    def test_no_problems_is_an_empty_report(self):
        assert format_report(()) == ""

    def test_report_lists_each_kind_with_its_hint(self):
        problems = (
            problem(path="assets/img/my photo.png"),
            problem(path="assets/video/x.webm"),
            ignored(path="assets/img/build.png"),
            missing(ref="/img/gone.png"),
            missing(ref="/img/banner.png", key="image"),
            missing(ref="me.jpg", content_file=AUTHOR, key="avatar"),
            malformed(detail="mapping values are not allowed here"),
            malformed(content_file=AUTHOR, detail="bad"),
        )

        assert format_report(problems) == textwrap.dedent(
            f"""\
            Error: The following asset files are referenced in your staged changes but are not staged:

              - assets/img/my photo.png
              - assets/video/x.webm

            Please stage these files before committing:
              git add 'assets/img/my photo.png' assets/video/x.webm

            Error: The following asset files are referenced in your staged changes but ignored by git:

              - assets/img/build.png

            Force-add them if they belong in the commit:
              git add -f assets/img/build.png

            Error: references missing asset /img/gone.png in {POST}
            Error: post {POST}'s frontmatter image /img/banner.png doesn't exist
            Error: data file {AUTHOR}'s avatar me.jpg doesn't exist
            Error: can't parse the front matter in {POST}: mapping values are not allowed here
            Error: can't parse the data file {AUTHOR}: bad
            """
        )


def outside_git_env() -> dict[str, str]:
    """The caller's environment without git variables a running hook sets."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        env=outside_git_env(),
    )


def run_hook(cwd: Path) -> tuple[int, str]:
    result = subprocess.run(
        [str(HOOK)],
        cwd=cwd,
        capture_output=True,
        text=True,
        env=outside_git_env(),
    )
    return result.returncode, result.stderr


def unstaged_report(path: str) -> str:
    return (
        "Error: The following asset files are referenced in your staged changes but are not staged:\n"
        "\n"
        f"  - {path}\n"
        "\n"
        "Please stage these files before committing:\n"
        f"  git add {path}\n"
    )


class TestHookScript:
    """Black-box: the real hook script against a throwaway git repo."""

    @pytest.fixture
    def site(self, tmp_path: Path) -> Path:
        git(tmp_path, "init", "-q")
        (tmp_path / "content/crumb").mkdir(parents=True)
        (tmp_path / "assets/img").mkdir(parents=True)
        (tmp_path / "assets/video").mkdir(parents=True)
        (tmp_path / "assets/video/recording.webm").write_bytes(b"\0")
        return tmp_path

    def stage(self, site: Path, path: str, body: bytes) -> None:
        (site / path).write_bytes(body)
        git(site, "add", path)

    def test_prose_mentioning_video_passes_with_an_untracked_video_dir(self, site):
        self.stage(site, POST, b"It's in video/audio form.\n")

        assert run_hook(site) == (0, "")

    def test_an_untracked_image_blocks(self, site):
        (site / "assets/img/new.jpg").write_bytes(b"\0")
        self.stage(site, POST, b'{{< figure src="img/new.jpg" >}}\n')

        assert run_hook(site) == (1, unstaged_report("assets/img/new.jpg"))

    def test_a_tracked_image_with_unstaged_changes_blocks(self, site):
        (site / "assets/img/old.jpg").write_bytes(b"\0")
        git(site, "add", "assets/img/old.jpg")
        git(site, "commit", "-q", "-m", "image")
        (site / "assets/img/old.jpg").write_bytes(b"\1")
        self.stage(site, POST, b"![x](/img/old.jpg)\n")

        assert run_hook(site) == (1, unstaged_report("assets/img/old.jpg"))

    def test_an_ignored_image_blocks_with_a_force_hint(self, site):
        (site / ".gitignore").write_text("assets/img/build/\n")
        (site / "assets/img/build").mkdir()
        (site / "assets/img/build/out.png").write_bytes(b"\0")
        self.stage(site, POST, b"![x](/img/build/out.png)\n")

        assert run_hook(site) == (
            1,
            "Error: The following asset files are referenced in your staged changes but ignored by git:\n"
            "\n"
            "  - assets/img/build/out.png\n"
            "\n"
            "Force-add them if they belong in the commit:\n"
            "  git add -f assets/img/build/out.png\n",
        )

    def test_a_nonexistent_image_blocks(self, site):
        self.stage(site, POST, b"![x](/img/nope.png)\n")

        assert run_hook(site) == (
            1,
            f"Error: references missing asset /img/nope.png in {POST}\n",
        )

    def test_a_file_that_is_not_utf8_is_still_checked(self, site):
        self.stage(site, POST, b"caf\xe9 ![x](/img/nope.png)\n")

        assert run_hook(site) == (
            1,
            f"Error: references missing asset /img/nope.png in {POST}\n",
        )

    def test_a_filename_with_a_quote_is_checked(self, site):
        path = 'content/crumb/say "hi".md'
        self.stage(site, path, b"![x](/img/nope.png)\n")

        assert run_hook(site) == (
            1,
            f"Error: references missing asset /img/nope.png in {path}\n",
        )

    def test_a_real_commit_runs_the_hook_on_the_commit_index(self, site):
        hooks = site / "hooks"
        hooks.mkdir()
        (hooks / "pre-commit").write_text(f"#!/bin/sh\nexec '{HOOK}'\n")
        (hooks / "pre-commit").chmod(0o755)
        git(site, "config", "core.hooksPath", str(hooks))
        (site / "assets/img/new.jpg").write_bytes(b"\0")
        self.stage(site, POST, b"![x](/img/new.jpg)\n")
        git(site, "add", "assets/img/new.jpg")

        result = git(site, "commit", "-q", "-m", "post", "--", POST)

        assert (result.returncode, result.stderr) == (
            1,
            unstaged_report("assets/img/new.jpg"),
        )
