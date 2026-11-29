"""Taskbar-safe initial geometry contract for File Integrity Ledger."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "products" / "file-integrity-ledger" / "main.py"
SPEC = importlib.util.spec_from_file_location("file_integrity_ledger_window_bounds", MAIN)
APP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(APP)


class WindowBoundsTests(unittest.TestCase):
    def test_windows_bounds_reserve_taskbar_and_window_decorations(self):
        with patch.object(APP, "sys", SimpleNamespace(platform="win32")):
            geometry, min_width, min_height = APP._window_bounds((0, 0, 1024, 728))
        size, position = geometry.split("+", 1)
        width, height = map(int, size.split("x"))
        left, top = map(int, position.split("+"))
        self.assertLessEqual(left + width, 1024 - 32)
        self.assertLessEqual(top + height, 728 - 32)
        self.assertGreaterEqual(min_width, 1)
        self.assertGreaterEqual(min_height, 1)

    def test_small_work_area_never_sets_minimum_larger_than_window(self):
        with patch.object(APP, "sys", SimpleNamespace(platform="win32")):
            geometry, min_width, min_height = APP._window_bounds((10, 20, 500, 400))
        size = geometry.split("+", 1)[0]
        width, height = map(int, size.split("x"))
        self.assertLessEqual(min_width, width)
        self.assertLessEqual(min_height, height)

    def test_invalid_work_area_fails_closed(self):
        with patch.object(APP, "sys", SimpleNamespace(platform="win32")):
            with self.assertRaises(ValueError):
                APP._window_bounds((0, 0, 0, 728))


if __name__ == "__main__":
    unittest.main()
