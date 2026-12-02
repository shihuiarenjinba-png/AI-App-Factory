"""Regression tests for exact source-to-request and source-branch binding."""
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import zlib

from scripts.package_source_preflight import inspect_source


def png_bytes(width, height):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + (b"\x00" * (width * 4)) for _ in range(height))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


class PackageSourcePreflightTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "source"
        self.root.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Preflight QA")
        self.git("config", "user.email", "qa@example.invalid")

        self.slug = "focus-session-desk"
        for slug in ("focus-session-desk", "file-integrity-ledger"):
            product = self.root / "products" / slug
            assets = product / "store" / "assets"
            assets.mkdir(parents=True)
            (product / "manifest.json").write_text(
                f'{{"kind":"app","slug":"{slug}","entry":"main.py"}}\n',
                encoding="utf-8",
            )
            (product / "main.py").write_text(
                "print('preflight fixture')\n", encoding="utf-8"
            )
            for filename, dimensions in (
                ("StoreLogo.png", (300, 300)),
                ("Square150.png", (150, 150)),
                ("Square44.png", (44, 44)),
            ):
                (assets / filename).write_bytes(png_bytes(*dimensions))

        self.git("add", "products")
        self.git("commit", "-m", "fixture: immutable Focus and File Integrity sources")
        self.git("branch", "-M", "codex/qa-fixture")
        self.source_sha = self.git("rev-parse", "HEAD")
        self.source_branch = self.git("branch", "--show-current")
        self.product = self.root / "products" / self.slug

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.root), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def test_current_focus_request_is_bound_to_exact_source_sha(self):
        request_id = f"app-{self.slug}-{self.source_sha[:12]}"
        report = inspect_source(self.root, self.slug, self.source_sha, request_id)

        self.assertEqual(report["source_sha"], self.source_sha)
        self.assertEqual(report["factory_request_id"], request_id)
        self.assertEqual(report["factory_request_source_sha"], self.source_sha)
        self.assertEqual(report["request_binding_status"], "PASS")
        self.assertEqual(report["identity_status"], "MISSING")
        self.assertEqual(report["version_status"], "UNAVAILABLE")
        self.assertEqual(report["status"], "DELIVERY_HOLD")
        self.assertIs(report["makeappx_invoked"], False)
        self.assertIs(report["product_msix_created"], False)
        self.assertIs(report["store_submission"], False)
        self.assertIs(report["publish"], False)

    def test_current_file_integrity_request_is_bound_to_exact_branch_and_sha(self):
        slug = "file-integrity-ledger"
        request_id = f"app-{slug}-{self.source_sha[:12]}"
        report = inspect_source(
            self.root,
            slug,
            self.source_sha,
            request_id,
            self.source_branch,
        )

        self.assertEqual(report["source_branch"], self.source_branch)
        self.assertEqual(report["expected_source_branch"], self.source_branch)
        self.assertEqual(report["source_sha"], self.source_sha)
        self.assertEqual(report["expected_source_sha"], self.source_sha)
        self.assertEqual(report["factory_request_id"], request_id)
        self.assertEqual(report["factory_request_source_sha"], self.source_sha)
        self.assertEqual(report["request_binding_status"], "PASS")
        self.assertEqual(report["asset_validation"], "PASS")
        self.assertEqual(report["identity_status"], "MISSING")
        self.assertEqual(report["version_status"], "UNAVAILABLE")
        self.assertEqual(report["status"], "DELIVERY_HOLD")
        self.assertIs(report["makeappx_invoked"], False)
        self.assertIs(report["product_msix_created"], False)
        self.assertIs(report["store_submission"], False)
        self.assertIs(report["publish"], False)

    def test_stale_focus_source_request_pair_is_rejected(self):
        stale_request_id = f"app-{self.slug}-fb6293839bc7"
        with self.assertRaisesRegex(
            ValueError, "factory request id does not match current source SHA"
        ):
            inspect_source(
                self.root, self.slug, self.source_sha, stale_request_id
            )

    def test_file_integrity_source_request_mismatch_is_rejected(self):
        slug = "file-integrity-ledger"
        wrong_request_id = f"app-{slug}-000000000000"
        with self.assertRaisesRegex(
            ValueError, "factory request id does not match current source SHA"
        ):
            inspect_source(
                self.root,
                slug,
                self.source_sha,
                wrong_request_id,
                self.source_branch,
            )

    def test_focus_source_branch_mismatch_is_rejected(self):
        request_id = f"app-{self.slug}-{self.source_sha[:12]}"
        with self.assertRaisesRegex(ValueError, "source branch mismatch"):
            inspect_source(self.root, self.slug, self.source_sha, request_id, "codex/stale-focus-source")

    def test_file_integrity_source_branch_mismatch_is_rejected(self):
        slug = "file-integrity-ledger"
        request_id = f"app-{slug}-{self.source_sha[:12]}"
        with self.assertRaisesRegex(ValueError, "source branch mismatch"):
            inspect_source(
                self.root,
                slug,
                self.source_sha,
                request_id,
                "codex/stale-integrity-source",
            )

    def test_request_id_is_not_inferred_when_not_supplied(self):
        report = inspect_source(self.root, self.slug, self.source_sha)

        self.assertIsNone(report["factory_request_id"])
        self.assertIsNone(report["factory_request_source_sha"])
        self.assertEqual(report["request_binding_status"], "NOT_SUPPLIED")
        self.assertEqual(report["identity_status"], "MISSING")
        self.assertEqual(report["version_status"], "UNAVAILABLE")
        self.assertIs(report["product_msix_created"], False)

    def test_source_checkout_mismatch_is_rejected_before_request_binding(self):
        with self.assertRaisesRegex(ValueError, "source checkout mismatch"):
            inspect_source(
                self.root,
                self.slug,
                "0" * 40,
                f"app-{self.slug}-{self.source_sha[:12]}",
            )


class PackageSourcePinContractTests(unittest.TestCase):
    WORKFLOW = (Path(__file__).resolve().parents[1] / ".github/workflows/package-source-preflight.yml").read_text(encoding="utf-8")

    def test_focus_preflight_is_pinned_to_current_pr163_source_and_request(self):
        for value in (
            "FOCUS_SOURCE_BRANCH: codex/app-preidentity-focus-source-successor-20261201",
            "FOCUS_SOURCE_SHA: dd052a8bf91cb468a885f0d3109bdf86c08715b2",
            "FOCUS_REQUEST_ID: app-focus-session-desk-dd052a8bf91c",
            "ref: ${{ env.FOCUS_SOURCE_BRANCH }}",
            "--expected-source-branch $env:FOCUS_SOURCE_BRANCH",
        ):
            with self.subTest(value=value):
                self.assertIn(value, self.WORKFLOW)

    def test_file_integrity_preflight_pins_canonical_pr164_source_and_request(self):
        for value in (
            "INTEGRITY_SOURCE_BRANCH: codex/integrity-pr160-native-missing-button-csv-20261201",
            "INTEGRITY_SOURCE_SHA: c9b0705b44ecd7fde02e52ea0e225f3a8fd41865",
            "INTEGRITY_REQUEST_ID: app-file-integrity-ledger-c9b0705b44ec",
        ):
            with self.subTest(value=value):
                self.assertIn(value, self.WORKFLOW)


    def test_preflight_workflow_runs_on_this_draft_successor(self):
        for value in (
            "      - codex/package-preflight-pr163-pr160-producer-20261202",
            "      - codex/package-preflight-pr164-canonical-source-20261202",
        ):
            with self.subTest(value=value):
                self.assertIn(value, self.WORKFLOW)


if __name__ == "__main__":
    unittest.main()
