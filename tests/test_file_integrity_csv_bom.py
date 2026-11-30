"""Regression tests for the raw UTF-8 BOM contract of GUI CSV exports."""
import unittest

from tools.file_integrity_csv_contract import assert_utf8_bom


class FileIntegrityCsvBomTests(unittest.TestCase):
    def test_accepts_raw_utf8_bom_bytes(self):
        assert_utf8_bom(b"\xef\xbb\xbfpath,bytes,sha256,status\n")

    def test_rejects_csv_bytes_without_utf8_bom(self):
        with self.assertRaisesRegex(AssertionError, "CSV is missing UTF-8 BOM"):
            assert_utf8_bom(b"path,bytes,sha256,status\n")

    def test_rejects_decoded_text_instead_of_raw_bytes(self):
        with self.assertRaisesRegex(AssertionError, "CSV export must be read as raw bytes"):
            assert_utf8_bom("path,bytes,sha256,status")


if __name__ == "__main__":
    unittest.main()
