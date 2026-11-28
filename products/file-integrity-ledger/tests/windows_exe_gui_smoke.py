"""Native Windows EXE first-use smoke; no source files or Store state changed."""
import hashlib
import csv
import ctypes
from ctypes import wintypes
import tempfile
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

from pywinauto import Desktop, keyboard

exe = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
out.mkdir(parents=True, exist_ok=True)
source = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
assert source == os.environ["EXPECTED_SOURCE_SHA"], "Not an exact raw source checkout"
assert exe.is_file(), "Native EXE missing"
receipt = {
    "source_sha": source,
    "exe_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
    "exe_name": exe.name,
    "steps": [],
    "result": "FAIL",
}
proc = None
try:
    proc = subprocess.Popen([str(exe)], cwd=str(exe.parent))
    window = Desktop(backend="uia").window(title_re=".*File Integrity Ledger.*")
    window.wait("visible", timeout=45)
    window.set_focus()
    time.sleep(1)
    assert proc.poll() is None, "EXE exited before first-use capture"
    rect = window.rectangle()
    assert rect.width() >= 850 and rect.height() >= 520, "Unexpected GUI geometry"
    work_area = wintypes.RECT()
    assert ctypes.windll.user32.SystemParametersInfoW(
        48, 0, ctypes.byref(work_area), 0
    ), "Unable to query Windows work area"
    assert (
        rect.left >= work_area.left and rect.top >= work_area.top
        and rect.right <= work_area.right and rect.bottom <= work_area.bottom
    ), f"GUI window overlaps the taskbar or leaves the desktop work area: {rect!r}"
    receipt["window_rectangle"] = [rect.left, rect.top, rect.right, rect.bottom]
    receipt["work_area"] = [
        work_area.left, work_area.top, work_area.right, work_area.bottom
    ]
    receipt["window_title"] = window.window_text()
    window.capture_as_image().save(out / "01-first-use.png")
    assert (out / "01-first-use.png").stat().st_size > 1000
    receipt["steps"].append("native_exe_first_use_visible_and_screenshot_saved")

    # Exercise native GUI against disposable fixtures only, never real user files.
    # Use the runner's short workspace temp path rather than the Windows
    # profile short-name path (RUNNER~1), which is a keyboard metacharacter.
    temp_root = os.environ.get("RUNNER_TEMP") or str(exe.parent)
    with tempfile.TemporaryDirectory(prefix="integrity-native-e2e-", dir=temp_root) as folder:
        work = Path(folder)
        target = work / "fixture.txt"
        target.write_bytes(b"integrity-original\\n")
        baseline = {
            "schema": 1, "kind": "file-integrity-ledger",
            "entries": [{"path": str(target), "size": target.stat().st_size,
                         "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}],
        }
        baseline_path = work / "baseline.json"
        baseline_path.write_text(json.dumps(baseline), encoding="utf-8")

        def open_baseline():
            # Tk's common file picker is a native Win32 dialog, not a child of
            # the app's UIA tree. Use the Win32 backend for dialogs and keep UIA
            # for the main application window.
            window.set_focus()
            keyboard.send_keys("^o")
            dialog = Desktop(backend="win32").window(title_re=".*Open snapshot.*")
            dialog.wait("visible", timeout=15)
            # The Windows 11 common picker exposes the filename combo as a
            # non-Edit control to Win32/UIA. Its File name field is focused on
            # open; use the native keyboard path rather than a guessed control ID.
            dialog.set_focus()
            keyboard.send_keys("%n")
            keyboard.send_keys("^a")
            # Escape pywinauto's keyboard metacharacters in paths (notably
            # the "~" in Windows runner short names such as RUNNER~1).
            path_keys = str(baseline_path)
            for token in ("~", "+", "^", "%", "{", "}"):
                path_keys = path_keys.replace(token, "\\" + token)
            keyboard.send_keys(path_keys, with_spaces=True, vk_packet=True)
            keyboard.send_keys("{ENTER}")
            dialog.wait_not("visible", timeout=15)
            time.sleep(0.7)
            window.wait("visible", timeout=10)
            assert proc.poll() is None, "EXE exited after opening the snapshot"
            window.capture_as_image().save(out / "02-loaded.png")
            assert (out / "02-loaded.png").stat().st_size > 1000
            receipt["steps"].append("native_snapshot_opened_and_loaded_screenshot_saved")

        def verify_expected(label, expected):
            window.set_focus()
            keyboard.send_keys("^r")
            time.sleep(0.7)
            warning = Desktop(backend="win32").window(title_re=".*Verify now.*")
            if expected != "UNCHANGED":
                warning.wait("visible", timeout=12)
                warning.capture_as_image().save(out / f"{label}-warning.png")
                warning.set_focus()
                keyboard.send_keys("{ENTER}")
                warning.wait_not("visible", timeout=10)
            else:
                assert not warning.exists(timeout=1), "Unexpected warning for unchanged fixture"
            window.wait("visible", timeout=10)
            assert proc.poll() is None, f"EXE exited during {label}"
            screenshot = out / f"{label}.png"
            window.capture_as_image().save(screenshot)
            assert screenshot.stat().st_size > 1000, f"{label}: screenshot missing or empty"
            receipt.setdefault("visual_observations", []).append({
                "label": label, "expected_status": expected,
                "screenshot": screenshot.name,
                "note": "Native GUI screenshot captured; Tk child text is not exposed through UIA",
            })
            receipt["steps"].append(f"{label}:expected_{expected}_visual_evidence_saved")

        open_baseline()
        receipt["steps"].append("native_snapshot_opened")
        verify_expected("02-unchanged", "UNCHANGED")
        target.write_bytes(b"integrity-changed\\n")
        verify_expected("03-modified", "MODIFIED")
        target.unlink()
        verify_expected("04-missing", "MISSING")
        assert not target.exists(), "Fixture deletion did not occur"
        receipt["steps"].append("fixture_only_no_user_files_accessed")
    window.close()
    proc.wait(timeout=15)
    assert proc.returncode == 0, f"Native EXE exit code {proc.returncode}"
    receipt["steps"].append("native_normal_exit")
    receipt["visual_review_required"] = True
    receipt["result"] = "PASS"
except BaseException as exc:
    receipt["error"] = str(exc)
    (out / "failure-traceback.txt").write_text(traceback.format_exc(), encoding="utf-8")
    if proc is not None and proc.poll() is None:
        try:
            window.capture_as_image().save(out / "failure-window.png")
        except Exception:
            pass
    raise
finally:
    if proc is not None and proc.poll() is None:
        proc.kill()
        proc.wait(timeout=10)
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps(receipt, ensure_ascii=False))
