"""
Check that staged content only references assets that will be in the commit.

Only files with lines being added in content/ and data/ are scanned, and
only real reference positions count:

- in the body of a content file, on added lines outside fenced code and
  code spans: figure shortcode src, markdown images, and src, srcset, href
  and poster on img, video, source, audio and a tags, even when a tag spans
  several lines
- in a content file's YAML front matter, whenever any line in it was added:
  every src, image (a string, or the path of an image map) and avatar value
- in a data/ YAML file with any added line: the same keys, across the file

Under content/, only .md and .html files are scanned; data/ files must be
.yaml, .yml or .json.

Each reference resolves against assets/<ref> and static/<ref>. An avatar
resolves only under assets/authors/, where the theme looks it up. A relative
ref in a page bundle (index.md or _index.md) also resolves against the
bundle's own directory. A reference is fine when a candidate is in the
index with no unstaged changes. It blocks when a candidate is on disk but
untracked, unstaged or ignored, when no candidate exists at all, or when
the YAML it sits in can't be parsed.

Usage:
  python -m blog.asset_refs [REPO_ROOT]    # defaults to the current directory
"""

import posixpath
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import unquote

import yaml

SCANNED_DIRS = ("content/", "data/")
DATA_DIR = "data/"
DATA_SUFFIXES = (".yaml", ".yml", ".json")
CONTENT_SUFFIXES = (".md", ".html")
BUNDLE_FILES = ("index.md", "_index.md")
FRONT_MATTER_DELIMITER = "---"
AVATAR_BASE = "authors/"

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
FENCE_OPEN = re.compile(r"^\s*(`{3,}|~{3,})")
CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)((?:[^\n]|\n(?![ \t]*\r?\n))+?)(?<!`)\1(?!`)")
FIGURE = re.compile(r"\{\{<\s*figure\b.*?(?:>\}\}|\Z)", re.DOTALL)
MARKDOWN_IMAGE = re.compile(r"!\[[^\]]*\]\(\s*(?:<([^>\n]+)>|([^)\s]+))")
HTML_TAG = re.compile(r"<(img|video|source|audio|a)\b[^>]*>?", re.IGNORECASE)
ATTR = re.compile(
    r"""(?<![\w-])(src|srcset|href|poster)\s*=\s*"""
    r"""(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""",
    re.IGNORECASE,
)
EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//)", re.IGNORECASE)


@dataclass(frozen=True)
class Reference:
    ref: str
    content_file: str
    base: str = ""  # the only directory the theme resolves this ref under
    key: str = ""  # the YAML key it came from; empty for body references


@dataclass(frozen=True)
class Problem:
    kind: str  # "unstaged", "ignored", "missing" or "malformed"
    ref: str
    content_file: str
    path: str  # the asset to stage; empty otherwise
    key: str = ""
    detail: str = ""  # what was wrong with malformed YAML


@dataclass(frozen=True)
class Scan:
    """What one staged file references, and YAML in it that can't be read."""

    references: tuple[Reference, ...] = ()
    errors: tuple[Problem, ...] = ()


@dataclass(frozen=True)
class RepoFiles:
    """The repository paths the check needs, relative to its root.

    tracked: paths in the index, staged or committed.
    unstaged: untracked paths and tracked paths with unstaged changes.
    ignored: candidate paths on disk that git ignores.
    on_disk: candidate paths that exist in the working tree.
    """

    tracked: frozenset[str] = field(default_factory=frozenset)
    unstaged: frozenset[str] = field(default_factory=frozenset)
    ignored: frozenset[str] = field(default_factory=frozenset)
    on_disk: frozenset[str] = field(default_factory=frozenset)


def added_line_numbers(diff: str) -> frozenset[int]:
    """Added line numbers in one file's `git diff -U0`, from its hunk headers."""
    added: set[int] = set()
    for line in diff.splitlines():
        hunk = HUNK.match(line)
        if hunk:
            start = int(hunk.group(1))
            count = int(hunk.group(2)) if hunk.group(2) is not None else 1
            added.update(range(start, start + count))
    return frozenset(added)


def _front_matter_end(lines: list[str]) -> int:
    """The line number of the closing delimiter, or 0 without front matter."""
    if not lines or lines[0].strip() != FRONT_MATTER_DELIMITER:
        return 0
    for index in range(1, len(lines)):
        if lines[index].strip() == FRONT_MATTER_DELIMITER:
            return index + 1
    return 0


def _fenced_lines(lines: list[str], skip: frozenset[int]) -> frozenset[int]:
    fenced: set[int] = set()
    closer: re.Pattern[str] | None = None
    for number, line in enumerate(lines, start=1):
        if number in skip:
            continue
        if closer is None:
            opening = FENCE_OPEN.match(line)
            if opening:
                fence = opening.group(1)
                closer = re.compile(rf"^\s*{re.escape(fence[0])}{{{len(fence)},}}\s*$")
                fenced.add(number)
        else:
            fenced.add(number)
            if closer.match(line):
                closer = None
    return frozenset(fenced)


def _only(lines: list[str], keep: frozenset[int]) -> str:
    """The text with every line outside `keep` blanked, so offsets map to lines."""
    return "\n".join(
        line if number in keep else "" for number, line in enumerate(lines, start=1)
    )


def _blank_code_spans(text: str) -> str:
    """Code spans replaced by spaces, keeping newlines so offsets still match."""
    return CODE_SPAN.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def _clean(ref: str, decode: bool) -> str | None:
    ref = ref.strip()
    if not ref or "{{" in ref or EXTERNAL.match(ref):
        return None
    ref = ref.split("#", 1)[0].split("?", 1)[0]
    if decode:
        ref = unquote(ref)
    return ref or None


def _is_page_link(tag: str, attr: str, ref: str) -> bool:
    """A link to a page rather than a file: an a href without an extension."""
    last = ref.rstrip("/").rsplit("/", 1)[-1]
    return tag == "a" and attr == "href" and (ref.endswith("/") or "." not in last)


def _attribute_values(tag: str, text: str) -> list[tuple[int, str]]:
    """(offset, value) for each reference attribute in one tag's text."""
    values: list[tuple[int, str]] = []
    for attr in ATTR.finditer(text):
        name = attr.group(1).lower()
        value = next(v for v in attr.group(2, 3, 4) if v is not None)
        if name == "srcset":
            entries = [entry.split()[0] for entry in value.split(",") if entry.split()]
            values += [(attr.start(), entry) for entry in entries]
        elif tag == "figure" and name != "src":
            continue
        elif not _is_page_link(tag, name, value):
            values.append((attr.start(), value))
    return values


def _body_matches(body: str) -> list[tuple[int, int, int, str]]:
    """(offset, start, end, ref) for each reference in body text."""
    found: list[tuple[int, int, int, str]] = []
    for figure in FIGURE.finditer(body):
        for offset, value in _attribute_values("figure", figure.group(0)):
            found.append((figure.start() + offset, *figure.span(), value))
    for image in MARKDOWN_IMAGE.finditer(body):
        value = image.group(1) or image.group(2)
        found.append((image.start(), *image.span(), value))
    for tag in HTML_TAG.finditer(body):
        name = tag.group(1).lower()
        for offset, value in _attribute_values(name, tag.group(0)):
            found.append((tag.start() + offset, *tag.span(), value))
    return found


def _body_references(
    path: str, lines: list[str], body: frozenset[int], added: frozenset[int]
) -> list[Reference]:
    text = _blank_code_spans(_only(lines, body))
    references: list[Reference] = []
    for _, start, end, value in sorted(_body_matches(text)):
        first = text.count("\n", 0, start) + 1
        last = text.count("\n", 0, max(start, end - 1)) + 1
        ref = _clean(value, decode=True)
        if ref and added.intersection(range(first, last + 1)):
            references.append(Reference(ref=ref, content_file=path))
    return references


def _yaml_values(node: Any) -> Iterator[tuple[str, str, str]]:
    """(key, value, base) for every asset value in parsed YAML, in order."""
    if isinstance(node, list):
        for item in node:
            yield from _yaml_values(item)
        return
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        if key == "src" and isinstance(value, str):
            yield "src", value, ""
        elif key == "image" and isinstance(value, str):
            yield "image", value, ""
        elif key == "image" and isinstance(value, dict):
            if isinstance(value.get("path"), str):
                yield "image.path", value["path"], ""
        elif key == "avatar" and isinstance(value, str):
            yield "avatar", value, AVATAR_BASE
        if isinstance(value, (dict, list)):
            yield from _yaml_values(value)


def _yaml_scan(path: str, source: str) -> Scan:
    try:
        parsed = yaml.safe_load(source)
    except yaml.YAMLError as error:
        detail = getattr(error, "problem", None) or str(error).splitlines()[0]
        return Scan(errors=(Problem("malformed", "", path, "", detail=detail),))
    references = []
    for key, value, base in _yaml_values(parsed):
        ref = _clean(value, decode=False)
        if ref:
            references.append(Reference(ref=ref, content_file=path, base=base, key=key))
    return Scan(references=tuple(references))


def scan_file(path: str, text: str, added: frozenset[int]) -> Scan:
    """The references and YAML errors one staged file brings into the commit."""
    if path.startswith(DATA_DIR):
        if not added or not path.endswith(DATA_SUFFIXES):
            return Scan()
        return _yaml_scan(path, text)
    if not path.endswith(CONTENT_SUFFIXES):
        return Scan()

    lines = text.split("\n")
    every = frozenset(range(1, len(lines) + 1))
    end = _front_matter_end(lines)
    front_matter = frozenset(range(1, end + 1))
    body = every - front_matter - _fenced_lines(lines, front_matter)

    scan = Scan()
    if added & front_matter:
        scan = _yaml_scan(path, "\n".join(lines[1 : end - 1]))
    body_references = tuple(_body_references(path, lines, body, added))
    return Scan(references=scan.references + body_references, errors=scan.errors)


def candidates(reference: Reference) -> tuple[str, ...]:
    """Repository paths a reference could point at, most specific first."""
    ref = reference.ref
    stripped = ref[1:] if ref.startswith("/") else ref
    if reference.base:
        return (f"assets/{reference.base}{stripped}",)
    paths: tuple[str, ...] = (f"assets/{stripped}", f"static/{stripped}")
    content_file = reference.content_file
    if not ref.startswith("/") and posixpath.basename(content_file) in BUNDLE_FILES:
        bundle_dir = posixpath.dirname(content_file)
        paths = (posixpath.normpath(posixpath.join(bundle_dir, ref)),) + paths
    return paths


def _outcome(reference: Reference, files: RepoFiles) -> Problem | None:
    paths = candidates(reference)
    if any(p in files.tracked and p not in files.unstaged for p in paths):
        return None
    where = (reference.ref, reference.content_file)
    for p in paths:
        if p in files.unstaged or (p in files.on_disk and p not in files.ignored):
            return Problem("unstaged", *where, p, key=reference.key)
        if p in files.ignored:
            return Problem("ignored", *where, p, key=reference.key)
    return Problem("missing", *where, "", key=reference.key)


def check(references: tuple[Reference, ...], files: RepoFiles) -> tuple[Problem, ...]:
    """Every problem with the references, each listed once."""
    problems: list[Problem] = []
    seen: set[tuple[str, ...]] = set()
    for reference in references:
        problem = _outcome(reference, files)
        if problem is None:
            continue
        if problem.kind == "missing":
            key: tuple[str, ...] = (problem.kind, problem.ref, problem.content_file)
        else:
            key = (problem.kind, problem.path)
        if key in seen:
            continue
        seen.add(key)
        problems.append(problem)
    return tuple(problems)


def _file_section(intro: str, paths: list[str], advice: str, command: str) -> str:
    listed = "".join(f"  - {path}\n" for path in paths)
    args = " ".join(shlex.quote(path) for path in paths)
    return (
        "Error: The following asset files are referenced in your staged "
        f"changes but {intro}:\n\n{listed}\n{advice}:\n  {command} {args}\n"
    )


def _line(problem: Problem) -> str:
    is_data = problem.content_file.startswith(DATA_DIR)
    if problem.kind == "malformed":
        where = (
            f"the data file {problem.content_file}"
            if is_data
            else f"the front matter in {problem.content_file}"
        )
        return f"Error: can't parse {where}: {problem.detail}\n"
    if not problem.key:
        return (
            f"Error: references missing asset {problem.ref} in {problem.content_file}\n"
        )
    owner = (
        f"data file {problem.content_file}'s"
        if is_data
        else f"post {problem.content_file}'s frontmatter"
    )
    return f"Error: {owner} {problem.key} {problem.ref} doesn't exist\n"


def format_report(problems: tuple[Problem, ...]) -> str:
    unstaged = [p.path for p in problems if p.kind == "unstaged"]
    ignored = [p.path for p in problems if p.kind == "ignored"]
    others = [p for p in problems if p.kind in ("missing", "malformed")]
    others.sort(key=lambda p: p.kind == "malformed")
    sections: list[str] = []
    if unstaged:
        sections.append(
            _file_section(
                "are not staged",
                unstaged,
                "Please stage these files before committing",
                "git add",
            )
        )
    if ignored:
        sections.append(
            _file_section(
                "ignored by git",
                ignored,
                "Force-add them if they belong in the commit",
                "git add -f",
            )
        )
    if others:
        sections.append("".join(_line(p) for p in others))
    return "\n".join(sections)


def _git(root: Path, *args: str, stdin: str = "", allow_fail: bool = False) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        input=stdin.encode(),
        capture_output=True,
        check=not allow_fail,
    )
    return result.stdout.decode("utf-8", errors="replace")


def _paths(nul_separated: str) -> frozenset[str]:
    return frozenset(p for p in nul_separated.split("\0") if p)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0]) if args else Path.cwd()

    staged = sorted(
        _paths(
            _git(
                root,
                "diff",
                "--cached",
                "-z",
                "--name-only",
                "--diff-filter=d",
                "--",
                *SCANNED_DIRS,
            )
        )
    )
    references: list[Reference] = []
    errors: list[Problem] = []
    for path in staged:
        diff = _git(
            root,
            "diff",
            "--cached",
            "-U0",
            "--no-color",
            "--no-ext-diff",
            "--",
            f":(literal){path}",
        )
        added = added_line_numbers(diff)
        if not added:
            continue
        scan = scan_file(path, _git(root, "show", f":{path}"), added)
        references += scan.references
        errors += scan.errors
    if not references and not errors:
        return 0

    wanted = {path for reference in references for path in candidates(reference)}
    tracked = _paths(_git(root, "ls-files", "-z"))
    unstaged = _paths(
        _git(root, "ls-files", "-z", "--others", "--exclude-standard")
    ) | _paths(_git(root, "diff", "-z", "--name-only"))
    on_disk = frozenset(p for p in wanted if (root / p).is_file())
    loose = sorted(on_disk - tracked - unstaged)
    ignored = (
        _paths(
            _git(
                root,
                "check-ignore",
                "-z",
                "--stdin",
                stdin="\0".join(loose),
                allow_fail=True,
            )
        )
        if loose
        else frozenset()
    )

    files = RepoFiles(
        tracked=tracked, unstaged=unstaged, ignored=ignored, on_disk=on_disk
    )
    report = format_report(tuple(errors) + check(tuple(references), files))
    if report:
        sys.stderr.write(report)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
