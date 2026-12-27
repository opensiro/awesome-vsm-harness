#!/usr/bin/env python3
"""Validate Awesome links against the canonical general VSM assessment Index."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

GENERAL_INDEX_BLOB_BASE = "https://github.com/opensiro/vsm-harness-index/blob/main"
GENERAL_ASSESSMENT_LINK_RE = re.compile(
    r"\[(?:General assessment|Assessment)\]\("
    + re.escape(GENERAL_INDEX_BLOB_BASE)
    + r"/assessments/(?:[A-Za-z0-9._-]+/)?([A-Za-z0-9._-]+)\.md\)"
)
# Backward-compatible import for repository-owned renderers that consume the
# canonical general-assessment link matcher.
ASSESSMENT_LINK_RE = GENERAL_ASSESSMENT_LINK_RE
MARKDOWN_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
STATE_VECTOR_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:A|C|P|—|\?)(?:\s+(?:A|C|P|—|\?)){5}(?![A-Za-z0-9])"
)
STATE_ASSIGNMENT_RE = re.compile(
    r"\bS(?:1|2|3\*?|4|5)\s*(?:=|:)\s*(?:A|C|P|—|\?)(?![A-Za-z0-9])"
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


def has_explicit_anchor(text: str, harness_id: str) -> bool:
    pattern = re.compile(
        r'<a\s+[^>]*id=["\']'
        + re.escape(harness_id)
        + r'["\'][^>]*>\s*</a>',
        re.IGNORECASE,
    )
    return bool(pattern.search(text))


def canonical_tldr_signature(text: str, harness_id: str) -> str | None:
    anchor = f'id="{harness_id}"'
    alternate_anchor = f"id='{harness_id}'"
    for line in text.splitlines():
        if anchor not in line and alternate_anchor not in line:
            continue
        if not line.lstrip().startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 9:
            return None
        signature = cells[-1]
        return " ".join(signature.split()) or None
    return None


def normalize_text(text: str) -> str:
    return " ".join(text.replace("`", "").split())


def validate(readme_text: str, index_dir: Path) -> tuple[list[str], int]:
    errors: list[str] = []
    entries = 0

    tldr_path = index_dir / "TLDR.md"
    rankings_path = index_dir / "RANKINGS.md"
    tldr_text = tldr_path.read_text(encoding="utf-8") if tldr_path.is_file() else ""
    rankings_text = (
        rankings_path.read_text(encoding="utf-8") if rankings_path.is_file() else ""
    )

    if not tldr_path.is_file():
        errors.append(f"canonical general Index file missing: {tldr_path}")
    if not rankings_path.is_file():
        errors.append(f"canonical general Index file missing: {rankings_path}")

    for line_number, line in enumerate(readme_text.splitlines(), start=1):
        assessment_match = GENERAL_ASSESSMENT_LINK_RE.search(line)
        if not assessment_match:
            continue

        entries += 1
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

        if expected_tldr not in urls:
            errors.append(f"{prefix}: missing general Index TL;DR link {expected_tldr}")
        if expected_ranking not in urls:
            errors.append(f"{prefix}: missing general Index Ranking link {expected_ranking}")

        if not has_explicit_anchor(tldr_text, harness_id):
            errors.append(f"{prefix}: general Index TLDR.md has no explicit anchor #{harness_id}")
        if not has_explicit_anchor(rankings_text, harness_id):
            errors.append(
                f"{prefix}: general Index RANKINGS.md has no explicit anchor #{harness_id}"
            )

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

        signature = canonical_tldr_signature(tldr_text, harness_id) if tldr_text else None
        if signature and len(signature) >= 30:
            if normalize_text(signature) in normalize_text(line):
                errors.append(
                    f"{prefix}: duplicates the canonical general TL;DR signature verbatim; "
                    "keep the curated description distinct and link to the general Index"
                )

    if entries == 0:
        errors.append("README.md: no general-Index-backed curated harness entries found")

    return errors, entries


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
