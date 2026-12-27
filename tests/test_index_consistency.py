import tempfile
import unittest
from pathlib import Path

from scripts.validate_index_consistency import GENERAL_INDEX_BLOB_BASE, validate


class IndexConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.index_dir = Path(self.tempdir.name)
        (self.index_dir / "assessments" / "al").mkdir(parents=True)
        (self.index_dir / "assessments" / "al" / "alpha.md").write_text(
            """---
harness_id: alpha
project_name: Alpha
repository: https://github.com/example/alpha
status: included
---
# Alpha
""",
            encoding="utf-8",
        )
        self.signature = (
            "Alpha coordinates work through a canonical signature that belongs in the Index."
        )
        (self.index_dir / "TLDR.md").write_text(
            "| Harness | Year | S1 | S2 | S3 | S3* | S4 | S5 | Signature |\n"
            "| --- | ---: | --- | --- | --- | --- | --- | --- | --- |\n"
            f'| <a id="alpha"></a>[Alpha](https://github.com/example/alpha) | '
            f"2026 | A | — | — | — | — | — | {self.signature} |\n",
            encoding="utf-8",
        )
        (self.index_dir / "RANKINGS.md").write_text(
            '| Rank | Harness | Vector |\n'
            '| ---: | --- | --- |\n'
            '| 4 | <a id="alpha"></a>[Alpha](https://github.com/example/alpha) | '
            '`A — — — — —` |\n',
            encoding="utf-8",
        )
        self.valid_entry = (
            "- [Alpha](https://github.com/example/alpha) - Organizational summary. "
            f"[General assessment]({GENERAL_INDEX_BLOB_BASE}/assessments/al/alpha.md) · "
            f"[TL;DR]({GENERAL_INDEX_BLOB_BASE}/TLDR.md#alpha) · "
            f"[Ranking]({GENERAL_INDEX_BLOB_BASE}/RANKINGS.md#alpha)."
        )

    def tearDown(self):
        self.tempdir.cleanup()

    def assert_error_contains(self, readme, fragment):
        errors, _ = validate(readme, self.index_dir)
        self.assertTrue(any(fragment in error for error in errors), errors)

    def test_valid_general_entry_passes(self):
        errors, entries = validate(self.valid_entry, self.index_dir)
        self.assertEqual([], errors)
        self.assertEqual(1, entries)

    def test_legacy_assessment_label_still_passes(self):
        readme = self.valid_entry.replace("[General assessment]", "[Assessment]")
        errors, entries = validate(readme, self.index_dir)
        self.assertEqual([], errors)
        self.assertEqual(1, entries)

    def test_sharded_link_resolves_sharded_record(self):
        errors, entries = validate(self.valid_entry, self.index_dir)
        self.assertEqual([], errors)
        self.assertEqual(1, entries)

    def test_old_flat_link_after_cutover_is_rejected(self):
        old_link = self.valid_entry.replace("/assessments/al/alpha.md", "/assessments/alpha.md")
        self.assert_error_contains(old_link, "stale or premature path")

    def test_sharded_link_before_cutover_is_rejected(self):
        new_path = self.index_dir / "assessments" / "al" / "alpha.md"
        flat_path = self.index_dir / "assessments" / "alpha.md"
        new_path.rename(flat_path)
        self.assert_error_contains(self.valid_entry, "stale or premature path")

    def test_invalid_shard_rejected(self):
        readme = self.valid_entry.replace("/assessments/al/alpha.md", "/assessments/zz/alpha.md")
        self.assert_error_contains(readme, "incorrect shard")

    def test_duplicate_flat_and_sharded_records_rejected(self):
        target = self.index_dir / "assessments" / "alpha.md"
        target.write_bytes((self.index_dir / "assessments" / "al" / "alpha.md").read_bytes())
        self.assert_error_contains(self.valid_entry, "both flat and sharded")

    def test_domain_specific_link_does_not_satisfy_general_index_contract(self):
        readme = self.valid_entry.replace(
            f"[General assessment]({GENERAL_INDEX_BLOB_BASE}/assessments/al/alpha.md)",
            "[SWE assessment](https://github.com/example/vsm-harness-capability-swe/blob/main/assessments/alpha.md)",
        )
        self.assert_error_contains(readme, "no general-Index-backed curated harness entries")

    def test_stale_anchors_cannot_admit_a_non_included_assessment(self):
        path = self.index_dir / "assessments" / "al" / "alpha.md"
        source = path.read_text(encoding="utf-8")
        for status in ("proposed", "excluded-no-agentic-vsm", "unknown", "", None):
            with self.subTest(status=status):
                field = "" if status is None else f"status: {status}"
                path.write_text(source.replace("status: included", field), encoding="utf-8")
                self.assert_error_contains(self.valid_entry, "expected 'included'")

    def test_conflicting_status_is_ambiguous_in_either_order(self):
        path = self.index_dir / "assessments" / "al" / "alpha.md"
        source = path.read_text(encoding="utf-8")
        for pair in ("proposed\nstatus: included", "included\nstatus: proposed"):
            with self.subTest(pair=pair):
                path.write_text(
                    source.replace("status: included", f"status: {pair}"), encoding="utf-8"
                )
                self.assert_error_contains(
                    self.valid_entry, "duplicate general assessment field 'status'"
                )

    def test_duplicate_identity_fields_cannot_be_overwritten(self):
        path = self.index_dir / "assessments" / "al" / "alpha.md"
        source = path.read_text(encoding="utf-8")
        for field in ("harness_id", "repository"):
            with self.subTest(field=field):
                path.write_text(
                    source.replace(f"{field}:", f"{field}: different\n{field}:"),
                    encoding="utf-8",
                )
                self.assert_error_contains(
                    self.valid_entry, f"duplicate general assessment field '{field}'"
                )

    def test_empty_generated_files_cannot_confirm_anchors(self):
        for name in ("TLDR.md", "RANKINGS.md"):
            with self.subTest(name=name):
                path = self.index_dir / name
                original = path.read_text(encoding="utf-8")
                path.write_text("", encoding="utf-8")
                self.assert_error_contains(self.valid_entry, f"{name} has no explicit anchor")
                path.write_text(original, encoding="utf-8")

    def test_missing_assessment_fails(self):
        readme = self.valid_entry.replace("/assessments/al/alpha.md", "/assessments/mi/missing.md")
        self.assert_error_contains(readme, "general assessment does not exist")

    def test_repository_mismatch_fails(self):
        readme = self.valid_entry.replace(
            "https://github.com/example/alpha",
            "https://github.com/example/not-alpha",
            1,
        )
        self.assert_error_contains(readme, "does not match general Index repository")

    def test_wrong_anchor_link_fails(self):
        readme = self.valid_entry.replace("TLDR.md#alpha", "TLDR.md#wrong")
        self.assert_error_contains(readme, "missing general Index TL;DR link")

    def test_missing_canonical_anchor_fails(self):
        (self.index_dir / "RANKINGS.md").write_text("# Rankings\n", encoding="utf-8")
        self.assert_error_contains(
            self.valid_entry, "general Index RANKINGS.md has no explicit anchor"
        )

    def test_state_vector_duplication_fails(self):
        readme = self.valid_entry.replace(
            "Organizational summary.",
            "Organizational summary: `A C C — — P`.",
        )
        self.assert_error_contains(
            readme, "duplicates a canonical general six-state VSM vector"
        )

    def test_per_system_state_assignment_fails(self):
        readme = self.valid_entry.replace(
            "Organizational summary.",
            "Organizational summary; S3: C.",
        )
        self.assert_error_contains(
            readme, "duplicates a canonical general per-system VSM state assignment"
        )

    def test_numeric_ranking_duplication_fails(self):
        readme = self.valid_entry.replace(
            "Organizational summary.",
            "Organizational summary; rank 2.",
        )
        self.assert_error_contains(readme, "duplicates a canonical general numeric ranking")

    def test_verbatim_tldr_signature_duplication_fails(self):
        readme = self.valid_entry.replace("Organizational summary.", self.signature)
        self.assert_error_contains(
            readme, "duplicates the canonical general TL;DR signature verbatim"
        )


if __name__ == "__main__":
    unittest.main()
