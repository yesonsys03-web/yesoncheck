#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Shared harness for diagnostic probes that drive the REAL app on a real Windows desktop (the GitHub-hosted runner).

Lives only on the diagnostic branch (never merged). A probe script (ci/app_drag_probe.py is the first one) uses it like this:

  parent process   make_clip() once, then per run: prepare_work() + isolated_environment() and start itself again as a child
  child process    AppSession(work) -> the app's own QApplication settings + the real yesoncheck VideoPlayer, in this process,
                   under Qt platform "windows"; then a helper thread drives real input (SendInput) while the GUI thread runs

What it offers:
  isolation    prepare_work / isolated_environment / check_isolated: temp HOME, USERPROFILE, LOCALAPPDATA, APPDATA, shared
               config folder and window-record folder (the rules of ci/screenshot_check.py, with platform "windows")
  media        make_clip: a synthetic clip drawn with cv2 (shapes + frame number), encoded by the vendored ffmpeg (H.264 mp4)
  app          AppSession: player, bridge (run a function on the GUI thread), tick counters, dialog guards, captured app log
  input        glide / click / press_key on top of drop_probe.Win32 (SendInput - works while the GUI thread is in a modal loop)
  geometry     widget_rect_px / center / describe_widget (widget introspection -> physical screen pixels)
  recorders    InputRecorder (which widget received mouse/key events), DropRecorder (drag events a widget saw), Ticks
  desktop      capture_desktop (BitBlt with CAPTUREBLT: layered windows such as drag images are in the picture; the cursor
               only when asked), cursor_info, crop_bgra / save_png / changed_box, windows_at (top-level windows under a
               point), foreground window
  browsers     find_browsers / launch_browser / locate_browser / stop_browser (Edge, Chrome in --app mode on a local page)

ci/drop_probe.py (phase 1) is imported as is for Win32, the page, the page-event log and gui_call.
Everything is synthetic: drawn frames, invented file names, the runner's own desktop.
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import traceback
import types
from ctypes import wintypes

CI_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(CI_DIR)
for _folder in (ROOT, CI_DIR):
    if _folder not in sys.path:
        sys.path.insert(0, _folder)

import drop_probe as dp             # noqa: E402  (phase 1 script, kept as is)
import screenshot_check as sc       # noqa: E402  (isolation rules, dialog guards)

CLIP_NAME = "EP101_SC001_TK1.mp4"   # invented
CLIP_SIZE = (640, 360)
CLIP_FPS = 24
CLIP_SECONDS = 60
ISOLATED_NAMES = ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA")
ORIGINAL_PREFIX = "APP_PROBE_ORIGINAL_"     # the parent's values of ISOLATED_NAMES, for the browsers
READY_TIMEOUT_S = 60.0

_raw_out = sys.stdout


# ------------------------------------------------------------------------------------------------------------------- output

def setup_streams():
    """UTF-8 on both streams; remember the real stdout so say() never goes through the app-log capture."""
    global _raw_out
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    _raw_out = sys.stdout


def say(*parts):
    print(*parts, file=_raw_out, flush=True)


class LineCapture:
    """Tee for sys.stdout / sys.stderr: everything still reaches the real stream; complete lines are kept with a time and the
    stream name, so a probe can quote what the app printed during one attempt."""

    class _Tee:
        def __init__(self, owner, name, stream):
            self._owner = owner
            self._name = name
            self._stream = stream
            self._pending = ""

        def write(self, text):
            self._stream.write(text)
            with self._owner._lock:
                self._pending += text
                while "\n" in self._pending:
                    line, self._pending = self._pending.split("\n", 1)
                    self._owner.lines.append((time.monotonic(), self._name, line))
            return len(text)

        def flush(self):
            self._stream.flush()

        def __getattr__(self, name):
            return getattr(self._stream, name)

    def __init__(self):
        self._lock = threading.Lock()
        self.lines = []

    def install(self):
        sys.stdout = self._Tee(self, "out", sys.stdout)
        sys.stderr = self._Tee(self, "err", sys.stderr)

    def mark(self):
        with self._lock:
            return len(self.lines)

    def since(self, mark, stream=None, prefix=None):
        with self._lock:
            rows = self.lines[mark:]
        return [text for _t, name, text in rows
                if (stream is None or name == stream) and (prefix is None or text.startswith(prefix))]

    def rows(self):
        """Every complete line so far: [(time.monotonic() when it was written, "out" | "err", text)]."""
        with self._lock:
            return list(self.lines)


# ---------------------------------------------------------------------------------------------------------------- isolation

def prepare_work(work, clip):
    """One run's temp folders (home, shared config with an empty work_paths.json, window records, media) -> the clip's copy."""
    sc.prepare_scene_folder(work, os.path.dirname(clip), [os.path.basename(clip)])
    for tail in (("AppData", "Local"), ("AppData", "Roaming")):
        os.makedirs(os.path.join(work, "home", *tail))
    return os.path.join(work, "media", os.path.basename(clip))


def isolated_environment(work, platform="windows"):
    """Environment for the child that runs the app: ci/screenshot_check.py's isolation, but on the real desktop (platform
    "windows"), APPDATA isolated too, and the parent's own values kept under ORIGINAL_PREFIX for the browsers.
    (platform="offscreen" exists for dry runs of the Qt-side code on another OS.)"""
    env = sc.child_environment(work, ROOT)
    env["QT_QPA_PLATFORM"] = platform
    env["APPDATA"] = os.path.join(work, "home", "AppData", "Roaming")
    env["PYTHONUNBUFFERED"] = "1"
    for name in ISOLATED_NAMES:
        if name in os.environ:
            env[ORIGINAL_PREFIX + name] = os.environ[name]
    return env


def check_isolated(work, platform="windows"):
    """Child side: fail at once when the app would read the real home or the real shared settings."""
    home = os.path.join(work, "home")
    expected = {
        "QT_QPA_PLATFORM": platform,
        "HOME": home,
        "USERPROFILE": home,
        "LOCALAPPDATA": os.path.join(home, "AppData", "Local"),
        "APPDATA": os.path.join(home, "AppData", "Roaming"),
        "YESONCHECK_CONFIG_DIR": os.path.join(work, "share", ".yesoncheck"),
        "YESONCHECK_INSTANCES_DIR": os.path.join(work, "instances"),
        "YESONCHECK_LANGUAGE": "ko",
    }
    for key, value in expected.items():
        if os.environ.get(key) != value:
            raise RuntimeError(f"isolation: {key}={os.environ.get(key)!r}, expected {value!r}")
    if os.path.expanduser("~") != home:
        raise RuntimeError(f"isolation: ~ is {os.path.expanduser('~')!r}, expected the temp home {home!r}")


def browser_environment():
    """Environment for Edge/Chrome started from the isolated child: the parent's own profile folders again, no app toggles."""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("YESONCHECK_") and not key.startswith("QT_") and not key.startswith(ORIGINAL_PREFIX)}
    for name in ISOLATED_NAMES:
        original = os.environ.get(ORIGINAL_PREFIX + name)
        if original is None:
            env.pop(name, None)
        else:
            env[name] = original
    return env


# -------------------------------------------------------------------------------------------------------------------- media

def make_clip(path, seconds=CLIP_SECONDS, fps=CLIP_FPS, size=CLIP_SIZE):
    """A synthetic clip: drawn shapes that move and the frame number in big digits (cv2), piped to the vendored ffmpeg as raw
    frames and encoded as H.264 mp4 (a keyframe every half second). Returns {frames, fps, size, bytes}."""
    import cv2
    import numpy as np

    width, height = size
    total = seconds * fps
    ramp = np.linspace(30, 90, width, dtype=np.uint8)
    background = np.empty((height, width, 3), np.uint8)
    background[:, :, 0] = ramp[None, :]
    background[:, :, 1] = 50
    background[:, :, 2] = ramp[None, ::-1]
    command = [sc.ffmpeg_path(ROOT), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}",
               "-framerate", str(fps), "-i", "pipe:0", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
               "-g", str(max(1, fps // 2)), path]
    errors_path = path + ".ffmpeg_stderr.txt"
    with open(errors_path, "wb") as errors:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=errors)
        broken = None
        try:
            for index in range(total):
                frame = background.copy()
                cv2.rectangle(frame, (40, 40), (width - 40, height - 40), (200, 200, 200), 2, cv2.LINE_AA)
                cv2.circle(frame, (70 + (index * 5) % (width - 140), height - 80), 26, (80, 220, 255), -1, cv2.LINE_AA)
                cv2.rectangle(frame, (60, 60), (60 + (index * 3) % 240 + 20, 90), (120, 230, 120), -1)
                cv2.putText(frame, f"{index + 1:04d}", (width // 2 - 120, height // 2 + 30), cv2.FONT_HERSHEY_SIMPLEX, 2.6,
                            (255, 255, 255), 6, cv2.LINE_AA)
                process.stdin.write(frame.tobytes())
            process.stdin.close()
        except (BrokenPipeError, OSError) as exc:      # ffmpeg ended early: its own message is in the stderr file (raised below)
            broken = exc
        code = process.wait(timeout=600)
    with open(errors_path, "rb") as handle:
        stderr_text = handle.read().decode("utf-8", "replace")
    if code != 0 or broken is not None:
        raise RuntimeError(f"ffmpeg could not make the clip (exit code {code}, pipe error {broken!r}).\ncommand: {command}\n"
                           f"stderr:\n{stderr_text}")
    os.remove(errors_path)
    return {"frames": total, "fps": fps, "size": [width, height], "bytes": os.path.getsize(path)}


# ---------------------------------------------------------------------------------------------------------------- Win32 bits

class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                ("hbmMask", ctypes.c_void_p), ("hbmColor", ctypes.c_void_p)]


class BITMAP(ctypes.Structure):
    _fields_ = [("bmType", wintypes.LONG), ("bmWidth", wintypes.LONG), ("bmHeight", wintypes.LONG),
                ("bmWidthBytes", wintypes.LONG), ("bmPlanes", wintypes.WORD), ("bmBitsPixel", wintypes.WORD),
                ("bmBits", ctypes.c_void_p)]


def extend_win32(win):
    """Prototypes this harness needs beyond drop_probe.Win32."""
    void_p, c_long, c_int = ctypes.c_void_p, ctypes.c_long, ctypes.c_int
    dp._proto(win.user32, "GetForegroundWindow", void_p)
    dp._proto(win.user32, "GetCapture", void_p)
    dp._proto(win.user32, "PostMessageW", wintypes.BOOL, void_p, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    dp._proto(win.user32, "GetIconInfo", wintypes.BOOL, void_p, ctypes.POINTER(ICONINFO))
    dp._proto(win.user32, "ScreenToClient", wintypes.BOOL, void_p, ctypes.POINTER(wintypes.POINT))
    dp._proto(win.gdi32, "GetObjectW", c_int, void_p, c_int, void_p)
    dp._proto(win.gdi32, "CreateDIBSection", void_p, void_p, ctypes.POINTER(dp.BITMAPINFO), wintypes.UINT,
              ctypes.POINTER(void_p), void_p, wintypes.DWORD)
    dp._proto(win.ole32, "CoCreateInstance", c_long, void_p, void_p, wintypes.DWORD, void_p, ctypes.POINTER(void_p))
    return win


def window_brief(info, own_pid=None, pids=None):
    """One short dict for a drop_probe window_info(): class, title, rect, size and whose process it is."""
    if info is None:
        return None
    left, top, right, bottom = info["rect"]
    owner = "app" if info["pid"] == own_pid else (pids or {}).get(info["pid"], f"pid {info['pid']}")
    return {"class": info["class"], "title": info["title"][:60], "rect": info["rect"], "size": [right - left, bottom - top],
            "owner": owner}


def windows_at(win, point, own_pid=None, pids=None):
    """Visible top-level windows whose rectangle holds the point, in z-order (EnumWindows order: topmost first)."""
    x, y = point
    found = []
    for info in win.top_windows():
        left, top, right, bottom = info["rect"]
        if info["visible"] and left <= x < right and top <= y < bottom:
            found.append(window_brief(info, own_pid, pids))
    return found


def foreground(win, own_pid=None, pids=None):
    return window_brief(win.window_info(win.user32.GetForegroundWindow()), own_pid, pids)


def point_owner(win, point, own_pid=None, pids=None):
    """Who is under the point according to WindowFromPoint: 'app' / a browser name / 'pid N', with the window classes."""
    found = win.describe_point(*point)
    window, root = found["window"], found["root"]
    if window is None or root is None:
        return {"owner": None, "text": "no window at this point"}
    owner = "app" if root["pid"] == own_pid else (pids or {}).get(root["pid"], f"pid {root['pid']}")
    return {"owner": owner, "text": f"{window['class']} in {root['class']} ({owner}) {root['title'][:40]!r}"}


def cursor_info(win):
    """The mouse cursor now: {showing, pos, handle, hotspot, size} (size = the cursor bitmap's pixels - a drag that bakes its
    picture into the cursor, as Qt's does, shows up here as a large cursor). Callable from any thread."""
    info = dp.CURSORINFO(cbSize=ctypes.sizeof(dp.CURSORINFO))
    if not win.user32.GetCursorInfo(ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    result = {"showing": bool(info.flags & win.CURSOR_SHOWING), "pos": [info.ptScreenPos.x, info.ptScreenPos.y],
              "handle": info.hCursor, "hotspot": None, "size": None}
    if not info.hCursor:
        return result
    icon = ICONINFO()
    if not win.user32.GetIconInfo(info.hCursor, ctypes.byref(icon)):
        result["icon_error"] = str(ctypes.WinError(ctypes.get_last_error()))
        return result
    try:
        result["hotspot"] = [icon.xHotspot, icon.yHotspot]
        bitmap = BITMAP()
        source = icon.hbmColor or icon.hbmMask
        if source and win.gdi32.GetObjectW(source, ctypes.sizeof(BITMAP), ctypes.byref(bitmap)):
            # a monochrome cursor has no colour bitmap: its mask holds two pictures, one above the other
            result["size"] = [bitmap.bmWidth, bitmap.bmHeight if icon.hbmColor else bitmap.bmHeight // 2]
    finally:
        for handle in (icon.hbmMask, icon.hbmColor):
            if handle:
                win.gdi32.DeleteObject(handle)
    return result


def capture_desktop(win, cursor=False):
    """The whole primary screen -> (width, height, BGRA bytes top-down, cursor_info). BitBlt with CAPTUREBLT: layered windows
    (shell drag images, translucent overlays) are in the picture. The mouse cursor is NOT part of what BitBlt copies; with
    cursor=True the current cursor shape is drawn in at its position (hot spot honoured). Callable from any thread - also while
    the GUI thread sits inside a drag."""
    u, g = win.user32, win.gdi32
    w, h = win.screen_w, win.screen_h
    pointer = cursor_info(win)
    screen = u.GetDC(None)
    if not screen:
        raise OSError("GetDC(NULL) failed")
    memory = g.CreateCompatibleDC(screen)
    bitmap = g.CreateCompatibleBitmap(screen, w, h)
    try:
        previous = g.SelectObject(memory, bitmap)
        if not g.BitBlt(memory, 0, 0, w, h, screen, 0, 0, win.SRCCOPY | win.CAPTUREBLT):
            raise ctypes.WinError(ctypes.get_last_error())
        if cursor and pointer["showing"] and pointer["handle"]:
            hot_x, hot_y = pointer["hotspot"] or (0, 0)
            u.DrawIconEx(memory, pointer["pos"][0] - hot_x, pointer["pos"][1] - hot_y, pointer["handle"], 0, 0, 0, None,
                         win.DI_NORMAL)
        g.SelectObject(memory, previous)
        header = dp.BITMAPINFO()
        header.bmiHeader = dp.BITMAPINFOHEADER(ctypes.sizeof(dp.BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        pixels = ctypes.create_string_buffer(w * h * 4)
        if g.GetDIBits(memory, bitmap, 0, h, pixels, ctypes.byref(header), 0) != h:
            raise OSError("GetDIBits did not return every scan line")
    finally:
        g.DeleteObject(bitmap)
        g.DeleteDC(memory)
        u.ReleaseDC(None, screen)
    return w, h, pixels.raw, pointer


def crop_box(width, height, center, size):
    """[left, top, right, bottom] of a size=(w, h) box around center, moved to lie inside the picture."""
    w, h = min(size[0], width), min(size[1], height)
    left = max(0, min(width - w, center[0] - w // 2))
    top = max(0, min(height - h, center[1] - h // 2))
    return [left, top, left + w, top + h]


def crop_bgra(bgra, width, box):
    """The box of a top-down BGRA picture -> (w, h, bytes)."""
    left, top, right, bottom = box
    rows = [bgra[(y * width + left) * 4:(y * width + right) * 4] for y in range(top, bottom)]
    return right - left, bottom - top, b"".join(rows)


def save_png(path, width, height, bgra):
    dp.write_png(path, width, height, bgra)


def changed_box(first, second, width, height, threshold=24):
    """Where two same-size BGRA pictures differ by more than threshold in some colour channel:
    {pixels, box [left, top, right, bottom]} or {pixels: 0, box: None} (numpy)."""
    import numpy as np

    a = np.frombuffer(first, dtype=np.uint8).reshape(height, width, 4)[:, :, :3].astype(np.int16)
    b = np.frombuffer(second, dtype=np.uint8).reshape(height, width, 4)[:, :, :3].astype(np.int16)
    changed = (np.abs(a - b) > threshold).any(axis=2)
    count = int(changed.sum())
    if count == 0:
        return {"pixels": 0, "box": None}
    ys, xs = np.nonzero(changed)
    return {"pixels": count, "box": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]}


# -------------------------------------------------------------------------------------------------------------------- input

def glide(win, start, end, seconds=0.4, steps=24):
    """Stepped absolute moves from start to end (real SendInput moves)."""
    (x0, y0), (x1, y1) = start, end
    for step in range(1, steps + 1):
        win.move_to(x0 + (x1 - x0) * step // steps, y0 + (y1 - y0) * step // steps)
        time.sleep(seconds / steps)


def click(win, point, hold=0.07, settle=0.15):
    """Move to the point, wait, press and release the left button there."""
    win.move_to(*point)
    time.sleep(settle)
    win.left_down()
    time.sleep(hold)
    win.left_up()


def press_key(win, vk):
    for flags in (0, win.KEYEVENTF_KEYUP):
        item = dp.INPUT(type=win.INPUT_KEYBOARD)
        item.u.ki = dp.KEYBDINPUT(vk, 0, flags, 0, 0)
        win._send(item)


# ----------------------------------------------------------------------------------------------------------------- geometry

def describe_widget(widget):
    """'Class#objectName' (+ the window it is in) - None stays None."""
    if widget is None:
        return None
    try:
        text = type(widget).__name__ + (f"#{widget.objectName()}" if widget.objectName() else "")
        if getattr(widget, "isWidgetType", lambda: False)() and not widget.isWindow():
            top = widget.window()
            text += f" in {type(top).__name__}" + (f"#{top.objectName()}" if top.objectName() else "")
        return text
    except RuntimeError as exc:         # the C++ object is gone
        return f"<deleted {type(widget).__name__}: {exc}>"


def widget_rect_px(widget):
    """A widget's rectangle in physical screen pixels [left, top, right, bottom] (GUI thread). Qt's global coordinates are
    logical; they are scaled by the widget's screen factor around that screen's origin (exact on the primary screen)."""
    from PyQt5.QtCore import QPoint

    top_left = widget.mapToGlobal(QPoint(0, 0))
    handle = widget.window().windowHandle()
    screen = handle.screen() if handle is not None else None
    if screen is None:
        from PyQt5.QtGui import QGuiApplication
        screen = QGuiApplication.primaryScreen()
    ratio = screen.devicePixelRatio()
    origin = screen.geometry().topLeft()
    left = origin.x() + (top_left.x() - origin.x()) * ratio
    top = origin.y() + (top_left.y() - origin.y()) * ratio
    return [round(left), round(top), round(left + widget.width() * ratio), round(top + widget.height() * ratio)]


def center(rect):
    return [(rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2]


# ------------------------------------------------------------------------------------------------------------ Qt-side pieces

def build_qt():
    """Qt classes of the harness (PyQt5 is imported here, in the child, after the platform is decided)."""
    from PyQt5.QtCore import QEvent, QObject, Qt, QTimer, pyqtSignal
    from PyQt5.QtWidgets import QApplication

    from yesoncheck import screenshot_files

    class Bridge(QObject):
        """bridge.run.emit(function) from any thread -> function() on the GUI thread (queued). Use with drop_probe.gui_call."""
        run = pyqtSignal(object)

        def __init__(self):
            super().__init__()
            self.run.connect(self._run, Qt.QueuedConnection)

        def _run(self, function):
            function()                      # gui_call's wrapper: never raises

    class Ticks(QObject):
        """Two 20 ms timers on the GUI thread, each appending the time of every tick: 'coarse' (Qt's default timer type - on
        Windows a WM_TIMER of the dispatcher's hidden window) and 'precise' (Qt.PreciseTimer - a multimedia timer whose ticks
        are posted to that window). How many ticks fall in an interval says whether the GUI thread's Qt timers ran then."""
        INTERVAL_MS = 20

        def __init__(self):
            super().__init__()
            self.times = {"coarse": [], "precise": []}
            self._timers = []
            for name, kind in (("coarse", Qt.CoarseTimer), ("precise", Qt.PreciseTimer)):
                timer = QTimer(self)
                timer.setTimerType(kind)
                timer.setInterval(self.INTERVAL_MS)
                timer.timeout.connect(lambda name=name: self.times[name].append(time.monotonic()))
                timer.start()
                self._timers.append(timer)

        def counts(self):
            return {name: len(times) for name, times in self.times.items()}

        def between(self, start, end):
            """Per timer: ticks inside [start, end] and the longest gap between neighbours (the ends count) in ms."""
            result = {}
            for name, times in self.times.items():
                inside = [t for t in list(times) if start <= t <= end]
                edges = [start] + inside + [end]
                result[name] = {"ticks": len(inside),
                                "max_gap_ms": round(max(b - a for a, b in zip(edges, edges[1:])) * 1000)}
            return result

    MOUSE = {QEvent.MouseButtonPress: "press", QEvent.MouseButtonRelease: "release", QEvent.MouseButtonDblClick: "dblclick",
             QEvent.MouseMove: "move"}
    OTHER = {QEvent.Enter: "enter", QEvent.Leave: "leave", QEvent.KeyPress: "keypress", QEvent.KeyRelease: "keyrelease",
             QEvent.WindowActivate: "window_activate", QEvent.WindowDeactivate: "window_deactivate"}

    class InputRecorder(QObject):
        """Application-wide event filter that only records (never consumes): mouse press/release/double-click, the first
        mouse moves, enter/leave, key presses and window (de)activation - with the receiver. Install it only for the phase to
        be observed: a Python filter on every event of the application costs time."""
        MAX_MOVES = 12

        def __init__(self):
            super().__init__()
            self.events = []
            self._moves = 0
            self._started = time.monotonic()
            self._installed = False

        def install(self):
            self.events = []
            self._moves = 0
            self._started = time.monotonic()
            if not self._installed:
                QApplication.instance().installEventFilter(self)
                self._installed = True

        def remove(self):
            if self._installed:
                QApplication.instance().removeEventFilter(self)
                self._installed = False
            return list(self.events)

        def eventFilter(self, watched, event):      # noqa: N802 (Qt name)
            try:                                    # an exception leaving a PyQt5 virtual ends the process
                kind = event.type()
                name = MOUSE.get(kind)
                if name is not None:
                    if name == "move":
                        if not watched.isWidgetType():
                            return False
                        self._moves += 1
                        if self._moves > self.MAX_MOVES:
                            return False
                    self.events.append({"ms": round((time.monotonic() - self._started) * 1000), "event": name,
                                        "to": describe_widget(watched), "widget": watched.isWidgetType(),
                                        "spontaneous": event.spontaneous(), "button": int(event.button()),
                                        "buttons": int(event.buttons())})
                    return False
                name = OTHER.get(kind)
                if name is not None and (watched.isWidgetType() or name.startswith("key")):
                    entry = {"ms": round((time.monotonic() - self._started) * 1000), "event": name,
                             "to": describe_widget(watched), "widget": watched.isWidgetType()}
                    if name.startswith("key"):
                        entry["key"] = int(event.key())
                    self.events.append(entry)
            except BaseException:
                traceback.print_exc()
            return False

    DRAG = {QEvent.DragEnter: "dragenter", QEvent.DragMove: "dragmove", QEvent.DragLeave: "dragleave", QEvent.Drop: "drop"}

    class DropRecorder(QObject):
        """Event filter for the widgets that take drops: records (never consumes) what drag events each one saw - the mime
        formats, what the app's own check screenshot_files.is_own_drag says for those formats at that moment, and the bare
        'this app is dragging' flag (is_own_drag of an empty list). Consecutive drag-moves on one widget are counted."""

        def __init__(self):
            super().__init__()
            self.events = []

        def watch(self, widgets):
            for widget in widgets:
                widget.installEventFilter(self)

        def take(self):
            events, self.events = self.events, []
            return events

        def eventFilter(self, watched, event):      # noqa: N802 (Qt name)
            try:
                name = DRAG.get(event.type())
                if name is None:
                    return False
                where = describe_widget(watched)
                if name == "dragmove" and self.events and self.events[-1]["event"] == "dragmove" \
                        and self.events[-1]["on"] == where:
                    self.events[-1]["count"] += 1
                    return False
                entry = {"event": name, "on": where}
                if name == "dragmove":
                    entry["count"] = 1
                if name != "dragleave":
                    formats = [str(f) for f in event.mimeData().formats()]
                    entry["formats"] = formats
                    entry["is_own_drag(formats)"] = screenshot_files.is_own_drag(formats)
                entry["own_drag_flag"] = screenshot_files.is_own_drag([])
                self.events.append(entry)
            except BaseException:
                traceback.print_exc()
            return False

    return types.SimpleNamespace(Bridge=Bridge, Ticks=Ticks, InputRecorder=InputRecorder, DropRecorder=DropRecorder)


# -------------------------------------------------------------------------------------------------------------- the real app

class AppSession:
    """The real app in this (isolated child) process: QApplication from the app's own create_application (its high-DPI
    settings), the startup settings a Windows launch reads, the real VideoPlayer - plus what a probe needs around it."""

    def __init__(self, work, name="app_probe", platform="windows", win=None, qt_messages=False):
        """platform / win exist for dry runs on another OS (offscreen + a stand-in for drop_probe.Win32); a probe run uses
        the defaults: the real desktop and the real Win32 calls.
        qt_messages: install the app's own Qt message handler (yesoncheck.qt_messages.install - what the built app does when
        it sets up its log) before the QApplication exists: Qt's C++ warnings then come as "[Qt 경고] ..." lines on
        sys.stderr, where LineCapture sees them (without it they go to the C runtime's stderr: the CI log only)."""
        check_isolated(work, platform)
        self.work = work
        self.capture = LineCapture()
        self.capture.install()
        self.unhandled = []                     # tracebacks of exceptions that reached sys.excepthook (PyQt slots, ...)
        sys.excepthook = self._excepthook       # like the built app: an exception in a slot is reported, the app goes on
        import yesoncheck

        if not os.path.realpath(yesoncheck.__file__).startswith(os.path.realpath(ROOT) + os.sep):
            raise RuntimeError(f"imported another yesoncheck: {yesoncheck.__file__} (expected under {ROOT})")
        from yesoncheck import app as yc_app

        if qt_messages:
            from yesoncheck import qt_messages as yc_qt_messages

            yc_qt_messages.install()
        self.qapp = yc_app.create_application([name])
        # after Qt: the process DPI awareness is the one Qt chose, as in the real app
        self.win = extend_win32(dp.Win32()) if win is None else win
        sc.isolate_harmony()
        self.dialogs = sc.install_dialog_guards()       # message boxes are recorded, never shown
        yc_app.load_language()
        yc_app.load_display_renderer()
        yc_app.load_slider_thumbnails()
        yc_app.load_downscale_filter()
        from yesoncheck.main_window import VideoPlayer

        self.player = VideoPlayer()
        self.qt = build_qt()
        self.bridge = self.qt.Bridge()
        self.ticks = self.qt.Ticks()
        self.pid = os.getpid()

    def _excepthook(self, exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        self.unhandled.append(text)
        print("[app_probe] unhandled exception (sys.excepthook):\n" + text, file=sys.stderr, flush=True)

    def pump(self, seconds):
        sc.pump(self.qapp, seconds)

    def show_player(self, x, y, width, height):
        """Place and show the player (logical px), let it settle -> its real window rectangle in physical px."""
        self.player.move(x, y)
        self.player.resize(width, height)
        self.player.show()
        self.pump(1.0)
        return self.win.window_info(int(self.player.winId()))["rect"]

    def call(self, function, what, timeout=20.0):
        """Run function() on the GUI thread from the driver thread and return its value (TimeoutError when it does not answer)."""
        return dp.gui_call(self.bridge, function, what, timeout)

    def ping_ms(self, timeout):
        """How long a queued call takes to reach the GUI thread - None when it did not run within timeout seconds."""
        done = threading.Event()
        started = time.monotonic()
        box = {}

        def reached():
            box["t"] = time.monotonic()
            done.set()

        self.bridge.run.emit(reached)
        if not done.wait(timeout):
            return None
        return round((box["t"] - started) * 1000)

    def environment(self):
        from PyQt5.QtCore import PYQT_VERSION_STR, QT_VERSION_STR
        from PyQt5.QtGui import QGuiApplication

        screen = self.qapp.primaryScreen()
        geometry = screen.geometry()
        policy = QGuiApplication.highDpiScaleFactorRoundingPolicy()
        return dict(self.win.environment(), python=sys.version.split()[0], windows=list(sys.getwindowsversion()[:3]),
                    PyQt5=PYQT_VERSION_STR, Qt=QT_VERSION_STR, qt_platform=self.qapp.platformName(),
                    qt_screen=[geometry.x(), geometry.y(), geometry.width(), geometry.height()],
                    qt_device_pixel_ratio=screen.devicePixelRatio(), qt_logical_dpi=screen.logicalDotsPerInch(),
                    qt_rounding_policy=str(getattr(policy, "name", policy)), screens=len(self.qapp.screens()))


# ----------------------------------------------------------------------------------------------------------------- browsers

BROWSER_PLACES = {
    "edge": [("ProgramFiles(x86)", r"Microsoft\Edge\Application\msedge.exe"),
             ("ProgramFiles", r"Microsoft\Edge\Application\msedge.exe")],
    "chrome": [("ProgramFiles", r"Google\Chrome\Application\chrome.exe"),
               ("ProgramFiles(x86)", r"Google\Chrome\Application\chrome.exe")],
}


def find_browser(name):
    paths = [os.path.join(os.environ[base], tail) for base, tail in BROWSER_PLACES[name] if os.environ.get(base)]
    exe = next((path for path in paths if os.path.isfile(path)), None)
    say(f"[browser] {name}: {exe or 'not installed (looked in ' + ', '.join(paths) + ')'}")
    return exe


def hide_edge_first_run():
    """HKLM policy HideFirstRunExperience=1 for Edge. Not being able to write it is printed and the probe goes on: whether
    first-run UI got in the way shows in the screenshots and in what is under the target point."""
    import winreg

    try:
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Edge", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "HideFirstRunExperience", 0, winreg.REG_DWORD, 1)
        say("[browser] edge: policy HideFirstRunExperience=1 written")
    except OSError:
        say("[browser] edge: could not write the HideFirstRunExperience policy - going on without it:")
        traceback.print_exc()
        sys.stderr.flush()


def launch_browser(name, exe, port, rect, profile_dir, stderr_path):
    """Start the browser in --app mode on the local drop page (drop_probe's page) with a fresh profile."""
    if name == "edge":
        hide_edge_first_run()
    x, y, w, h = rect
    url = f"http://127.0.0.1:{port}/?browser={name}"
    command = [exe, f"--app={url}", f"--user-data-dir={profile_dir}", "--no-first-run", "--no-default-browser-check",
               f"--window-position={x},{y}", f"--window-size={w},{h}", "--disable-sync", "--disable-background-networking",
               "--disable-component-update", "--disable-default-apps", "--disable-extensions", "--disable-popup-blocking",
               "--disable-search-engine-choice-screen", "--disable-features=Translate", "--disable-gpu"]
    say(f"[browser] {name}: launching {' '.join(command)}")
    errors = open(stderr_path, "wb")
    return subprocess.Popen(command, stdout=errors, stderr=errors, stdin=subprocess.DEVNULL, env=browser_environment())


def stop_browser(name, process):
    done = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, text=True, errors="replace")
    say(f"[browser] {name}: taskkill /PID {process.pid} /T /F -> {done.returncode} {(done.stdout + done.stderr).strip()[:300]}")
    try:
        process.wait(10)
    except subprocess.TimeoutExpired:
        say(f"[browser] {name}: process {process.pid} still alive 10s after taskkill")


def locate_browser(win, name, process, rect):
    """The browser's real window (by process id; the page title is the cross-check), moved to rect when it is elsewhere ->
    {window, area (the page's render widget), point (centre of the page area: where to drop)}."""
    title = f"drop-probe-{name}"
    deadline = time.monotonic() + 15.0
    while True:
        windows = [w for w in win.top_windows()
                   if w["visible"] and w["class"].startswith("Chrome_WidgetWin") and (w["pid"] == process.pid or title in w["title"])
                   and w["rect"][2] - w["rect"][0] > 100 and w["rect"][3] - w["rect"][1] > 100]
        if windows or time.monotonic() > deadline:
            break
        time.sleep(0.25)
    if not windows:
        visible = [w for w in win.top_windows() if w["visible"] and w["title"]]
        raise RuntimeError(f"no visible Chrome_WidgetWin window of pid {process.pid} or titled '{title}' within 15s; "
                           f"visible titled windows: {json.dumps(visible, ensure_ascii=False)}")
    window = max(windows, key=lambda w: (title in w["title"], (w["rect"][2] - w["rect"][0]) * (w["rect"][3] - w["rect"][1])))
    x, y, w, h = rect
    planned = [x, y, x + w, y + h]
    if max(abs(a - b) for a, b in zip(window["rect"], planned)) > 12:
        say(f"[browser] {name}: window is at {window['rect']}, asked {planned} - moving it with SetWindowPos")
        win.place_window(window["hwnd"], x, y, w, h)
        time.sleep(0.7)
        window = win.window_info(window["hwnd"])
    children = [c for c in win.child_windows(window["hwnd"]) if c["class"] == "Chrome_RenderWidgetHostHWND" and c["visible"]]
    area = max(children, key=lambda c: (c["rect"][2] - c["rect"][0]) * (c["rect"][3] - c["rect"][1])) if children else window
    left, top, right, bottom = area["rect"]
    left, top = max(left, 0), max(top, 0)                   # a browser that refused the asked size may reach past the screen:
    right, bottom = min(right, win.screen_w), min(bottom, win.screen_h)     # the drop point is the centre of the part on screen
    if right - left < 60 or bottom - top < 60:
        raise RuntimeError(f"the page area of {name} is (almost) off the screen: {area['rect']} on {win.screen_w}x{win.screen_h}")
    point = [(left + right) // 2, (top + bottom) // 2 + (0 if children else 15)]
    say(f"[browser] {name}: window rect {window['rect']} (pid {window['pid']}, title {window['title']!r}); "
        f"page area {area['class']} {area['rect']}; drop point {point}")
    return {"window": window, "area": area, "point": point, "pid": window["pid"]}


def open_browser(win, log, name, port, rect, work, out):
    """find + launch + wait for the page's 'ready' + locate -> (process, target) or (process or None, reason text)."""
    exe = find_browser(name)
    if exe is None:
        return None, f"{name} is not installed"
    process = launch_browser(name, exe, port, rect, os.path.join(work, "profile_" + name),
                             os.path.join(out, f"browser_{name}_{os.getpid()}_stderr.log"))
    ready = log.wait_for(lambda event: event.get("kind") == "ready" and event.get("browser") == name, READY_TIMEOUT_S)
    if ready is None:
        return process, (f"{name}: the page did not report ready within {READY_TIMEOUT_S:.0f}s "
                         f"(browser process exit code so far: {process.poll()})")
    time.sleep(1.0)
    try:
        return process, locate_browser(win, name, process, rect)
    except RuntimeError as exc:
        return process, f"{name}: {exc}"
