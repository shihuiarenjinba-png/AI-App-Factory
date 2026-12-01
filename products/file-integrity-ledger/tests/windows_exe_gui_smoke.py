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

from pywinauto import Desktop, keyboard, mouse

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.file_integrity_csv_contract import assert_utf8_bom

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

def _send_path_to_native_dialog(dialog, destination):
    """Type a literal Windows path without pywinauto key-sequence expansion."""
    dialog.set_focus()
    keyboard.send_keys("%n")
    keyboard.send_keys("^a")
    path_keys = str(destination)
    for token in ("~", "+", "^", "%", "{", "}"):
        path_keys = path_keys.replace(token, "\\" + token)
    keyboard.send_keys(path_keys, with_spaces=True, vk_packet=True)
    keyboard.send_keys("{ENTER}")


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
    # Use the hosted runner's short temp root to avoid profile short names such as
    # RUNNER~1, which pywinauto interprets as a keyboard metacharacter.
    temp_root = os.environ.get("RUNNER_TEMP") or str(exe.parent)
    with tempfile.TemporaryDirectory(
        prefix="integrity-native-e2e-", dir=temp_root
    ) as folder:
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
            window.set_focus()
            # Tk/ttk child widgets are not exposed as UIA Button controls on
            # hosted Windows runners. Use the application's bound accelerator,
            # after explicitly focusing the Tk client area (not the title bar).
            # The native picker below is the observable proof that it worked.
            window.click_input(coords=(40, 65))
            window.type_keys("^o", set_foreground=True)
            receipt["steps"].append("native_open_accelerator_sent")
            # Wait for the actual native picker and interact with its edit control.
            # Sending Alt+N and Enter without verifying focus previously left the
            # picker open, causing a false failure at the UNCHANGED assertion.
            picker = None
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                desktop = Desktop(backend="uia")
                candidates = list(desktop.windows()) + list(window.descendants())
                dialogs = [w for w in candidates
                           if w.is_visible() and w.element_info.class_name == "#32770"]
                if dialogs:
                    picker = dialogs[-1]
                    break
                time.sleep(0.25)
            if picker is None:
                visible = [(w.window_text(), w.element_info.class_name)
                           for w in Desktop(backend="uia").windows() if w.is_visible()]
                raise AssertionError(f"Native picker not found; windows: {visible!r}")
            # Some hosted Windows pickers expose no UIA Edit control.
            # Try UIA, Win32, then the keyboard filename shortcut.
            edits = picker.descendants(control_type="Edit")
            if edits:
                filename = next((e for e in edits if e.element_info.automation_id == "1148"), edits[-1])
                filename.set_edit_text(str(baseline_path))
                open_buttons = [b for b in picker.descendants(control_type="Button")
                                if b.element_info.automation_id == "1" and b.is_visible()]
                if len(open_buttons) == 1:
                    open_buttons[0].click_input()
                else:
                    filename.set_focus()
                    keyboard.send_keys("{ENTER}")
            else:
                from pywinauto import Application
                win32_edits = []
                try:
                    native = Application(backend="win32").connect(handle=picker.handle).window(handle=picker.handle)
                    win32_edits = native.descendants(class_name="Edit")
                except Exception:
                    pass
                if win32_edits:
                    win32_edits[-1].set_edit_text(str(baseline_path))
                    keyboard.send_keys("{ENTER}")
                else:
                    _send_path_to_native_dialog(picker, baseline_path)
            # Re-enumerate live dialogs instead of trusting a cached UIAWrapper.
            # A destroyed picker can retain stale element visibility in UIA.
            picker_handle = picker.handle
            close_deadline = time.monotonic() + 15
            while time.monotonic() < close_deadline:
                live = [w for w in Desktop(backend="uia").windows()
                        if w.handle == picker_handle
                        and w.element_info.class_name == "#32770"
                        and w.is_visible()]
                if not live:
                    break
                time.sleep(0.25)
            else:
                visible = [(w.window_text(), w.element_info.class_name)
                           for w in Desktop(backend="uia").windows() if w.is_visible()]
                raise AssertionError(f"Snapshot picker remained open; windows={visible!r}")
            window.wait("visible", timeout=15)
            # Tkinter/ttk rows are not reliably exposed by UIA on hosted runners.
            # Capture a post-open image and control inventory before failing closed;
            # picker closure alone is NOT evidence that the snapshot was loaded.
            window.capture_as_image().save(out / "02-after-open.png")
            texts = [x.window_text() for x in window.descendants() if x.window_text()]
            (out / "after-open-controls.json").write_text(
                json.dumps({"visible_texts": texts, "target": str(target),
                            "window_title": window.window_text()}, indent=2), encoding="utf-8")
            # UIA cannot read ttk.Treeview on hosted runners. Do not treat
            # absent UIA text as a failed load; subsequent GUI-driven CSV
            # exports must prove the actual loaded path and status instead.
            receipt["steps"].append("post_open_screenshot_captured_csv_proof_pending")

        def verify_expected(label, expected):
            window.set_focus()
            keyboard.send_keys("^r")
            time.sleep(1)
            if expected != "UNCHANGED":
                # The warning is advisory and may be exposed under a native
                # dialog title, or not shown when the app already refreshed.
                # Do not make the title a proxy for verification success:
                # the GUI-exported CSV status is asserted below.
                warning_deadline = time.monotonic() + 3
                while time.monotonic() < warning_deadline:
                    dialogs = [w for w in Desktop(backend="uia").windows()
                               if w.is_visible() and w.handle != window.handle
                               and (w.element_info.class_name == "#32770"
                                    or "Verify now" in w.window_text())]
                    if dialogs:
                        dialog = dialogs[-1]
                        buttons = [b for b in dialog.descendants(control_type="Button")
                                   if b.is_visible() and
                                   (b.window_text().strip().lower() in ("ok", "&ok", "はい")
                                    or b.element_info.automation_id == "2")]
                        if buttons:
                            buttons[0].click_input()
                        else:
                            dialog.set_focus()
                            keyboard.send_keys("{ENTER}")
                        receipt["steps"].append(f"{label}:advisory_dialog_dismissed")
                        break
                    time.sleep(0.2)
            window.capture_as_image().save(out / f"{label}.png")

            # The app's explicit Ctrl+E binding is stable across Tk themes,
            # accessibility providers, and Windows runner focus traversal.
            # A Tk messagebox may disable its parent without exposing the
            # expected title or #32770 UIA class. Fail closed on unknown modals.
            if not window.is_enabled():
                modals = [w for w in Desktop(backend="uia").windows()
                          if w.is_visible() and w.handle != window.handle
                          and w.process_id() == proc.pid]
                (out / f"{label}-blocking-modal.json").write_text(
                    json.dumps({"windows": [(w.window_text(), w.element_info.class_name)
                                            for w in modals]}, indent=2), encoding="utf-8")
                if not modals:
                    # UIA sometimes omits native Tk messageboxes on hosted
                    # runners. Enumerate actual Win32 top-level windows owned
                    # by this EXE, rather than assuming UIA sees every modal.
                    import win32gui
                    import win32process
                    native_handles = []
                    def collect_modal(hwnd, _):
                        if not win32gui.IsWindowVisible(hwnd) or hwnd == window.handle:
                            return
                        _, pid = win32process.GetWindowThreadProcessId(hwnd)
                        if pid == proc.pid:
                            native_handles.append(hwnd)
                    win32gui.EnumWindows(collect_modal, None)
                    (out / f"{label}-win32-modal.json").write_text(
                        json.dumps({"handles": [
                            {"handle": h, "title": win32gui.GetWindowText(h),
                             "class": win32gui.GetClassName(h)}
                            for h in native_handles]}, indent=2), encoding="utf-8")
                    # A Tk showwarning(parent=root) is an owned popup.
                    # On hosted Windows runners EnumWindows can omit its
                    # transient dialog; GW_ENABLEDPOPUP resolves the actual
                    # enabled owned popup without relying on its title/PID.
                    import win32con
                    popup = win32gui.GetWindow(window.handle, win32con.GW_ENABLEDPOPUP)
                    popup_ok = (popup and popup != window.handle
                                and win32gui.IsWindow(popup)
                                and win32gui.IsWindowVisible(popup)
                                and win32gui.IsWindowEnabled(popup))
                    (out / f"{label}-enabled-popup.json").write_text(
                        json.dumps({"popup": popup, "valid": bool(popup_ok),
                                    "title": win32gui.GetWindowText(popup) if popup_ok else "",
                                    "class": win32gui.GetClassName(popup) if popup_ok else "",
                                    "enum_handles": native_handles}, indent=2), encoding="utf-8")
                    # Prefer a unique enumerated modal; otherwise accept only
                    # the enabled popup owned by this exact app window.
                    if len(native_handles) == 1:
                        modal_handle = native_handles[0]
                    else:
                        assert popup_ok, f"{label}: no verified enabled owned popup"
                        modal_handle = popup
                    modal = Desktop(backend="win32").window(handle=modal_handle)
                    modal.set_focus()
                    keyboard.send_keys("{ENTER}")
                    deadline_enabled = time.monotonic() + 8
                    while time.monotonic() < deadline_enabled and not window.is_enabled():
                        time.sleep(0.2)
                    assert window.is_enabled(), f"{label}: native modal did not close"
                    receipt["steps"].append(f"{label}:win32_modal_acknowledged")
                else:
                    modal = modals[-1]
                    modal.capture_as_image().save(out / f"{label}-blocking-modal.png")
                    ok = [b for b in modal.descendants(control_type="Button")
                          if b.is_visible() and b.is_enabled()
                          and (b.window_text().strip().lower().replace("&", "") in ("ok", "はい")
                               or b.element_info.automation_id in ("1", "2"))]
                    assert len(ok) == 1, f"{label}: modal has no unambiguous OK button"
                    ok[0].click_input()
                    deadline_enabled = time.monotonic() + 8
                    while time.monotonic() < deadline_enabled and not window.is_enabled():
                        time.sleep(0.2)
                    assert window.is_enabled(), f"{label}: app remains disabled after modal OK"
                    receipt["steps"].append(f"{label}:blocking_modal_acknowledged")
            window.set_focus()
            window.click_input(coords=(40, 65))
            keyboard.send_keys("^e")
            receipt["steps"].append(f"{label}:native_export_accelerator_sent")
            export_picker = None
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                dialogs = [w for w in Desktop(backend="uia").windows() + window.descendants()
                           if w.is_visible() and (w.element_info.class_name == "#32770"
                           or w.window_text().strip() in ("Export CSV", "CSV出力"))]
                if dialogs:
                    export_picker = dialogs[-1]
                    break
                time.sleep(0.25)
            if export_picker is None:
                # Capture the actual desktop state before a bounded second
                # accelerator attempt. This distinguishes focus loss from a
                # missing picker without manufacturing CSV output.
                visible = [(w.window_text(), w.element_info.class_name)
                           for w in Desktop(backend="uia").windows() if w.is_visible()]
                (out / f"{label}-export-not-open.json").write_text(
                    json.dumps({"visible_windows": visible, "process_alive": proc.poll() is None,
                                "target": str(target)}, indent=2), encoding="utf-8")
                window.capture_as_image().save(out / f"{label}-export-not-open.png")
                window.set_focus()
                keyboard.send_keys("^e")
                retry_deadline = time.monotonic() + 8
                while time.monotonic() < retry_deadline:
                    dialogs = [w for w in Desktop(backend="uia").windows() + window.descendants()
                               if w.is_visible() and (w.element_info.class_name == "#32770"
                               or w.window_text().strip() in ("Export CSV", "CSV出力"))]
                    if dialogs:
                        export_picker = dialogs[-1]
                        break
                    time.sleep(0.25)
            assert export_picker is not None, f"{label}: GUI CSV export picker not opened; diagnostic captured"
            csv_path = work / f"{label}.csv"
            edits = export_picker.descendants(control_type="Edit")
            if edits:
                filename = next((e for e in edits if e.element_info.automation_id in ("1001", "1148")), edits[-1])
                filename.set_edit_text(str(csv_path))
                buttons = [b for b in export_picker.descendants(control_type="Button")
                           if b.element_info.automation_id == "1" and b.is_visible()]
                if len(buttons) == 1:
                    buttons[0].click_input()
                else:
                    filename.set_focus()
                    keyboard.send_keys("{ENTER}")
            else:
                # Some native Save As dialogs expose no UIA Edit descendants.
                # Try the Win32 filename field before a focused keyboard fallback.
                from pywinauto import Application
                win32_edits = []
                try:
                    native = Application(backend="win32").connect(handle=export_picker.handle).window(handle=export_picker.handle)
                    win32_edits = native.descendants(class_name="Edit")
                except Exception:
                    pass
                if win32_edits:
                    win32_edits[-1].set_edit_text(str(csv_path))
                    win32_edits[-1].set_focus()
                    keyboard.send_keys("{ENTER}")
                else:
                    _send_path_to_native_dialog(export_picker, csv_path)
            # A native Save As dialog may accept Enter as filename completion
            # rather than Save. Explicitly activate Save when still open.
            picker_handle = export_picker.handle
            if not csv_path.exists():
                live = [w for w in Desktop(backend="uia").windows()
                        if w.handle == picker_handle and w.is_visible()]
                if live:
                    save_buttons = [b for b in live[0].descendants(control_type="Button")
                                    if b.is_visible() and
                                    (b.element_info.automation_id == "1" or
                                     b.window_text().strip().lower() in ("save", "&save"))]
                    if len(save_buttons) == 1:
                        save_buttons[0].click_input()
                    else:
                        live[0].set_focus()
                        keyboard.send_keys("%s")
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline and not csv_path.exists():
                time.sleep(0.25)
            if not csv_path.exists():
                # Preserve concrete evidence before failing closed; never
                # substitute an independently generated CSV for GUI output.
                visible = [(w.window_text(), w.element_info.class_name)
                           for w in Desktop(backend="uia").windows() if w.is_visible()]
                (out / f"{label}-save-diagnostic.json").write_text(
                    json.dumps({"requested_path": str(csv_path),
                                "work_files": [p.name for p in work.iterdir()],
                                "visible_windows": visible}, indent=2), encoding="utf-8")
                try:
                    Desktop(backend="uia").window(handle=picker_handle).capture_as_image().save(
                        out / f"{label}-save-picker.png")
                except Exception:
                    pass
            assert csv_path.exists(), f"{label}: GUI did not write CSV"
            raw_csv = csv_path.read_bytes()
            assert_utf8_bom(raw_csv)
            with csv_path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            assert len(rows) == 1, f"{label}: expected exactly one CSV row, got {rows!r}"
            assert rows[0]["path"] == str(target), f"{label}: wrong fixture path"
            assert rows[0]["status"] == expected, (
                f"{label}: expected {expected}, got {rows[0]['status']}")
            receipt["steps"].append(f"{label}:{expected}:gui_csv_verified")
            receipt.setdefault("csv_evidence", {})[label] = rows[0]
            receipt.setdefault("csv_bom_verified", {})[label] = {
                "present": True,
                "bytes": len(raw_csv),
                "sha256": hashlib.sha256(raw_csv).hexdigest(),
            }
            (out / f"{label}.csv").write_bytes(raw_csv)

        def export_missing_with_native_button():
            """Exercise the visible Export CSV button after the MISSING result."""
            window.set_focus()
            rect = window.rectangle()
            click_point = (rect.left + 566, rect.top + 123)
            mouse.click(button="left", coords=click_point)
            receipt["steps"].append("missing_state_native_export_button_click_sent")

            save_dialog = Desktop(backend="win32").window(title_re=".*Export CSV.*")
            save_dialog.wait("visible", timeout=15)
            save_dialog.capture_as_image().save(out / "05-missing-button-save-dialog.png")
            dialog_handle = save_dialog.handle
            csv_path = work / "missing-button.csv"
            _send_path_to_native_dialog(save_dialog, csv_path)

            deadline = time.monotonic() + 12
            while time.monotonic() < deadline and not csv_path.exists():
                time.sleep(0.25)
            if not csv_path.exists():
                # Some common-dialog builds treat Enter as filename completion.
                # Activate Save only while the exact dialog is still visible.
                try:
                    live = Desktop(backend="win32").window(handle=dialog_handle)
                    if live.is_visible():
                        live.set_focus()
                        keyboard.send_keys("%s")
                except Exception:
                    pass
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and not csv_path.exists():
                    time.sleep(0.25)

            assert csv_path.is_file(), "Native Export CSV button did not write the selected file"
            raw_csv = csv_path.read_bytes()
            assert_utf8_bom(raw_csv)
            with csv_path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            assert len(rows) == 1, f"Button export expected one MISSING row, got {rows!r}"
            assert rows[0]["path"] == str(target), "Button export path does not match the disposable fixture"
            assert rows[0]["bytes"] == str(baseline["entries"][0]["size"]), "Button export byte count mismatch"
            assert rows[0]["sha256"] == baseline["entries"][0]["sha256"], "Button export digest mismatch"
            assert rows[0]["status"] == "MISSING", f"Button export status mismatch: {rows[0]['status']}"

            window.wait("visible", timeout=10)
            window.capture_as_image().save(out / "06-missing-button-exported.png")
            assert (out / "06-missing-button-exported.png").stat().st_size > 1000
            receipt["native_button_csv_export"] = {
                "filename": csv_path.name,
                "sha256": hashlib.sha256(raw_csv).hexdigest(),
                "bytes": len(raw_csv),
                "header": list(rows[0].keys()),
                "data_rows": len(rows),
                "fixture_status": rows[0]["status"],
                "utf8_bom": True,
                "button_click_screen_xy": list(click_point),
                "save_dialog_screenshot": "05-missing-button-save-dialog.png",
                "result_screenshot": "06-missing-button-exported.png",
            }
            receipt.setdefault("csv_evidence", {})["04-missing-button"] = rows[0]
            receipt.setdefault("csv_bom_verified", {})["04-missing-button"] = {
                "present": True,
                "bytes": len(raw_csv),
                "sha256": hashlib.sha256(raw_csv).hexdigest(),
            }
            (out / "04-missing-button.csv").write_bytes(raw_csv)
            receipt["steps"].append("missing_state_native_export_button_csv_verified")
            assert not target.exists(), "Button export changed the disposable missing fixture"

        open_baseline()
        receipt["steps"].append("native_snapshot_opened")
        verify_expected("02-unchanged", "UNCHANGED")
        target.write_bytes(b"integrity-changed\\n")
        verify_expected("03-modified", "MODIFIED")
        target.unlink()
        verify_expected("04-missing", "MISSING")
        assert not target.exists(), "Fixture deletion did not occur"
        export_missing_with_native_button()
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
