"""Static regression for the source-pinned Focus MSIX export trigger."""
import unittest
from pathlib import Path

from tools.msix_export_ref_guard import validate_export_context

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github/workflows/msix-export.yml").read_text(encoding="utf-8")
BUILDER_BRANCH = "codex/focus-source-pinned-msix-export-20261201-0333"
REQUEST_PATH = "ops/focus-session-desk-msix-export.request.json"


class MsixExportTriggerTests(unittest.TestCase):
    def test_export_requires_an_explicit_marker_push_not_workflow_dispatch(self):
        self.assertIn("  push:", WORKFLOW)
        self.assertNotIn("workflow_dispatch", WORKFLOW)
        self.assertIn("branches:", WORKFLOW)
        self.assertIn("- " + BUILDER_BRANCH, WORKFLOW)
        self.assertIn("paths:", WORKFLOW)
        self.assertIn("- " + REQUEST_PATH, WORKFLOW)
        self.assertIn("python tools/msix_export_request.py", WORKFLOW)
        self.assertIn("operator_confirmed", (ROOT / "tools/msix_export_request.py").read_text(encoding="utf-8"))

    def test_builder_and_product_source_are_separate_checkouts(self):
        self.assertGreaterEqual(WORKFLOW.count("uses: actions/checkout@v4"), 2)
        self.assertIn("ref: ${{ env.FOCUS_SOURCE_BRANCH }}", WORKFLOW)
        self.assertIn("path: sources/focus-session-desk", WORKFLOW)
        self.assertIn("git -C $source rev-parse HEAD", WORKFLOW)
        self.assertIn("git -C $source branch --show-current", WORKFLOW)
        self.assertIn("FOCUS_SOURCE_BRANCH: codex/focus-store-assets-gate-20261118", WORKFLOW)

    def test_guard_accepts_only_the_exact_push_branch(self):
        self.assertEqual(
            validate_export_context("push", "refs/heads/" + BUILDER_BRANCH, "branch"),
            BUILDER_BRANCH,
        )
        rejected = (
            ("workflow_dispatch", "refs/heads/" + BUILDER_BRANCH, "branch"),
            ("push", "refs/heads/main", "branch"),
            ("push", "refs/heads/release", "branch"),
            ("push", "refs/heads/codex/another-branch", "branch"),
            ("push", "refs/tags/v1.0", "tag"),
            ("pull_request", "refs/heads/" + BUILDER_BRANCH, "branch"),
            ("push", "refs/heads/codex/../main", "branch"),
            ("push", "refs/heads/codex//test", "branch"),
            ("push", "", ""),
        )
        for event, ref, ref_type in rejected:
            with self.subTest(event=event, ref=ref):
                with self.assertRaises(ValueError):
                    validate_export_context(event, ref, ref_type)

    def test_external_identity_is_required_and_materialized_outside_source(self):
        self.assertIn("APPROVED_IDENTITY_JSON_B64", WORKFLOW)
        self.assertIn("RUNNER_TEMP", WORKFLOW)
        self.assertIn("APPROVED_IDENTITY_FILE=$path", WORKFLOW)
        self.assertIn("--approved-identity-file", WORKFLOW)
        self.assertIn("External approved Identity secret is missing; HOLD", WORKFLOW)

    def test_builder_uses_exact_source_root_and_emits_factory_handoff(self):
        self.assertIn("--root sources/focus-session-desk", WORKFLOW)
        self.assertIn("--repository-root sources/focus-session-desk", WORKFLOW)
        self.assertIn("factory-msix-handoff-focus-session-desk", WORKFLOW)
        self.assertIn("actions/upload-artifact@v4", WORKFLOW)
        self.assertIn("retention-days: 5", WORKFLOW)
        self.assertIn("runs-on: windows-latest", WORKFLOW)

    def test_builder_never_submits_or_publishes(self):
        self.assertNotIn("msstore publish", WORKFLOW.lower())
        self.assertNotIn("submit for certification", WORKFLOW.lower())
        self.assertNotIn("Partner Center submit", WORKFLOW)


if __name__ == "__main__":
    unittest.main()
