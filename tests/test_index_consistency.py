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

    def test_one_good_row_cannot_hide_a_second_row_without_general_evidence(self):
        project = "- [Beta](https://github.com/example/beta) - Second entry."
        for suffix in (
            "",
            " [Assessment](https://example.com/other)",
            " [Domain assessment](https://example.com/domain)",
            f" [TL;DR]({GENERAL_INDEX_BLOB_BASE}/TLDR.md#beta)",
        ):
            with self.subTest(suffix=suffix):
                readme = f"## Organizational Building Blocks\n{self.valid_entry}\n{project}{suffix}"
                self.assert_error_contains(readme, "README.md:3")
                self.assert_error_contains(readme, "exactly one general assessment")

    def test_extra_general_links_on_a_valid_entry_are_not_ignored(self):
        for extra in (
            f"[Assessment]({GENERAL_INDEX_BLOB_BASE}/assessments/be/beta.md)",
            f"[Other]({GENERAL_INDEX_BLOB_BASE}/assessments/be/beta.md)",
            "[General assessment](https://example.com/other)",
        ):
            with self.subTest(extra=extra):
                self.assert_error_contains(self.valid_entry + " " + extra,
                                           "exactly one general assessment")

    def test_copying_a_curated_identity_is_reported_by_the_validator(self):
        self.assert_error_contains(self.valid_entry + "\n" + self.valid_entry,
                                   "duplicate canonical Index assessment")

    def test_canonical_links_cannot_hide_conflicting_anchors(self):
        for name in ("RANKINGS", "TLDR"):
            with self.subTest(name=name):
                line = self.valid_entry + f" [Other]({GENERAL_INDEX_BLOB_BASE}/{name}.md#beta)"
                self.assert_error_contains(line, "ambiguous general Index")

    def test_domain_supplement_and_unrelated_sections_are_preserved(self):
        readme = (
            f"## Contents\n- [Guide]({GENERAL_INDEX_BLOB_BASE}/CONTRIBUTOR_START.md)\n"
            "## Organizational Building Blocks\n" + self.valid_entry
            + " [SWE assessment](https://github.com/example/swe/blob/main/assessments/alpha.md)"
            + "\n## Related Awesome Lists\n- [Other list](https://github.com/example/list)"
        )
        self.assertEqual(validate(readme, self.index_dir), ([], 1))

    def test_domain_view_cannot_replace_the_general_link(self):
        readme = (self.valid_entry + "\n## Priority Domain Views\n### Science\n"
                  "- [Beta](https://example.com/beta) - [Science assessment](https://example.com/b)")
        self.assert_error_contains(readme, "README.md:4: expected exactly one")

    def test_ignore_fenced_examples_and_flag_detached_links(self):
        for fence in ("```", "~~~~"):
            with self.subTest(fence=fence):
                text = (f"{fence}md\n## Organizational Building Blocks\n"
                        f"{self.valid_entry}\n{fence}\n{self.valid_entry}")
                self.assertEqual(validate(text, self.index_dir), ([], 1))
        loose = self.valid_entry.removeprefix("- ")
        self.assert_error_contains(self.valid_entry + "\n" + loose, "README.md:2")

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

    def test_only_one_exact_table_anchor_can_back_a_curated_link(self):
        for name in ("RANKINGS.md", "TLDR.md"):
            path = self.index_dir / name
            text = path.read_text()
            for change in ('data-id="alpha"', 'id="ALPHA"'):
                with self.subTest(page=name, attribute=change):
                    path.write_text(text.replace('id="alpha"', change))
                    self.assert_error_contains(self.valid_entry, f"{name} has no explicit anchor")
            path.write_text(text + text)
            self.assert_error_contains(self.valid_entry, f"{name} repeats anchor")
            path.write_text(text)

    def test_anchor_must_still_identify_the_same_assessment_and_repository(self):
        project = "[Alpha](https://github.com/example/alpha)"
        linked = "[Alpha](assessments/al/alpha.md) ([source](https://github.com/example/alpha))"
        for name in ("TLDR.md", "RANKINGS.md"):
            path = self.index_dir / name
            text = path.read_text()
            path.write_text(text.replace(project, linked))
            self.assertEqual(validate(self.valid_entry, self.index_dir), ([], 1))
            for wrong in (linked.replace("al/alpha", "be/beta"), linked.replace("example/", "fork/"),
                          linked.replace("al/alpha", "alpha"), project.replace("example/", "fork/"),
                          linked.split(" ")[0], linked + " " + project):
                with self.subTest(page=name, target=wrong):
                    path.write_text(text.replace(project, wrong))
                    self.assert_error_contains(self.valid_entry, f"{name} anchor target")
            path.write_text(text)

    def test_parent_modes_in_any_vector_position_are_detected(self):
        for token in ("A(P)", "C(P)"):
            for position in range(6):
                vector = ["A", "C", "P", "?", "—", "A"]
                vector[position] = token
                with self.subTest(token=token, position=position):
                    self.assert_error_contains(self.valid_entry + " " + " ".join(vector), "six-state")
        self.assert_error_contains(self.valid_entry + " A(P) C(P) A(P) C(P) A(P) C(P)", "six-state")

    def test_escaped_audit_assignments_and_parent_modes_are_detected(self):
        for assignment in (r"S3\*: C(P)", r"S3\*=A", "S3*=A(P)", "S5: P"):
            with self.subTest(assignment=assignment):
                self.assert_error_contains(self.valid_entry + " " + assignment, "per-system")

    def test_partial_vectors_and_ordinary_descriptions_are_not_assignments(self):
        for note in ("A(P) C — P ?", r"S3\*: Coordination and review.", "S1: Automated service.",
                     "A(P) shows the optional parent path."):
            with self.subTest(note=note):
                self.assertEqual(validate(self.valid_entry + " " + note, self.index_dir), ([], 1))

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
