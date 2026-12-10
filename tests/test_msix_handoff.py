import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile
import struct
import zlib

from tools.msix_handoff import create_handoff, validate_app_handoff

XML=(b'<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10">'
     b'<Identity Name="OkinawaDesktopTools.Demo" Publisher="CN=TEST" Version="1.0.0.0"/>'
     b'<Applications><Application Id="App" Executable="demo.exe" '
     b'EntryPoint="Windows.FullTrustApplication"/></Applications></Package>')


def png_bytes(width, height, value=0):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )
    raw = b"".join(
        b"\x00" + bytes([value, 0, 0, 255]) * width for _ in range(height)
    )
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


class FactoryTransportTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.temp_root=Path(temporary.name)
        self.root=self.temp_root/"repo"
        self.root.mkdir()
        subprocess.run(["git","init","-q",str(self.root)],check=True)
        self.git("config","user.name","Handoff Fixture")
        self.git("config","user.email","handoff@example.invalid")

        self.kind="app"
        (self.root/"factory").mkdir()
        (self.root/"factory/config.json").write_text(json.dumps({"kind":self.kind}))
        self.prod=self.root/"products/demo-product"
        self.tracked_identity_path=self.prod/"store/approved-identity.json"
        assets=self.prod/"store/assets"
        assets.mkdir(parents=True)
        (self.prod/"manifest.json").write_text(
            json.dumps({"slug":"demo-product","kind":self.kind,"entry":"main.py"})
        )
        (self.prod/"main.py").write_text("print('handoff fixture')\n",encoding="utf-8")
        for name,dimensions in (
            ("StoreLogo.png",(300,300)),
            ("Square150.png",(150,150)),
            ("Square44.png",(44,44)),
        ):
            (assets/name).write_bytes(png_bytes(*dimensions))
        self.tracked_identity_path.write_text(
            json.dumps({"source_sha":"0"*40,"request_id":"historical-stale-return"}),
            encoding="utf-8",
        )

        self.git("add",".")
        self.git("commit","-qm","immutable app source and Store assets")
        self.git("branch","-M","codex/handoff-fixture")
        self.source_sha=self.git("rev-parse","HEAD")
        self.identity_path=self.temp_root/"operator"/"approved-identity.json"
        self.identity_path.parent.mkdir(parents=True)
        self.request_id=f"app-demo-product-{self.source_sha[:12]}"
        self.approved={
            "reviewed":True,
            "operator_verified":True,
            "source":"partner_center",
            "request_id":self.request_id,
            "product_type":"APP",
            "source_factory":"AI-App-Factory",
            "source_repository":"shihuiarenjinba-png/AI-App-Factory",
            "source_branch":"codex/handoff-fixture",
            "source_sha":self.source_sha,
            "verified_source_sha":self.source_sha,
            "expected_head_sha":self.source_sha,
            "store_id":"9PTESTING",
            "display_name":"Demo Product",
            "name":"OkinawaDesktopTools.Demo",
            "publisher":"CN=TEST",
            "version":"1.0.0.0",
            "verified_by":"LOCAL_OPERATOR_FIXTURE",
            "evidence_url":"https://partner.microsoft.com/dashboard/products/demo",
            "package_version_gate":"APPROVED",
        }
        self.save_approved()
        self.package=self.root/"sample.msix"
        self.write_package()

    def git(self,*args):
        return subprocess.run(
            ["git","-C",str(self.root),*args],
            check=True,capture_output=True,text=True
        ).stdout.strip()

    def save_approved(self):
        self.identity_path.write_text(
            json.dumps(self.approved),encoding="utf-8"
        )

    def write_package(self,manifest=XML,asset_overrides=None,include_metadata=True):
        asset_overrides=asset_overrides or {}
        with zipfile.ZipFile(self.package,"w") as archive:
            archive.writestr("AppxManifest.xml",manifest)
            archive.writestr("demo.exe",b"windows test executable")
            if include_metadata:
                archive.writestr(
                    "AppxBlockMap.xml",
                    b'<BlockMap xmlns="http://schemas.microsoft.com/appx/2010/blockmap"/>'
                )
                archive.writestr(
                    "[Content_Types].xml",
                    b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
                )
            for name in ("StoreLogo.png","Square150.png","Square44.png"):
                data=asset_overrides.get(
                    name,(self.prod/"store/assets"/name).read_bytes()
                )
                archive.writestr("Assets/"+name,data)

    def create(self):
        return create_handoff(
            self.root,"demo-product",self.package,self.root/"exports",self.source_sha,
            self.identity_path,
        )

    def test_produces_handoff_with_actual_bytes_and_asset_hashes(self):
        meta=self.create()
        self.assertEqual(meta["type"],self.kind)
        self.assertEqual(meta["status"],"QA_UNSIGNED")
        saved=self.root/"exports/factory-msix-handoff"
        self.assertEqual((saved/"package.msix").read_bytes(),self.package.read_bytes())
        approved_bytes = self.identity_path.read_bytes()
        self.assertEqual((saved/"approved-identity.json").read_bytes(), approved_bytes)
        self.assertNotEqual(approved_bytes, self.tracked_identity_path.read_bytes())
        self.assertEqual(meta["approved_identity_file_sha"], self.git("hash-object", str(self.identity_path)))
        self.assertEqual(meta["package_sha256"],hashlib.sha256(self.package.read_bytes()).hexdigest())
        expected_exe_sha=hashlib.sha256(b"windows test executable").hexdigest()
        self.assertEqual(meta["executable_sha256"],expected_exe_sha)
        self.assertEqual(meta["prebuilt_exe_sha256"],expected_exe_sha)
        self.assertEqual(meta["product_type"],"APP")
        self.assertEqual(meta["source_factory"],"AI-App-Factory")
        self.assertEqual(meta["source_repository"],"https://github.com/shihuiarenjinba-png/AI-App-Factory")
        self.assertEqual(meta["source_branch"],"codex/handoff-fixture")
        self.assertEqual(meta["source_sha"],self.source_sha)
        self.assertEqual(meta["expected_head_sha"],self.source_sha)
        self.assertEqual(meta["factory_head_sha"],self.source_sha)
        self.assertEqual(meta["request_id"],self.request_id)
        self.assertEqual(meta["store_id"],self.approved["store_id"])
        self.assertEqual(meta["display_name"],self.approved["display_name"])
        self.assertEqual(meta["package_version_gate"],self.approved["package_version_gate"])
        actual={
            "package_sha256":meta["package_sha256"],
            "package_bytes":meta["package_bytes"],
            "executable_sha256":expected_exe_sha,
            "name":meta["identity"]["name"],
            "publisher":meta["identity"]["publisher"],
            "version":meta["identity"]["version"],
        }
        validate_app_handoff(meta,self.approved,self.source_sha,"codex/handoff-fixture",actual,approved_identity_bytes=approved_bytes)
        self.assertEqual(set(meta["asset_sha256"]),{"StoreLogo.png","Square150.png","Square44.png"})

    def test_app_handoff_rejects_missing_or_mutated_windows_intake_fields(self):
        meta=self.create()
        actual={
            "package_sha256":meta["package_sha256"],
            "package_bytes":meta["package_bytes"],
            "executable_sha256":meta["prebuilt_exe_sha256"],
            "name":meta["identity"]["name"],
            "publisher":meta["identity"]["publisher"],
            "version":meta["identity"]["version"],
        }
        approved_bytes = self.identity_path.read_bytes()
        mutations={
            "product_type":"GAME",
            "source_factory":"Other-Factory",
            "source_repository":"https://github.com/evil/AI-App-Factory",
            "source_branch":"codex/old-source",
            "source_sha":"0"*40,
            "expected_head_sha":"0"*40,
            "factory_head_sha":"0"*40,
            "request_id":"app-demo-product-000000000000",
            "store_id":"9POTHERID",
            "display_name":"Other Product",
            "prebuilt_exe_sha256":"0"*64,
            "package_version_gate":"HOLD",
            "approved_identity_file_sha":"0"*40,
        }
        for field,wrong in mutations.items():
            with self.subTest(field=field):
                changed=dict(meta)
                changed[field]=wrong
                expected_error = ("APP approved Identity artifact" if field == "approved_identity_file_sha"
                                  else "APP handoff field missing or mismatched")
                with self.assertRaisesRegex(ValueError,expected_error):
                    validate_app_handoff(changed,self.approved,self.source_sha,"codex/handoff-fixture",actual,approved_identity_bytes=approved_bytes)
                missing=dict(meta)
                missing.pop(field)
                with self.assertRaisesRegex(ValueError,expected_error):
                    validate_app_handoff(missing,self.approved,self.source_sha,"codex/handoff-fixture",actual,approved_identity_bytes=approved_bytes)

    def test_missing_modified_or_malformed_approved_identity_bundle_fails(self):
        meta=self.create()
        actual={
            "package_sha256":meta["package_sha256"],
            "package_bytes":meta["package_bytes"],
            "executable_sha256":meta["prebuilt_exe_sha256"],
            "name":meta["identity"]["name"],
            "publisher":meta["identity"]["publisher"],
            "version":meta["identity"]["version"],
        }
        approved_bytes=self.identity_path.read_bytes()
        candidates=(None, approved_bytes+b" ", b"{not-json")
        for candidate in candidates:
            with self.subTest(candidate_type=type(candidate).__name__):
                with self.assertRaisesRegex(ValueError,"APP approved Identity artifact"):
                    validate_app_handoff(
                        meta,self.approved,self.source_sha,"codex/handoff-fixture",actual,
                        approved_identity_bytes=candidate,
                    )

    def test_operator_verified_missing_or_false_fails(self):
        for value in ("missing", False):
            with self.subTest(value=value):
                if value == "missing":
                    self.approved.pop("operator_verified", None)
                else:
                    self.approved["operator_verified"] = False
                self.save_approved()
                with self.assertRaisesRegex(ValueError,"operator_verified must be true"):
                    self.create()
                self.approved["operator_verified"] = True
                self.save_approved()

    def test_invalid_authoritative_version_fails(self):
        self.approved["version"] = "1.0.0"
        self.save_approved()
        with self.assertRaisesRegex(ValueError,"Invalid authoritative Package Version"):
            self.create()

    def test_invalid_partner_center_evidence_fails(self):
        self.approved["evidence_url"] = "https://partner.microsoft.com.evil.example/item"
        self.save_approved()
        with self.assertRaisesRegex(ValueError,"Invalid official Partner Center evidence URL"):
            self.create()

    def test_source_branch_mismatch_fails(self):
        self.approved["source_branch"]="codex/another-branch"
        self.save_approved()
        with self.assertRaisesRegex(ValueError,"source branch"):
            self.create()

    def test_request_id_mismatch_fails(self):
        self.approved["request_id"]="app-demo-product-000000000000"
        self.save_approved()
        with self.assertRaisesRegex(ValueError,"request ID"):
            self.create()

    def test_missing_store_id_fails(self):
        self.approved.pop("store_id")
        self.save_approved()
        with self.assertRaisesRegex(ValueError,"Store ID"):
            self.create()

    def test_missing_display_name_fails(self):
        self.approved.pop("display_name")
        self.save_approved()
        with self.assertRaisesRegex(ValueError,"Display Name"):
            self.create()

    def test_no_partner_center_evidence_fails(self):
        self.approved["reviewed"]=False
        self.save_approved()
        with self.assertRaisesRegex(ValueError,"Partner Center Identity not verified"):
            self.create()

    def test_wrong_publisher_fails(self):
        self.approved["publisher"]="CN=FAKE"
        self.save_approved()
        with self.assertRaisesRegex(ValueError,"approved publisher"):
            self.create()

    def test_wrong_source_sha_fails(self):
        with self.assertRaisesRegex(ValueError,"Git source"):
            create_handoff(self.root,"demo-product",self.package,self.root/"exports","not-a-sha")

    def test_kind_mismatch_fails(self):
        (self.root/"factory/config.json").write_text(json.dumps({"kind":"game"}))
        self.git("add","factory/config.json")
        self.git("commit","-qm","factory kind changed")
        new_head=self.git("rev-parse","HEAD")
        self.source_sha=new_head
        self.approved.update(
            source_sha=new_head,
            verified_source_sha=new_head,
            expected_head_sha=new_head,
            request_id=f"app-demo-product-{new_head[:12]}",
        )
        self.save_approved()
        with self.assertRaisesRegex(ValueError,"factory mismatch"):
            self.create()

    def test_factory_config_worktree_change_fails(self):
        (self.root/"factory/config.json").write_text(json.dumps({"kind":"game"}))
        with self.assertRaisesRegex(ValueError,"Factory config differs"):
            self.create()

    def test_stale_identity_source_fails(self):
        self.approved.update(
            source_sha="0"*40,
            verified_source_sha="0"*40,
            expected_head_sha="0"*40,
            request_id="app-demo-product-000000000000",
        )
        self.save_approved()
        with self.assertRaisesRegex(ValueError,"stale approved Identity"):
            self.create()

    def test_missing_external_identity_fails(self):
        self.identity_path.unlink()
        with self.assertRaisesRegex(ValueError,"external approved Identity file is missing"):
            self.create()

    def test_external_identity_inside_repository_fails(self):
        inside=self.root/"operator-identity.json"
        inside.write_bytes(self.identity_path.read_bytes())
        with self.assertRaisesRegex(ValueError,"outside the repository worktree"):
            create_handoff(self.root,"demo-product",self.package,self.root/"exports",self.source_sha,inside)

    def test_external_identity_path_traversal_fails(self):
        traversed=self.temp_root/".."/"operator"/"approved-identity.json"
        with self.assertRaisesRegex(ValueError,"path traversal"):
            create_handoff(self.root,"demo-product",self.package,self.root/"exports",self.source_sha,traversed)

    def test_external_identity_symlink_fails(self):
        link=self.temp_root/"operator-link.json"
        try:
            link.symlink_to(self.identity_path)
        except OSError:
            self.skipTest("symlink creation is unavailable on this runner")
        self.addCleanup(lambda: link.unlink(missing_ok=True))
        with self.assertRaisesRegex(ValueError,"symlink or junction"):
            create_handoff(self.root,"demo-product",self.package,self.root/"exports",self.source_sha,link)

    def test_external_identity_duplicate_keys_fails(self):
        self.identity_path.write_bytes(b'{"source_sha":"a","source_sha":"b"}')
        with self.assertRaisesRegex(ValueError,"duplicate keys"):
            self.create()

    def test_msix_store_asset_mismatch_fails(self):
        self.write_package(asset_overrides={"Square150.png":b"not-the-source-asset"})
        with self.assertRaisesRegex(ValueError,"Store asset differs from current source"):
            self.create()

    def test_invalid_msix_fails(self):
        self.package.write_bytes(b"not a msix")
        with self.assertRaisesRegex(ValueError,"invalid MSIX"):
            self.create()

    def test_plain_zip_with_manifest_is_not_msix(self):
        with zipfile.ZipFile(self.package,"w") as archive:
            archive.writestr("AppxManifest.xml",XML)
            archive.writestr("demo.exe",b"windows test executable")
        with self.assertRaisesRegex(ValueError,"required MSIX package metadata"):
            self.create()

    def test_duplicate_case_insensitive_member_is_rejected(self):
        with zipfile.ZipFile(self.package,"a") as archive:
            archive.writestr("appxmanifest.xml",XML)
        with self.assertRaisesRegex(ValueError,"duplicate MSIX ZIP member"):
            self.create()

    def test_malformed_block_map_is_rejected(self):
        with zipfile.ZipFile(self.package,"w") as archive:
            archive.writestr("AppxManifest.xml",XML)
            archive.writestr("demo.exe",b"windows test executable")
            archive.writestr("AppxBlockMap.xml",b"<Other/>")
            archive.writestr("[Content_Types].xml",b"<Types/>")
        with self.assertRaisesRegex(ValueError,"block map root"):
            self.create()

    def test_manifest_only_msix_metadata_cannot_export(self):
        with zipfile.ZipFile(self.package,"w") as archive:
            archive.writestr("AppxManifest.xml",XML)
            archive.writestr("AppxBlockMap.xml",b"<BlockMap/>")
            archive.writestr("[Content_Types].xml",b"<Types/>")
        with self.assertRaisesRegex(ValueError,"executable payload missing"):
            self.create()

    def test_wrong_executable_path_cannot_export(self):
        with zipfile.ZipFile(self.package,"w") as archive:
            archive.writestr("AppxManifest.xml",XML.replace(b"demo.exe",b"other.exe"))
            archive.writestr("demo.exe",b"unrelated program")
            archive.writestr("AppxBlockMap.xml",b"<BlockMap/>")
            archive.writestr("[Content_Types].xml",b"<Types/>")
        with self.assertRaisesRegex(ValueError,"executable payload missing"):
            self.create()

    def test_traversal_executable_path_cannot_export(self):
        with zipfile.ZipFile(self.package,"w") as archive:
            archive.writestr("AppxManifest.xml",XML.replace(b"demo.exe",b"../demo.exe"))
            archive.writestr("demo.exe",b"windows test executable")
            archive.writestr("AppxBlockMap.xml",b"<BlockMap/>")
            archive.writestr("[Content_Types].xml",b"<Types/>")
        with self.assertRaisesRegex(ValueError,"unsafe MSIX executable path"):
            self.create()

    def test_crc_corrupted_executable_cannot_export(self):
        raw=bytearray(self.package.read_bytes())
        offset=raw.index(b"windows test executable")
        raw[offset]=ord("W")
        self.package.write_bytes(raw)
        with self.assertRaisesRegex(ValueError,"invalid MSIX container"):
            self.create()

    def test_duplicate_bundle_fails(self):
        self.create()
        with self.assertRaisesRegex(ValueError,"already exists"):
            self.create()


if __name__=="__main__":
    unittest.main()
