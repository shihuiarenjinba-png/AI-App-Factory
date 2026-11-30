"""Fail-closed tests for the explicit Focus unsigned-MSIX request marker."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from tools.msix_export_request import (
    EXPECTED_FIELDS,
    REQUEST_ID,
    SOURCE_SHA,
    validate_request,
)


class MsixExportRequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.previous_cwd = Path.cwd()
        os.chdir(self.tmp.name)
        self.addCleanup(os.chdir, self.previous_cwd)
        Path("ops").mkdir()
        self.path = Path("ops/focus-session-desk-msix-export.request.json")
        self.data = {
            "schema_version": 1,
            "source_sha": SOURCE_SHA,
            "request_id": REQUEST_ID,
            "scope": "UNSIGNED_QA_MSIX_ONLY",
            "operator_confirmed": True,
        }

    def write(self, raw=None):
        if raw is None:
            raw = json.dumps(self.data, separators=(",", ":")).encode("utf-8")
        self.path.write_bytes(raw)

    def validate(self):
        return validate_request(self.path, SOURCE_SHA, REQUEST_ID)

    def test_accepts_exact_explicit_unsigned_qa_request(self):
        self.write()
        result = self.validate()
        self.assertEqual(result["source_sha"], SOURCE_SHA)
        self.assertEqual(result["request_id"], REQUEST_ID)
        self.assertIs(result["operator_confirmed"], True)

    def test_rejects_missing_marker(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            self.validate()

    def test_rejects_source_drift(self):
        self.data["source_sha"] = "a" * 40
        self.write()
        with self.assertRaisesRegex(ValueError, "source SHA mismatch"):
            self.validate()

    def test_rejects_request_drift(self):
        self.data["request_id"] = "app-focus-session-desk-wrong"
        self.write()
        with self.assertRaisesRegex(ValueError, "request ID mismatch"):
            self.validate()

    def test_rejects_missing_operator_confirmation(self):
        self.data["operator_confirmed"] = False
        self.write()
        with self.assertRaisesRegex(ValueError, "operator confirmation"):
            self.validate()

    def test_rejects_wrong_scope(self):
        self.data["scope"] = "STORE_SUBMISSION"
        self.write()
        with self.assertRaisesRegex(ValueError, "scope"):
            self.validate()

    def test_rejects_unknown_fields(self):
        self.data["package_version"] = "1.2.3.4"
        self.write()
        with self.assertRaisesRegex(ValueError, "fields"):
            self.validate()

    def test_rejects_duplicate_json_keys(self):
        self.write(b'{"schema_version":1,"source_sha":"' + SOURCE_SHA.encode()
                   + b'","request_id":"' + REQUEST_ID.encode()
                   + b'","scope":"UNSIGNED_QA_MSIX_ONLY","operator_confirmed":true,'
                   + b'"operator_confirmed":false}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.validate()

    def test_rejects_oversized_marker(self):
        self.write(b"x" * 4097)
        with self.assertRaisesRegex(ValueError, "bounded"):
            self.validate()

    def test_rejects_linked_marker_when_supported(self):
        target = Path(self.tmp.name) / "target.json"
        target.write_text(json.dumps(self.data), encoding="utf-8")
        try:
            self.path.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation is not permitted on this runner")
        with self.assertRaisesRegex(ValueError, "linked"):
            self.validate()


if __name__ == "__main__":
    unittest.main()
