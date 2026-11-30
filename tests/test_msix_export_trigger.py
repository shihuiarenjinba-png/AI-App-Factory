"""Static regression for the source-pinned Focus MSIX export workflow."""
import unittest
from pathlib import Path

from tools.msix_export_ref_guard import validate_export_context

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = (ROOT / ".github/workflows/msix-export.yml").read_text(encoding="utf-8")


class MsixExportTriggerTests(unittest.TestCase):
    def test_export_is_manual_only_and_uses_exact_source_confirmation(self):
        self.assertIn("  workflow_dispatch:", WORKFLOW)
        self.assertNotIn("\n  push:", WORKFLOW)
        self.assertIn("confirm_source_sha:", WORKFLOW)
        self.assertIn("confirm_request_id:", WORKFLOW)
        self.assertIn("FOCUS_SOURCE_SHA: b6b69464a9c7450489338bc7542fd22cf190ed42", WORKFLOW)
        self.assertIn("FOCUS_REQUEST_ID: app-focus-session-desk-b6b69464a9c7", WORKFLOW)
        self.assertIn("$env:CONFIRM_SOURCE_SHA -cne $env:FOCUS_SOURCE_SHA", WORKFLOW)
        self.assertIn("$env:CONFIRM_REQUEST_ID -cne $env:FOCUS_REQUEST_ID", WORKFLOW)

    def test_builder_and_product_source_are_separate_checkouts(self):
        self.assertGreaterEqual(WORKFLOW.count("uses: actions/checkout@v4"), 2)
        self.assertIn("ref: ${{ env.FOCUS_SOURCE_BRANCH }}", WORKFLOW)
        self.assertIn("path: sources/focus-session-desk", WORKFLOW)
        self.assertIn("git -C $source rev-parse HEAD", WORKFLOW)
        self.assertIn("git -C $source branch --show-current", WORKFLOW)
        self.assertIn("FOCUS_SOURCE_BRANCH: codex/focus-store-assets-gate-20261118", WORKFLOW)

    def test_manual_dispatch_is_restricted_to_codex_builder_branches(self):
        for event, ref, ref_type in (
            ("workflow_dispatch", "refs/heads/main", "branch"),
            ("workflow_dispatch", "refs/heads/release", "branch"),
            ("workflow_dispatch", "refs/heads/release/v1", "branch"),
            ("workflow_dispatch", "refs/tags/v1.0", "tag"),
            ("push", "refs/heads/codex/example", "branch"),
            ("pull_request", "refs/heads/codex/example", "branch"),
            ("workflow_dispatch", "refs/heads/codex/../main", "branch"),
            ("workflow_dispatch", "refs/heads/codex//test", "branch"),
            ("workflow_dispatch", "", ""),
        ):
            with self.subTest(event=event, ref=ref):
                with self.assertRaises(ValueError):
                    validate_export_context(event, ref, ref_type)
        self.assertEqual(
            validate_export_context(
                "workflow_dispatch",
                "refs/heads/codex/focus-source-pinned-msix-export-20261201-0333",
                "branch",
            ),
            "codex/focus-source-pinned-msix-export-20261201-0333",
        )

    def test_external_identity_is_required_and_materialized_outside_source(self):
        self.assertIn("APPROVED_IDENTITY_JSON_B64", WORKFLOW)
        self.assertIn("RUNNER_TEMP", WORKFLOW)
        self.assertIn("APPROVED_IDENTITY_FILE=$path", WORKFLOW)
        self.assertIn("--approved-identity-file", WORKFLOW)
        self.assertIn("external approved Identity secret is missing; HOLD", WORKFLOW)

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
