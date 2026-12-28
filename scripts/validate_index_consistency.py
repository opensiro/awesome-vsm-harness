#!/usr/bin/env python3
"""Validate Awesome links against the canonical general VSM assessment Index."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

GENERAL_INDEX = "https://github.com/opensiro/vsm-harness-index/"
GENERAL_INDEX_BLOB_BASE = GENERAL_INDEX + "blob/main"
GENERAL_ASSESSMENT_LINK_RE = re.compile(
    r"\[(?:General assessment|Assessment)\]\("
    + re.escape(GENERAL_INDEX_BLOB_BASE)
    + r"/assessments/(?:[A-Za-z0-9._-]+/)?([A-Za-z0-9._-]+)\.md\)"
)
# Keep the previous import name for consumers of the canonical link matcher.
ASSESSMENT_LINK_RE = GENERAL_ASSESSMENT_LINK_RE
MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
EXPLICIT_ANCHOR = re.compile(r"""<a\s+id=(["'])([^"']+)\1\s*>\s*</a>""", re.IGNORECASE)
STATE = r"(?:[AC](?:\(P\))?|P|—|\?)"
STATE_VECTOR_RE = re.compile(rf"(?<![A-Za-z0-9_]){STATE}(?:\s+{STATE}){{5}}(?![A-Za-z0-9_(])")
STATE_ASSIGNMENT_RE = re.compile(
    rf"\bS(?:[1245]|3(?:\\?\*)?)\s*[=:]\s*{STATE}(?![A-Za-z0-9_(])"
)
RANK_VALUE_RE = re.compile(
    r"\b(?:autonomy\s+)?rank(?:ing)?\s*(?:#|=|:)?\s*\d+\b", re.IGNORECASE
)


def normalize_repository_url(url: str) -> str:
    normalized = url.strip().rstrip("/")
    if normalized.lower().endswith(".git"):
        normalized = normalized[:-4]
    return normalized.lower()


def parse_front_matter(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}

    result: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return result
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        if key in {"harness_id", "repository", "status"} and key in result:
            raise ValueError(f"duplicate general assessment field {key!r}")
        result[key] = value.strip().strip('"').strip("'")
    return {}


def anchored_rows(text: str) -> dict[str, list[str]]:
    """Keep ambiguous targets visible and match fragment IDs exactly."""
    rows: dict[str, list[str]] = {}
    for line in text.splitlines():
        if line.lstrip().startswith("|"):
            for anchor in EXPLICIT_ANCHOR.finditer(line):
                rows.setdefault(anchor.group(2), []).append(line)
    return rows


def matches_project_cell(row: str, relative: str, repository: str) -> bool:
    """Resolve the anchored project cell, including the older direct-repository format."""
    anchors = list(EXPLICIT_ANCHOR.finditer(row))
    if len(anchors) != 1 or not repository:
        return False
    cell = row[anchors[0].end():].split("|", 1)[0].strip()
    legacy = MARKDOWN_LINK_RE.fullmatch(cell)
    if legacy:
        return normalize_repository_url(legacy[2]) == normalize_repository_url(repository)
    linked = re.fullmatch(
        r"\[[^\]]+\]\((assessments/[^)\s]+)\)\s+\(\[source\]\((https?://[^)\s]+)\)\)", cell
    )
    return bool(linked and linked[1] == relative
                and normalize_repository_url(linked[2]) == normalize_repository_url(repository))


def canonical_tldr_signature(rows: list[str]) -> str | None:
    if len(rows) != 1:
        return None
    cells = rows[0].strip().strip("|").split("|")
    if len(cells) < 9:
        return None
    return " ".join(cells[-1].split()) or None


def normalize_text(text: str) -> str:
    return " ".join(text.replace("`", "").split())


def curated_entries(text: str) -> tuple[list[tuple[int, str, re.Match[str]]], list[str]]:
    """Identify projects independently of link validity for both checks and metrics."""
    entries = []
    errors = []
    seen = {}
    section = ""
    fence = None
    for number, line in enumerate(text.splitlines(), start=1):
        # A fenced example is not part of the public inventory.
        if fence:
            if re.fullmatch(r" {0,3}" + fence + fence[0] + r"*\s*", line):
                fence = None
            continue
        opening = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if opening:
            fence = opening.group(1)
            continue
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        bullet = re.match(r"^\s*(?:[-+*]|\d+[.)])\s+", line)
        links = MARKDOWN_LINK_RE.findall(line)
        general = [
            url for label, url in links
            if label in ("Assessment", "General assessment")
            or (url.startswith(GENERAL_INDEX) and "/assessments/" in url)
        ]
        # Related lists and navigation also use bullets. In other sections,
        # general Index evidence identifies a project even in a short excerpt.
        curated = bullet and section in ("Organizational Building Blocks", "Priority Domain Views")
        if not curated and not general and not any(
            GENERAL_INDEX_BLOB_BASE + "/" + page in line for page in ("TLDR.md#", "RANKINGS.md#")
        ):
            continue
        matches = list(GENERAL_ASSESSMENT_LINK_RE.finditer(line))
        if not bullet:
            errors.append(f"README.md:{number}: put general evidence on the project bullet")
            continue
        if len(general) != 1 or len(matches) != 1:
            errors.append(f"README.md:{number}: expected exactly one general assessment link")
            continue
        match = matches[0]
        harness_id = match.group(1)
        if harness_id in seen:
            errors.append(
                f"README.md:{number}: duplicate canonical Index assessment link for "
                f"{harness_id} (first entry on line {seen[harness_id]})"
            )
            continue
        seen[harness_id] = number
        entries.append((number, line, match))
    return entries, errors


def validate(readme_text: str, index_dir: Path) -> tuple[list[str], int]:
    entries, errors = curated_entries(readme_text)

    tldr_path = index_dir / "TLDR.md"
    rankings_path = index_dir / "RANKINGS.md"
    tables = {}
    for path in (tldr_path, rankings_path):
        if not path.is_file():
            errors.append(f"canonical general Index file missing: {path}")
            tables[path.name] = {}
        else:
            tables[path.name] = anchored_rows(path.read_text(encoding="utf-8"))

    for line_number, line, assessment_match in entries:
        harness_id = assessment_match.group(1)
        prefix = f"README.md:{line_number} [{harness_id}]"

        # Validate the link target against the *actual* Index checkout. This
        # catches stale flat links after cutover and premature sharded links
        # before cutover, while allowing either layout during deployment.
        flat_relative = f"assessments/{harness_id}.md"
        sharded_relative = f"assessments/{harness_id[:2]}/{harness_id}.md"
        actual_relative = assessment_match.group(0).split("/assessments/", 1)[1].removesuffix(")")
        if actual_relative not in (f"{harness_id}.md", f"{harness_id[:2]}/{harness_id}.md"):
            errors.append(f"{prefix}: assessment link has an incorrect shard")
            continue
        candidates = [index_dir / flat_relative, index_dir / sharded_relative]
        existing = [path for path in candidates if path.is_file()]
        if not existing:
            errors.append(f"{prefix}: general assessment does not exist: {flat_relative} or {sharded_relative}")
            continue
        if len(existing) != 1:
            errors.append(f"{prefix}: assessment exists in both flat and sharded layout")
            continue
        assessment_path = existing[0]
        resolved_relative = assessment_path.relative_to(index_dir).as_posix().removeprefix("assessments/")
        if actual_relative != resolved_relative:
            errors.append(f"{prefix}: assessment link points at a stale or premature path: {actual_relative}; expected {resolved_relative}")
            continue

        try:
            front_matter = parse_front_matter(assessment_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            errors.append(f"{prefix}: {exc}")
            continue

        status = front_matter.get("status")
        if status != "included":
            errors.append(
                f"{prefix}: general assessment status is {status!r}, expected 'included'"
            )
            continue

        canonical_harness_id = front_matter.get("harness_id")
        canonical_repository = front_matter.get("repository")

        if canonical_harness_id != harness_id:
            errors.append(
                f"{prefix}: general assessment harness_id is {canonical_harness_id!r}, "
                f"expected {harness_id!r}"
            )

        links = MARKDOWN_LINK_RE.findall(line)
        upstream_links = [
            (label, url)
            for label, url in links
            if not url.startswith(GENERAL_INDEX_BLOB_BASE)
        ]
        if not upstream_links:
            errors.append(f"{prefix}: missing upstream repository link")
        elif canonical_repository is None:
            errors.append(f"{prefix}: general assessment front matter has no repository field")
        elif normalize_repository_url(upstream_links[0][1]) != normalize_repository_url(
            canonical_repository
        ):
            errors.append(
                f"{prefix}: upstream repository {upstream_links[0][1]!r} does not match "
                f"general Index repository {canonical_repository!r}"
            )

        expected_tldr = f"{GENERAL_INDEX_BLOB_BASE}/TLDR.md#{harness_id}"
        expected_ranking = f"{GENERAL_INDEX_BLOB_BASE}/RANKINGS.md#{harness_id}"
        urls = [url for _, url in links]

        for label, expected in (("TL;DR", expected_tldr), ("Ranking", expected_ranking)):
            page = expected.split("#", 1)[0]
            if expected not in urls:
                errors.append(f"{prefix}: missing general Index {label} link {expected}")
            elif sum(url.split("#", 1)[0] == page for url in urls) != 1:
                errors.append(f"{prefix}: ambiguous general Index {label} links")

        for name, table in tables.items():
            if harness_id not in table:
                errors.append(f"{prefix}: general Index {name} has no explicit anchor #{harness_id}")
            elif len(table[harness_id]) > 1:
                errors.append(f"{prefix}: general Index {name} repeats anchor #{harness_id}")
            elif not matches_project_cell(table[harness_id][0], "assessments/" + resolved_relative,
                                          canonical_repository or ""):
                errors.append(f"{prefix}: general Index {name} anchor target does not match the assessment")

        if STATE_VECTOR_RE.search(line):
            errors.append(
                f"{prefix}: duplicates a canonical general six-state VSM vector; "
                "link to the general Index instead"
            )
        if STATE_ASSIGNMENT_RE.search(line):
            errors.append(
                f"{prefix}: duplicates a canonical general per-system VSM state assignment; "
                "link to the general Index instead"
            )
        if RANK_VALUE_RE.search(line):
            errors.append(
                f"{prefix}: duplicates a canonical general numeric ranking; "
                "link to the general Index instead"
            )

        signature = canonical_tldr_signature(tables["TLDR.md"].get(harness_id, []))
        if signature and len(signature) >= 30:
            if normalize_text(signature) in normalize_text(line):
                errors.append(
                    f"{prefix}: duplicates the canonical general TL;DR signature verbatim; "
                    "keep the curated description distinct and link to the general Index"
                )

    if not entries:
        errors.append("README.md: no general-Index-backed curated harness entries found")

    return errors, len(entries)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--readme", type=Path, default=Path("README.md"))
    parser.add_argument("--index-dir", type=Path, required=True)
    args = parser.parse_args()

    if not args.readme.is_file():
        print(f"ERROR: README not found: {args.readme}", file=sys.stderr)
        return 2
    if not args.index_dir.is_dir():
        print(f"ERROR: general Index checkout not found: {args.index_dir}", file=sys.stderr)
        return 2

    errors, entries = validate(args.readme.read_text(encoding="utf-8"), args.index_dir)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1

    print(
        f"Validated {entries} curated harness entries against canonical general Index checkout."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
