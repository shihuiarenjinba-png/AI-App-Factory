import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zlib
import struct

from tools.build_windows_msix import (
    appx_manifest,
    build,
    stage_package_layout,
    verify_assets,
    verify_inputs,
)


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


class WindowsPackageContractTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "repo"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "config", "user.name", "QA Fixture"], check=True)
        subprocess.run(["git", "-C", str(self.root), "config", "user.email", "qa@example.invalid"], check=True)

        self.product = self.root / "products" / "demo-product"
        asset_dir = self.product / "store" / "assets"
        asset_dir.mkdir(parents=True)
        (self.product / "main.py").write_text(
            "import tkinter as tk\nroot=tk.Tk()\nroot.title('QA fixture')\nroot.mainloop()\n",
            encoding="utf-8",
        )
        (self.product / "manifest.json").write_text(
            json.dumps({"kind": "app", "slug": "demo-product", "entry": "main.py"}),
            encoding="utf-8",
        )
        for name, dims in (
            ("StoreLogo.png", (300, 300)),
            ("Square150.png", (150, 150)),
            ("Square44.png", (44, 44)),
        ):
            (asset_dir / name).write_bytes(png_bytes(*dims))
        self.tracked_identity_path = self.product / "store" / "approved-identity.json"
        self.tracked_identity_path.write_text(
            json.dumps({"source_sha": "0" * 40, "request_id": "historical-stale-return"}),
            encoding="utf-8",
        )

        subprocess.run(
            ["git", "-C", str(self.root), "add", "products/demo-product"],
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(self.root), "commit", "-m", "immutable package source"],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "-C", str(self.root), "branch", "-M", "codex/demo-product"],
            check=True,
        )
        self.source_sha = subprocess.run(
            ["git", "-C", str(self.root), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        self.identity_path = self.root.parent / "approved-identity.json"
        self.identity = {
            "schema_version": "1.0",
            "reviewed": True,
            "operator_verified": True,
            "source": "partner_center",
            "request_id": f"app-demo-product-{self.source_sha[:12]}",
            "product_type": "APP",
            "source_factory": "AI-App-Factory",
            "source_repository": "shihuiarenjinba-png/AI-App-Factory",
            "source_branch": "codex/demo-product",
            "source_sha": self.source_sha,
            "verified_source_sha": self.source_sha,
            "expected_head_sha": self.source_sha,
            "store_id": "9PTEST123",
            "display_name": "Demo Product",
            "name": "OkinawaDesktopTools.Demo",
            "publisher": "CN=TEST",
            "version": "1.0.0.0",
            "verified_by": "LOCAL_OPERATOR_FIXTURE",
            "evidence_url": "https://partner.microsoft.com/dashboard/products/demo",
            "package_version_gate": "APPROVED",
        }
        self.write_identity()

    def write_identity(self, value=None):
        self.identity_path.write_text(
            json.dumps(value if value is not None else self.identity),
            encoding="utf-8",
        )

    def test_external_current_identity_passes_and_historical_tracked_identity_is_ignored(self):
        historical_bytes = self.tracked_identity_path.read_bytes()
        product, cfg, raw_identity = verify_inputs(self.root, "demo-product", self.identity_path)
        self.assertTrue(product.samefile(self.product))
        self.assertEqual(cfg["source_sha"], self.source_sha)
        self.assertEqual(cfg["version"], "1.0.0.0")
        self.assertEqual(raw_identity, self.identity_path.read_bytes())
        self.assertNotEqual(raw_identity, historical_bytes)
        self.assertEqual(self.tracked_identity_path.read_bytes(), historical_bytes)
        self.assertEqual(len(verify_assets(product)), 3)

    def test_missing_external_identity_holds(self):
        self.identity_path.unlink()
        with self.assertRaisesRegex(ValueError, "external approved Identity file is missing"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_external_identity_inside_repository_is_rejected(self):
        inside = self.root / "operator-identity.json"
        inside.write_bytes(self.identity_path.read_bytes())
        with self.assertRaisesRegex(ValueError, "outside the repository worktree"):
            verify_inputs(self.root, "demo-product", inside)

    def test_external_identity_path_traversal_is_rejected(self):
        traversed = self.root.parent / ".." / "approved-identity.json"
        with self.assertRaisesRegex(ValueError, "path traversal"):
            verify_inputs(self.root, "demo-product", traversed)

    def test_external_identity_symlink_is_rejected(self):
        link = self.root.parent / "approved-identity-link.json"
        try:
            link.symlink_to(self.identity_path)
        except OSError:
            self.skipTest("symlink creation is unavailable on this runner")
        self.addCleanup(lambda: link.unlink(missing_ok=True))
        with self.assertRaisesRegex(ValueError, "symlink or junction"):
            verify_inputs(self.root, "demo-product", link)

    def test_external_identity_duplicate_json_keys_are_rejected(self):
        self.identity_path.write_bytes(b'{"source_sha":"a","source_sha":"b"}')
        with self.assertRaisesRegex(ValueError, "duplicate keys"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_external_identity_oversized_file_is_rejected(self):
        self.identity_path.write_bytes(b"x" * (64 * 1024 + 1))
        with self.assertRaisesRegex(ValueError, "empty or oversized"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_operator_verified_missing_or_false_is_rejected(self):
        for value in ("missing", False):
            with self.subTest(value=value):
                candidate = dict(self.identity)
                if value == "missing":
                    candidate.pop("operator_verified", None)
                else:
                    candidate["operator_verified"] = False
                self.write_identity(candidate)
                with self.assertRaisesRegex(ValueError, "operator_verified must be true"):
                    verify_inputs(self.root, "demo-product", self.identity_path)

    def test_wrong_partner_center_source_is_rejected(self):
        self.write_identity(dict(self.identity, source="manual"))
        with self.assertRaisesRegex(ValueError, "Partner Center Identity not verified"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_request_id_mismatch_is_rejected(self):
        self.write_identity(dict(self.identity, request_id="app-demo-product-000000000000"))
        with self.assertRaisesRegex(ValueError, "request ID"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_missing_store_id_is_rejected(self):
        candidate = dict(self.identity)
        candidate.pop("store_id")
        self.write_identity(candidate)
        with self.assertRaisesRegex(ValueError, "Store ID"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_invalid_authoritative_version_is_rejected(self):
        self.write_identity(dict(self.identity, version="1.0.0"))
        with self.assertRaisesRegex(ValueError, "Invalid authoritative Package Version"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_untrusted_partner_center_evidence_is_rejected(self):
        self.write_identity(dict(self.identity, evidence_url="https://partner.microsoft.com.evil.example/item"))
        with self.assertRaisesRegex(ValueError, "Invalid official Partner Center evidence URL"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_stale_source_identity_is_rejected(self):
        stale = dict(
            self.identity,
            source_sha="0" * 40,
            verified_source_sha="0" * 40,
            expected_head_sha="0" * 40,
            request_id="app-demo-product-000000000000",
        )
        self.write_identity(stale)
        with self.assertRaisesRegex(ValueError, "stale approved Identity"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_missing_authoritative_version_is_not_guessed(self):
        missing = dict(self.identity)
        missing.pop("version")
        self.write_identity(missing)
        with self.assertRaisesRegex(ValueError, "Version missing; do not infer"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_version_gate_hold_is_rejected(self):
        held = dict(self.identity, package_version_gate="HOLD")
        self.write_identity(held)
        with self.assertRaisesRegex(ValueError, "Version gate is not approved"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_missing_null_and_unknown_package_version_gate_are_rejected(self):
        cases = ("MISSING", None, "UNKNOWN")
        for gate in cases:
            with self.subTest(gate=gate):
                candidate = dict(self.identity)
                if gate == "MISSING":
                    candidate.pop("package_version_gate", None)
                else:
                    candidate["package_version_gate"] = gate
                self.write_identity(candidate)
                with self.assertRaisesRegex(ValueError, "Version gate is not approved"):
                    verify_inputs(self.root, "demo-product", self.identity_path)

    def test_all_explicit_approved_package_version_gate_values_pass(self):
        for gate in ("PASS", "APPROVED", "VERIFIED"):
            with self.subTest(gate=gate):
                self.write_identity(dict(self.identity, package_version_gate=gate))
                product, cfg, raw_identity = verify_inputs(self.root, "demo-product", self.identity_path)
                self.assertTrue(product.samefile(self.product))
                self.assertEqual(cfg["package_version_gate"], gate)

    def test_source_branch_mismatch_is_rejected(self):
        self.write_identity(dict(self.identity, source_branch="codex/another-product"))
        with self.assertRaisesRegex(ValueError, "source branch"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_missing_source_branch_is_rejected(self):
        candidate = dict(self.identity)
        candidate.pop("source_branch")
        self.write_identity(candidate)
        with self.assertRaisesRegex(ValueError, "source branch"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_non_codex_branch_is_rejected(self):
        subprocess.run(
            ["git", "-C", str(self.root), "branch", "-M", "main"],
            check=True,
        )
        with self.assertRaisesRegex(ValueError, "isolated codex work branch"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_missing_display_name_is_rejected(self):
        candidate = dict(self.identity)
        candidate.pop("display_name")
        self.write_identity(candidate)
        with self.assertRaisesRegex(ValueError, "Display Name"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_historical_tracked_identity_is_preserved_and_not_used(self):
        historical = self.tracked_identity_path.read_bytes()
        product, cfg, raw_identity = verify_inputs(self.root, "demo-product", self.identity_path)
        self.assertEqual(cfg, self.identity)
        self.assertEqual(raw_identity, self.identity_path.read_bytes())
        self.assertEqual(self.tracked_identity_path.read_bytes(), historical)

    def test_modified_historical_tracked_identity_is_rejected(self):
        self.tracked_identity_path.write_text('{"tampered":true}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "product source differs from committed HEAD"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_modified_product_source_is_rejected(self):
        (self.product / "main.py").write_text("print('modified')\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "differs from committed HEAD"):
            verify_inputs(self.root, "demo-product", self.identity_path)

    def test_missing_png_is_rejected(self):
        (self.product / "store/assets/StoreLogo.png").unlink()
        with self.assertRaisesRegex(ValueError, "asset missing or unsafe"):
            verify_assets(self.product)

    def test_png_crc_mismatch_is_rejected(self):
        path = self.product / "store/assets/Square150.png"
        data = bytearray(path.read_bytes())
        data[-5] ^= 0x01
        path.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "CRC mismatch"):
            verify_assets(self.product)

    def test_wrong_png_dimensions_are_rejected(self):
        path = self.product / "store/assets/Square150.png"
        path.write_bytes(png_bytes(44, 44))
        with self.assertRaisesRegex(ValueError, "dimensions mismatch"):
            verify_assets(self.product)

    def test_identity_manifest_uses_exact_verified_name_publisher_version(self):
        xml = appx_manifest(self.identity, "demo-product.exe")
        root = ET.fromstring(xml)
        node = next(x for x in root.iter() if x.tag.endswith("}Identity"))
        self.assertEqual(node.attrib["Name"], self.identity["name"])
        self.assertEqual(node.attrib["Publisher"], self.identity["publisher"])
        self.assertEqual(node.attrib["Version"], self.identity["version"])

    def test_stage_copies_exact_executable_and_png_bytes(self):
        exe = self.root / "demo-product.exe"
        exe.write_bytes(b"fixture executable bytes")
        layout = self.root / "layout"
        receipt = stage_package_layout(self.product, self.identity, exe, layout)
        self.assertEqual((layout / "demo-product.exe").read_bytes(), exe.read_bytes())
        for name in ("StoreLogo.png", "Square150.png", "Square44.png"):
            self.assertEqual(
                (layout / "Assets" / name).read_bytes(),
                (self.product / "store/assets" / name).read_bytes(),
            )
            self.assertEqual(receipt["asset_sha256"][name], verify_assets(self.product)[name])

    def test_stage_rejects_mismatched_asset_copy(self):
        exe = self.root / "demo-product.exe"
        exe.write_bytes(b"fixture executable bytes")
        layout = self.root / "layout"
        import tools.build_windows_msix as builder_module
        real_copy = builder_module.shutil.copyfile

        def corrupt_square150(source, destination, *args, **kwargs):
            result = real_copy(source, destination, *args, **kwargs)
            if Path(destination).name == "Square150.png":
                Path(destination).write_bytes(b"corrupt staged bytes")
            return result

        with patch("tools.build_windows_msix.shutil.copyfile", side_effect=corrupt_square150):
            with self.assertRaisesRegex(ValueError, "staged Store asset SHA-256 mismatch"):
                stage_package_layout(self.product, self.identity, exe, layout)

    def test_stale_identity_blocks_build_before_pyinstaller_or_makeappx(self):
        stale = dict(
            self.identity,
            source_sha="0" * 40,
            verified_source_sha="0" * 40,
            expected_head_sha="0" * 40,
        )
        self.write_identity(stale)
        output = self.root / "package-output"
        with patch("tools.build_windows_msix.sys.platform", "win32"):
            with self.assertRaisesRegex(ValueError, "stale approved Identity"):
                build(self.root, "demo-product", output, self.identity_path)
        self.assertFalse(output.exists())

    def test_unsafe_slug_is_rejected_before_path_lookup(self):
        for slug in ("../demo-product", "../../products/demo-product",
                     "demo/product", "Demo-product", "", "a"):
            with self.subTest(slug=slug):
                with self.assertRaisesRegex(ValueError, "unsafe product slug"):
                    verify_inputs(self.root, slug, self.identity_path)


if __name__ == "__main__":
    unittest.main()
