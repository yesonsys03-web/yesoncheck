#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Real-app drag probe (diagnostic branch only): the REAL YesonCheck player drags its screenshot on a Windows desktop.

Phase 1 (ci/drop_probe.py) measured what a browser page receives from a bare PyQt5 window. This probe runs the product code:
the real VideoPlayer in this process under Qt platform "windows", a synthetic clip, the real screenshot frame, a real
SendInput press on the frame's drag button, the product's capture, and the product's drag call (player._screenshot_exec_drag
- wrapped by a recorder that calls the original). What is measured per attempt:

  3a  what the browser page's drop event got (types, items, files: name, size, readable)
  3b  the app side: the drag call's return value / exception, the app's log lines
  3c  liveness of the GUI thread during the drag: two 20 ms Qt timers (coarse, precise) counted between entry and return,
      a still-mouse window, a queued call (ping), and - with the clip playing - frames advanced during the drag
  3d  mouse state after the drag: Qt's button state, the OS button, the drag button's isDown, the frame shown again; then
      real input - one click on another tool button (did it register?), one Esc (did the frame close?)
  3e  self-drop: the same drag released over the app's own video area / sidebar - nothing may open; what the app's drag
      handlers saw (formats, is_own_drag) is recorded by an event filter that never consumes
  3f  control: the same with the old Qt drag (QDrag.exec_) forced
  3g  what is drawn while dragging: desktop shots (layered windows included, with and without the cursor drawn in) mid-way and
      over the target, the cursor bitmap's size, and what moves with the cursor between two shots; on every attempt a small
      shot of the spot above the pointer where the shell puts its default drag image (is the white tile empty?)
  2c  on every attempt, over the drop target just before the button goes up: is the app's drag picture drawn at the pointer
      (grey-value correlation between the QDrag's pixmap and the desktop at the picture's place), and is the shell's drop
      description ("+ Copy") next to it; for the whole child: every stdout / stderr line (Qt's messages through the app's
      own handler) is kept and scanned for tracebacks and Qt warnings

Variants (one child process each - a crash or a stuck drag in one does not take the others with it):
  shell      the product as it is (windows_shell_drag.drag_file: SHDoDragDrop with the shell's default drop source)
  qt         control: QDrag.exec_(Qt.CopyAction)
  shell_r1a  product drag, then a release sent to Qt: QApplication.sendEvent(window handle, QMouseEvent(release))
  shell_r1c  product drag, then a release posted to the window: PostMessageW(hwnd, WM_LBUTTONUP)
  shell_r1d  product drag, then a release through Qt's window-system interface (what Qt's own Windows drag does):
             QTest.mouseRelease(window handle, Qt.LeftButton)
             (r1a / r1d rows 'edge': applied when the drag call returns, before the app shows the frame again;
              rows 'edge_late': applied by a 0 ms timer, after the app has shown the frame again)
  shell_r2   SHDoDragDrop with a ctypes IDropSource whose QueryContinueDrag runs QApplication.processEvents()
  shell_r3   default drop source + a drag image put on the shell data object (IDragSourceHelper::InitializeFromBitmap)
  shell_r23  the ctypes IDropSource and the drag image together
  shell_r3t  as shell_r3, plus IDragSourceHelper2::SetFlags(DSH_ALLOWDROPDESCRIPTIONTEXT) before the bitmap (does the
             shell's "+ Copy" label come back next to a custom image?)
  shell_fix  the candidate fix in one piece: default drop source + drag image with the text flag + the r1a release
             when the drag call returns
  shell_fixb / shell_fixfg   probe 2b ("fix" / "fix+fg"): who is in front after a drop on a browser? Both drag like shell_fix.
             In shell_fixfg the open frame's app_state (the one thing ScreenshotFrame.show_again asks before it activates the
             frame) answers by the OS foreground window - Active only when that window belongs to this process - instead of
             QGuiApplication.applicationState; shell_fixb keeps the product's answer (and records it). After the drag returns:
             foreground / Qt state / focus / frame visibility at +100, +500 and +1500 ms, a real Enter (did the frame copy, or
             did the page get the key?), a real click on the pencil button (how many until it is on?), a real Esc. Row
             '<browser>_cover': the same, and the browser window is slid over a part of the frame for one shot (is the frame
             drawn above the browser or beneath it?).
  product    probe 2c: the product as it is after 342f8cf - screenshot_drag.run_drag itself puts the QDrag's pixmap on the
             shell data object (windows_shell_drag.set_drag_image: drag image + text flag) and, when the shell drag returns,
             sends the left release to the drag source's window. Nothing from the probe is applied. It is the plumbing of
             'shell' (the product's own player._screenshot_exec_drag, wrapped by a recorder that only records) - 'product'
             is that same code path with a shorter row list, not a second implementation.
The remedies live only here (probe code); the product files are not changed.
Since the merge of 342f8cf the product's run_drag does the drag image and the release itself. Every remedy variant
(shell_r*, shell_fix*) therefore runs a copy of run_drag's Windows branch as it was BEFORE that change
(run_drag_before_290fdbd, kept here) with the probe's shell drag: those variants keep the meaning they had when they were
measured (old flow + the probe's remedy). 'shell' and 'product' are the new product code.

  python ci/app_drag_probe.py --out DIR                 parent: makes the clip, runs every variant as a child, prints the table
  python ci/app_drag_probe.py --out DIR --variants product,shell_fix --rows edge:3,chrome:3,self_video:3
                                                        only these variants; --rows: the same row list for each of them
  python ci/app_drag_probe.py --render DIR              only re-render the table from DIR/results_*.jsonl (any OS)
"""
import argparse
import ctypes
import faulthandler
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from ctypes import wintypes

import app_probe_common as apc
from app_probe_common import dp, say

FULL_ROWS = (("edge", 3), ("playing", 3), ("chrome", 3), ("self_video", 3), ("self_sidebar", 3))
PAGE_ROWS = (("edge", 3), ("chrome", 3))
FG_ROWS = (("edge", 3), ("edge_cover", 1), ("chrome", 3), ("chrome_cover", 1), ("self_video", 3))      # probe 2b
PRODUCT_ROWS = (("edge", 3), ("chrome", 3), ("self_video", 3))                                         # probe 2c
PLAN = {
    "shell": FULL_ROWS,
    "qt": FULL_ROWS,
    "shell_r2": FULL_ROWS,
    "shell_r3": PAGE_ROWS,
    "shell_r23": PAGE_ROWS,
    "shell_r1a": (("edge", 3), ("edge_late", 3)),
    "shell_r1c": (("edge", 3),),
    "shell_r1d": (("edge", 3), ("edge_late", 3)),
    "shell_r3t": (("edge", 3), ("chrome", 3), ("self_video", 3)),
    "shell_fix": FULL_ROWS,
    "shell_fixb": FG_ROWS,
    "shell_fixfg": FG_ROWS,
    "product": PRODUCT_ROWS,
}
PRODUCT_VARIANTS = ("shell", "product")     # the product's own drag call, nothing from the probe (one plumbing, two row lists)
BASELINE_VARIANTS = ("shell", "qt", "product")      # a harness failure in one of these fails the run
ROW_BROWSER = {"edge": "edge", "edge_late": "edge", "edge_cover": "edge", "playing": "edge", "chrome": "chrome",
               "chrome_cover": "chrome", "self_video": None, "self_sidebar": None}
R1_ROUTES = {"shell_r1a": "QApplication.sendEvent(window handle, QMouseEvent(MouseButtonRelease))",
             "shell_r1c": "PostMessageW(hwnd, WM_LBUTTONUP, 0, client position)",
             "shell_r1d": "QTest.mouseRelease(window handle, Qt.LeftButton, Qt.NoModifier, position)",
             "shell_fix": "QApplication.sendEvent(window handle, QMouseEvent(MouseButtonRelease))",
             "shell_fixb": "QApplication.sendEvent(window handle, QMouseEvent(MouseButtonRelease))",
             "shell_fixfg": "QApplication.sendEvent(window handle, QMouseEvent(MouseButtonRelease))"}
SEND_EVENT_VARIANTS = ("shell_r1a", "shell_fix", "shell_fixb", "shell_fixfg")
SOURCE_VARIANTS = ("shell_r2", "shell_r23")                 # SHDoDragDrop gets the ctypes IDropSource
IMAGE_VARIANTS = {"shell_r3": False, "shell_r23": False, "shell_r3t": True, "shell_fix": True,   # drag image; value: text flag
                  "shell_fixb": True, "shell_fixfg": True}
FG_VARIANTS = {"shell_fixb": False, "shell_fixfg": True}    # probe 2b; value: frame.app_state answers by the OS foreground window
FG_LABELS = {"shell_fixb": "fix", "shell_fixfg": "fix+fg"}
COVER_ROWS = ("edge_cover", "chrome_cover")
SAMPLE_MS = (100, 500, 1500)    # 2b: after the drag call returned
FG_TOOL = "pencil"              # 2b: the tool button that gets the real click
FG_CLICKS = 3                   # 2b: at most this many clicks on it
FG_ATTEMPT_S = 45               # 2b: child time allowance per attempt (the sequence after the drag is longer)
COPY_WORD = "복사함"            # in the app's log line of a finished copy: "[스크린샷] 복사함: ..."
ROW_TARGET = {"self_video": "video", "self_sidebar": "sidebar"}
# 2c - calibrated on the phase-2 shots (run 50218603047): with the probe's drag image over a browser page the correlation
# was 0.95..0.97 (a stand-in for the pixmap: the app's own video area scaled down), with the white default tile -0.02..0.02;
# over the app's own video (self-drop) 0.64..0.70 with the image and 0.37 without (the video itself looks like the pixmap) -
# so the yes/no is meant for browser rows. The "+ Copy" box: light share 0.79 and 95 blue pixels with it, 0.00 and 0 without.
PICTURE_SEEN = 0.85             # correlation at or above this: the app's picture is drawn at the pointer
LABEL_BOX = (12, 14, 62, 32)    # the shell's drop description, from the pointer: left, top, right, bottom
LABEL_LIGHT_SHARE = 0.5         # share of light neutral pixels in that box ...
LABEL_BLUE_PIXELS = 20          # ... and blue (text) pixels in it: both at or above -> the description is there

ENTER_DRAG_TIMEOUT_S = 6.0      # press on the drag button -> the product reaches its drag call (capture delay + grab + JPG)
RETURN_TIMEOUT_S = 10.0         # button-up -> the drag call returns
STARTUP_S = 150                 # child time limit: import + player + background work
ATTEMPT_S = 30                  # ... plus this per attempt
BROWSER_S = 75                  # ... plus this per browser row
TICK_MS = 20

S_OK = 0
E_NOINTERFACE = -2147467262             # 0x80004002 as a signed 32-bit value
DRAGDROP_S_DROP = 0x00040100
DRAGDROP_S_CANCEL = 0x00040101
DRAGDROP_S_USEDEFAULTCURSORS = 0x00040102
MK_LBUTTON = 0x0001
WM_LBUTTONUP = 0x0202
VK_RETURN = 0x0D
QT_KEY_ENTERS = (0x01000004, 0x01000005)    # Qt.Key_Return, Qt.Key_Enter
SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x0001, 0x0004, 0x0010
GW_HWNDNEXT = 2
CLSCTX_INPROC_SERVER = 1
IID_IUNKNOWN = "00000000-0000-0000-C000-000000000046"
IID_IDROPSOURCE = "00000121-0000-0000-C000-000000000046"
CLSID_DRAGDROPHELPER = "4657278A-411B-11D2-839A-00C04FD918D0"
IID_IDRAGSOURCEHELPER = "DE5BF786-477A-11D2-839D-00C04FD918D0"
IID_IDRAGSOURCEHELPER2 = "83E07D0D-0C5F-4163-BF1A-60B274051E40"
INITIALIZE_FROM_BITMAP_SLOT = 3         # IDragSourceHelper: QueryInterface 0, AddRef 1, Release 2, InitializeFromBitmap 3
SET_FLAGS_SLOT = 5                      # IDragSourceHelper2: ... InitializeFromWindow 4, SetFlags 5
DSH_ALLOWDROPDESCRIPTIONTEXT = 0x1
# the shell's default drag image (no image given): a 102x102 tile whose top-left corner is 51 px left of / 92 px above the
# pointer (measured in the first run: "moving the pointer 90px changed ... implies [102, 102] at [-51, -92]")
DEFAULT_TILE_INNER = (-43, -84, 43, -6)     # a box inside that tile, relative to the pointer: left, top, right, bottom
APP_STATES = {0: "Suspended", 1: "Hidden", 2: "Inactive", 4: "Active"}
DROP_ACTIONS = {0: "IgnoreAction", 1: "CopyAction", 2: "MoveAction", 4: "LinkAction"}
LOG_PREFIX = "[스크린샷]"               # the app's log prefix for everything about screenshots


class StuckDrag(Exception):
    """The drag call never returned - the GUI thread is blocked, nothing more can be measured in this process."""


# ----------------------------------------------------------------------------------------------- remedies (probe-only code)

class DropSource:
    """R2: a COM IDropSource written with ctypes, to hand to SHDoDragDrop instead of NULL (the shell's default drop source).

    QueryContinueDrag applies the standard rule - Esc: DRAGDROP_S_CANCEL; the button no longer down: DRAGDROP_S_DROP;
    otherwise S_OK - and, like Qt's own Windows drop source, lets the application's events run while the drag goes on
    (process_events()). 'No longer down' is read from grfKeyState and, as Qt does, from the asynchronous key state
    (button_down()), because grfKeyState can lag until the mouse moves.
    GiveFeedback returns DRAGDROP_S_USEDEFAULTCURSORS.
    Keep the Python object alive until SHDoDragDrop has returned; .pointer is the interface pointer value."""

    def __init__(self, process_events, button_down):
        hresult = ctypes.c_long
        self._process_events = process_events
        self._button_down = button_down
        self.calls = {"QueryInterface": 0, "AddRef": 0, "Release": 0, "QueryContinueDrag": 0, "GiveFeedback": 0,
                      "processEvents": 0}
        self.refused_iids = []          # interfaces the shell asked for that this object does not have
        self.errors = []                # tracebacks of exceptions inside the callbacks (none expected)
        self.ended_by = None
        self.query_times = []           # time.monotonic() of every QueryContinueDrag
        self._refs = 1
        self._known = {uuid.UUID(IID_IUNKNOWN).bytes_le, uuid.UUID(IID_IDROPSOURCE).bytes_le}
        query_interface_t = ctypes.WINFUNCTYPE(hresult, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
        count_t = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)
        query_continue_t = ctypes.WINFUNCTYPE(hresult, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD)
        give_feedback_t = ctypes.WINFUNCTYPE(hresult, ctypes.c_void_p, wintypes.DWORD)

        class Vtable(ctypes.Structure):
            _fields_ = [("QueryInterface", query_interface_t), ("AddRef", count_t), ("Release", count_t),
                        ("QueryContinueDrag", query_continue_t), ("GiveFeedback", give_feedback_t)]

        class Instance(ctypes.Structure):
            _fields_ = [("vtable", ctypes.POINTER(Vtable))]

        self._callbacks = (query_interface_t(self._query_interface), count_t(self._add_ref), count_t(self._release),
                           query_continue_t(self._query_continue_drag), give_feedback_t(self._give_feedback))
        self._vtable = Vtable(*self._callbacks)
        self._instance = Instance(ctypes.pointer(self._vtable))
        self.pointer = ctypes.addressof(self._instance)

    def _query_interface(self, this, riid, ppv):
        try:
            self.calls["QueryInterface"] += 1
            asked = ctypes.string_at(riid, 16)
            if asked in self._known:
                ppv[0] = this
                self._refs += 1
                return S_OK
            self.refused_iids.append(str(uuid.UUID(bytes_le=asked)))
            ppv[0] = None
            return E_NOINTERFACE
        except BaseException:           # an exception may not leave a ctypes callback
            self.errors.append(traceback.format_exc())
            return E_NOINTERFACE

    def _add_ref(self, this):
        self.calls["AddRef"] += 1
        self._refs += 1
        return self._refs

    def _release(self, this):
        self.calls["Release"] += 1
        self._refs -= 1
        return max(self._refs, 0)

    def _query_continue_drag(self, this, escape_pressed, key_state):
        self.calls["QueryContinueDrag"] += 1
        self.query_times.append(time.monotonic())
        try:
            if escape_pressed:
                self.ended_by = "Esc (fEscapePressed)"
                return DRAGDROP_S_CANCEL
            if not key_state & MK_LBUTTON:
                self.ended_by = "grfKeyState without MK_LBUTTON"
                return DRAGDROP_S_DROP
            if not self._button_down():
                self.ended_by = "asynchronous key state: button up (grfKeyState still had MK_LBUTTON)"
                return DRAGDROP_S_DROP
            self._process_events()
            self.calls["processEvents"] += 1
            return S_OK
        except BaseException:           # recorded; the drag goes on by the standard rule alone
            self.errors.append(traceback.format_exc())
            if escape_pressed:
                return DRAGDROP_S_CANCEL
            return S_OK if key_state & MK_LBUTTON else DRAGDROP_S_DROP

    def _give_feedback(self, this, effect):
        self.calls["GiveFeedback"] += 1
        return DRAGDROP_S_USEDEFAULTCURSORS

    def report(self):
        gaps = [round((b - a) * 1000) for a, b in zip(self.query_times, self.query_times[1:])]
        return {"calls": dict(self.calls), "ended_by": self.ended_by, "refused_iids": sorted(set(self.refused_iids)),
                "errors": list(self.errors), "max_query_gap_ms": max(gaps) if gaps else None, "refs_left": self._refs}


class SHDRAGIMAGE(ctypes.Structure):
    """shobjidl_core.h SHDRAGIMAGE."""
    _fields_ = [("sizeDragImage", wintypes.SIZE), ("ptOffset", wintypes.POINT), ("hbmpDragImage", ctypes.c_void_p),
                ("crColorKey", wintypes.DWORD)]


def bitmap_from_image(win, image):
    """A QImage as a 32-bit top-down DIB section -> HBITMAP (the caller owns it)."""
    from PyQt5.QtGui import QImage

    image = image.convertToFormat(QImage.Format_ARGB32)         # bytes in memory: B, G, R, A - what a 32-bit DIB holds
    width, height = image.width(), image.height()
    if width <= 0 or height <= 0 or image.bytesPerLine() != width * 4:
        raise ValueError(f"unexpected image for a drag bitmap: {width}x{height}, {image.bytesPerLine()} bytes per line")
    header = dp.BITMAPINFO()
    header.bmiHeader = dp.BITMAPINFOHEADER(ctypes.sizeof(dp.BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    bitmap = win.gdi32.CreateDIBSection(None, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
    if not bitmap or not bits.value:
        raise ctypes.WinError(ctypes.get_last_error())
    ctypes.memmove(bits, image.constBits().asstring(width * height * 4), width * height * 4)
    return bitmap


def set_drag_image(win, data_object, image, allow_text=False):
    """R3: give a shell data object a drag image - CoCreateInstance(CLSID_DragDropHelper) -> IDragSourceHelper::
    InitializeFromBitmap(SHDRAGIMAGE*, IDataObject*). The pointer is placed in the middle of the image's lower edge region.
    On success the helper owns the bitmap; on failure it is deleted here and OSError is raised.
    allow_text: first IDragSourceHelper2::SetFlags(DSH_ALLOWDROPDESCRIPTIONTEXT) on the same helper - its HRESULT (or the
    QueryInterface failure) is reported, and the bitmap is set either way."""
    clsid, iid = dp.guid(CLSID_DRAGDROPHELPER), dp.guid(IID_IDRAGSOURCEHELPER)
    helper = ctypes.c_void_p()
    dp.check_hr(win.ole32.CoCreateInstance(ctypes.addressof(clsid), None, CLSCTX_INPROC_SERVER, ctypes.addressof(iid),
                                           ctypes.byref(helper)), "CoCreateInstance(CLSID_DragDropHelper, IID_IDragSourceHelper)")
    flags = None
    try:
        if allow_text:
            iid2 = dp.guid(IID_IDRAGSOURCEHELPER2)
            helper2 = ctypes.c_void_p()
            hr = dp.Win32._method(helper.value, 0, ctypes.c_long, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                                  ctypes.addressof(iid2), ctypes.byref(helper2))
            if hr < 0 or not helper2.value:
                flags = "QueryInterface(IDragSourceHelper2) " + dp.hresult_text(hr)
            else:
                try:
                    flags = dp.hresult_text(dp.Win32._method(helper2.value, SET_FLAGS_SLOT, ctypes.c_long, [wintypes.DWORD],
                                                             DSH_ALLOWDROPDESCRIPTIONTEXT))
                finally:
                    win.release(helper2.value)
        bitmap = bitmap_from_image(win, image)
        info = SHDRAGIMAGE()
        info.sizeDragImage.cx, info.sizeDragImage.cy = image.width(), image.height()
        info.ptOffset.x, info.ptOffset.y = image.width() // 2, image.height() * 3 // 4
        info.hbmpDragImage = bitmap
        info.crColorKey = 0xFFFFFFFF            # CLR_NONE: no colour of the bitmap is treated as transparent
        hr = dp.Win32._method(helper.value, INITIALIZE_FROM_BITMAP_SLOT, ctypes.c_long,
                              [ctypes.POINTER(SHDRAGIMAGE), ctypes.c_void_p], ctypes.byref(info), data_object)
        if hr < 0:
            win.gdi32.DeleteObject(bitmap)
            dp.check_hr(hr, "IDragSourceHelper::InitializeFromBitmap")
        return {"InitializeFromBitmap": dp.hresult_text(hr), "size": [image.width(), image.height()],
                "offset": [info.ptOffset.x, info.ptOffset.y],
                **({"SetFlags(DSH_ALLOWDROPDESCRIPTIONTEXT)": flags} if allow_text else {})}
    finally:
        win.release(helper.value)


def run_drag_before_290fdbd(shell_drag):
    """screenshot_drag.run_drag's Windows branch as the product had it at 263989e - before the product itself put the drag
    image on the data object and told Qt about the release (290fdbd / 342f8cf). The probe's remedy variants were measured on
    that flow; through this copy they still are: nothing of the product's new image / release code runs in them, the probe's
    remedy is the only one. The product's helpers that did not change (_dragged_file, own_drag_in_progress, the log line)
    are called, not copied. shell_drag(path) -> (hr, effect)."""
    from PyQt5.QtCore import Qt

    from yesoncheck import screenshot_drag, screenshot_files
    from yesoncheck import windows_shell_drag as wsd

    def run(drag):
        try:
            path = screenshot_drag._dragged_file(drag)
            with screenshot_files.own_drag_in_progress():
                hr, effect = shell_drag(path)
        finally:
            drag.deleteLater()
        dropped = hr == wsd.DRAGDROP_S_DROP
        print(screenshot_drag.SHELL_DRAG_LOG.format(result="놓음" if dropped else "취소", effect=effect), flush=True)
        return Qt.CopyAction if dropped and effect & wsd.DROPEFFECT_COPY else Qt.IgnoreAction

    return run


def make_shell_drag(win, state, custom_source, with_image, allow_text=False):
    """The old product's windows_shell_drag.drag_file(path) -> (hr, effect) (263989e: shell data object + SHDoDragDrop, no
    drag image), for run_drag_before_290fdbd: plus (with_image) the probe's drag image on the data object and/or
    (custom_source) the ctypes IDropSource instead of NULL. What happened is left in state["remedy"]."""
    from PyQt5.QtWidgets import QApplication

    from yesoncheck import screenshot_drag
    from yesoncheck import windows_shell_drag as wsd

    def shell_drag(path):
        info = state["remedy"] = {}
        shell32 = wsd._shell32()
        data_object = wsd.create_data_object(path)
        try:
            if with_image:
                info["drag_image"] = set_drag_image(win, data_object, state["thumb"], allow_text)
            try:
                info["source_formats"] = win.data_object_formats(data_object)["formats"]
            except OSError:
                info["source_formats_error"] = traceback.format_exc()
            source = DropSource(QApplication.processEvents, screenshot_drag.left_button_down) if custom_source else None
            effect = wintypes.DWORD(wsd.DROPEFFECT_NONE)
            try:
                hr = shell32.SHDoDragDrop(None, data_object, source.pointer if source else None, wsd.DROPEFFECT_COPY,
                                          ctypes.byref(effect))
            finally:
                if source is not None:
                    info["drop_source"] = source.report()
        finally:
            wsd.release(data_object)
        if hr not in (wsd.DRAGDROP_S_DROP, wsd.DRAGDROP_S_CANCEL):
            raise OSError(f"SHDoDragDrop returned neither drop nor cancel: 0x{hr & 0xFFFFFFFF:08X} (effect {effect.value})")
        return hr, effect.value

    return shell_drag


# ------------------------------------------------------------------------------- probe 2b: who is in front after the drag

_FOREGROUND_DLL = []


def foreground_is_ours():
    """The candidate's test, self-contained (ctypes and os only): does the OS foreground window belong to this process?
    No foreground window at all (the system is switching) counts as 'not ours'."""
    if not _FOREGROUND_DLL:
        user32 = ctypes.WinDLL("user32", use_last_error=True)       # its own handle: these prototypes touch no other code
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        user32.GetForegroundWindow.argtypes = ()
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.GetWindowThreadProcessId.argtypes = (ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD))
        _FOREGROUND_DLL.append(user32)
    user32 = _FOREGROUND_DLL[0]
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


def candidate_app_state():
    """"fix+fg": what the open frame's app_state returns instead of QGuiApplication.applicationState()."""
    from PyQt5.QtCore import Qt

    return Qt.ApplicationActive if foreground_is_ours() else Qt.ApplicationInactive


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", ctypes.c_void_p),
                ("hwndFocus", ctypes.c_void_p), ("hwndCapture", ctypes.c_void_p), ("hwndMenuOwner", ctypes.c_void_p),
                ("hwndMoveSize", ctypes.c_void_p), ("hwndCaret", ctypes.c_void_p), ("rcCaret", wintypes.RECT)]


def extend_front(win):
    """Prototypes the 2b samples need beyond drop_probe.Win32 / app_probe_common.extend_win32."""
    void_p = ctypes.c_void_p
    dp._proto(win.user32, "GetGUIThreadInfo", wintypes.BOOL, wintypes.DWORD, ctypes.POINTER(GUITHREADINFO))
    dp._proto(win.user32, "GetClipboardSequenceNumber", wintypes.DWORD)
    dp._proto(win.user32, "GetTopWindow", void_p, void_p)
    dp._proto(win.user32, "GetWindow", void_p, void_p, wintypes.UINT)
    return win


def who(info, own_pid, pids):
    """A window_info as a short dict with the process id kept: {class, owner, pid, title} - None stays None."""
    if info is None:
        return None
    brief = apc.window_brief(info, own_pid, pids)
    return {"class": brief["class"], "owner": brief["owner"], "pid": info["pid"], "title": brief["title"][:40]}


def who_text(entry):
    return "none" if not entry else f"{entry['class']} ({entry['owner']})"


def z_walk(win, limit=4000):
    """Top-level windows from the top of the z-order down: GetTopWindow(NULL), then GetWindow(GW_HWNDNEXT)."""
    found = []
    hwnd = win.user32.GetTopWindow(None)
    while hwnd and len(found) < limit:
        found.append(hwnd)
        hwnd = win.user32.GetWindow(hwnd, GW_HWNDNEXT)
    return found


def stack_text(ranks):
    """{'overlay': 3, 'browser': 7, 'player': 4} -> 'overlay > player > browser' (topmost first; unknown ones left out)."""
    known = sorted((rank, name) for name, rank in ranks.items() if rank is not None)
    return " > ".join(name for _rank, name in known) or "-"


def outline_white(picture, width, height, rect, columns=None):
    """How much of the frame's outermost line is on the screen: the frame draws a 1 px pure-white rectangle on its edge
    (ScreenshotFrame._paint). -> share of pure-white pixels on each edge and on all four, of a BGRA desktop shot.
    rect = the frame [x, y, w, h] in screen px; columns = (first, end): only that x range (the part another window covers)."""
    import numpy as np

    x, y, w, h = rect
    pixels = np.frombuffer(picture, dtype=np.uint8).reshape(height, width, 4)[:, :, :3]
    white = pixels.min(axis=2) >= 250
    first, end = (x, x + w) if columns is None else (max(x, columns[0]), min(x + w, columns[1]))
    first, end = max(0, first), min(width, end)
    top, bottom = max(0, y), min(height, y + h)
    parts = {}
    if end > first and 0 <= y < height:
        parts["top"] = white[y, first:end]
    if end > first and 0 <= y + h - 1 < height:
        parts["bottom"] = white[y + h - 1, first:end]
    if first <= x < end and bottom > top:
        parts["left"] = white[top:bottom, x]
    if first <= x + w - 1 < end and bottom > top:
        parts["right"] = white[top:bottom, x + w - 1]
    out = {name: round(float(values.mean()), 3) for name, values in parts.items() if values.size}
    total = sum(int(values.size) for values in parts.values())
    out["all"] = round(sum(int(values.sum()) for values in parts.values()) / total, 3) if total else None
    out["pixels"] = total
    return out


PAGE_KEY_SCRIPT = r"""
  document.addEventListener('keydown', guarded('keydown', function (e) {
    post({kind: 'keydown', key: e.key, code: e.code, keyCode: e.keyCode, repeat: e.repeat, hasFocus: document.hasFocus()});
  }));
  window.addEventListener('focus', function () { post({kind: 'focus', hasFocus: document.hasFocus()}); });
  window.addEventListener('blur', function () { post({kind: 'blur', hasFocus: document.hasFocus()}); });

"""
PAGE_KEY_ANCHOR = "  post({kind: 'ready'"


def add_page_key_report():
    """2b: the probe page also reports keydown / focus / blur. ci/drop_probe.py stays as it is - its page text is read at
    request time, so the text is extended here, in this process, before a browser asks for it."""
    if dp.PAGE.count(PAGE_KEY_ANCHOR) != 1:
        raise RuntimeError(f"the probe page has no single line starting {PAGE_KEY_ANCHOR!r} - cannot add the keydown report")
    dp.PAGE = dp.PAGE.replace(PAGE_KEY_ANCHOR, PAGE_KEY_SCRIPT + PAGE_KEY_ANCHOR)


# ------------------------------------------------------------------------------------------- GUI-thread side of the probe

class Gui:
    """Everything that reads or drives Qt objects. Call only on the GUI thread (AppSession.call from the driver thread)."""

    def __init__(self, session, pids):
        self.session = session
        self.player = session.player
        self.win = session.win
        self.pids = pids                # process id -> "edge" / "chrome" (filled by the driver)
        self.click_tool = "rect"        # the tool button the real click after the drag goes to (2b: the pencil)

    def layout(self):
        player = self.player
        lists = {name: getattr(player, name, None) for name in ("sidebar", "seq_sidebar", "all_sidebar")}
        return {"player": self.win.window_info(int(player.winId()))["rect"],
                "video": apc.widget_rect_px(player.videoWidget.viewport()),
                "video_visible": player.videoWidget.isVisible(),
                "sidebar": apc.widget_rect_px(lists["sidebar"].viewport()) if lists["sidebar"] is not None else None,
                "sidebar_visible": lists["sidebar"].isVisible() if lists["sidebar"] is not None else None,
                "lists": {name: (widget is not None) for name, widget in lists.items()}}

    def drop_widgets(self):
        """The widgets whose drag events are recorded: the player window, the video view and its viewport, the three lists
        and their viewports, the tab widget."""
        player = self.player
        found = [player, player.videoWidget, player.videoWidget.viewport()]
        for name in ("sidebar", "seq_sidebar", "all_sidebar"):
            widget = getattr(player, name, None)
            if widget is not None:
                found += [widget, widget.viewport()]
        tabs = getattr(player, "sidebar_tabs", None)
        if tabs is not None:
            found.append(tabs)
        return found

    def frame_index(self):
        return self.player.get_current_frame_index()

    def play_from_start(self):
        player = self.player
        if player.timer.isActive():
            player.pause_video()
        player.seek_to_frame(1)
        player.play_video()
        return player.timer.isActive()

    def pause(self):
        if self.player.timer.isActive():
            self.player.pause_video()

    def open_frame(self):
        self.player.start_screenshot()

    def frame_geometry(self):
        """Where the frame's pieces are on the screen (physical px) - None when no frame is open."""
        from PyQt5.QtWidgets import QToolButton

        frame = self.player._screenshot_frame
        if frame is None:
            return None
        button = frame.drag_source()
        bar = button.parentWidget()
        overlay = button.window()
        tool = frame.style.tool
        other_name = f"shotTool_{self.click_tool}" if tool != self.click_tool else "shotTool_move"
        other = bar.findChild(QToolButton, other_name)
        if other is None:
            raise RuntimeError(f"the toolbar has no button named {other_name}")
        return {"drag_button": apc.widget_rect_px(button), "other_button": apc.widget_rect_px(other), "other_name": other_name,
                "tool": tool, "toolbar": apc.widget_rect_px(bar), "frame_rect": [int(v) for v in frame.rect],
                "overlay": apc.describe_widget(overlay), "overlay_rect": apc.widget_rect_px(overlay),
                "overlay_hwnd": int(overlay.winId()), "overlay_visible": overlay.isVisible(),
                "toolbar_visible": bar.isVisible(), "busy": frame.is_busy, "away": frame.is_away}

    def tool(self):
        frame = self.player._screenshot_frame
        return None if frame is None else frame.style.tool

    def frame_closed(self):
        return self.player._screenshot_frame is None

    def force_close(self):
        self.player._screenshot_close()

    def state(self):
        """Mouse / focus / frame state as Qt and the OS report it at this moment."""
        from PyQt5.QtGui import QCursor, QGuiApplication
        from PyQt5.QtWidgets import QApplication, QToolButton, QWidget

        from yesoncheck import screenshot_drag, screenshot_files

        win, pid = self.win, self.session.pid
        capture = apc.window_brief(win.window_info(win.user32.GetCapture()), pid, self.pids)
        front = apc.foreground(win, pid, self.pids)
        state = {"qt_mouse_buttons": int(QApplication.mouseButtons()),
                 "os_left_down": bool(screenshot_drag.left_button_down()),
                 "own_drag_flag": bool(screenshot_files.is_own_drag([])),
                 "capture": capture and f"{capture['class']} ({capture['owner']})",
                 "mouse_grabber": apc.describe_widget(QWidget.mouseGrabber()),
                 "app_state": APP_STATES.get(int(QGuiApplication.applicationState()), "?"),
                 "active_window": apc.describe_widget(QApplication.activeWindow()),
                 "focus_widget": apc.describe_widget(QApplication.focusWidget()),
                 "foreground": front and f"{front['class']} ({front['owner']})",
                 "widget_at_cursor": apc.describe_widget(QApplication.widgetAt(QCursor.pos())),
                 "frame": None}
        frame = self.player._screenshot_frame
        if frame is not None:
            button = frame.drag_source()
            state["frame"] = {"open": frame.is_open, "busy": frame.is_busy, "away": frame.is_away,
                              "overlays_visible": [overlay.isVisible() for overlay in frame.overlays],
                              "toolbar_visible": button.parentWidget().isVisible(), "drag_button_down": button.isDown(),
                              "drag_button_under_mouse": button.underMouse(), "tool": frame.style.tool,
                              "hovered_buttons": sorted(child.objectName() for child in
                                                        button.parentWidget().findChildren(QToolButton) if child.underMouse())}
        return state

    def watch_app_state(self, candidate):
        """2b: stand in for the open frame's app_state - the callable ScreenshotFrame.show_again asks before it activates the
        frame (nothing else reads it). Every call is recorded (Qt's state, the OS foreground window, the answer given).
        candidate=False: the answer is the product's own (QGuiApplication.applicationState); True: candidate_app_state().
        -> the list the calls are appended to."""
        from PyQt5.QtGui import QGuiApplication

        frame = self.player._screenshot_frame
        if frame is None:
            raise RuntimeError("no frame is open - nothing to put an app_state on")
        original = frame.app_state
        calls = []
        win, pid, pids = self.win, self.session.pid, self.pids

        def app_state():
            entry = {"t": time.monotonic()}
            try:                        # the record must not change what show_again does
                entry["qt_state"] = APP_STATES.get(int(QGuiApplication.applicationState()), "?")
                entry["foreground"] = who(win.window_info(win.user32.GetForegroundWindow()), pid, pids)
                entry["foreground_is_ours"] = bool(foreground_is_ours())
            except BaseException:
                entry["record_error"] = traceback.format_exc()
            calls.append(entry)
            value = candidate_app_state() if candidate else original()      # an exception here goes to show_again's caller
            entry["answer"] = APP_STATES.get(int(value), "?")
            return value

        frame.app_state = app_state
        return calls

    def front_at_return(self):
        """2b: the OS foreground window and Qt's application state, read inside the drag recorder when the drag call returns
        (before the app's show_again)."""
        from PyQt5.QtGui import QGuiApplication

        win = self.win
        return {"foreground": who(win.window_info(win.user32.GetForegroundWindow()), self.session.pid, self.pids),
                "foreground_is_ours": bool(foreground_is_ours()),
                "app_state": APP_STATES.get(int(QGuiApplication.applicationState()), "?")}

    def front_state(self):
        """2b: focus and frame visibility as Qt reports them at this moment."""
        from PyQt5.QtGui import QCursor, QGuiApplication
        from PyQt5.QtWidgets import QApplication, QToolButton

        focus_window = QGuiApplication.focusWindow()
        focus_owner = None
        if focus_window is not None:
            focus_owner = next((widget for widget in QApplication.topLevelWidgets() if widget.windowHandle() == focus_window), None)
        state = {"app_state": APP_STATES.get(int(QGuiApplication.applicationState()), "?"),
                 "active_window": apc.describe_widget(QApplication.activeWindow()),
                 "focus_widget": apc.describe_widget(QApplication.focusWidget()),
                 "focus_window": (apc.describe_widget(focus_owner) if focus_owner is not None
                                  else None if focus_window is None else f"{type(focus_window).__name__} (no top-level widget)"),
                 "qt_mouse_buttons": int(QApplication.mouseButtons()),
                 "widget_at_cursor": apc.describe_widget(QApplication.widgetAt(QCursor.pos())),
                 "frame": None}
        frame = self.player._screenshot_frame
        if frame is not None:
            button = frame.drag_source()
            bar = button.parentWidget()
            overlays = frame.overlays
            state["frame"] = {"open": frame.is_open, "busy": frame.is_busy, "away": frame.is_away,
                              "awake": getattr(frame, "_awake", None),
                              "overlays_visible": [overlay.isVisible() for overlay in overlays],
                              "overlays_active": [overlay.isActiveWindow() for overlay in overlays],
                              "opacity": [round(overlay.windowOpacity(), 2) for overlay in overlays],
                              "toolbar_visible": bar.isVisible(), "tool": frame.style.tool,
                              "drag_button_down": button.isDown(),
                              "hovered_buttons": sorted(child.objectName() for child in bar.findChildren(QToolButton)
                                                        if child.underMouse())}
        return state

    def own_content(self):
        """What a wrongly accepted self-drop would change: the opened file and the three lists."""
        player = self.player
        counts = {}
        for name in ("sidebar", "seq_sidebar", "all_sidebar"):
            widget = getattr(player, name, None)
            counts[name] = widget.count() if widget is not None else None
        return {"filename_a": os.path.basename(player.filename_a) if player.filename_a else None,
                "filename_b": os.path.basename(player.filename_b) if getattr(player, "filename_b", None) else None,
                "list_counts": counts}


class DragRecorder:
    """Stands in for player._screenshot_exec_drag: records, calls the variant's drag (for 'shell' / 'product' the product's
    own screenshot_drag.run_drag, exactly the callable the player holds), records again, applies the R1 remedy if the variant
    asks for one, and behaves like the original towards the caller (same return value, same exception). Runs on the GUI
    thread; the driver thread waits on the events."""

    def __init__(self, session, gui, variant):
        from PyQt5.QtCore import Qt

        from yesoncheck import screenshot_drag

        self.session = session
        self.gui = gui
        self.variant = variant
        self.state = {}                 # shared with make_shell_drag: "thumb" in, "remedy" out
        self.thumb = None               # (width, height, BGRA bytes) of the last QDrag's pixmap - read by the driver thread
        self.entered = threading.Event()
        self.returned = threading.Event()
        self.record = None
        self.list_formats = False
        self.late = False
        win = session.win
        if variant == "qt":
            self.original = lambda drag: drag.exec_(Qt.CopyAction)
            self.what = "control: drag.exec_(Qt.CopyAction)"
        elif variant in PRODUCT_VARIANTS:
            self.original = session.player._screenshot_exec_drag           # the product's default, untouched
            if self.original is not screenshot_drag.run_drag:
                raise RuntimeError(f"the player's drag call is not screenshot_drag.run_drag: {self.original!r}")
            self.what = ("product default, nothing from the probe (player._screenshot_exec_drag = screenshot_drag.run_drag -> "
                         "windows_shell_drag.drag_file(path, image), then the product's own release)")
        elif variant in SOURCE_VARIANTS or variant in IMAGE_VARIANTS or variant in R1_ROUTES:
            custom = make_shell_drag(win, self.state, custom_source=variant in SOURCE_VARIANTS,
                                     with_image=variant in IMAGE_VARIANTS, allow_text=IMAGE_VARIANTS.get(variant, False))
            self.original = run_drag_before_290fdbd(custom)
            self.what = ("the probe's copy of run_drag as it was before 290fdbd (no drag image, no release from the product) "
                         "with the probe's shell drag" + (" + the probe's release" if variant in R1_ROUTES else ""))
        else:
            raise ValueError(f"unknown variant {variant!r}")

    def arm(self, list_formats, late=False):
        self.record = None
        self.list_formats = list_formats
        self.late = late                # R1 only: apply the remedy after the app has shown the frame again
        self.state.pop("remedy", None)
        self.entered.clear()
        self.returned.clear()

    def __call__(self, drag):
        record = self.record = {"entered": True}
        source = None
        try:
            source = drag.source()
            mime = drag.mimeData()
            urls = mime.urls()
            path = os.path.normpath(urls[0].toLocalFile()) if len(urls) == 1 and urls[0].isLocalFile() else None
            pixmap = drag.pixmap()
            self.state["thumb"] = pixmap.toImage()
            self.thumb = None
            if not pixmap.isNull():
                from PyQt5.QtGui import QImage

                argb = self.state["thumb"].convertToFormat(QImage.Format_ARGB32)        # in memory: B, G, R, A
                data = argb.constBits().asstring(argb.width() * argb.height() * 4)
                self.thumb = (argb.width(), argb.height(), data)
                record["pixmap_alpha"] = [min(data[3::4]), max(data[3::4])]
            index = self.gui.frame_index()
            stem = os.path.splitext(os.path.basename(self.session.player.filename_a or ""))[0]
            record.update({"qt_formats": [str(name) for name in mime.formats()], "path": path,
                           "file": os.path.basename(path) if path else None,
                           "file_size": os.path.getsize(path) if path else None,
                           "expected_name": f"{stem}_f{index + 1:04d}.jpg",
                           "pixmap": [pixmap.width(), pixmap.height()], "hot_spot": [drag.hotSpot().x(), drag.hotSpot().y()],
                           "source": apc.describe_widget(source), "frame_index_enter": index,
                           "state_at_entry": self.gui.state()})
        except BaseException:
            record["entry_error"] = traceback.format_exc()
        record["t_enter"] = time.monotonic()
        self.entered.set()
        try:
            result = self.original(drag)
            record["result"] = int(result)
            return result
        except BaseException:
            record["error"] = traceback.format_exc()
            raise
        finally:
            record["t_return"] = time.monotonic()
            try:
                record["frame_index_return"] = self.gui.frame_index()
                record["at_return"] = self.gui.state()
                if self.variant in FG_VARIANTS:
                    record["front_at_return"] = self.gui.front_at_return()
                if "remedy" in self.state:
                    record["remedy"] = self.state.pop("remedy")
                if self.variant in R1_ROUTES and self.late:
                    from PyQt5.QtCore import QTimer

                    record["r1_when"] = "0 ms timer started when the drag call returned (runs after the app shows the frame again)"
                    QTimer.singleShot(0, lambda: self._late_remedy(record, source))
                elif self.variant in R1_ROUTES:
                    record["r1_when"] = "when the drag call returned (before the app shows the frame again)"
                    record["r1"] = self._release_remedy(source)
                    record["after_remedy"] = self.gui.state()
                if self.list_formats and record.get("path") and self.variant != "qt" and "remedy" not in record:
                    record["source_formats"] = self._shell_formats(record["path"])
            except BaseException:
                record["return_error"] = traceback.format_exc()
            self.returned.set()

    def _shell_formats(self, path):
        """What a shell data object for this file offers (a second object made the way the product makes its own)."""
        from yesoncheck import windows_shell_drag as wsd

        data_object = wsd.create_data_object(path)
        try:
            return self.session.win.data_object_formats(data_object)["formats"]
        finally:
            wsd.release(data_object)

    def _late_remedy(self, record, button):
        """Timer slot (GUI thread, back in the app's event loop): the same remedy, after the app has shown the frame again."""
        try:
            record["before_remedy"] = self.gui.state()
            record["r1"] = self._release_remedy(button)
            record["after_remedy"] = self.gui.state()
        except BaseException:
            record["return_error"] = traceback.format_exc()

    def _release_remedy(self, button):
        """R1: tell Qt the button was released (the shell's drag loop swallowed the real release)."""
        from PyQt5 import sip
        from PyQt5.QtCore import QEvent, QPointF, Qt
        from PyQt5.QtGui import QCursor, QMouseEvent
        from PyQt5.QtWidgets import QApplication

        if button is None or sip.isdeleted(button):
            return {"skipped": "the drag's source widget is gone"}
        top = button.window()
        global_pos = QCursor.pos()
        local = top.mapFromGlobal(global_pos)
        if self.variant in SEND_EVENT_VARIANTS:
            handle = top.windowHandle()
            if handle is None:
                return {"skipped": "the source widget's window has no window handle"}
            event = QMouseEvent(QEvent.MouseButtonRelease, QPointF(local), QPointF(local), QPointF(global_pos), Qt.LeftButton,
                                Qt.NoButton, Qt.NoModifier)
            delivered = QApplication.sendEvent(handle, event)
            return {"route": R1_ROUTES[self.variant], "sendEvent": bool(delivered), "accepted": bool(event.isAccepted()),
                    "window": apc.describe_widget(top), "window_visible": top.isVisible()}
        if self.variant == "shell_r1d":
            from PyQt5.QtTest import QTest

            handle = top.windowHandle()
            if handle is None:
                return {"skipped": "the source widget's window has no window handle"}
            # QTest's QWindow overload hands a release to QWindowSystemInterface::handleMouseEvent (synchronous delivery) -
            # the entry Qt's Windows drag itself uses for its synthesized release
            QTest.mouseRelease(handle, Qt.LeftButton, Qt.NoModifier, local)
            return {"route": R1_ROUTES[self.variant], "local_pos": [local.x(), local.y()], "window": apc.describe_widget(top),
                    "window_visible": top.isVisible()}
        win = self.session.win
        hwnd = int(top.winId())
        point = wintypes.POINT(*win.cursor_pos())
        if not win.user32.ScreenToClient(hwnd, ctypes.byref(point)):
            raise ctypes.WinError(ctypes.get_last_error())
        lparam = (point.y & 0xFFFF) << 16 | (point.x & 0xFFFF)
        posted = win.user32.PostMessageW(hwnd, WM_LBUTTONUP, 0, lparam)
        return {"route": R1_ROUTES[self.variant], "posted": bool(posted),
                "client_pos": [point.x, point.y], "window": apc.describe_widget(top), "window_visible": top.isVisible()}


# ------------------------------------------------------------------------------------------------------ the driver thread

class Driver:
    """Real input from a helper thread while the GUI thread runs the app (and, during a drag, sits inside the drag call)."""

    def __init__(self, args, session, log, port, clip_info):
        self.args = args
        self.session = session
        self.win = session.win
        self.log = log
        self.port = port
        self.variant = args.variant
        self.rows = args.rows or PLAN[args.variant]
        self.thumb_saved = False
        self.first_attempt_mark = None  # 2c: where the first attempt starts in the captured output
        self.pids = {}
        self.gui = Gui(session, self.pids)
        self.recorder = DragRecorder(session, self.gui, args.variant)
        self.drops = session.qt.DropRecorder()
        self.inputs = session.qt.InputRecorder()
        self.clip_info = clip_info
        self.lines = []
        self.fatal = None
        self.running_browser = None     # (name, process)
        self.layout = None
        self.title_point = None
        self.fg = args.variant in FG_VARIANTS       # probe 2b
        if self.fg:
            self.gui.click_tool = FG_TOOL
        self.player_hwnd = None
        self.browser_target = None
        self.after_picture = None       # 2b: (width, height, BGRA) of the shot taken ~1.5 s after the drag returned
        self.results = open(os.path.join(args.out, f"results_{args.variant}.jsonl"), "w", encoding="utf-8")

    # -- plumbing

    def call(self, function, what, timeout=20.0):
        return self.session.call(function, what, timeout)

    def emit(self, record):
        self.results.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        self.results.flush()

    def shot_path(self, name):
        return os.path.join(self.args.out, f"{self.variant}_{name}.png")

    def full_shot(self, name):
        try:
            width, height, pixels, _pointer = apc.capture_desktop(self.win, cursor=True)
            apc.save_png(self.shot_path(name), width, height, pixels)
        except Exception:
            say(f"[shot] could not save {name}:")
            traceback.print_exc()
            sys.stderr.flush()

    def owner(self, point):
        return apc.point_owner(self.win, point, self.session.pid, self.pids)

    # -- set-up on the GUI thread (called before the Qt loop starts)

    def prepare(self):
        """Main thread, before app.exec_(): wrap the product's drag call and start recording drag events."""
        self.session.player._screenshot_exec_drag = self.recorder
        self.player_hwnd = int(self.session.player.winId())
        if self.fg and isinstance(self.win, dp.Win32):
            extend_front(self.win)
        self.drops.watch(self.gui.drop_widgets())
        self.layout = self.gui.layout()
        left, top, right, _bottom = self.layout["player"]
        self.title_point = [min(left + 170, right - 160), top + 16]

    # -- whole run

    def run(self):
        """Helper-thread body: never raises; ends the Qt loop when done (exits the process if the GUI thread is stuck)."""
        try:
            self._run()
        except StuckDrag as exc:
            self.fatal = f"stuck drag: {exc}"
            say(f"[fatal] {self.fatal} - the GUI thread is blocked, ending this child")
            self.full_shot("stuck")
            self.finish()
            os._exit(3)
        except BaseException:
            self.fatal = "the driver failed:\n" + traceback.format_exc()
            say(f"[fatal] {self.fatal}")
            try:
                self.win.left_up()
            except BaseException:
                traceback.print_exc()
        try:
            self.call(self.gui.pause, "pause", 5.0)
            self.session.bridge.run.emit(self.session.qapp.quit)
        except BaseException:
            traceback.print_exc()
            self.finish()
            os._exit(2)

    def _run(self):
        win = self.win
        win.left_up()                   # whatever an earlier child left behind
        environment = dict(self.call(self.session.environment, "environment"), kind="environment", variant=self.variant,
                           drag_call=self.recorder.what, layout=self.layout, title_point=self.title_point,
                           clip=self.clip_info, plan=[list(row) for row in self.rows],
                           drop_widgets=[apc.describe_widget(w) for w in self.call(self.gui.drop_widgets, "drop widgets")])
        say("[environment] " + json.dumps(environment, ensure_ascii=False, default=str))
        self.emit(environment)
        self.full_shot("start")
        for row, attempts in self.rows:
            target, problem = self.target_for(row)
            for number in range(1, attempts + 1):
                if problem:
                    line = {"kind": "attempt", "variant": self.variant, "row": row, "attempt": number, "reason": problem,
                            "skipped": True}
                    self.lines.append(line)
                    self.emit(line)
                    say(f"[attempt] {self.variant}/{row}/{number}: skipped - {problem}")
                    continue
                self.attempt(row, number, target)
        self.stop_browser()

    def target_for(self, row):
        """The drop target of a row -> ({point, browser}, None) or (None, why not)."""
        name = ROW_BROWSER[row]
        if name is None:
            self.stop_browser()         # nothing else on the desktop during self-drops
            rect = self.layout[ROW_TARGET[row]]
            shown = self.layout[ROW_TARGET[row] + "_visible"]
            if rect is None or not shown or rect[2] - rect[0] < 20 or rect[3] - rect[1] < 20:
                return None, f"the app shows no usable {ROW_TARGET[row]} area (rect {rect}, visible {shown})"
            return {"point": apc.center(rect), "browser": None}, None
        if self.running_browser is not None and self.running_browser[0] != name:
            self.stop_browser()
        if self.running_browser is None:
            _left, top, right, _bottom = self.layout["player"]
            x = right + 4
            rect = (x, top, self.win.screen_w - x - 4, min(660, self.win.screen_h - top - 60))
            if rect[2] < 280:
                return None, f"no room for a browser window beside the player: {rect} on a {self.win.screen_w}px wide screen"
            process, located = apc.open_browser(self.win, self.log, name, self.port, rect, self.session.work, self.args.out)
            if process is not None:
                self.running_browser = (name, process)
            if isinstance(located, str):
                self.full_shot(f"{name}_not_ready")
                return None, located
            self.pids[located["pid"]] = name
            self.pids[process.pid] = name
            self.browser_target = located
            self.full_shot(f"{name}_ready")
        return {"point": self.browser_target["point"], "browser": name}, None

    def stop_browser(self):
        if self.running_browser is not None:
            apc.stop_browser(*self.running_browser)
            self.running_browser = None
            time.sleep(0.5)

    # -- one attempt

    def attempt(self, row, number, target):
        tag = f"{self.variant}/{row}/{number}"
        line = {"kind": "attempt", "variant": self.variant, "row": row, "attempt": number, "browser": target["browser"],
                "reason": None}
        started = time.monotonic()
        mark = self.session.capture.mark()
        if self.first_attempt_mark is None:
            self.first_attempt_mark = mark
        dialogs_before, unhandled_before = len(self.session.dialogs), len(self.session.unhandled)
        self.log.set_attempt(tag)
        try:
            self._attempt(tag, line, row, number, target)
        except StuckDrag:
            self._close_out(line, mark, dialogs_before, unhandled_before, started)
            raise
        except Exception:
            line["harness_error"] = traceback.format_exc()
            line["reason"] = "the probe itself failed in this attempt: " + line["harness_error"].strip().splitlines()[-1]
            say(f"[attempt] {tag}: harness error\n{line['harness_error']}")
            self.full_shot(f"{row}_{number}_harness_error")
            try:
                self.win.left_up()
                if self.recorder.entered.is_set() and not self.recorder.returned.wait(5.0):
                    self.win.press_escape()
                    if not self.recorder.returned.wait(5.0):
                        raise StuckDrag("the drag call did not return after a harness error, a button-up and Esc")
                self.call(self.gui.force_close, "close the frame after a harness error")
            except StuckDrag:
                self._close_out(line, mark, dialogs_before, unhandled_before, started)
                raise
            except Exception:
                line["cleanup_error"] = traceback.format_exc()
        self._close_out(line, mark, dialogs_before, unhandled_before, started)
        time.sleep(0.3)

    def _close_out(self, line, mark, dialogs_before, unhandled_before, started):
        capture = self.session.capture
        line["app_log"] = capture.since(mark, stream="out", prefix=LOG_PREFIX)
        line["app_stderr"] = capture.since(mark, stream="err")[-60:]
        line["new_dialogs"] = [dict(d, text=str(d.get("text"))[-1500:]) for d in self.session.dialogs[dialogs_before:]]
        line["unhandled"] = self.session.unhandled[unhandled_before:]
        line["seconds"] = round(time.monotonic() - started, 2)
        self.lines.append(line)
        self.emit(line)
        say("[attempt] " + digest(line))

    def _attempt(self, tag, line, row, number, target):
        win, session, gui, recorder = self.win, self.session, self.gui, self.recorder
        notes = line["notes"] = []
        shots = number == 1 and row in ("edge", "chrome", "self_video", "self_sidebar") and not self.fg
        self.call(self.drops.take, "clear the drag-event record")

        # the app to the front (real click on its title bar), the frame open
        line["under_title_point"] = self.owner(self.title_point)["text"]
        apc.click(win, self.title_point)
        time.sleep(0.45)
        if row == "playing":
            line["playing_started"] = self.call(gui.play_from_start, "rewind and play")
        self.call(gui.open_frame, "open the screenshot frame")
        time.sleep(0.6)
        geometry = self.call(gui.frame_geometry, "frame geometry")
        if geometry is None:
            line["reason"] = "player.start_screenshot() left no frame open"
            return
        line["geometry"] = geometry
        app_state_calls = None
        if self.fg:
            line["app_state"] = ("candidate: Active only when the OS foreground window belongs to this process"
                                 if FG_VARIANTS[self.variant] else "product: QGuiApplication.applicationState")
            app_state_calls = self.call(lambda: gui.watch_app_state(FG_VARIANTS[self.variant]), "watch the frame's app_state")
        line["before"] = self.call(gui.state, "state before the press")
        own_before = self.call(gui.own_content, "own content before")

        # baseline: the same counters with no drag going on
        b0, f0 = time.monotonic(), self.call(gui.frame_index, "frame index")
        time.sleep(1.0)
        b1, f1 = time.monotonic(), self.call(gui.frame_index, "frame index")
        line["baseline"] = {"seconds": round(b1 - b0, 3), "ticks": session.ticks.between(b0, b1), "frames": f1 - f0}

        # press on the drag button and hold
        press = apc.center(geometry["drag_button"])
        win.move_to(*press)
        time.sleep(0.3)
        line["under_press_point"] = self.owner(press)["text"]
        recorder.arm(list_formats=number == 1, late=row.endswith("_late"))
        t_press = time.monotonic()
        win.left_down()
        if not recorder.entered.wait(ENTER_DRAG_TIMEOUT_S):
            win.left_up()
            time.sleep(0.5)
            line["reason"] = (f"the app did not reach its drag call within {ENTER_DRAG_TIMEOUT_S:.0f}s of the press on the drag "
                              f"button")
            line["after_failed_press"] = self.call(gui.state, "state after the failed press")
            self.full_shot(f"{row}_{number}_no_drag")
            self.call(gui.force_close, "close the frame")
            return
        line["press_to_drag_call_ms"] = round((recorder.record["t_enter"] - t_press) * 1000)

        # the GUI thread is inside the drag call now
        time.sleep(0.25)
        for step in range(1, 7):
            win.move_to(press[0] + 4 * step, press[1] + 2 * step)
            time.sleep(0.03)
        start = [press[0] + 24, press[1] + 12]
        end = target["point"]
        middle = [(start[0] + end[0]) // 2, (start[1] + end[1]) // 2]
        apc.glide(win, start, middle, 0.35, 20)
        time.sleep(0.15)
        s0 = time.monotonic()
        ping = session.ping_ms(0.7)             # a queued call: does the GUI thread run Qt events while the mouse is still?
        time.sleep(max(0.0, 0.7 - (time.monotonic() - s0)))
        s1 = time.monotonic()
        still = {"seconds": round(s1 - s0, 3), "ticks": session.ticks.between(s0, s1), "gui_ping_ms": ping}
        line["tile"] = self.tile_shot(f"{row}_{number}_tile")
        if shots:
            line["drag_image"] = {"mid": self.drag_image_shots(f"{row}_mid", moved=True)}
        apc.glide(win, win.cursor_pos(), end, 0.35, 20)
        entered_page = None
        if target["browser"]:
            deadline = time.monotonic() + dp.ENTER_TIMEOUT_S
            nudge = 0
            while entered_page is None and not recorder.returned.is_set() and time.monotonic() < deadline:
                nudge += 1
                win.move_to(end[0] + nudge % 3 - 1, end[1] + (nudge // 3) % 3 - 1)
                entered_page = self.log.wait_for(dp.of(tag, "dragenter"), 0.1)
        for nudge in range(6):                  # hover: drag-over keeps firing, the target's answer reaches the source
            win.move_to(end[0] + nudge % 2, end[1])
            time.sleep(0.1)
        if shots:
            line["drag_image"]["target"] = self.drag_image_shots(f"{row}_target", moved=False)
        try:
            line["over"] = self.over_shot(f"{row}_{number}_over")
        except Exception:               # the instrument failed - the drag itself goes on and is measured as before
            line["over"] = {"error": traceback.format_exc()}
        line["cursor_before_release"] = win.cursor_pos()
        line["under_release_point"] = self.owner(line["cursor_before_release"])["text"]
        if recorder.returned.is_set():
            notes.append("the drag call returned before the synthetic button-up")
        t_release = time.monotonic()
        win.left_up()
        if not recorder.returned.wait(RETURN_TIMEOUT_S):
            win.left_up()
            win.press_escape()
            if not recorder.returned.wait(5.0):
                line["reason"] = (f"the drag call did not return within {RETURN_TIMEOUT_S + 5:.0f}s of the button-up "
                                  f"(a second button-up and Esc were sent)")
                line["drag"] = public_record(recorder.record)
                raise StuckDrag(line["reason"])
            notes.append("the drag call returned only after a second button-up and Esc")

        record = recorder.record
        t_enter, t_return = record["t_enter"], record["t_return"]
        line["drag"] = public_record(record)
        line["release_to_return_ms"] = round((t_return - t_release) * 1000)
        frames = None
        if "frame_index_enter" in record and "frame_index_return" in record:
            frames = record["frame_index_return"] - record["frame_index_enter"]
        line["during"] = {"seconds": round(t_return - t_enter, 3), "ticks": session.ticks.between(t_enter, t_return),
                          "frames": frames}
        line["still"] = still
        if record.get("error"):
            line["reason"] = "the drag call raised: " + record["error"].strip().splitlines()[-1]
        if self.fg:                     # 2b: first of all - the pointer has not moved since the button went up
            line["front"] = self.front_after_return(row, number, geometry, target, t_return)

        # what the page got
        if target["browser"]:
            self.collect_page(tag, line, entered_page is not None)
        else:
            time.sleep(1.2)             # anything a wrongly accepted self-drop would open has time to show
        time.sleep(0.5)
        line["settled"] = self.call(gui.state, "state after the drag")
        line["drag"] = public_record(recorder.record)       # again: a late remedy has added its part by now
        own_after = self.call(gui.own_content, "own content after")
        line["own_content"] = {"before": own_before, "after": own_after, "unchanged": own_before == own_after}
        line["drop_events"] = self.call(self.drops.take, "drag events the app's widgets saw")

        # real input after the drag: (2b: Enter first, then) a click on another tool button, then Esc
        if self.fg:
            if row in COVER_ROWS:
                line["cover"] = self.cover_step(row, number, geometry, target)
            line["enter"] = self.enter_step(geometry, target)
        line["post"] = self.post_drag_input(target)
        if self.fg:
            line["app_state_calls"] = [dict({key: value for key, value in call.items() if key != "t"},
                                            ms_after_return=round((call["t"] - t_return) * 1000))
                                       for call in list(app_state_calls)]
            line["page_side"] = [{"kind": event["kind"], "ms_after_return": round((event["_t"] - t_return) * 1000),
                                  "hasFocus": event.get("hasFocus"), "key": event.get("key")}
                                 for event in self.log.find(lambda event: event.get("_attempt") == tag
                                                            and event.get("kind") in ("focus", "blur", "keydown"))]
        if row == "playing":
            self.call(gui.pause, "pause")
        if line.get("page") is not None and line["page"].get("drop") is None:
            self.full_shot(f"{row}_{number}_no_drop")

    def collect_page(self, tag, line, entered):
        """The page answers a release with a drop (`drop_sync` at once, `drop` after reading the files) or with `dragleave`."""
        log = self.log

        def kinds(*wanted):
            return lambda event: event.get("_attempt") == tag and event.get("kind") in wanted

        waited = dp.DROP_TIMEOUT_S if entered else 2.0
        ending = log.wait_for(kinds("drop_sync", "drop", "dragleave"), waited)
        if ending is not None and ending.get("kind") == "dragleave":
            ending = log.wait_for(kinds("drop_sync", "drop"), 1.0)
        drop = log.wait_for(dp.of(tag, "drop"), dp.DROP_TIMEOUT_S if ending is not None else 0)
        if drop is None:
            partial = log.find(dp.of(tag, "drop_sync"))
            if partial:
                drop = partial[-1]
                line["notes"].append(f"only the synchronous drop report arrived (no file-read report within {waited:.0f}s)")
        if drop is not None and drop.get("kind") == "drop":
            log.wait_for(dp.of(tag, "drop_sync"), 0.5)
        events = log.find(lambda event: event.get("_attempt") == tag)
        enters = [event for event in events if event.get("kind") == "dragenter"]
        page = line["page"] = {"dragenter_types": enters[0].get("types") if enters else None, "drop": dp.public(drop),
                               "events": [event.get("kind") for event in events]}
        errors = [dp.public(event) for event in events if event.get("kind") == "error"]
        if errors:
            page["errors"] = errors
        if drop is None and line["reason"] is None:
            if enters:
                left = any(event.get("kind") == "dragleave" for event in events)
                line["reason"] = ("the page saw dragenter, then dragleave instead of drop (the drop was refused or cancelled)"
                                  if left else f"the page saw dragenter but neither drop nor dragleave within {waited:.0f}s")
            else:
                line["reason"] = (f"the page saw no dragenter within {dp.ENTER_TIMEOUT_S:.0f}s of hovering (the drag never "
                                  f"reached the page)")
        line["page_check"] = page_check(line["drag"], dp.public(drop))

    def post_drag_input(self, target=None):
        win, gui = self.win, self.gui
        geometry = self.call(gui.frame_geometry, "frame geometry after the drag")
        if geometry is None:
            return {"skipped": "no frame is open after the drag"}
        post = {"geometry": geometry}
        if not (geometry["overlay_visible"] and geometry["toolbar_visible"]):
            post["note"] = "the frame's window or toolbar is not visible after the drag - the click goes to whatever is there"
        other = apc.center(geometry["other_button"])
        tool_before = geometry["tool"]
        self.call(self.inputs.install, "start recording input events")
        try:
            apc.glide(win, win.cursor_pos(), other, 0.3, 12)
            time.sleep(0.35)
            post["under_click_point"] = self.owner(other)["text"]
            post["hover"] = self.call(gui.state, "state while hovering the other tool button")
            tool_after, clicks = tool_before, 0
            for _ in range(FG_CLICKS if self.fg else 2):
                win.left_down()
                time.sleep(0.07)
                win.left_up()
                clicks += 1
                time.sleep(0.45)
                tool_after = self.call(gui.tool, "tool after the click")
                if tool_after != tool_before:
                    break
                time.sleep(0.4)         # together with the waits above: longer than the double-click interval
            post.update({"other_button": geometry["other_name"], "tool_before": tool_before, "tool_after": tool_after,
                         "clicks_needed": clicks if tool_after != tool_before else None,
                         "after_click": self.call(gui.state, "state after the click")})
            if self.fg:
                post["front_after_click"] = self.front_sample("after the click", geometry, target)
            click_events = self.call(lambda: list(self.inputs.events), "input events so far")
            closed, escapes = False, 0
            for _ in range(2):
                win.press_escape()
                escapes += 1
                time.sleep(0.5)
                if self.call(gui.frame_closed, "is the frame closed"):
                    closed = True
                    break
            post.update({"escapes_sent": escapes, "esc_closed": closed, "escapes_needed": escapes if closed else None})
            if self.fg:
                post["foreground_after_esc"] = who(win.window_info(win.user32.GetForegroundWindow()), self.session.pid, self.pids)
        finally:
            events = self.call(self.inputs.remove, "stop recording input events")
        post["events"] = events[:80]
        post["click_events"] = click_events[:60]
        widget_events = [event for event in click_events if event.get("widget")]
        post["press_receivers"] = [event["to"] for event in widget_events if event["event"] == "press"]
        post["release_receivers"] = [event["to"] for event in widget_events if event["event"] == "release"]
        post["move_receivers"] = sorted({event["to"] for event in widget_events if event["event"] == "move"})
        post["key_receivers"] = [event["to"] for event in events if event.get("event") == "keypress" and event.get("widget")]
        if not self.call(gui.frame_closed, "is the frame closed"):
            self.call(gui.force_close, "close the frame (Esc did not)")
            post["forced_close"] = True
        return post

    # -- 2b: who is in front after the drag

    def front_sample(self, label, geometry, target, t_return=None):
        """One look: the OS foreground window first (no waiting), then Qt's view (a call into the GUI thread), then the rest
        of the Win32 view. With t_return, the times of the three parts in ms after the drag call returned."""
        win = self.win

        def ms():
            return round((time.monotonic() - t_return) * 1000)

        sample = {"label": label}
        front = win.window_info(win.user32.GetForegroundWindow())
        sample["foreground"] = who(front, self.session.pid, self.pids)
        sample["foreground_is_app"] = bool(front) and front["pid"] == self.session.pid
        if t_return is not None:
            sample["foreground_ms"] = ms()
        sample["qt"] = self.call(self.gui.front_state, f"front state {label}")
        if t_return is not None:
            sample["qt_ms"] = ms()
        sample["os"] = self.os_view(geometry, target)
        if t_return is not None:
            sample["os_ms"] = ms()
        return sample

    def os_view(self, geometry, target):
        """Win32 (driver thread): the foreground thread's active / focus window, whether the frame's window is visible, where
        it is in the z-order next to the player and the browser (EnumWindows order and a GetWindow walk), and who is at the
        frame's centre / the tool button / the drop point (top-level windows whose rectangle holds the point, topmost first,
        and WindowFromPoint)."""
        win, pid, pids = self.win, self.session.pid, self.pids
        out = {}
        try:
            info = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
            if not win.user32.GetGUIThreadInfo(0, ctypes.byref(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            out["os_active"] = who(win.window_info(info.hwndActive), pid, pids)
            out["os_focus"] = who(win.window_info(info.hwndFocus), pid, pids)
        except Exception:
            out["os_focus_error"] = traceback.format_exc()
        if geometry is None:
            return out
        overlay = geometry["overlay_hwnd"]
        out["overlay_os_visible"] = bool(win.user32.IsWindowVisible(overlay))
        browser = self.browser_target["window"]["hwnd"] if target and target.get("browser") and self.browser_target else None
        wanted = {name: hwnd for name, hwnd in (("overlay", overlay), ("player", self.player_hwnd), ("browser", browser)) if hwnd}
        try:
            order = [info["hwnd"] for info in win.top_windows()]
            out["z_enum"] = {name: (order.index(hwnd) if hwnd in order else None) for name, hwnd in wanted.items()}
            out["stack"] = stack_text(out["z_enum"])
            walk = z_walk(win)
            out["z_walk"] = {name: (walk.index(hwnd) if hwnd in walk else None) for name, hwnd in wanted.items()}
            out["stack_walk"] = stack_text(out["z_walk"])
        except Exception:
            out["z_error"] = traceback.format_exc()
        x, y, w, h = geometry["frame_rect"]
        points = {"frame_centre": [x + w // 2, y + h // 2], "tool_button": apc.center(geometry["other_button"])}
        if target:
            points["drop_point"] = list(target["point"])
        out["at"] = {name: self.at_point(point) for name, point in points.items()}
        return out

    def at_point(self, point):
        tops = apc.windows_at(self.win, point, self.session.pid, self.pids)
        return {"point": list(point), "top": [f"{info['class']} ({info['owner']})" for info in tops[:3]],
                "hit": self.owner(point)["text"]}

    def front_after_return(self, row, number, geometry, target, t_return):
        """The pointer stays where the button went up: three looks at SAMPLE_MS after the drag call returned, then one shot
        of the desktop (no cursor drawn in) and how much of the frame's white outline is on it."""
        front = {"samples": []}
        for wanted in SAMPLE_MS:
            delay = t_return + wanted / 1000 - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            front["samples"].append(self.front_sample(f"+{wanted}ms", geometry, target, t_return))
        self.after_picture = None
        try:
            width, height, picture, _pointer = apc.capture_desktop(self.win, cursor=False)
            front["shot_ms"] = round((time.monotonic() - t_return) * 1000)
            apc.save_png(self.shot_path(f"{row}_{number}_after"), width, height, picture)
            front["outline_white"] = outline_white(picture, width, height, geometry["frame_rect"])
            self.after_picture = (width, height, picture)
        except Exception:
            front["shot_error"] = traceback.format_exc()
        return front

    def cover_step(self, row, number, geometry, target):
        """'<browser>_cover' rows: slide the browser window - no activation, no z-order change - over the right part of the
        frame, take one shot (is the frame's white outline still on the screen there, or is the page drawn over it?) and
        slide the window back to where it was."""
        win = self.win
        out = {}
        try:
            hwnd = self.browser_target["window"]["hwnd"]
            home = win.window_info(hwnd)["rect"]
            x, y, w, h = geometry["frame_rect"]
            left = x + w * 55 // 100
            columns = (left + 20, x + w)        # past the browser window's own (partly invisible) border
            flags = SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
            out["columns"] = list(columns)
            if self.after_picture is not None:
                width, height, picture = self.after_picture
                out["outline_white_before"] = outline_white(picture, width, height, geometry["frame_rect"], columns)
            if not win.user32.SetWindowPos(hwnd, None, left, home[1], 0, 0, flags):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                time.sleep(0.7)
                out["browser_rect"] = {"home": home, "moved": win.window_info(hwnd)["rect"]}
                width, height, picture, _pointer = apc.capture_desktop(win, cursor=False)
                apc.save_png(self.shot_path(f"{row}_{number}_covered"), width, height, picture)
                out["outline_white_covered"] = outline_white(picture, width, height, geometry["frame_rect"], columns)
                out["at_covered_point"] = self.at_point([x + w - 24, y + h // 2])
                out["sample"] = self.front_sample("browser slid over the frame", geometry, target)
            finally:
                if not win.user32.SetWindowPos(hwnd, None, home[0], home[1], 0, 0, flags):
                    raise ctypes.WinError(ctypes.get_last_error())
                time.sleep(0.6)
                out["browser_rect_back"] = win.window_info(hwnd)["rect"]
        except Exception:
            out["error"] = traceback.format_exc()
        return out

    def enter_step(self, geometry, target):
        """A real Enter (SendInput). The frame copies on Enter: a new '[스크린샷] 복사함' log line and a new clipboard sequence
        number. The probe page reports every keydown it gets. Qt key presses are recorded with their receiver."""
        win, log, capture = self.win, self.log, self.session.capture
        out = {"front_before": self.front_sample("before Enter", geometry, target)}
        sequence_before = win.user32.GetClipboardSequenceNumber()
        mark = capture.mark()

        def copy_lines():
            return [text for text in capture.since(mark, stream="out", prefix=LOG_PREFIX) if COPY_WORD in text]

        self.call(self.inputs.install, "start recording input events")
        try:
            t_sent = time.monotonic()

            def page_keys():
                return log.find(lambda event: event.get("kind") == "keydown" and event.get("_t", 0) >= t_sent - 0.05)

            apc.press_key(win, VK_RETURN)
            answered = None
            while answered is None and time.monotonic() < t_sent + 4.0:
                if copy_lines() or page_keys():
                    answered = round((time.monotonic() - t_sent) * 1000)
                else:
                    time.sleep(0.05)
            out["answered_after_ms"] = answered
            time.sleep(1.0)             # the copy's show_again; a second receiver, if there is one
        finally:
            events = self.call(self.inputs.remove, "stop recording input events")
        copied, keys = copy_lines(), page_keys()
        sequence_after = win.user32.GetClipboardSequenceNumber()
        presses = [{"to": event["to"], "key": event.get("key")} for event in events if event["event"] == "keypress"]
        frame_got = bool(copied) or any(press["key"] in QT_KEY_ENTERS for press in presses)
        page_got = any(event.get("key") == "Enter" or event.get("keyCode") == VK_RETURN for event in keys)
        out.update({"went_to": ("frame and page" if frame_got and page_got else "frame" if frame_got
                                else "page" if page_got else "nobody seen"),
                    "copied": bool(copied), "log": capture.since(mark, stream="out", prefix=LOG_PREFIX),
                    "clipboard_sequence": [sequence_before, sequence_after],
                    "clipboard_changed": sequence_after != sequence_before,
                    "page_keydowns": [dp.public(event) for event in keys], "qt_keypresses": presses[:8],
                    "window_events": [event for event in events if event["event"].startswith("window_")][:12]})
        # the frame is shown again after a copy: wait for it before the click
        ready, waited = None, time.monotonic()
        while time.monotonic() - waited < 3.0:
            state = self.call(self.gui.front_state, "front state after Enter")
            frame = state["frame"]
            ready = bool(frame) and not frame["busy"] and all(frame["overlays_visible"]) and frame["toolbar_visible"]
            if ready or frame is None:
                break
            time.sleep(0.15)
        out["frame_ready_for_click"] = ready
        out["front_after"] = self.front_sample("after Enter", geometry, target)
        return out

    # -- 3g: what is drawn while dragging

    def tile_shot(self, name):
        """Every attempt, mid-drag: the spot above the pointer where the shell draws its default drag image (a white tile).
        How white is the inside of that tile? 1.0 = an empty white tile. Only meaningful when a drag-image window is there."""
        import numpy as np

        win = self.win
        width, height, picture, pointer = apc.capture_desktop(win, cursor=False)
        x, y = pointer["pos"]
        drag_windows = [info for info in apc.windows_at(win, [x, y], self.session.pid, self.pids) if "drag" in info["class"].lower()]
        left, top = max(0, x + DEFAULT_TILE_INNER[0]), max(0, y + DEFAULT_TILE_INNER[1])
        right, bottom = min(width, x + DEFAULT_TILE_INNER[2]), min(height, y + DEFAULT_TILE_INNER[3])
        out = {"pointer": [x, y], "drag_window": drag_windows[0]["size"] if drag_windows else None, "box": [left, top, right, bottom]}
        if right > left and bottom > top:
            pixels = np.frombuffer(picture, dtype=np.uint8).reshape(height, width, 4)[top:bottom, left:right, :3]
            white = pixels.min(axis=2) >= 250
            out["white_fraction"] = round(float(white.mean()), 4)
            out["non_white_pixels"] = int((~white).sum())
            if not drag_windows:
                out["verdict"] = "no drag-image window"
            elif out["white_fraction"] >= 0.995:
                out["verdict"] = "empty white tile"
            elif out["white_fraction"] >= 0.45:
                out["verdict"] = "white tile with a picture in it"
            else:
                out["verdict"] = "not a white tile (another image)"
        box = apc.crop_box(width, height, [x, y - 40], (170, 170))
        apc.save_png(self.shot_path(name), *apc.crop_bgra(picture, width, box))
        return out

    def over_shot(self, name):
        """2c, every attempt, over the drop target just before the button goes up - one desktop capture without the cursor:
        picture  the QDrag's pixmap is held at (width // 2, height * 3 // 4) by the pointer (the product's and the probe's
                 SHDRAGIMAGE offset), so its place on the desktop is known: Pearson correlation of grey values between the
                 pixmap and that patch (the drop description's place left out). A translucent copy over a plain page stays
                 linear in the pixmap, so ~1 = the app's picture is drawn there; ~0 = something else is (the white default
                 tile, or nothing).
        label    the shell's drop description ("+ Copy") right-below the pointer: a light neutral box with blue text - the
                 share of light neutral pixels and the number of blue ones in LABEL_BOX.
        tile     the share of white inside the default tile's place (as tile_shot), and the drag-image window's size."""
        import numpy as np

        win = self.win
        width, height, picture, pointer = apc.capture_desktop(win, cursor=False)
        x, y = pointer["pos"]
        desk = np.frombuffer(picture, dtype=np.uint8).reshape(height, width, 4)[:, :, :3].astype(np.int16)      # B, G, R
        drag_windows = [info for info in apc.windows_at(win, [x, y], self.session.pid, self.pids) if "drag" in info["class"].lower()]
        out = {"pointer": [x, y], "drag_window": drag_windows[0]["size"] if drag_windows else None,
               "drag_window_class": drag_windows[0]["class"] if drag_windows else None}

        left, top, right, bottom = x + LABEL_BOX[0], y + LABEL_BOX[1], x + LABEL_BOX[2], y + LABEL_BOX[3]
        if left >= 0 and top >= 0 and right <= width and bottom <= height:
            box = desk[top:bottom, left:right]
            light = (box.min(axis=2) >= 240) & (box.max(axis=2) - box.min(axis=2) <= 6)
            blue = (box[:, :, 0] - box[:, :, 2] >= 60) & (box[:, :, 0] >= 180)
            share, count = round(float(light.mean()), 3), int(blue.sum())
            out["label"] = {"light_share": share, "blue_pixels": count,
                            "seen": share >= LABEL_LIGHT_SHARE and count >= LABEL_BLUE_PIXELS}
        else:
            out["label"] = {"seen": None, "why": "the description's place is outside the screen"}

        left, top = max(0, x + DEFAULT_TILE_INNER[0]), max(0, y + DEFAULT_TILE_INNER[1])
        right, bottom = min(width, x + DEFAULT_TILE_INNER[2]), min(height, y + DEFAULT_TILE_INNER[3])
        if right > left and bottom > top:
            out["tile_white"] = round(float((desk[top:bottom, left:right].min(axis=2) >= 250).mean()), 4)

        thumb = self.recorder.thumb
        if thumb is None:
            out["picture"] = {"seen": None, "why": "the QDrag had no pixmap"}
        else:
            w, h, data = thumb
            if not self.thumb_saved:
                apc.save_png(self.shot_path("thumb"), w, h, data)
                self.thumb_saved = True
            hold_x, hold_y = w // 2, h * 3 // 4         # where the pointer holds the picture - product and probe alike
            left, top = x - hold_x, y - hold_y
            if left < 0 or top < 0 or left + w > width or top + h > height:
                out["picture"] = {"seen": None, "why": "the picture's place is partly outside the screen",
                                  "box": [left, top, left + w, top + h]}
            else:
                grey = np.array([0.114, 0.587, 0.299])
                want = np.frombuffer(data, dtype=np.uint8).reshape(h, w, 4)[:, :, :3].astype(np.float64) @ grey
                have = desk[top:top + h, left:left + w].astype(np.float64) @ grey
                keep = np.ones((h, w), dtype=bool)
                keep[min(h, hold_y + 8):h, min(w, hold_x + 6):min(w, hold_x + 72)] = False       # the description's place
                a, b = want[keep], have[keep]
                flat = a.std() < 1e-6 or b.std() < 1e-6
                value = None if flat else round(float(np.corrcoef(a, b)[0, 1]), 3)
                out["picture"] = {"box": [left, top, left + w, top + h], "correlation": value,
                                  "pixmap_std": round(float(a.std()), 1), "desktop_std": round(float(b.std()), 1),
                                  "desktop_mean": round(float(b.mean()), 1), "pixmap_mean": round(float(a.mean()), 1),
                                  "seen": value is not None and value >= PICTURE_SEEN}
        box = apc.crop_box(width, height, [x, y - 30], (300, 230))
        out["crop_box"] = box
        apc.save_png(self.shot_path(name), *apc.crop_bgra(picture, width, box))
        return out

    def drag_image_shots(self, name, moved):
        """Desktop shots while the button is held: without the cursor (what windows draw - a shell drag image is a layered
        window), with the cursor drawn in (a Qt drag bakes its picture into the cursor), and - moved - a third one after
        moving the pointer 90 px to the right: what changed between the two cursor-less shots is what moves with the pointer."""
        win = self.win
        out = {}
        width, height, first, pointer = apc.capture_desktop(win, cursor=False)
        position = pointer["pos"]
        out["cursor"] = {key: pointer[key] for key in ("showing", "pos", "hotspot", "size")}
        out["windows_at_cursor"] = apc.windows_at(win, position, self.session.pid, self.pids)
        out["drag_class_windows"] = [apc.window_brief(info, self.session.pid, self.pids) for info in win.top_windows()
                                     if info["visible"] and "drag" in info["class"].lower()]
        box = apc.crop_box(width, height, position, (460, 340))
        out["crop_box"] = box
        apc.save_png(self.shot_path(f"{name}_nocursor"), *apc.crop_bgra(first, width, box))
        _w, _h, with_cursor, _pointer = apc.capture_desktop(win, cursor=True)
        apc.save_png(self.shot_path(f"{name}_cursor"), *apc.crop_bgra(with_cursor, width, box))
        apc.save_png(self.shot_path(f"{name}_full"), width, height, with_cursor)
        if moved:
            # stay over the same window: crossing into another one (the page turns green on dragenter) would change far more
            shift = 90
            if position[0] + 90 >= width - 5 or self.owner([position[0] + 90, position[1]])["text"] != self.owner(position)["text"]:
                shift = -90
            win.move_to(position[0] + shift, position[1])
            time.sleep(0.4)
            _w, _h, second, pointer2 = apc.capture_desktop(win, cursor=False)
            changed = apc.changed_box(first, second, width, height)
            out["moved"] = {"by": [pointer2["pos"][0] - position[0], pointer2["pos"][1] - position[1]], "changed": changed}
            if changed["box"]:
                # one picture drawn at both pointer positions: the changed box is the union of the two
                left, top, right, bottom = changed["box"]
                step = pointer2["pos"][0] - position[0]
                first_left = left if step >= 0 else left - step
                out["moved"]["implied_image"] = {"size": [right - left - abs(step), bottom - top],
                                                 "offset_from_first_cursor": [first_left - position[0], top - position[1]]}
            apc.save_png(self.shot_path(f"{name}_moved_nocursor"), *apc.crop_bgra(second, width, box))
        return out

    # -- endings

    def out_of_time(self):
        """Child time limit (timer thread): print every thread's stack, keep what was measured, exit 2."""
        self.fatal = f"the child did not finish within its time limit ({self.args.limit}s) - every thread's stack was printed"
        say(f"[fatal] {self.fatal}")
        faulthandler.dump_traceback(all_threads=True)
        try:
            self.full_shot("out_of_time")
            self.finish()
        except BaseException:
            traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(2)

    def finish(self):
        """Stop the browser, write the summary line (idempotent enough: the file is closed at the end)."""
        try:
            if self.running_browser is not None:
                apc.stop_browser(*self.running_browser)
                self.running_browser = None
        except BaseException:
            traceback.print_exc()
        if not self.results.closed:
            try:
                scan = self.whole_run()
            except BaseException:
                scan = {"error": traceback.format_exc()}
            self.emit({"kind": "summary", "variant": self.variant, "fatal": self.fatal, "attempts": len(self.lines),
                       "unhandled_total": len(self.session.unhandled), "dialogs_total": len(self.session.dialogs),
                       "cursor_mismatches": self.win.cursor_mismatches, "whole_run": scan})
            self.results.close()

    def whole_run(self):
        """2c: everything this child wrote to sys.stdout / sys.stderr since the app objects were made (the app's log, Qt's
        messages through the app's handler, tracebacks - not the probe's own say() lines) -> <variant>_app_output.txt, and
        what a scan of it finds."""
        rows = self.session.capture.rows()
        start = rows[0][0] if rows else 0.0
        with open(os.path.join(self.args.out, f"{self.variant}_app_output.txt"), "w", encoding="utf-8") as handle:
            for moment, stream, text in rows:
                handle.write(f"{moment - start:9.3f} {stream} {text}\n")
        errors = [text for _moment, stream, text in rows if stream == "err"]
        first = len(rows) if self.first_attempt_mark is None else self.first_attempt_mark
        qt_messages = {}                # text -> [lines before the first attempt (start-up), lines from the first attempt on]
        for index, (_moment, stream, text) in enumerate(rows):
            if stream == "err" and text.startswith("[Qt "):
                qt_messages.setdefault(text, [0, 0])[index >= first] += 1
        return {"stdout_lines": len(rows) - len(errors), "stderr_lines": len(errors),
                "traceback_lines": sum("Traceback (most recent call last)" in text for _moment, _stream, text in rows),
                "qt_message_lines": sum(sum(counts) for counts in qt_messages.values()),
                "qt_message_lines_in_attempts": sum(counts[1] for counts in qt_messages.values()),
                "qt_messages": [[text[:400], *counts] for text, counts in list(qt_messages.items())[:60]],
                "stderr_other": [text[:400] for text in errors if not text.startswith("[Qt ")][:80],
                "log_lines": [text for _moment, stream, text in rows if stream == "out" and text.startswith(LOG_PREFIX)][:200]}


def public_record(record):
    """The recorder's dict without its clock values."""
    if record is None:
        return None
    result = {key: value for key, value in dict(record).items() if key not in ("t_enter", "t_return", "path")}
    if "result" in result:
        result["result_name"] = DROP_ACTIONS.get(result["result"], "?")
    if record.get("file") and record.get("expected_name"):
        result["name_ok"] = record["file"] == record["expected_name"]
    return result


def page_check(drag, drop):
    """3a in one dict: is what the page got exactly one readable JPG file under `Files` with the dragged file's name and size?"""
    if not drop:
        return {"got_drop": False}
    files = drop.get("files") or []
    first = files[0] if files else {}
    return {"got_drop": True, "types": drop.get("types"), "only_files_type": drop.get("types") == ["Files"],
            "items": [f"{item.get('kind')}:{item.get('type')}" for item in drop.get("items") or []],
            "file_count": len(files), "name": first.get("name"), "size": first.get("size"), "type": first.get("type"),
            "name_matches": bool(drag) and first.get("name") == drag.get("file"),
            "size_matches": bool(drag) and first.get("size") == drag.get("file_size"),
            "read_bytes": first.get("byteLength"), "read_ok": first.get("byteLength") == first.get("size") and "size" in first,
            "head_hex": first.get("head_hex"), "read_error": first.get("read_error")}


def tick_text(ticks, seconds):
    """'coarse 180/200 gap 31ms, precise 199/200 gap 22ms' - ticks counted / ticks a free-running 20 ms timer would make."""
    if not ticks:
        return "-"
    expected = int(seconds * 1000 / TICK_MS) if seconds else 0
    return ", ".join(f"{name} {ticks[name]['ticks']}/{expected} gap {ticks[name]['max_gap_ms']}ms" for name in ("coarse", "precise")
                     if name in ticks)


def digest(line):
    """One log line per attempt."""
    tag = f"{line['variant']}/{line['row']}/{line['attempt']}"
    parts = [tag]
    drag = line.get("drag") or {}
    if "result" in drag:
        parts.append(f"result {drag['result']} {drag.get('result_name')}")
    if drag.get("file"):
        parts.append(f"file {drag['file']} ({drag.get('file_size')}B)")
    during = line.get("during")
    if during:
        parts.append(f"drag {during['seconds']}s ticks[{tick_text(during['ticks'], during['seconds'])}] frames {during['frames']}")
    still = line.get("still")
    if still:
        parts.append(f"still[{tick_text(still['ticks'], still['seconds'])}] ping {still['gui_ping_ms']}ms")
    check = line.get("page_check")
    if check:
        parts.append("page " + (f"{','.join(check['types'] or [])} files {check['file_count']} name_ok {check['name_matches']} "
                                f"read_ok {check['read_ok']}" if check.get("got_drop") else "NO DROP"))
    at_return = drag.get("at_return") or {}
    if at_return:
        frame = at_return.get("frame") or {}
        parts.append(f"at return qtButtons {at_return.get('qt_mouse_buttons')} osLeft {at_return.get('os_left_down')} "
                     f"dragBtnDown {frame.get('drag_button_down')} ownFlag {at_return.get('own_drag_flag')}")
    post = line.get("post") or {}
    if post:
        parts.append(f"post clicks_needed {post.get('clicks_needed')} esc_closed {post.get('esc_closed')} "
                     f"press->{post.get('press_receivers')}")
    own = line.get("own_content")
    if own and line.get("browser") is None:
        parts.append(f"own content unchanged {own['unchanged']}")
    if line.get("front"):
        looks = fg_samples(line)
        parts.append("2b " + " ; ".join(f"{label}: {look_text(look)}" for label, look in looks.items())
                     + f" ; Enter -> {dig(line, 'enter', 'went_to')} ; asked app_state "
                     + "/".join(str(call.get("answer")) for call in line.get("app_state_calls") or []))
    if line.get("app_log"):
        parts.append("log " + " / ".join(line["app_log"]))
    if line.get("reason"):
        parts.append("REASON " + line["reason"])
    if line.get("unhandled"):
        parts.append(f"UNHANDLED x{len(line['unhandled'])}")
    if line.get("new_dialogs"):
        parts.append(f"DIALOGS x{len(line['new_dialogs'])}")
    return " | ".join(parts)


# ------------------------------------------------------------------------------------------------------------------ child

def child_main(args):
    apc.setup_streams()
    faulthandler.enable()
    args.out = os.path.abspath(args.out)
    work = os.path.abspath(args.work)
    started = time.monotonic()
    session = apc.AppSession(work, name="app_drag_probe", qt_messages=True)
    win = session.win
    say(f"[child {args.variant}] app objects ready after {time.monotonic() - started:.1f}s")

    width = max(440, min(1000, win.screen_w - 464))
    height = max(400, min(720, win.screen_h - 110))
    rect = session.show_player(4, 4, width, height)
    clip = os.path.join(work, "media", apc.CLIP_NAME)
    if not session.player.open_file("A", clip):
        raise RuntimeError(f"the player did not open the clip {clip}")
    session.pump(1.5)
    waited = time.monotonic()
    while apc.sc.running_threads() and time.monotonic() - waited < 60:     # slider thumbnails etc.: let them finish first
        session.pump(0.25)
    left = [type(thread).__name__ for thread in apc.sc.running_threads()]
    say(f"[child {args.variant}] player window {rect}; clip open; background threads still running after "
        f"{time.monotonic() - waited:.1f}s: {left or 'none'}; dialogs so far: {session.dialogs}")

    if args.variant in FG_VARIANTS:
        add_page_key_report()
    log = dp.EventLog()
    server = dp.start_server(log)
    with open(args.clip_info, encoding="utf-8") as handle:
        clip_info = json.load(handle)
    driver = Driver(args, session, log, server.server_address[1], clip_info)
    driver.prepare()
    worker = threading.Thread(target=driver.run, name="probe-driver", daemon=True)
    limit = threading.Timer(args.limit, driver.out_of_time)
    limit.daemon = True
    limit.start()
    from PyQt5.QtCore import QTimer

    QTimer.singleShot(500, worker.start)
    session.qapp.exec_()
    worker.join(30)
    limit.cancel()
    if worker.is_alive():
        driver.fatal = "the driver thread was still running 30s after the Qt loop ended"
        say(f"[fatal] {driver.fatal}")
    driver.finish()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(2 if driver.fatal else 0)      # no interpreter teardown with live windows and worker threads


# ----------------------------------------------------------------------------------------------------------------- parent

def child_limit(variant, rows=None):
    rows = rows or PLAN[variant]
    browsers = len({ROW_BROWSER[row] for row, _n in rows if ROW_BROWSER[row]})
    per_attempt = FG_ATTEMPT_S if variant in FG_VARIANTS else ATTEMPT_S
    return STARTUP_S + per_attempt * sum(n for _row, n in rows) + BROWSER_S * browsers


def parent_main(args):
    apc.setup_streams()
    out = args.out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    base = os.path.realpath(tempfile.mkdtemp(prefix="app_probe_", dir=os.environ.get("RUNNER_TEMP") or None))
    media = os.path.join(base, "media_source")
    os.makedirs(media)
    clip = os.path.join(media, apc.CLIP_NAME)
    started = time.monotonic()
    clip_info = dict(apc.make_clip(clip), name=apc.CLIP_NAME, seconds_to_make=None)
    clip_info["seconds_to_make"] = round(time.monotonic() - started, 1)
    clip_info_path = os.path.join(base, "clip_info.json")
    with open(clip_info_path, "w", encoding="utf-8") as handle:
        json.dump(clip_info, handle)
    say(f"[parent] synthetic clip: {clip_info}")

    if any(variant in PRODUCT_VARIANTS for variant in args.variants):
        error_path_check(base, clip, out)
    exits = {}
    for variant in args.variants:
        work = os.path.join(base, f"work_{variant}")
        apc.prepare_work(work, clip)
        limit = child_limit(variant, args.rows)
        command = [sys.executable, os.path.abspath(__file__), "--child", "--variant", variant, "--work", work, "--out", out,
                   "--clip-info", clip_info_path, "--limit", str(limit)]
        if args.rows:
            command += ["--rows", ",".join(f"{row}:{count}" for row, count in args.rows)]
        say(f"\n[parent] ===== variant {variant}: {args.rows or PLAN[variant]} (child time limit {limit}s) =====")
        began = time.monotonic()
        process = subprocess.Popen(command, env=apc.isolated_environment(work), cwd=apc.ROOT)
        try:
            code = process.wait(limit + 60)
        except subprocess.TimeoutExpired:
            done = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, text=True,
                                  errors="replace")
            say(f"[parent] variant {variant}: the child ignored its own time limit - taskkill -> {done.returncode} "
                f"{(done.stdout + done.stderr).strip()[:300]}")
            code = "killed by the parent (time limit)"
        exits[variant] = code
        say(f"[parent] variant {variant}: child exit code {code} after {time.monotonic() - began:.0f}s")

    with open(os.path.join(out, "exits.json"), "w", encoding="utf-8") as handle:
        json.dump(exits, handle)
    lines, environments, summaries = load_results(out)
    table = render_table(lines, environments, summaries, exits, load_extra(out))
    say("")
    say(table)
    with open(os.path.join(out, "table.txt"), "w", encoding="utf-8") as handle:
        handle.write(table + "\n")
    baseline_failed = [variant for variant in BASELINE_VARIANTS + tuple(FG_VARIANTS) if variant in exits and exits[variant] != 0]
    if baseline_failed:
        say(f"[parent] a baseline or 2b variant did not finish cleanly: {baseline_failed}")
        return 2
    return 0 if any((line.get("page_check") or {}).get("got_drop") for line in lines) else 1


ERROR_PATH_FILE = "error_path.json"
E_INVALIDARG = -2147024809      # 0x80070057 as the signed 32-bit number a ctypes c_int32 result is


def error_path_check(base, clip, out):
    """2c, parent: the product's failure text (windows_shell_drag._check for a negative HRESULT) never runs in a drag that
    works - a small child (the app's isolated environment, no Qt) calls it once and leaves what happened in error_path.json."""
    work = os.path.join(base, "work_error_path")
    apc.prepare_work(work, clip)
    target = os.path.join(out, ERROR_PATH_FILE)
    try:
        done = subprocess.run([sys.executable, os.path.abspath(__file__), "--error-path", target],
                              env=apc.isolated_environment(work), cwd=apc.ROOT, timeout=120)
    except subprocess.TimeoutExpired:
        say("[parent] error-path check: the child did not finish within 120s (it was stopped) - no error_path.json")
        return
    say(f"[parent] error-path check: child exit code {done.returncode}")


def error_path_main(args):
    """Child of error_path_check: what does the product's _check do with a failure HRESULT on this Python, and what does
    ctypes.FormatError take? Each call's outcome (returned value, or exception type + text + traceback) -> the JSON file."""
    apc.setup_streams()
    from yesoncheck import windows_shell_drag as wsd

    report = {"python": sys.version, "calls": []}

    def call(what, function):
        entry = {"call": what}
        try:
            entry["returned"] = repr(function())
        except BaseException as exc:
            entry.update(raised=type(exc).__name__, text=str(exc), traceback=traceback.format_exc())
        report["calls"].append(entry)
        say("[error path] " + json.dumps(entry, ensure_ascii=False))

    unsigned = E_INVALIDARG & 0xFFFFFFFF
    call("windows_shell_drag._check(-2147024809, 'probe step', 'probe_shot_f0001.jpg')   # E_INVALIDARG, as a c_int32 result",
         lambda: wsd._check(E_INVALIDARG, "probe step", "probe_shot_f0001.jpg"))
    call("ctypes.FormatError(0x80070057)   # the unsigned number (what _check passed before 7ca3a0d)", lambda: ctypes.FormatError(unsigned))
    call("ctypes.FormatError(-2147024809)  # the same HRESULT as the signed number", lambda: ctypes.FormatError(E_INVALIDARG))
    call("ctypes.FormatError(0x00040101)   # a code below 2**31 (DRAGDROP_S_CANCEL)", lambda: ctypes.FormatError(0x00040101))
    call("windows_shell_drag._check(0x00040100, 'probe step', 'probe_shot_f0001.jpg')   # a success value (DRAGDROP_S_DROP)",
         lambda: wsd._check(0x00040100, "probe step", "probe_shot_f0001.jpg"))
    with open(args.error_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=1)
    return 0


def load_extra(out):
    """What a run leaves beside the result lines: {"error_path": {...}} when the 2c error-path check ran."""
    extra = {}
    name = os.path.join(out, ERROR_PATH_FILE)
    if os.path.isfile(name):
        with open(name, encoding="utf-8") as handle:
            extra["error_path"] = json.load(handle)
    return extra


def load_results(out):
    lines, environments, summaries = [], {}, {}
    for name in sorted(os.listdir(out)):
        if not (name.startswith("results_") and name.endswith(".jsonl")):
            continue
        with open(os.path.join(out, name), encoding="utf-8") as handle:
            for text in handle:
                record = json.loads(text)
                if record.get("kind") == "attempt":
                    lines.append(record)
                elif record.get("kind") == "environment":
                    environments[record["variant"]] = record
                elif record.get("kind") == "summary":
                    summaries[record["variant"]] = record
    order = {variant: index for index, variant in enumerate(PLAN)}
    lines.sort(key=lambda line: (order.get(line["variant"], 99), list(ROW_BROWSER).index(line["row"]), line["attempt"]))
    return lines, environments, summaries


# ------------------------------------------------------------------------------------------------------------------ table

def tally(values):
    """Distinct values with their counts, in first-seen order: 'Files x3' / 'True x2 | False x1'."""
    seen = {}
    for value in values:
        key = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
        seen[key] = seen.get(key, 0) + 1
    return " | ".join(f"{key} x{count}" for key, count in seen.items()) or "-"


def span(values, unit=""):
    """'12' or '12..31' for numbers (None values are counted separately)."""
    numbers = [value for value in values if isinstance(value, (int, float))]
    missing = len(values) - len(numbers)
    if not numbers:
        return "-" if not missing else f"none x{missing}"
    low, high = min(numbers), max(numbers)
    text = f"{low:g}{unit}" if low == high else f"{low:g}..{high:g}{unit}"
    return text + (f" (none x{missing})" if missing else "")


def dig(record, *keys):
    for key in keys:
        if not isinstance(record, dict):
            return None
        record = record.get(key)
    return record


def grid(title, header, rows):
    widths = [max(len(str(row[i])) for row in [header] + rows) for i in range(len(header))]

    def fmt(row):
        return "  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)).rstrip()

    return [title, fmt(header), fmt(["-" * width for width in widths])] + [fmt(row) for row in rows] + [""]


def tick_rate(lines, where):
    """Ticks counted as a share of what a free-running 20 ms timer makes, per timer, over the attempts: '97..101%'."""
    result = {}
    for name in ("coarse", "precise"):
        shares, gaps = [], []
        for line in lines:
            block = dig(line, where)
            ticks = dig(block, "ticks", name)
            if not ticks or not block.get("seconds"):
                continue
            shares.append(round(100 * ticks["ticks"] / (block["seconds"] * 1000 / TICK_MS)))
            gaps.append(ticks["max_gap_ms"])
        result[name] = f"{span(shares, '%')} gap<={max(gaps)}ms" if shares else "-"
    return result


def render_table(lines, environments, summaries, exits, extra=None):
    out = ["REAL-APP DRAG PROBE - the product's screenshot drag on a Windows desktop (ci/app_drag_probe.py)", ""]
    for variant in PLAN:
        environment = environments.get(variant)
        if environment:
            out.append("environment (first child): " + json.dumps(
                {key: environment.get(key) for key in ("windows", "screen_px", "system_dpi", "qt_device_pixel_ratio", "Qt", "PyQt5",
                                                       "python", "qt_platform", "is_admin", "SetProcessDpiAwareness(2)", "clip",
                                                       "layout")}, ensure_ascii=False, default=str))
            out.append("")
            break
    out.append("children: " + ", ".join(
        f"{variant} exit {exits.get(variant, '?')}" + (f" FATAL {summaries[variant]['fatal']}" if dig(summaries, variant, "fatal") else "")
        for variant in PLAN if variant in exits or variant in environments))
    for variant, environment in environments.items():
        out.append(f"  {variant}: drag call = {environment.get('drag_call')}")
    out.append("")
    groups = {}
    for line in lines:
        groups.setdefault((line["variant"], line["row"]), []).append(line)
    sections = (("3a/3b/3f  PAGE AND APP SIDE", section_page), ("3c  GUI THREAD DURING THE DRAG (two 20 ms Qt timers; % of free-running)",
                                                               section_liveness),
                ("3d  AFTER THE DRAG RETURNS", section_after), ("3d  REAL INPUT AFTER THE DRAG (one click on another tool button, then Esc)",
                                                               section_input),
                ("3e  WHAT THE APP'S OWN WIDGETS SAW (drag events; a self-drop must open nothing)", section_self),
                ("3g  WHAT IS DRAWN WHILE DRAGGING (attempt 1 of a row)", section_image),
                ("3g  THE SPOT ABOVE THE POINTER, EVERY ATTEMPT (share of white pixels inside the default tile's place; "
                 "drags are numbered per child process)", section_tile),
                ("REMEDIES (probe-only code)", section_remedy),
                ("2b  WHO IS IN FRONT AFTER THE DRAG (fix = the product's app_state; fix+fg = Active only when the OS foreground "
                 "window is this process's)", section_front),
                ("2b  THE PRE-SET CRITERIA", section_verdict),
                ("2c  EVERY ATTEMPT: PAGE / AFTER THE DRAG / WHAT WAS DRAWN OVER THE TARGET (picture: correlation with the "
                 f"QDrag's pixmap, yes at >= {PICTURE_SEEN} - meant for browser rows; '+ Copy': light share / blue pixels)",
                 section_product),
                ("2c  THE WHOLE CHILD: stdout / stderr of the app (Qt messages come through the app's own handler)",
                 lambda title, _groups: section_whole(title, summaries)),
                ("2c  THE PRODUCT'S FAILURE TEXT (windows_shell_drag._check, called directly - a working drag never gets there)",
                 lambda title, _groups: section_error_path(title, extra or {})),
                ("PROBLEMS", section_problems))
    for title, function in sections:
        try:
            out += function(title, groups)
        except Exception:
            out += [title, "  (the table code failed for this section - the raw lines are in results_*.jsonl)", traceback.format_exc()]
    return "\n".join(out)


def section_page(title, groups):
    rows = []
    for (variant, row), lines in groups.items():
        done = [line for line in lines if line.get("drag")]
        rows.append([variant, row, len(lines),
                     tally([",".join(dig(line, "page_check", "types") or []) or "(no drop)" for line in lines]) if ROW_BROWSER[row] else "n/a",
                     tally([",".join(dig(line, "page_check", "items") or []) for line in lines if dig(line, "page_check", "got_drop")]),
                     tally([f"count {dig(line, 'page_check', 'file_count')} name {'ok' if dig(line, 'page_check', 'name_matches') else 'DIFF'} "
                            f"size {'ok' if dig(line, 'page_check', 'size_matches') else 'DIFF'} "
                            f"read {'ok' if dig(line, 'page_check', 'read_ok') else 'FAILED'}"
                            for line in lines if dig(line, "page_check", "got_drop")]),
                     tally([f"{dig(line, 'drag', 'file')} {'=' if dig(line, 'drag', 'name_ok') else '!='} expected" for line in done][:1])
                     + f" size {span([dig(line, 'drag', 'file_size') for line in done], 'B')}",
                     tally([f"{dig(line, 'drag', 'result')} {dig(line, 'drag', 'result_name')}" if "result" in line["drag"]
                            else "raised" for line in done]),
                     tally([" / ".join(text.replace(LOG_PREFIX + " ", "") for text in line.get("app_log") or []
                                       if "Windows" in text or "끌지" in text) or "(none)" for line in lines])])
    return grid(title, ["variant", "row", "n", "page types", "page items", "page file", "dragged file", "drag call returned",
                        "app log (shell drag line)"], rows)


def section_liveness(title, groups):
    rows = []
    for (variant, row), lines in groups.items():
        done = [line for line in lines if line.get("during")]
        if not done:
            continue
        base, during, still = tick_rate(done, "baseline"), tick_rate(done, "during"), tick_rate(done, "still")
        frames = "-"
        if row == "playing":
            frames = (f"{span([round(line['during']['frames'] / line['during']['seconds'], 1) for line in done if line['during']['frames'] is not None])} fps "
                      f"(before: {span([round(line['baseline']['frames'] / line['baseline']['seconds'], 1) for line in done])} fps)")
        rows.append([variant, row, len(done), span([line["during"]["seconds"] for line in done], "s"),
                     f"{base['coarse']} / {base['precise']}", f"{during['coarse']} / {during['precise']}",
                     f"{still['coarse']} / {still['precise']}", span([line["still"]["gui_ping_ms"] for line in done], "ms"),
                     frames, span([line.get("release_to_return_ms") for line in done], "ms")])
    return grid(title, ["variant", "row", "n", "drag lasted", "before: coarse / precise", "whole drag: coarse / precise",
                        "mouse still 0.7s: coarse / precise", "queued call answered", "playing: frames advanced",
                        "release->return"], rows)


def state_text(state):
    if not state:
        return "-"
    frame = state.get("frame") or {}
    return (f"qtButtons={state.get('qt_mouse_buttons')} osLeft={state.get('os_left_down')} "
            f"dragBtnDown={frame.get('drag_button_down')} ownFlag={state.get('own_drag_flag')} capture={state.get('capture')} "
            f"grabber={state.get('mouse_grabber')}")


def shown_text(state):
    if not state:
        return "-"
    frame = state.get("frame")
    if not frame:
        return "no frame"
    return (f"frame overlays={frame.get('overlays_visible')} toolbar={frame.get('toolbar_visible')} busy={frame.get('busy')} "
            f"away={frame.get('away')} dragBtnDown={frame.get('drag_button_down')} qtButtons={state.get('qt_mouse_buttons')} "
            f"app={state.get('app_state')} fg={state.get('foreground')}")


def section_after(title, groups):
    rows = []
    for (variant, row), lines in groups.items():
        done = [line for line in lines if dig(line, "drag", "at_return")]
        if not done:
            continue
        rows.append([variant, row, len(done), tally([state_text(dig(line, "drag", "at_return")) for line in done])])
        if any(dig(line, "drag", "before_remedy") for line in done):
            rows.append(["", "", "", "frame shown again, before the remedy: "
                         + tally([state_text(dig(line, "drag", "before_remedy")) for line in done])])
        if any(dig(line, "drag", "after_remedy") for line in done):
            rows.append(["", "", "", "right after the remedy: " + tally([state_text(dig(line, "drag", "after_remedy")) for line in done])])
        rows.append(["", "", "", "settled (>=0.5s later): " + tally([shown_text(line.get("settled")) for line in done])])
    return grid(title, ["variant", "row", "n", "at return, before the app shows the frame again"], rows)


def section_input(title, groups):
    rows = []
    for (variant, row), lines in groups.items():
        done = [line for line in lines if dig(line, "post", "tool_before")]
        skipped = [line for line in lines if dig(line, "post", "skipped")]
        if not done and not skipped:
            continue
        rows.append([variant, row, len(done),
                     tally([f"at={dig(line, 'post', 'hover', 'widget_at_cursor')} "
                            f"hovered={dig(line, 'post', 'hover', 'frame', 'hovered_buttons')}" for line in done]),
                     tally([",".join(dig(line, "post", "move_receivers") or []) or "(none)" for line in done]),
                     tally([f"{line['post']['clicks_needed']}" for line in done]),
                     tally([f"press->{','.join(line['post']['press_receivers']) or '(none)'} release->{','.join(line['post']['release_receivers']) or '(none)'}"
                            for line in done]),
                     tally([f"{line['post']['esc_closed']} after {line['post']['escapes_sent']}" for line in done])
                     + (f" | skipped x{len(skipped)}" if skipped else "")])
    return grid(title, ["variant", "row", "n", "pointer over the other button: widget there / buttons Qt holds hovered",
                        "mouse moves went to", "clicks needed",
                        "widgets that got the first click(s)", "Esc closed the frame"], rows)


def section_self(title, groups):
    rows = []
    for (variant, row), lines in groups.items():
        done = [line for line in lines if "drop_events" in line]
        if not done:
            continue
        seen = []
        for line in done:
            parts = []
            for event in line["drop_events"]:
                if event["event"] == "dragmove":
                    continue
                text = f"{event['event']}@{event['on'].split(' in ')[0]}"
                if "formats" in event:
                    marker = "marker" if apc_marker() in event["formats"] else "no marker"
                    text += f"[{len(event['formats'])} formats, {marker}, is_own={event['is_own_drag(formats)']}, flag={event['own_drag_flag']}]"
                parts.append(text)
            seen.append(" ".join(parts) or "(no drag event reached the app)")
        rows.append([variant, row, len(done), tally([str(dig(line, "own_content", "unchanged")) for line in done]),
                     tally([str(len(line.get("new_dialogs") or [])) for line in done]), tally(seen)])
    return grid(title, ["variant", "row", "n", "file + lists unchanged", "new dialogs", "drag events at the app's widgets"], rows)


def apc_marker():
    return "application/x-yesoncheck-screenshot"


def section_image(title, groups):
    rows = []
    for (variant, row), lines in groups.items():
        for line in lines:
            image = line.get("drag_image")
            if not image:
                continue
            for where in ("mid", "target"):
                shot = image.get(where)
                if not shot:
                    continue
                moved = shot.get("moved")
                rows.append([variant, row, where, f"{shot['cursor']['size']} hot {shot['cursor']['hotspot']}",
                             ", ".join(sorted({w["class"] for w in shot.get("drag_class_windows") or []})) or "(none)",
                             ", ".join(f"{w['class']}({w['owner']}) {w['size']}" for w in (shot.get("windows_at_cursor") or [])[:3]) or "-",
                             "-" if not moved else (f"{moved['changed']['pixels']}px changed, box {moved['changed']['box']}, implies "
                                                    f"{dig(moved, 'implied_image', 'size')} at {dig(moved, 'implied_image', 'offset_from_first_cursor')}"
                                                    if moved["changed"]["box"] else "nothing changed (no window moves with the pointer)")])
    return grid(title, ["variant", "row", "where", "cursor bitmap", "windows with 'drag' in class", "top windows at the pointer",
                        "moving the pointer 90px changed"], rows)


def section_tile(title, groups):
    rows, counters = [], {}
    for (variant, row), lines in groups.items():
        cells = []
        for line in lines:
            if not dig(line, "drag", "entered"):
                continue
            counters[variant] = counters.get(variant, 0) + 1
            tile = line.get("tile")
            if tile:
                cells.append(f"drag {counters[variant]}: {tile.get('verdict', '?')} ({tile.get('white_fraction')})")
        if cells:
            rows.append([variant, row, " | ".join(cells)])
    return grid(title, ["variant", "row", "drag number in this process: verdict (white share)"], rows)


def section_remedy(title, groups):
    rows = []
    for (variant, row), lines in groups.items():
        for line in lines:
            drag = line.get("drag") or {}
            remedy, r1 = drag.get("remedy"), drag.get("r1")
            if not remedy and not r1 and not (line["attempt"] == 1 and drag.get("source_formats")):
                continue
            parts = []
            if r1:
                parts.append(f"R1 {drag.get('r1_when')}: " + json.dumps(r1, ensure_ascii=False))
            if remedy:
                source = remedy.get("drop_source")
                if source:
                    parts.append(f"R2 calls {source['calls']} ended_by {source['ended_by']!r} max QueryContinueDrag gap "
                                 f"{source['max_query_gap_ms']}ms refused {source['refused_iids']} errors {len(source['errors'])}")
                if remedy.get("drag_image"):
                    parts.append("R3 " + json.dumps(remedy["drag_image"]))
                if line["attempt"] == 1 and remedy.get("source_formats"):
                    parts.append("source formats " + ", ".join(remedy["source_formats"]))
                if remedy.get("source_formats_error"):
                    parts.append("source formats ERROR " + remedy["source_formats_error"].strip().splitlines()[-1])
            if line["attempt"] == 1 and drag.get("source_formats"):
                parts.append("shell data object formats " + ", ".join(drag["source_formats"]))
            rows.append([variant, row, line["attempt"], " ; ".join(parts)])
    return grid(title, ["variant", "row", "#", "what the remedy did"], rows)


def attempt_errors(line):
    """Short words for everything that went wrong in one attempt ('-' when nothing did)."""
    parts = []
    if line.get("reason"):
        parts.append("REASON")
    for key in ("harness_error", "cleanup_error"):
        if line.get(key):
            parts.append(key)
    for key in ("entry_error", "return_error", "error"):
        if dig(line, "drag", key):
            parts.append(f"drag {key}")
    if dig(line, "over", "error"):
        parts.append("over-shot error")
    if line.get("unhandled"):
        parts.append(f"unhandled x{len(line['unhandled'])}")
    if line.get("new_dialogs"):
        parts.append(f"dialogs x{len(line['new_dialogs'])}")
    errors = line.get("app_stderr") or []
    if errors:
        qt = sum(text.startswith("[Qt ") for text in errors)
        parts.append(f"stderr x{len(errors)}" + (f" (Qt x{qt})" if qt else ""))
    return ", ".join(parts) or "-"


def section_product(title, groups):
    rows = []
    for (variant, row), lines in groups.items():
        for line in lines:
            over = line.get("over")
            if over is None:
                continue
            check, drag, post = line.get("page_check") or {}, line.get("drag") or {}, line.get("post") or {}
            if ROW_BROWSER[row]:
                page = "(no drop)" if not check.get("got_drop") else (
                    f"{','.join(check.get('types') or [])} | {check.get('file_count')} file "
                    f"name {'ok' if check.get('name_matches') else 'DIFF'} size {'ok' if check.get('size_matches') else 'DIFF'} "
                    f"read {'ok' if check.get('read_ok') else 'FAILED'} {check.get('type')}")
            else:
                page = (f"self-drop: own content unchanged {dig(line, 'own_content', 'unchanged')}, "
                        f"new dialogs {len(line.get('new_dialogs') or [])}")
            at_return = drag.get("at_return") or {}
            hover = post.get("hover") or {}
            picture, label = over.get("picture") or {}, over.get("label") or {}
            rows.append([
                variant, row, line["attempt"], page,
                f"{drag.get('result')} {drag.get('result_name')}" if "result" in drag else ("raised" if drag.get("error") else "-"),
                f"qtButtons {at_return.get('qt_mouse_buttons')} btnDown {dig(at_return, 'frame', 'drag_button_down')}",
                f"hovered {dig(hover, 'frame', 'hovered_buttons')} moves->{','.join(short_widget(name) for name in post.get('move_receivers') or []) or '(none)'}",
                f"{post.get('clicks_needed')} press->{','.join(short_widget(name) for name in post.get('press_receivers') or []) or '(none)'}",
                f"{post.get('esc_closed')} after {post.get('escapes_sent')}",
                f"{picture.get('correlation')} {yes_no(picture.get('seen'))}" if "correlation" in picture else f"? ({picture.get('why')})",
                f"{label.get('light_share')}/{label.get('blue_pixels')} {yes_no(label.get('seen'))}" if "light_share" in label
                else f"? ({label.get('why')})",
                f"{over.get('drag_window')} white {over.get('tile_white')}",
                attempt_errors(line)])
    if not rows:
        return []
    return grid(title, ["variant", "row", "#", "page got / self-drop", "drag call", "at return", "pointer over the other button",
                        "clicks: first press went to", "Esc closed", "picture", "'+ Copy'", "drag-image window, tile place",
                        "errors"], rows)


def yes_no(value):
    return "?" if value is None else ("yes" if value else "NO")


def section_whole(title, summaries):
    out = []
    for variant, summary in summaries.items():
        scan = summary.get("whole_run")
        if not scan:
            continue
        if scan.get("error"):
            out += [f"  {variant}: the scan failed:", scan["error"]]
            continue
        out.append(f"  {variant}: stdout lines {scan['stdout_lines']}, stderr lines {scan['stderr_lines']}, traceback lines "
                   f"{scan['traceback_lines']}, Qt message lines {scan['qt_message_lines']} (of them from the first attempt on: "
                   f"{scan['qt_message_lines_in_attempts']}), unhandled exceptions {summary.get('unhandled_total')}, dialogs "
                   f"{summary.get('dialogs_total')}")
        for text, before, during in scan.get("qt_messages") or []:
            out.append(f"      start-up x{before}, attempts x{during}  {text}")
        for text in scan.get("stderr_other") or []:
            out.append(f"      stderr: {text}")
    return [title] + out + [""] if out else []


def section_error_path(title, extra):
    report = extra.get("error_path")
    if not report:
        return []
    out = [title, f"  python {report.get('python')}"]
    for entry in report.get("calls") or []:
        result = f"returned {entry['returned']}" if "returned" in entry else f"RAISED {entry.get('raised')}: {entry.get('text')}"
        out.append(f"  {entry.get('call')}")
        out.append(f"      -> {result}")
    return out + [""]


def short_widget(text):
    """'_FrameOverlay in X' -> '_FrameOverlay'; None -> 'none'."""
    return "none" if not text else str(text).split(" in ")[0]


def look_text(sample):
    """One 2b look in a cell: 'fg Chrome_WidgetWin_1 (edge) | Qt Active | focus _FrameOverlay | frame shown+active'."""
    if not sample:
        return "-"
    qt = sample.get("qt") or {}
    frame = qt.get("frame")
    if not frame:
        shown = "no frame"
    else:
        shown = "frame " + ("shown" if frame.get("overlays_visible") and all(frame["overlays_visible"]) else "HIDDEN")
        shown += "+active" if any(frame.get("overlays_active") or []) else ""
        shown += " busy" if frame.get("busy") else ""
        shown += " away" if frame.get("away") else ""
    return f"fg {who_text(sample.get('foreground'))} | Qt {qt.get('app_state')} | focus {short_widget(qt.get('focus_widget'))} | {shown}"


def stack_cell(sample):
    view = (sample or {}).get("os") or {}
    if "stack" not in view:
        return "z-order ERROR" if view.get("z_error") else "-"
    text = view["stack"]
    if view.get("stack_walk") != view["stack"]:
        text += f" (GetWindow walk: {view.get('stack_walk')})"
    return text


def fg_samples(line):
    return {sample["label"]: sample for sample in dig(line, "front", "samples") or []}


def section_front(title, groups):
    """Probe 2b, one line per attempt."""
    rows = []
    for (variant, row), lines in groups.items():
        if variant not in FG_VARIANTS:
            continue
        for line in lines:
            if line.get("skipped"):
                rows.append([FG_LABELS[variant], row, line["attempt"], "skipped: " + str(line.get("reason"))] + [""] * 11)
                continue
            samples = fg_samples(line)
            at_return = dig(line, "drag", "front_at_return") or {}
            calls = line.get("app_state_calls") or []
            asked = " ; ".join(f"+{call.get('ms_after_return')}ms -> {call.get('answer')} (Qt {call.get('qt_state')}, fg "
                               f"{who_text(call.get('foreground'))})" for call in calls) or "(never asked)"
            last = samples.get(f"+{SAMPLE_MS[-1]}ms")
            at = dig(last, "os", "at") or {}
            enter = line.get("enter") or {}
            post = line.get("post") or {}
            sequence = enter.get("clipboard_sequence") or [None, None]
            cover = line.get("cover")
            cover_text = "-"
            if cover:
                cover_text = (f"outline in the covered part {dig(cover, 'outline_white_before', 'all')} -> "
                              f"{dig(cover, 'outline_white_covered', 'all')}; top there {dig(cover, 'at_covered_point', 'top')}; "
                              f"hit {dig(cover, 'at_covered_point', 'hit')}" if not cover.get("error") else "ERROR (see PROBLEMS)")
            rows.append([
                FG_LABELS[variant], row, line["attempt"],
                f"fg {who_text(at_return.get('foreground'))} pid {dig(at_return, 'foreground', 'pid')} | Qt {at_return.get('app_state')}",
                asked,
                *[look_text(samples.get(f"+{wanted}ms")) for wanted in SAMPLE_MS],
                f"{stack_cell(last)} | frame centre: {(dig(at, 'frame_centre', 'top') or ['-'])[0]} | tool button: "
                f"{(dig(at, 'tool_button', 'top') or ['-'])[0]} | outline white {dig(line, 'front', 'outline_white', 'all')}",
                f"{enter.get('went_to')} (copy line {'yes' if enter.get('copied') else 'no'}, clipboard "
                f"{'changed' if enter.get('clipboard_changed') else 'same'} {sequence[0]}->{sequence[1]}, page keydown "
                f"{len(enter.get('page_keydowns') or [])}, Qt keypress {len(enter.get('qt_keypresses') or [])})" if enter else "-",
                look_text(enter.get("front_after")),
                f"{post.get('clicks_needed')} (hovered {dig(post, 'hover', 'frame', 'hovered_buttons')}, press->"
                f"{','.join(short_widget(name) for name in post.get('press_receivers') or []) or '(none)'})" if post.get("tool_before") else str(post.get("skipped") or "-"),
                look_text(post.get("front_after_click")),
                f"{post.get('esc_closed')} after {post.get('escapes_sent')}; then fg {who_text(post.get('foreground_after_esc'))}" if post.get("tool_before") else "-",
                cover_text])
    if not rows:
        return []
    return grid(title, ["variant", "row", "#", "when the drag call returned", "show_again asked app_state (every call in this attempt)",
                        *[f"+{wanted} ms" for wanted in SAMPLE_MS], f"+{SAMPLE_MS[-1]} ms: z-order (topmost first) / who is on top / frame outline",
                        "real Enter went to", "after Enter", f"clicks on the {FG_TOOL} button until it is on", "after the click",
                        "Esc closed the frame", "cover"], rows)


def fg_checks(line):
    """The five pre-set criteria for one browser attempt -> {1..5: (ok, text)}; and what a self-drop attempt is compared on."""
    browser = line.get("browser")
    samples = fg_samples(line)
    looks = [dig(line, "drag", "front_at_return")] + [samples.get(f"+{wanted}ms") for wanted in SAMPLE_MS] \
        + [dig(line, "enter", "front_before"), dig(line, "enter", "front_after")]
    owners = [dig(look, "foreground", "owner") for look in looks]
    frames = [dig(sample, "qt", "frame") or {} for sample in samples.values()]
    shown = bool(frames) and all(frame.get("overlays_visible") and all(frame["overlays_visible"]) for frame in frames)
    os_shown = all(dig(sample, "os", "overlay_os_visible") for sample in samples.values()) if samples else False
    outline = dig(line, "front", "outline_white", "all")
    stack = stack_cell(samples.get(f"+{SAMPLE_MS[-1]}ms"))
    post = line.get("post") or {}
    return {1: (bool(browser) and all(owner == browser for owner in owners), "fg " + "/".join(str(owner) for owner in owners)),
            2: (shown and os_shown and isinstance(outline, (int, float)) and outline >= 0.9,
                f"isVisible {shown}, IsWindowVisible {os_shown}, outline {outline}, z-order {stack}"),
            3: (dig(line, "enter", "went_to") == "page", f"Enter -> {dig(line, 'enter', 'went_to')}"),
            4: (post.get("clicks_needed") in (1, 2), f"clicks {post.get('clicks_needed')}"),
            5: (post.get("esc_closed") is True, f"Esc closed {post.get('esc_closed')}")}


def fg_self_key(line):
    samples = fg_samples(line)
    last = samples.get(f"+{SAMPLE_MS[-1]}ms") or {}
    return {"fg app at return and at every look": all([dig(line, "drag", "front_at_return", "foreground_is_ours")]
                                                     + [sample.get("foreground_is_app") for sample in samples.values()]),
            "Qt state at the last look": dig(last, "qt", "app_state"),
            "focus at the last look": short_widget(dig(last, "qt", "focus_widget")),
            "frame shown and active at the last look": bool(dig(last, "qt", "frame", "overlays_visible"))
            and all(dig(last, "qt", "frame", "overlays_visible")) and any(dig(last, "qt", "frame", "overlays_active") or []),
            "Enter": dig(line, "enter", "went_to"),
            "app_state answers": "/".join(str(call.get("answer")) for call in line.get("app_state_calls") or []),
            "after Enter: fg app": dig(line, "enter", "front_after", "foreground_is_app"),
            "after Enter: frame shown and active": bool(dig(line, "enter", "front_after", "qt", "frame", "overlays_visible"))
            and all(dig(line, "enter", "front_after", "qt", "frame", "overlays_visible"))
            and any(dig(line, "enter", "front_after", "qt", "frame", "overlays_active") or []),
            "clicks": dig(line, "post", "clicks_needed"),
            "Esc closed": dig(line, "post", "esc_closed"), "file + lists unchanged": dig(line, "own_content", "unchanged"),
            "new dialogs": len(line.get("new_dialogs") or []), "unhandled": len(line.get("unhandled") or [])}


def section_verdict(title, groups):
    """Probe 2b: the pre-set criteria, counted. (1 the foreground stays the browser - at return, at the three looks, before
    and after Enter; 2 the frame is visible - Qt isVisible, IsWindowVisible and >= 90% of its white outline on the shot; 3 Enter goes to
    the page; 4 the tool button is on within 1-2 clicks; 5 Esc closes the frame.) The z-order is printed with 2, not judged."""
    if not any(variant in FG_VARIANTS for variant, _row in groups):
        return []
    out = [title]
    for variant in FG_VARIANTS:
        passed, total = 0, 0
        for (name, row), lines in groups.items():
            if name != variant or ROW_BROWSER.get(row) is None:
                continue
            for line in lines:
                if line.get("skipped"):
                    out.append(f"  {FG_LABELS[variant]} {row}/{line['attempt']}: skipped - {line.get('reason')}")
                    continue
                checks = fg_checks(line)
                plain = row not in COVER_ROWS
                if plain:
                    total += 1
                    passed += all(ok for ok, _text in checks.values())
                out.append(f"  {FG_LABELS[variant]} {row}/{line['attempt']}{'' if plain else ' (extra row, not counted)'}: "
                           + "  ".join(f"[{number} {'ok' if ok else 'NO'}] {text}" for number, (ok, text) in checks.items()))
        out.append(f"  {FG_LABELS[variant]}: all five on {passed}/{total} plain browser attempts")
    out.append("  self-drop attempts (the two variants should read the same):")
    for variant in FG_VARIANTS:
        for (name, row), lines in groups.items():
            if name != variant or ROW_BROWSER.get(row) is not None:
                continue
            out.append(f"    {FG_LABELS[variant]} {row}: " + tally([fg_self_key(line) for line in lines if not line.get("skipped")]))
    return out + [""]


def section_problems(title, groups):
    out = [title]
    for (variant, row), lines in groups.items():
        for line in lines:
            tag = f"{variant}/{row}/{line['attempt']}"
            if line.get("reason"):
                out.append(f"  {tag}: {line['reason']}")
            for note in line.get("notes") or []:
                out.append(f"  {tag}: note: {note}")
            for key in ("harness_error", "cleanup_error"):
                if line.get(key):
                    out.append(f"  {tag}: {key}:\n{line[key]}")
            for key in ("entry_error", "return_error", "error"):
                if dig(line, "drag", key):
                    out.append(f"  {tag}: drag {key}:\n{line['drag'][key]}")
            for text in line.get("unhandled") or []:
                out.append(f"  {tag}: unhandled exception in the app:\n{text}")
            for dialog in line.get("new_dialogs") or []:
                out.append(f"  {tag}: dialog ({dialog.get('kind')}) {dialog.get('title')!r}: {str(dialog.get('text'))[:600]}")
            if dig(line, "post", "forced_close"):
                out.append(f"  {tag}: the frame was closed by the probe (Esc did not close it)")
            if dig(line, "over", "error"):
                out.append(f"  {tag}: 2c shot over the target failed:\n{line['over']['error']}")
            if dig(line, "front", "shot_error"):
                out.append(f"  {tag}: 2b shot after the drag failed:\n{line['front']['shot_error']}")
            if dig(line, "cover", "error"):
                out.append(f"  {tag}: 2b cover step failed:\n{line['cover']['error']}")
            for call in line.get("app_state_calls") or []:
                if call.get("record_error"):
                    out.append(f"  {tag}: 2b app_state record failed:\n{call['record_error']}")
            looks = (dig(line, "front", "samples") or []) + [dig(line, "enter", "front_before"), dig(line, "enter", "front_after"),
                                                             dig(line, "post", "front_after_click"), dig(line, "cover", "sample")]
            for look in looks:
                for key in ("os_focus_error", "z_error"):
                    if dig(look, "os", key):
                        out.append(f"  {tag}: 2b look '{look.get('label')}' {key}:\n{look['os'][key]}")
            errors = dig(line, "drag", "remedy", "drop_source", "errors")
            for text in errors or []:
                out.append(f"  {tag}: exception inside the ctypes drop source:\n{text}")
    if len(out) == 1:
        out.append("  (none)")
    return out + [""]


# ------------------------------------------------------------------------------------------------------------------- main

def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", help="folder for results_<variant>.jsonl, table.txt and the screenshots")
    parser.add_argument("--variants", default=",".join(PLAN), help="comma list out of " + ",".join(PLAN))
    parser.add_argument("--rows", help="the same rows for every variant of this run: row:attempts[,row:attempts...] - rows out of "
                        + ",".join(ROW_BROWSER))
    parser.add_argument("--render", metavar="DIR", help="only re-render the table from DIR/results_*.jsonl")
    parser.add_argument("--error-path", metavar="FILE", help=argparse.SUPPRESS)
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--variant", help=argparse.SUPPRESS)
    parser.add_argument("--work", help=argparse.SUPPRESS)
    parser.add_argument("--clip-info", help=argparse.SUPPRESS)
    parser.add_argument("--limit", type=int, default=600, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    args.variants = [name for name in args.variants.split(",") if name]
    for name in args.variants + ([args.variant] if args.variant else []):
        if name not in PLAN:
            parser.error(f"unknown variant {name!r}")
    rows = []
    for part in (args.rows or "").split(","):
        if not part:
            continue
        name, _colon, count = part.partition(":")
        if name not in ROW_BROWSER or not count.isdigit() or int(count) < 1:
            parser.error(f"--rows: {part!r} is not row:attempts with a row out of {','.join(ROW_BROWSER)}")
        rows.append((name, int(count)))
    args.rows = tuple(rows) or None
    if not args.render and not args.out and not args.error_path:
        parser.error("--out is required")
    return args


def main(argv=None):
    args = parse_args(argv)
    if args.render:
        apc.setup_streams()
        folder = os.path.abspath(args.render)
        exits = {}
        if os.path.isfile(os.path.join(folder, "exits.json")):
            with open(os.path.join(folder, "exits.json"), encoding="utf-8") as handle:
                exits = json.load(handle)
        say(render_table(*load_results(folder), exits, load_extra(folder)))
        return 0
    if sys.platform != "win32":
        print("app_drag_probe.py measures Windows drags: it runs only on Windows (the CI runner).", file=sys.stderr)
        return 2
    if args.error_path:
        return error_path_main(args)
    if args.child:
        try:
            child_main(args)
        except BaseException:
            traceback.print_exc()
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(1)
    return parent_main(args)


if __name__ == "__main__":
    sys.exit(main())
