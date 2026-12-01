"""Regression checks for the local-only APP MSIX handoff boundary."""
import unittest
from fnmatch import fnmatchcase
from pathlib import Path

from tools.msix_export_ref_guard import validate_export_context

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github/workflows/msix-export.yml").read_text(encoding="utf-8")
SELECTOR = (ROOT / "tools/msix_push_product.py").read_text(encoding="utf-8")
BUILDER = (ROOT / "tools/build_windows_msix.py").read_text(encoding="utf-8")
HANDOFF = (ROOT / "tools/msix_handoff.py").read_text(encoding="utf-8")


class MsixExportTriggerTests(unittest.TestCase):
    def test_only_codex_product_changes_trigger_the_cloud_guard(self):
        self.assertIn('      - "codex/**"', WORKFLOW)
        self.assertIn('      - "products/**"', WORKFLOW)
        for branch in ("codex/factory-autoloop-20261026", "codex/products/demo/identity-return"):
            with self.subTest(branch=branch):
                self.assertTrue(fnmatchcase(branch, "codex/**"))
        for branch in ("main", "release", "release/v1"):
            with self.subTest(branch=branch):
                self.assertFalse(fnmatchcase(branch, "codex/**"))

    def test_manual_dispatch_cannot_export_main_release_or_tags(self):
        rejected = (
            ("workflow_dispatch", "refs/heads/main", "branch"),
            ("workflow_dispatch", "refs/heads/release", "branch"),
            ("workflow_dispatch", "refs/heads/release/v1", "branch"),
            ("workflow_dispatch", "refs/tags/v1.0", "tag"),
            ("push", "refs/heads/main", "branch"),
            ("pull_request", "refs/heads/codex/example", "branch"),
            ("workflow_dispatch", "refs/heads/codex/../main", "branch"),
            ("workflow_dispatch", "refs/heads/codex//test", "branch"),
            ("workflow_dispatch", "refs/heads/codex/evil\\nref", "branch"),
            ("workflow_dispatch", "", ""),
        )
        for event, ref, ref_type in rejected:
            with self.subTest(event=event, ref=ref):
                with self.assertRaises(ValueError):
                    validate_export_context(event, ref, ref_type)

    def test_codex_work_branch_is_allowed_for_push_and_dispatch(self):
        for event in ("push", "workflow_dispatch"):
            for branch in ("codex/factory-autoloop-20261026", "codex/products/demo/identity-return"):
                with self.subTest(event=event, branch=branch):
                    self.assertEqual(
                        validate_export_context(event, "refs/heads/" + branch, "branch"),
                        branch,
                    )

    def test_cloud_workflow_is_an_explicit_hold_and_never_transports_identity(self):
        self.assertIn("MSIX_EXPORT_HOLD=LOCAL_OPERATOR_REQUIRED", WORKFLOW)
        self.assertNotIn("APPROVED_IDENTITY_JSON_B64", WORKFLOW)
        self.assertNotIn("secrets.", WORKFLOW)
        self.assertNotIn("actions/upload-artifact@v4", WORKFLOW)
        self.assertNotIn("tools/build_windows_msix.py", WORKFLOW)
        self.assertNotIn("tools/msix_handoff.py", WORKFLOW)

    def test_selector_accepts_only_a_local_external_identity_file_path(self):
        self.assertIn("APPROVED_IDENTITY_FILE", SELECTOR)
        self.assertIn("external approved Identity file path missing", SELECTOR)
        self.assertIn("outside the repository worktree", SELECTOR)
        self.assertNotIn("APPROVED_IDENTITY_JSON_B64", SELECTOR)

    def test_builder_and_handoff_require_external_operator_file_and_preserve_bytes(self):
        self.assertIn("--approved-identity-file", BUILDER)
        self.assertIn("load_external_approved_identity", BUILDER)
        self.assertIn("outside the repository worktree", BUILDER)
        self.assertIn("--approved-identity-file", HANDOFF)
        self.assertIn("approved_identity_file_sha", HANDOFF)
        self.assertIn('dest / "approved-identity.json"', HANDOFF)

    def test_never_submits_to_store(self):
        self.assertNotIn("msstore publish", WORKFLOW)
        self.assertNotIn("Partner Center submit", WORKFLOW)


if __name__ == "__main__":
    unittest.main()
