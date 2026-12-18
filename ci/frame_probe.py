"""Phase 3 probe (diagnostic only - branch diag/windows-drop-probe, never merged): the PRODUCT's in-window screenshot frame,
measured with real input (SendInput) and desktop captures on a Windows runner.

    python ci/frame_probe.py --out DIR [--plan auto:move,auto:input,...]      parent: one isolated child per (mode, group)
    python ci/frame_probe.py --render DIR                                     the table again from a results folder

mode   auto     the product's default (in-window frame on Windows)
       overlay  YESONCHECK_SHOT_HOST=overlay (the product's own escape hatch: the frame as separate windows) - the baseline
group  move     P1 (frame is drawn in the player window), P2 (title-bar drags: does the frame stay on the picture?),
                P3 (resize drags, maximize / restore)
       input    P7 (keys, wheel, clicks), P6 + P11e (drag the frame out of the window and back), P6b (drop it on the side
                bar), P11b (S again), P11c (maximize button), P11d (phrase dialog), CLOSE_ESC (Esc closes the frame and
                deletes its widgets; S opens a new one)
       capture  P12d (copy with the app in front), P12c (drop on the own video), P4 (is the frame in the picture?)
       browser  P12a (drop on a browser page), P12b (click the frame afterwards), P11a (browser in front, click the frame)
       close    CLOSE_X (auto only, no child of this probe): the REAL app - python -m yesoncheck.app <clip>, the product's own
                launch() and exit path - driven from outside: S, a click in the frame, a real click on the title bar's X ->
                exit code, the app's own output, the windows it showed

Nothing here replaces product code: the recorders around player._screenshot_exec_drag, player._screenshot_grab,
windows_foreground.foreground_is_ours and the frame's activate / hide_overlays / show_again call the originals and only write
down what they saw. What the pictures say is read from the pictures alone: the frame is the
1 px pure-white rectangle outline, the video picture is located through the grey block of the synthetic clip (its edges with
sub-pixel interpolation; the picture rectangle follows from the known inset). Everything is synthetic; the app runs with an
isolated home (ci/app_probe_common.py)."""
import argparse
import collections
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
from ctypes import wintypes

import app_probe_common as apc
from app_probe_common import dp, say

MODES = ("auto", "overlay")
GROUPS = ("move", "input", "capture", "browser", "close")
DEFAULT_PLAN = ("auto:move,auto:input,auto:capture,auto:browser,overlay:move,overlay:input,overlay:capture,overlay:browser,"
                "auto:close")
LOG_PREFIX = "[스크린샷]"
COPY_WORD, SAVE_WORD = "복사함", "저장함"
IN_WINDOW_WORD, OVERLAY_WORD = "플레이어 창 안에 그림", "따로 된 창에 그림"
CLIP_W, CLIP_H, CLIP_FPS, CLIP_SECONDS = 640, 360, 24, 8
CLIP_BG, MARK, INSET = 60, 170, 32          # grey levels of the clip and the block's inset from every picture edge (clip px)
WHITE = 250
VK_RETURN, VK_ESCAPE, VK_SPACE, VK_CONTROL, VK_S, VK_E, VK_D = 0x0D, 0x1B, 0x20, 0x11, 0x53, 0x45, 0x44
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_WHEEL = 0x0008, 0x0010, 0x0800
SPI_GETDRAGFULLWINDOWS, SPI_SETDRAGFULLWINDOWS, SPIF_SENDCHANGE = 0x0026, 0x0025, 0x0002
WM_GETTITLEBARINFOEX, SMTO_ABORTIFHUNG = 0x033F, 0x0002
TITLE_MAXIMIZE, TITLE_CLOSE = 3, 5          # indexes of TITLEBARINFOEX.rgrect
STATE_UNUSABLE = 0x0001 | 0x8000 | 0x10000  # STATE_SYSTEM_UNAVAILABLE | INVISIBLE | OFFSCREEN
FRAME_WIDGET_NAMES = ("screenshotWindowHost", "shotToolbar", "shotNote")
CLEAN_LEVELS = 8                            # a grabbed picture is "free of the frame" up to this grey-level difference
APP_STATES = {0: "Suspended", 1: "Hidden", 2: "Inactive", 4: "Active"}
STARTUP_S = 150
GROUP_S = {"move": 240, "input": 480, "capture": 240, "browser": 360}
SETTLE_S = 0.4                              # the brief's "after 400 ms"


# ------------------------------------------------------------------------------------------------------------- the pictures

def make_pattern_clip(path):
    """Grey only: background CLIP_BG, one block of MARK inset by INSET px - nothing white, nothing that moves."""
    import numpy as np

    frame = np.full((CLIP_H, CLIP_W, 3), CLIP_BG, np.uint8)
    frame[INSET:CLIP_H - INSET, INSET:CLIP_W - INSET] = MARK
    command = [apc.sc.ffmpeg_path(apc.ROOT), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s",
               f"{CLIP_W}x{CLIP_H}", "-framerate", str(CLIP_FPS), "-i", "pipe:0", "-c:v", "libx264", "-preset", "veryfast",
               "-pix_fmt", "yuv420p", "-g", "12", path]
    done = subprocess.run(command, input=frame.tobytes() * (CLIP_FPS * CLIP_SECONDS), capture_output=True)
    if done.returncode != 0:
        raise RuntimeError(f"ffmpeg could not make the clip (exit code {done.returncode}).\ncommand: {command}\n"
                           f"stderr:\n{done.stderr.decode('utf-8', 'replace')}")
    return {"frames": CLIP_FPS * CLIP_SECONDS, "fps": CLIP_FPS, "size": [CLIP_W, CLIP_H], "bytes": os.path.getsize(path),
            "background": CLIP_BG, "block": MARK, "inset": INSET}


def runs(mask, min_len):
    """Horizontal runs of True at least min_len long -> [(row, start, end)] (end exclusive)."""
    import numpy as np

    height, width = mask.shape
    padded = np.zeros((height, width + 2), np.int8)
    padded[:, 1:-1] = mask
    step = np.diff(padded, axis=1)
    rows, starts = np.nonzero(step == 1)
    _rows, ends = np.nonzero(step == -1)
    keep = (ends - starts) >= min_len
    return list(zip(rows[keep].tolist(), starts[keep].tolist(), ends[keep].tolist()))


def thin_lines(mask, piece=20, span=40):
    """Horizontal lines one pixel thick -> [(row, start, end)]. A piece counts when the same stretch of the row above and of
    the row below is mostly not set; pieces of one row no more than 12 px apart are one line (the frame's handles - a dark
    10 px square with a white 8 px square in it - cut every border line at its middle and at both ends)."""
    by_row = collections.defaultdict(list)
    height = mask.shape[0]
    for row, start, end in runs(mask, piece):
        above = mask[row - 1, start:end].mean() if row > 0 else 0.0
        below = mask[row + 1, start:end].mean() if row + 1 < height else 0.0
        if above < 0.5 and below < 0.5:
            by_row[row].append((start, end))
    found = []
    for row, parts in by_row.items():
        parts.sort()
        current = list(parts[0])
        for start, end in parts[1:] + [(None, None)]:
            if start is not None and start - current[1] <= 12:
                current[1] = end
                continue
            if current[1] - current[0] >= span:
                found.append((row, current[0], current[1]))
            current = [start, end]
    return sorted(found)


def find_frames(img):
    """White 1 px rectangle outlines -> ([[left, top, right, bottom]] (right / bottom exclusive), thin horizontal lines,
    thin vertical lines). With the corner handles a border line starts 5 px after the corner and ends 5 px before the next."""
    mask = (img >= WHITE).all(axis=2)
    across = thin_lines(mask)
    down = thin_lines(mask.T)
    rects = []
    for index, (top, a1, b1) in enumerate(across):
        for bottom, a2, b2 in across[index + 1:]:
            if bottom - top < 30 or abs(a1 - a2) > 3 or abs(b1 - b2) > 3:
                continue
            lefts = [x for x, c, d in down if a1 - 8 <= x <= a1 + 1 and c <= top + 8 and d >= bottom - 8]
            rights = [x for x, c, d in down if b1 - 2 <= x <= b1 + 7 and c <= top + 8 and d >= bottom - 8]
            if lefts and rights:
                rects.append([min(lefts), top, max(rights) + 1, bottom + 1])
    return rects, len(across), len(down)


def _cross(block):
    """block: lines across an edge, each rising from the background to the grey block -> where they cross the half level
    (median over the lines; pixel centres are at index + 0.5), or None."""
    import numpy as np

    low, high = float(np.median(block[:, 0])), float(np.median(block[:, -1]))
    if high - low < 40:
        return None
    mid = (low + high) / 2
    above = block >= mid
    first = above.argmax(axis=1)
    lines = np.nonzero(above.any(axis=1) & (first > 0))[0]
    if len(lines) < 3:
        return None
    first = first[lines]
    before, after = block[lines, first - 1], block[lines, first]
    return float(np.median(first - 0.5 + (mid - before) / np.maximum(after - before, 1e-6)))


def find_marker(img):
    """The clip's grey block in a screen picture -> [left, top, right, bottom] with sub-pixel edges, or None."""
    import numpy as np

    grey = img.astype(np.int16)
    low, high = grey.min(axis=2), grey.max(axis=2)
    mask = (low >= MARK - 16) & (high <= MARK + 16) & (high - low <= 12)
    rows = runs(mask, 60)
    if not rows:
        return None
    (a, b), _count = collections.Counter((start, end) for _row, start, end in rows).most_common(1)[0]
    columns = [(x, c, d) for x, c, d in runs(mask.T, 40) if a <= x < b]
    if not columns:
        return None
    (c, d), _count = collections.Counter((start, end) for _x, start, end in columns).most_common(1)[0]
    height, width = mask.shape
    if a < 5 or c < 5 or b + 5 > width or d + 5 > height:
        return None
    luma = grey.sum(axis=2) / 3.0
    r0, r1 = c + (d - c) // 5, d - (d - c) // 5
    c0, c1 = a + (b - a) // 5, b - (b - a) // 5
    left = _cross(luma[r0:r1, a - 5:a + 4])
    right = _cross(luma[r0:r1, b - 4:b + 5][:, ::-1])
    top = _cross(luma[c - 5:c + 4, c0:c1].T)
    bottom = _cross(luma[d - 4:d + 5, c0:c1].T[:, ::-1])
    if None in (left, right, top, bottom):
        return None
    return [a - 5 + left, c - 5 + top, b + 5 - right, d + 5 - bottom]


def picture_from_marker(marker):
    left, top, right, bottom = marker
    sx, sy = (right - left) / (CLIP_W - 2 * INSET), (bottom - top) / (CLIP_H - 2 * INSET)
    return [left - INSET * sx, top - INSET * sy, right + INSET * sx, bottom + INSET * sy]


def analyse(raw, width, height):
    """One desktop capture -> {frames, lines, marker, picture, frame, d}: d = frame edges minus picture edges
    [left, top, right, bottom] in px for the white rectangle nearest to the picture (None when either is not found)."""
    import numpy as np

    img = np.frombuffer(raw, np.uint8).reshape(height, width, 4)[:, :, :3]
    frames, across, down = find_frames(img)
    marker = find_marker(img)
    found = {"frames": frames, "lines": [across, down], "marker": marker, "picture": None, "frame": None, "d": None}
    if marker is not None:
        picture = found["picture"] = picture_from_marker(marker)
        if frames:
            frame = found["frame"] = min(frames, key=lambda rect: sum(abs(p - q) for p, q in zip(rect, picture)))
            found["d"] = [frame[i] - picture[i] for i in range(4)]
    return found


def rounded(values, digits=2):
    return None if values is None else [round(float(v), digits) for v in values]


def save_sheet(path, shots, width, height, box, count=6):
    """A contact sheet: count captures (evenly spaced), each cropped to box, side by side."""
    import numpy as np

    if not shots:
        return None
    picks = sorted({round(i * (len(shots) - 1) / max(1, count - 1)) for i in range(count)})
    left, top, right, bottom = box
    tiles = []
    for index in picks:
        tile = np.frombuffer(shots[index]["raw"], np.uint8).reshape(height, width, 4)[top:bottom, left:right]
        tiles += [tile, np.full((tile.shape[0], 4, 4), 255, np.uint8)]
    sheet = np.ascontiguousarray(np.hstack(tiles[:-1]))
    apc.save_png(path, sheet.shape[1], sheet.shape[0], sheet.tobytes())
    return os.path.basename(path)


class Shots:
    """Desktop captures in a loop on their own thread (pure Win32: it also runs while the GUI thread sits in a modal loop)."""
    MIN_GAP_S = 0.012
    LIMIT = 150

    def __init__(self, win):
        self.win = win
        self.items = []
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self.items = []
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="probe-shots", daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set() and len(self.items) < self.LIMIT:
            before = time.monotonic()
            try:
                _w, _h, raw, pointer = apc.capture_desktop(self.win)
            except BaseException:
                self.items.append({"t": before, "error": traceback.format_exc()})
                return
            after = time.monotonic()
            self.items.append({"t": (before + after) / 2, "took_ms": (after - before) * 1000, "raw": raw,
                               "cursor": pointer["pos"]})
            rest = self.MIN_GAP_S - (time.monotonic() - before)
            if rest > 0:
                time.sleep(rest)

    def stop(self):
        self._stop.set()
        self._thread.join(10)
        errors = [item["error"] for item in self.items if "error" in item]
        if errors:
            raise RuntimeError("a desktop capture failed:\n" + errors[0])
        return self.items


def timing(shots):
    gaps = [(b["t"] - a["t"]) * 1000 for a, b in zip(shots, shots[1:])]
    if not gaps:
        return {"captures": len(shots)}
    ordered = sorted(gaps)
    return {"captures": len(shots), "interval_ms_median": round(ordered[len(ordered) // 2], 1),
            "interval_ms_max": round(ordered[-1], 1), "full": len(shots) >= Shots.LIMIT,
            "capture_ms_median": round(sorted(s["took_ms"] for s in shots)[len(shots) // 2], 1)}


# ------------------------------------------------------------------------------------------------------------------- input

def key_event(win, vk, up=False):
    item = dp.INPUT(type=win.INPUT_KEYBOARD)
    item.u.ki = dp.KEYBDINPUT(vk, 0, win.KEYEVENTF_KEYUP if up else 0, 0, 0)
    win._send(item)


def chord(win, modifier, vk):
    key_event(win, modifier)
    time.sleep(0.03)
    apc.press_key(win, vk)
    time.sleep(0.03)
    key_event(win, modifier, up=True)


def mouse_event(win, flags, data=0):
    item = dp.INPUT(type=win.INPUT_MOUSE)
    item.u.mi = dp.MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)
    win._send(item)


def right_click(win, point):
    win.move_to(*point)
    time.sleep(0.15)
    mouse_event(win, MOUSEEVENTF_RIGHTDOWN)
    time.sleep(0.07)
    mouse_event(win, MOUSEEVENTF_RIGHTUP)


def drag(win, start, end, seconds, steps=None, hold=0.1):
    win.move_to(*start)
    time.sleep(0.15)
    win.left_down()
    time.sleep(hold)
    apc.glide(win, start, end, seconds, steps or max(10, int(seconds / 0.0125)))
    time.sleep(0.06)
    win.left_up()


def title_point(rect):
    left, top, right, _bottom = rect
    return [min(left + 170, right - 160), max(top, 0) + 16]


class TITLEBARINFOEX(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcTitleBar", wintypes.RECT), ("rgstate", wintypes.DWORD * 6),
                ("rgrect", wintypes.RECT * 6)]


def title_button(hwnd, index):
    """Centre of a title-bar button as Windows itself reports it (WM_GETTITLEBARINFOEX) - None when Windows gives no usable
    rectangle for it (the caller then says so and uses its own estimate)."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SendMessageTimeoutW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.WPARAM, ctypes.c_void_p, wintypes.UINT,
                                           wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
    user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
    info = TITLEBARINFOEX()
    info.cbSize = ctypes.sizeof(info)
    answer = ctypes.c_size_t(0)
    if not user32.SendMessageTimeoutW(hwnd, WM_GETTITLEBARINFOEX, 0, ctypes.byref(info), SMTO_ABORTIFHUNG, 2000,
                                      ctypes.byref(answer)):
        return None
    rect = info.rgrect[index]
    if info.rgstate[index] & STATE_UNUSABLE or rect.right - rect.left < 8 or rect.bottom - rect.top < 8:
        return None
    return [(rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2]


def estimated_title_button(win, rect, index):
    """Where the button should be when Windows does not say: 46 px wide buttons, the window rectangle includes the 8 px
    invisible border on the right."""
    _left, top, right, _bottom = rect
    from_right = {TITLE_CLOSE: 23, TITLE_MAXIMIZE: 46 + 23}[index]
    return [min(right, win.screen_w + 8) - 8 - from_right, max(top, 0) + 14]


def qimage_rgb(image):
    """QImage -> (height, width, 3) uint8 RGB array (its own copy)."""
    import numpy as np
    from PyQt5.QtGui import QImage

    rgb = image.convertToFormat(QImage.Format_RGB888)
    pointer = rgb.constBits()
    pointer.setsize(rgb.byteCount())
    rows = np.frombuffer(pointer, np.uint8).reshape(rgb.height(), rgb.bytesPerLine())
    return rows[:, :rgb.width() * 3].reshape(rgb.height(), rgb.width(), 3).copy()


def compare_grab(got, reference):
    """Two lossless grabs of the same rectangle (RGB arrays): the largest difference overall and in the outer 2 px band -
    the place of the frame's border (1 px white outline + the dark line inside it)."""
    import numpy as np

    result = {"size": [int(got.shape[1]), int(got.shape[0])], "same_size": got.shape == reference.shape}
    if not result["same_size"]:
        return result
    diff = np.abs(got.astype(np.int16) - reference.astype(np.int16)).max(axis=2)
    band = np.ones(diff.shape, bool)
    band[2:-2, 2:-2] = False
    ys, xs = np.nonzero(diff > CLEAN_LEVELS)
    result.update(max_diff=int(diff.max()), pixels_differing=int((diff > 0).sum()),
                  band2_max_diff=int(diff[band].max()), band2_pixels_differing=int((diff[band] > 0).sum()),
                  inner_max_diff=int(diff[~band].max()) if (~band).any() else 0,
                  box_over_limit=[int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1] if len(xs) else None,
                  white_pixels=[int((got >= WHITE).all(axis=2).sum()), int((reference >= WHITE).all(axis=2).sum())])
    result["clean"] = result["max_diff"] <= CLEAN_LEVELS
    return result


# ------------------------------------------------------------------------------------------------------------------- probe

class DragWatch:
    """Around player._screenshot_exec_drag (the product's own drag call, called unchanged): when it was entered, what it
    carried, when it returned and the state at that moment - before the product's show_again."""

    def __init__(self, probe):
        self.probe = probe
        self.original = probe.player._screenshot_exec_drag
        self.entered = threading.Event()
        self.returned = threading.Event()
        self.info = {}
        probe.player._screenshot_exec_drag = self

    def arm(self):
        self.info = {}
        self.entered.clear()
        self.returned.clear()

    def __call__(self, drag_object):
        info = self.info = {"t_enter": time.monotonic()}
        try:
            files = [url.toLocalFile() for url in drag_object.mimeData().urls()]
            info["file"] = files[0] if files else None
            info["file_size"] = os.path.getsize(files[0]) if files else None
            info["pixmap"] = [drag_object.pixmap().width(), drag_object.pixmap().height()]
        except BaseException:
            info["record_error"] = traceback.format_exc()
        self.entered.set()
        try:
            result = self.original(drag_object)
            info["result"] = int(result)
            return result
        except BaseException:
            info["drag_error"] = traceback.format_exc()
            raise
        finally:
            info["t_return"] = time.monotonic()
            try:
                info["at_return"] = self.probe.snap_gui()
            except BaseException:
                info["record_error_return"] = traceback.format_exc()
            self.returned.set()


class Probe:
    def __init__(self, args, session, clip_info):
        self.args = args
        self.mode, self.group = args.mode, args.group
        self.session = session
        self.player = session.player
        self.win = session.win
        self.clip_info = clip_info
        self.out = args.out
        self.pids = {}
        self.fatal = None
        self.results = open(os.path.join(self.out, f"frame_results_{self.mode}_{self.group}.jsonl"), "a", encoding="utf-8")
        self.shots = Shots(self.win)
        self.fg_calls = []
        self.activations = []
        self.frame_calls = []       # the frame's hide_overlays / show_again and the player's screen grabs, in order
        self.last_grab = None       # the newest grab: {"t", "t_done", "rect", "array"}
        self.held = None
        self.home = None            # the player's window geometry (logical) every attempt starts from
        self.watch = None
        self.log = None
        self.target = None
        self.png_count = 0

    # -- plumbing

    def call(self, function, what="gui", timeout=20.0):
        return self.session.call(function, what, timeout)

    def emit(self, record):
        self.results.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        self.results.flush()
        say(f"[{self.mode}/{self.group}] {record.get('item')} #{record.get('attempt')}: ok={record.get('ok')} "
            f"{record.get('brief', '')}" + ("  HARNESS ERROR" if "harness_error" in record else ""))

    def png(self, name, raw=None, box=None):
        """Save one desktop capture (or the given one), optionally cropped - at most 60 files per child."""
        self.png_count += 1
        if self.png_count > 60:
            return None
        if raw is None:
            _w, _h, raw, _pointer = apc.capture_desktop(self.win)
        width, height = self.win.screen_w, self.win.screen_h
        if box is not None:
            width, height, raw = apc.crop_bgra(raw, width, box)
        path = os.path.join(self.out, f"frame_{self.mode}_{self.group}_{name}.png")
        apc.save_png(path, width, height, raw)
        return os.path.basename(path)

    def who(self, hwnd):
        info = self.win.window_info(hwnd)
        if info is None:
            return "none"
        owner = "app" if info["pid"] == self.session.pid else self.pids.get(info["pid"], f"pid {info['pid']}")
        return f"{owner}:{info['class']}"

    def install_recorders(self):
        """GUI thread, once: the recorders that only write down (they call the originals)."""
        from yesoncheck import windows_foreground

        self.watch = DragWatch(self)
        original = windows_foreground.foreground_is_ours
        probe = self

        def foreground_is_ours(*args, **kwargs):
            value = original(*args, **kwargs)
            entry = {"t": time.monotonic(), "value": value, "type": type(value).__name__}
            try:
                names = []
                caller = sys._getframe(1)
                while caller is not None and len(names) < 14:
                    names.append(caller.f_code.co_name)
                    caller = caller.f_back
                entry["callers"] = names[:5]
                entry["in_show_again"] = "show_again" in names
                entry["foreground"] = probe.who(probe.win.user32.GetForegroundWindow())
            except BaseException:
                entry["record_error"] = traceback.format_exc()
            probe.fg_calls.append(entry)
            return value

        windows_foreground.foreground_is_ours = foreground_is_ours
        original_grab = self.player._screenshot_grab

        def grab(spec, rect):
            entry = {"what": "grab", "t": time.monotonic(), "rect": [int(v) for v in rect]}
            pixmap = original_grab(spec, rect)
            entry["t_done"] = time.monotonic()
            try:
                probe.last_grab = dict(entry, array=qimage_rgb(pixmap.toImage()))
            except BaseException:
                entry["record_error"] = traceback.format_exc()
            probe.frame_calls.append(entry)
            return pixmap

        self.player._screenshot_grab = grab

    def watch_activate(self):
        """GUI thread, per frame: write down QApplication.focusWidget() right after the frame's activate() returns."""
        from PyQt5.QtWidgets import QApplication

        frame = self.player._screenshot_frame
        if frame is None or getattr(frame, "_probe_watched", False):
            return
        original = frame.activate
        probe = self

        def activate(*args, **kwargs):
            try:
                return original(*args, **kwargs)
            finally:
                try:
                    probe.activations.append({"t": time.monotonic(), "awake": getattr(frame, "_awake", None),
                                              "focus_after": apc.describe_widget(QApplication.focusWidget())})
                except BaseException:
                    probe.activations.append({"record_error": traceback.format_exc()})

        def watched(name, original_call, with_state):
            def call(*args, **kwargs):
                entry = {"what": name, "t": time.monotonic()}
                try:
                    return original_call(*args, **kwargs)
                finally:
                    entry["t_done"] = time.monotonic()
                    try:
                        if with_state:
                            entry["state"] = probe.snap_gui()
                    except BaseException:
                        entry["record_error"] = traceback.format_exc()
                    probe.frame_calls.append(entry)
            return call

        frame.activate = activate
        frame.hide_overlays = watched("hide_overlays", frame.hide_overlays, False)
        frame.show_again = watched("show_again", frame.show_again, True)
        frame._probe_watched = True

    # -- GUI-thread readers

    def snap_gui(self):
        from PyQt5.QtGui import QGuiApplication
        from PyQt5.QtWidgets import QApplication

        player = self.player
        frame = player._screenshot_frame
        own = [(player, "player")]              # the app's own top-level windows by name
        if frame is not None:
            own += [(overlay, f"frame window {index}") for index, overlay in enumerate(frame.overlays)]
            bar = frame.drag_source().parentWidget()
            if bar.isWindow():
                own.append((bar, "toolbar window"))
        handles = {}
        for widget, name in own:
            handle = widget.effectiveWinId()    # nothing while the window has no native window (does not create one)
            if handle:
                handles[int(handle)] = name
        active = QApplication.activeWindow()
        foreground = self.win.user32.GetForegroundWindow()
        state = {"focus": apc.describe_widget(QApplication.focusWidget()),
                 "active_window": apc.describe_widget(active),
                 "active_is": next((name for widget, name in own if widget is active), apc.describe_widget(active)),
                 "app_state": APP_STATES.get(int(QGuiApplication.applicationState()), "?"),
                 "foreground": self.who(foreground),
                 "foreground_is": handles.get(int(foreground or 0)) or self.who(foreground),
                 "maximized": player.isMaximized(), "frame": None}
        if frame is not None:
            host = frame.window_host
            bar = frame.drag_source().parentWidget()
            state["frame"] = {"open": frame.is_open, "in_window": frame.in_window,
                              "host_visible": None if host is None else host.isVisible(),
                              "awake": getattr(frame, "_awake", None), "busy": frame.is_busy, "away": frame.is_away,
                              "tool": frame.style.tool, "marks": len(frame.marks), "rect": [int(v) for v in frame.rect],
                              "holds_key_focus": frame.holds_key_focus(),
                              "player_holds_key_focus": player.screenshot_holds_key_focus(),
                              "overlays_visible": [overlay.isVisible() for overlay in frame.overlays],
                              "toolbar_visible": bar.isVisible()}
        return state

    def snap(self):
        return self.call(self.snap_gui, "snap")

    def geom_gui(self):
        player = self.player
        found = {"player": self.win.window_info(int(player.winId()))["rect"],
                 "video": apc.widget_rect_px(player.videoWidget.viewport()),
                 "sidebar": apc.widget_rect_px(player.sidebar.viewport()) if player.sidebar.isVisible() else None,
                 "frame": None}
        frame = player._screenshot_frame
        if frame is not None:
            x, y, w, h = [int(v) for v in frame.rect]
            button = frame.drag_source()
            host = frame.window_host
            found.update(frame=[x, y, x + w, y + h], toolbar=apc.widget_rect_px(button.parentWidget()),
                         drag_button=apc.widget_rect_px(button), host=None if host is None else apc.widget_rect_px(host))
            bar = found["toolbar"]
            found["toolbar_where"] = ("below" if bar[1] >= y + h else "above" if bar[3] <= y else
                                      "inside" if bar[0] >= x and bar[2] <= x + w else "beside")
        return found

    def geom(self):
        return self.call(self.geom_gui, "geometry")

    def reset_gui(self):
        player = self.player
        if player._screenshot_frame is not None:
            player._screenshot_close()
        if player.isMaximized() or player.isMinimized():
            player.showNormal()
        x, y, w, h = self.home
        if (player.x(), player.y(), player.width(), player.height()) != (x, y, w, h):
            player.move(x, y)
            player.resize(w, h)

    # -- steps (driver thread)

    def reset(self):
        """Every attempt starts the same: buttons up, no frame, the window at its home place, the app in front (a real click
        on its title bar)."""
        self.win.left_up()
        self.call(self.reset_gui, "reset")
        time.sleep(0.35)
        apc.click(self.win, title_point(self.geom()["player"]))
        time.sleep(0.35)

    def open_frame(self):
        self.call(self.player.start_screenshot, "start_screenshot")
        self.call(self.watch_activate, "watch activate")
        time.sleep(0.6)
        found = self.geom()
        if found["frame"] is None:
            raise RuntimeError("start_screenshot left no frame open")
        return found

    @staticmethod
    def inside(found):
        left, top, right, bottom = found["frame"]
        return [left + (right - left) // 2, top + (bottom - top) * 2 // 5]

    def click_inside(self, found=None):
        apc.click(self.win, self.inside(found or self.geom()))

    def stroke(self, shift=0):
        left, top, right, bottom = self.geom()["frame"]
        width, height = right - left, bottom - top
        start = [left + width // 4 + shift, top + height // 4 + shift]
        drag(self.win, start, [start[0] + width // 5, start[1] + height // 8], 0.25, 10, hold=0.06)
        time.sleep(0.3)

    def marks(self):
        frame = self.snap()["frame"]
        return None if frame is None else frame["marks"]

    def set_tool(self, tool):
        self.call(lambda: self.player._screenshot_frame.set_tool(tool), "set_tool")

    def lines(self, mark, word=None):
        found = self.session.capture.since(mark, "out", LOG_PREFIX)
        return found if word is None else [line for line in found if word in line]

    def wait_log(self, mark, word, timeout=3.0):
        end = time.monotonic() + timeout
        while True:
            found = self.lines(mark, word)
            if found or time.monotonic() >= end:
                return found
            time.sleep(0.05)

    def enter_copies(self, wait=3.0, settle=1.0):
        """A real Enter -> how many copy lines the app printed (waits for the first, then settle seconds for more)."""
        mark = self.session.capture.mark()
        apc.press_key(self.win, VK_RETURN)
        if self.wait_log(mark, COPY_WORD, wait):
            time.sleep(settle)
        return len(self.lines(mark, COPY_WORD))

    def shrink_frame(self, found, keep=130):
        """Drag the frame's right-edge handle to the left (real input) so the frame is keep px wide."""
        left, top, right, bottom = found["frame"]
        drag(self.win, [right, top + (bottom - top) // 2], [left + keep, top + (bottom - top) // 2], 0.4)
        time.sleep(0.4)
        return self.geom()

    def start_drag(self):
        """Real press on the drag button -> waits until the product reaches its drag call. The button stays down."""
        self.watch.arm()
        point = apc.center(self.geom()["drag_button"])
        self.win.move_to(*point)
        time.sleep(0.2)
        self.win.left_down()
        if not self.watch.entered.wait(6.0):
            self.win.left_up()
            raise RuntimeError("the product did not reach its drag call within 6 s of the press on the drag button")
        time.sleep(0.2)
        return point

    def end_drag(self):
        self.win.left_up()
        if not self.watch.returned.wait(10.0):
            raise RuntimeError("the drag call did not return within 10 s of the button release")
        info = dict(self.watch.info)
        returned = info["t_return"]
        samples = {"+0ms": info.pop("at_return", None)}
        for label, after in (("+200ms", 0.2), ("+1000ms", 1.0)):
            time.sleep(max(0.0, returned + after - time.monotonic()))
            samples[label] = self.snap()
        info["file"] = info.get("file") and os.path.basename(info["file"])
        return info, samples

    # -- running

    def run(self):
        try:
            self.call(self.install_recorders, "install recorders")
            self.home = self.call(lambda: (self.player.x(), self.player.y(), self.player.width(), self.player.height()), "home")
            apc.click(self.win, title_point(self.geom()["player"]))
            time.sleep(0.5)
            self.emit({"item": "environment", "attempt": 0, "mode": self.mode, "group": self.group,
                       "environment": self.call(self.session.environment, "environment"), "clip": self.clip_info,
                       "geometry": self.geom(), "state": self.snap(),
                       "uses_window_host": self.call(self._uses_window_host, "uses_window_host"),
                       "host_mode_env": os.environ.get("YESONCHECK_SHOT_HOST")})
            getattr(self, "group_" + self.group)()
        except BaseException:
            self.fatal = traceback.format_exc()
            say(f"[fatal] {self.mode}/{self.group}:\n{self.fatal}")
            self.emit({"item": "fatal", "attempt": 0, "mode": self.mode, "group": self.group, "harness_error": self.fatal})
        finally:
            try:
                self.win.left_up()
                if self.target is not None and self.target.get("process") is not None:
                    apc.stop_browser("edge", self.target["process"])
            except BaseException:
                say("[cleanup] " + traceback.format_exc())
            self.session.bridge.run.emit(self.session.qapp.quit)

    @staticmethod
    def _uses_window_host():
        from yesoncheck import screenshot_window_host

        return bool(screenshot_window_host.uses_window_host())

    def attempt(self, item, number, function, label=None):
        """One attempt of one item: its own record, the app's lines / stderr / dialogs / unhandled exceptions during it, and
        a harness error (with the traceback) stays inside this record."""
        capture = self.session.capture
        mark, dialogs, unhandled = capture.mark(), len(self.session.dialogs), len(self.session.unhandled)
        fg_from, act_from, calls_from = len(self.fg_calls), len(self.activations), len(self.frame_calls)
        record = {"item": item, "attempt": number, "mode": self.mode, "group": self.group}
        if label:
            record["label"] = label
        if self.log is not None:
            self.log.set_attempt(f"{item}_{number}")
        try:
            self.reset()
            record.update(function(record) or {})
        except BaseException:
            record["harness_error"] = traceback.format_exc()
            record.setdefault("ok", None)
            try:
                record["png_at_error"] = self.png(f"{item}_{number}_error")
            except BaseException:
                record["png_error"] = traceback.format_exc()
        self.win.left_up()
        record["app_log"] = capture.since(mark, "out", LOG_PREFIX)
        record["stderr"] = capture.since(mark, "err")[:80]
        record["dialogs"] = self.session.dialogs[dialogs:]
        record["unhandled"] = self.session.unhandled[unhandled:]
        record["foreground_is_ours_calls"] = [dict(entry, t=round(entry["t"], 3)) for entry in self.fg_calls[fg_from:]]
        record["activate_calls"] = [dict(entry, t=round(entry.get("t", 0), 3)) for entry in self.activations[act_from:]]
        record["frame_calls"] = [{key: (round(value, 3) if key in ("t", "t_done") else value) for key, value in entry.items()
                                  if key != "state"} for entry in self.frame_calls[calls_from:]]
        self.emit(record)
        return record

    def times(self, item, count, function, label=None):
        for number in range(1, count + 1):
            self.attempt(item, number, function, label)

    # ---------------------------------------------------------------------------------------------------------- group: move

    def group_move(self):
        self.times("P1", 3, self.p1, self.baseline_label())
        self.attempt("P2", 1, self.p2)
        self.attempt("P3", 1, self.p3)

    def baseline_label(self):
        """P1, P6 and P6b ask for the in-window vessel: in overlay mode their rows only show what the escape hatch does."""
        return None if self.mode == "auto" else "baseline: the criteria are the in-window frame's, not met by design"

    def p1(self, record):
        from PyQt5.QtCore import Qt

        mark = self.session.capture.mark()
        found = self.open_frame()
        state = self.snap()
        frame_state = state["frame"]
        host_native = self.call(lambda: (None if self.player._screenshot_frame.window_host is None else
                                         bool(self.player._screenshot_frame.window_host.testAttribute(Qt.WA_NativeWindow))),
                                "host native")
        point = self.inside(found)
        at = self.win.describe_point(*point)
        player_hwnd = self.call(lambda: int(self.player.winId()), "winId")
        width, height, raw, _pointer = apc.capture_desktop(self.win)
        seen = analyse(raw, width, height)
        record.update(geometry=found, state=state, host_native=host_native,
                      hwnd_at_frame={"window": at["window"] and at["window"]["class"], "root": at["root"] and at["root"]["class"],
                                     "root_is_player": bool(at["root"]) and at["root"]["hwnd"] == player_hwnd,
                                     "window_is_player": bool(at["window"]) and at["window"]["hwnd"] == player_hwnd},
                      picture_frames=seen["frames"], picture_d=rounded(seen["d"]), marker=rounded(seen["marker"]),
                      png=self.png(f"P1_{record['attempt']}", raw) if record["attempt"] == 1 else None)
        border_seen = found["frame"] in seen["frames"]
        line = any(IN_WINDOW_WORD in text for text in self.lines(mark))
        record["border_in_picture_at_qt_rect"] = border_seen
        record["in_window_line"] = line
        record["ok"] = bool(line and frame_state["in_window"] and frame_state["host_visible"] and host_native is False
                            and record["hwnd_at_frame"]["root_is_player"] and border_seen)
        record["brief"] = (f"line={line} in_window={frame_state['in_window']} host_visible={frame_state['host_visible']} "
                           f"host_native={host_native} root_is_player={record['hwnd_at_frame']['root_is_player']} "
                           f"border_in_picture={border_seen} d={record['picture_d']}")

    def measured_drag(self, name, start, end, seconds, rest):
        """A real drag from start to end with the capture thread running -> what every capture shows of frame and picture."""
        before = self.geom()["player"]
        mark = self.session.capture.mark()
        self.shots.start()
        time.sleep(0.15)
        drag(self.win, start, end, seconds)
        time.sleep(0.35)
        shots = self.shots.stop()
        after = self.geom()["player"]
        width, height = self.win.screen_w, self.win.screen_h
        rows = [analyse(shot["raw"], width, height) for shot in shots]
        seen = [row for row in rows if row["d"] is not None]
        result = dict(timing(shots), name=name, seconds=seconds, window_before=before, window_after=after,
                      window_changed=before != after, with_frame_and_picture=len(seen),
                      without_frame=sum(1 for row in rows if not row["frames"]),
                      without_picture=sum(1 for row in rows if row["marker"] is None),
                      frames_per_capture=dict(collections.Counter(len(row["frames"]) for row in rows)))
        origin = shots[0]["t"] if shots else None
        result["app_lines"] = [{"ms": None if origin is None else round((t - origin) * 1000), "text": line}
                               for t, name, line in self.session.capture.rows()[mark:]
                               if name == "out" and line.startswith(LOG_PREFIX)]
        result["no_frame_ms"] = [round((shot["t"] - origin) * 1000) for shot, row in zip(shots, rows) if not row["frames"]][:12]
        places = [tuple(round(v) for v in row["picture"][:2]) for row in rows if row["picture"] is not None]
        sizes = [round(row["picture"][2] - row["picture"][0]) for row in rows if row["picture"] is not None]
        result["distinct_picture_places"] = len(set(places))
        result["distinct_picture_widths"] = len(set(sizes))
        result["largest_step_px"] = max([max(abs(a[0] - b[0]), abs(a[1] - b[1])) for a, b in zip(places, places[1:])] or [0])
        if seen:
            vs_rest = [max(abs(row["d"][i] - rest[i]) for i in range(4)) for row in seen]
            absolute = [max(abs(v) for v in row["d"]) for row in seen]
            worst = max(range(len(seen)), key=lambda i: vs_rest[i])
            result.update(max_dev_from_rest_px=round(max(vs_rest), 2), max_abs_d_px=round(max(absolute), 2),
                          captures_off_rest=sum(1 for v in vs_rest if v > 0.25), worst_d=rounded(seen[worst]["d"]),
                          last_d=rounded(seen[-1]["d"]))
            first = shots[0]["t"]
            result["off_rest_samples"] = [
                {"capture": index, "ms": round((shots[index]["t"] - first) * 1000), "d": rounded(row["d"], 1),
                 "frame": row["frame"], "picture": rounded(row["picture"], 1), "frames": len(row["frames"])}
                for index, row in enumerate(rows)
                if row["d"] is not None and max(abs(row["d"][i] - rest[i]) for i in range(4)) > 0.25][:12]
            worst_shot = shots[rows.index(seen[worst])]
            box = [max(0, min(before[0], after[0]) - 8), max(0, min(before[1], after[1]) - 8),
                   min(width, max(before[2], after[2]) + 8), min(height, max(before[3], after[3]) + 8)]
            result["sheet"] = save_sheet(os.path.join(self.out, f"frame_{self.mode}_{self.group}_{name}_sheet.png"), shots,
                                         width, height, box)
            if max(vs_rest) > 0.25:
                result["worst_png"] = self.png(f"{name}_worst", worst_shot["raw"], box)
        return result

    def rest_d(self):
        """Frame minus picture with nothing moving (two captures must agree)."""
        found = []
        for _ in range(2):
            width, height, raw, _pointer = apc.capture_desktop(self.win)
            found.append(analyse(raw, width, height))
            time.sleep(0.15)
        if found[0]["d"] is None or found[1]["d"] is None:
            raise RuntimeError(f"at rest the picture does not show both the frame and the clip's block: "
                               f"frames {found[0]['frames']}, marker {found[0]['marker']}, lines {found[0]['lines']}")
        return found[1]["d"], found

    def p2(self, record):
        found = self.open_frame()
        rest, both = self.rest_d()
        record.update(geometry=found, state=self.snap(), rest_d=rounded(rest), rest_d_first=rounded(both[0]["d"]),
                      rest_frame=both[1]["frame"], rest_picture=rounded(both[1]["picture"]),
                      png_rest=self.png("P2_rest"), drags=[])
        step = [260, 60]
        plan = [("fast", 0.3, 1), ("fast", 0.3, -1), ("fast", 0.3, 1), ("slow", 1.5, -1), ("slow", 1.5, 1), ("slow", 1.5, -1)]
        for index, (kind, seconds, sign) in enumerate(plan, 1):
            start = title_point(self.geom()["player"])
            end = [start[0] + sign * step[0], start[1] + sign * step[1]]
            record["drags"].append(self.measured_drag(f"P2_{kind}{index}", start, end, seconds, rest))
            time.sleep(0.3)
        record["state_after"] = self.snap()
        devs = [d.get("max_dev_from_rest_px") for d in record["drags"]]
        record["max_dev_from_rest_px"] = None if None in devs else max(devs)
        moved = all(d["window_changed"] and d["distinct_picture_places"] >= 3 for d in record["drags"])
        record["ok"] = None if record["max_dev_from_rest_px"] is None or not moved else record["max_dev_from_rest_px"] <= 0.25
        record["brief"] = (f"rest d={record['rest_d']} max dev from rest={record['max_dev_from_rest_px']} px; per drag "
                           + "; ".join(f"{d['name']}: {d['captures']} captures every {d.get('interval_ms_median')} ms, "
                                       f"{d['distinct_picture_places']} places, dev {d.get('max_dev_from_rest_px')}, "
                                       f"off-rest {d.get('captures_off_rest')}, no frame {d['without_frame']}"
                                       for d in record["drags"]))

    def p3(self, record):
        found = self.open_frame()
        rest, both = self.rest_d()
        record.update(geometry=found, rest_d=rounded(rest), drags=[], rests=[])
        grips = (("corner", lambda r: [r[2] - 4, r[3] - 4], [(-90, -70), (90, 70), (-90, -70)]),
                 ("left", lambda r: [r[0] + 3, (r[1] + r[3]) // 2], [(70, 0), (-70, 0), (70, 0)]))
        for name, grip, deltas in grips:
            for index, (dx, dy) in enumerate(deltas, 1):
                start = grip(self.geom()["player"])
                result = self.measured_drag(f"P3_{name}{index}", start, [start[0] + dx, start[1] + dy], 0.8, rest)
                time.sleep(0.4)
                width, height, raw, _pointer = apc.capture_desktop(self.win)
                result["rest_after_d"] = rounded(analyse(raw, width, height)["d"])
                result["in_window_after"] = (self.snap()["frame"] or {}).get("in_window")
                record["drags"].append(result)
        for name in ("maximize", "restore"):
            point = title_point(self.geom()["player"])
            apc.click(self.win, point)
            time.sleep(0.09)
            apc.click(self.win, point, settle=0.0)
            time.sleep(1.0)
            width, height, raw, _pointer = apc.capture_desktop(self.win)
            seen = analyse(raw, width, height)
            state = self.snap()
            record["rests"].append({"name": name, "maximized": state["maximized"], "d": rounded(seen["d"]),
                                    "frames": seen["frames"], "picture": rounded(seen["picture"]),
                                    "in_window": (state["frame"] or {}).get("in_window"),
                                    "png": self.png(f"P3_{name}", raw)})
        during = [d.get("max_abs_d_px") for d in record["drags"]]
        after = [max(abs(v) for v in d["rest_after_d"]) if d.get("rest_after_d") else None for d in record["drags"]]
        rests = [max(abs(v) for v in r["d"]) if r["d"] else None for r in record["rests"]]
        record.update(max_abs_d_during_px=None if None in during else max(during),
                      max_abs_d_rest_after_px=None if None in after else round(max(after), 2),
                      max_abs_d_max_restore_px=None if None in rests else round(max(rests), 2))
        sized = all(d["window_changed"] for d in record["drags"]) and record["rests"][0]["maximized"] \
            and not record["rests"][1]["maximized"]
        numbers = (record["max_abs_d_during_px"], record["max_abs_d_rest_after_px"], record["max_abs_d_max_restore_px"])
        record["ok"] = None if None in numbers or not sized else max(numbers) <= 1.0
        record["brief"] = (f"rest d={record['rest_d']}; max |frame-picture| during resize {numbers[0]} px, at rest after "
                           f"{numbers[1]} px, after maximize/restore {numbers[2]} px; window resized every time={sized}; "
                           + "; ".join(f"{d['name']}: {d['captures']} captures every {d.get('interval_ms_median')} ms, "
                                       f"{d['distinct_picture_widths']} widths, max|d| {d.get('max_abs_d_px')}, "
                                       f"no frame {d['without_frame']}, app lines {len(d['app_lines'])}"
                                       for d in record["drags"]))

    # --------------------------------------------------------------------------------------------------------- group: input

    def group_input(self):
        self.attempt("P7", 1, self.p7)
        self.times("P6_P11e", 3, self.out_and_back, self.baseline_label())
        self.attempt("P6b", 1, self.p6b, self.baseline_label())
        self.times("P11b", 3, self.p11b)
        self.times("P11c", 3, self.p11c)
        self.times("P11d", 3, self.p11d)
        self.times("CLOSE_ESC", 3, self.close_esc)

    def sidebar_point(self, found):
        if found["sidebar"] is None:
            raise RuntimeError("the side bar list is not visible")
        left, top, right, bottom = found["sidebar"]
        return [(left + right) // 2, top + (bottom - top) * 4 // 5]

    def p7(self, record):
        checks = record["checks"] = {}

        def check(name, function):
            try:
                checks[name] = function()
            except BaseException:
                checks[name] = {"ok": None, "harness_error": traceback.format_exc()}

        found = self.open_frame()
        self.click_inside(found)
        time.sleep(SETTLE_S)
        record["state_after_click"] = self.snap()

        def keys():
            apc.press_key(self.win, VK_E)
            time.sleep(0.3)
            after_e = self.snap()["frame"]["tool"]
            apc.press_key(self.win, VK_D)
            time.sleep(0.3)
            after_d = self.snap()["frame"]["tool"]
            return {"ok": after_e == "eraser" and after_d == "pencil", "after_E": after_e, "after_D": after_d}

        def space():
            before = self.call(lambda: (self.player.timer.isActive(), self.player.get_current_frame_index()), "playing")
            apc.press_key(self.win, VK_SPACE)
            time.sleep(0.6)
            after = self.call(lambda: (self.player.timer.isActive(), self.player.get_current_frame_index()), "playing")
            if after[0]:
                self.call(self.player.pause_video, "pause")
            return {"ok": not after[0] and after[1] == before[1], "playing_before": before[0], "playing_after": after[0],
                    "frame_index": [before[1], after[1]]}

        def wheel():
            before = self.call(self.player.get_current_frame_index, "index")
            self.win.move_to(*self.inside(self.geom()))
            time.sleep(0.15)
            for _ in range(3):
                mouse_event(self.win, MOUSEEVENTF_WHEEL, -120)
                time.sleep(0.12)
            time.sleep(0.3)
            after = self.call(self.player.get_current_frame_index, "index")
            return {"ok": after == before, "frame_index": [before, after]}

        def outside_click():
            self.set_tool("move")
            before = self.geom()
            small = self.shrink_frame(before)
            left, top, right, bottom = before["frame"]
            point = [right - 40, top + (bottom - top) // 2]
            recorder = self.call(self.session.qt.InputRecorder, "recorder")
            self.call(recorder.install, "install")
            apc.click(self.win, point)
            time.sleep(0.4)
            events = self.call(recorder.remove, "remove")
            presses = [event["to"] for event in events if event["event"] == "press" and event["widget"]]
            state = self.snap()
            frame_state = state["frame"] or {}
            return {"ok": bool(presses) and "shot" not in presses[0] and "screenshotWindowHost" not in presses[0]
                    and bool(frame_state.get("open")), "frame_before": before["frame"], "frame_shrunk": small["frame"],
                    "point": point, "press_went_to": presses[:3], "frame_open": frame_state.get("open"),
                    "in_window": frame_state.get("in_window"), "awake_after": frame_state.get("awake"),
                    "focus_after": state["focus"]}

        def wake_then_draw():
            self.set_tool("pencil")
            apc.click(self.win, self.sidebar_point(self.geom()))
            time.sleep(SETTLE_S)
            asleep = self.snap()
            counts = [self.marks()]
            for shift in (0, 14):
                self.stroke(shift)
                counts.append(self.marks())
            return {"ok": counts[1] == counts[0] and counts[2] == counts[0] + 1, "marks": counts,
                    "awake_after_sidebar_click": asleep["frame"]["awake"], "focus_after_sidebar_click": asleep["focus"]}

        def escape(focus):
            def run():
                if self.snap()["frame"] is None:
                    self.open_frame()
                if focus == "frame":
                    self.click_inside()
                else:
                    apc.click(self.win, self.sidebar_point(self.geom()))
                time.sleep(SETTLE_S)
                before = self.snap()
                mark = self.session.capture.mark()
                apc.press_key(self.win, VK_ESCAPE)
                time.sleep(0.6)
                closed = self.snap()["frame"] is None
                return {"ok": closed, "closed": closed, "focus_before": before["focus"],
                        "awake_before": (before["frame"] or {}).get("awake"), "lines": self.lines(mark)}
            return run

        check("keys_E_D", keys)
        check("space_does_not_play", space)
        check("wheel_keeps_video_frame", wheel)
        check("click_on_video_outside_frame", outside_click)
        check("first_press_wakes_second_draws", wake_then_draw)
        check("esc_with_frame_focus", escape("frame"))
        check("esc_with_player_focus", escape("player"))
        oks = [value.get("ok") for value in checks.values()]
        record["ok"] = None if None in oks else all(oks)
        record["brief"] = ", ".join(f"{name}={value.get('ok')}" for name, value in checks.items())

    def out_and_back(self, record):
        """P6 + P11e: with the move tool drag the frame until a third of it is outside the window, hold, drag it back over
        the video and release; then one real pencil stroke."""
        found = self.open_frame()
        self.set_tool("move")                    # the tool is remembered from the frame before
        left, top, right, bottom = found["frame"]
        width = right - left
        window = found["player"]
        room_right = self.win.screen_w - 8 - (right + (window[2] - right) + width // 3)
        dx = (window[2] - right) + width // 3 if room_right >= 0 else -((left - window[0]) + width // 3)
        start = self.inside(found)
        away = [start[0] + dx, start[1]]
        mark = self.session.capture.mark()
        self.shots.start()
        self.win.move_to(*start)
        time.sleep(0.15)
        self.win.left_down()
        time.sleep(0.1)
        apc.glide(self.win, start, away, 0.6, 30)
        time.sleep(0.35)
        lines_out = self.lines(mark)
        state_out = self.snap()
        apc.glide(self.win, away, start, 0.6, 30)
        time.sleep(0.2)
        self.win.left_up()
        time.sleep(SETTLE_S)
        shots = self.shots.stop()
        state_back = self.snap()
        lines_all = self.lines(mark)
        screen_w, screen_h = self.win.screen_w, self.win.screen_h
        rows = [analyse(shot["raw"], screen_w, screen_h) for shot in shots]
        counts = collections.Counter(len(row["frames"]) for row in rows)
        offsets = [row["frames"][0][0] - shot["cursor"][0] for row, shot in zip(rows, shots) if len(row["frames"]) == 1]
        box = [max(0, min(window[0], left + min(dx, 0)) - 8), max(0, window[1] - 8),
               min(screen_w, max(window[2], right + max(dx, 0)) + 8), min(screen_h, window[3] + 8)]
        self.set_tool("pencil")
        before = self.marks()
        self.stroke()
        after = self.marks()
        frame_back = state_back["frame"] or {}
        went_out = any(OVERLAY_WORD in line and "창 밖으로 나감" in line for line in lines_out)
        came_back = bool(lines_all) and IN_WINDOW_WORD in lines_all[-1]
        record.update(geometry=found, dx=dx, lines_while_out=lines_out, lines=lines_all, state_out=state_out,
                      state_back=state_back, frames_per_capture={str(k): v for k, v in sorted(counts.items())},
                      captures_without_any_line=sum(1 for row in rows if row["lines"] == [0, 0]),
                      frame_left_minus_cursor_px=[min(offsets), max(offsets)] if offsets else None,
                      marks=[before, after], sheet=save_sheet(
                          os.path.join(self.out, f"frame_{self.mode}_{self.group}_P6_{record['attempt']}_sheet.png"),
                          shots, screen_w, screen_h, box, count=8), **timing(shots))
        record["p6_ok"] = went_out and came_back and counts.get(0, 0) == 0
        record["p11e_ok"] = bool(frame_back.get("in_window")) and bool(frame_back.get("awake")) \
            and "screenshotWindowHost" in str(state_back["focus"]) and after == before + 1
        record["ok"] = record["p6_ok"] and record["p11e_ok"]
        record["brief"] = (f"P6: out-line={went_out} back-line={came_back} frames/capture={dict(sorted(counts.items()))} "
                           f"of {len(shots)} captures every {record.get('interval_ms_median')} ms, left-cursor "
                           f"{record['frame_left_minus_cursor_px']}; P11e: after release in_window="
                           f"{frame_back.get('in_window')} awake={frame_back.get('awake')} focus={state_back['focus']} "
                           f"marks {before}->{after}; focus while out={state_out['focus']}")

    def p6b(self, record):
        found = self.open_frame()
        self.set_tool("move")
        small = self.shrink_frame(found)
        left, top, right, bottom = small["frame"]
        centre = [(left + right) // 2, top + (bottom - top) * 2 // 5]
        side = self.sidebar_point(small)
        target = [side[0], centre[1]]
        mark = self.session.capture.mark()
        self.win.move_to(*centre)
        time.sleep(0.15)
        self.win.left_down()
        time.sleep(0.1)
        apc.glide(self.win, centre, target, 0.6, 30)
        time.sleep(0.3)
        lines_pressed = self.lines(mark)
        state_pressed = self.snap()
        self.win.left_up()
        time.sleep(SETTLE_S)
        lines_released = self.lines(mark)
        state_released = self.snap()
        png = self.png("P6b_released")
        mark_back = self.session.capture.mark()
        now = self.geom()["frame"]
        grab = [(now[0] + now[2]) // 2, now[1] + (now[3] - now[1]) * 2 // 5]
        drag(self.win, grab, centre, 0.6, 30)
        time.sleep(SETTLE_S)
        lines_back = self.lines(mark_back)
        state_back = self.snap()
        new = [line for line in lines_released if line not in lines_pressed]
        at_release = any(OVERLAY_WORD in line and "영상 밖" in line for line in new)
        record.update(frame_shrunk=small["frame"], sidebar=small["sidebar"], target=target, lines_while_pressed=lines_pressed,
                      lines_after_release=lines_released, lines_after_drag_back=lines_back, png=png,
                      in_window=[(state_pressed["frame"] or {}).get("in_window"),
                                 (state_released["frame"] or {}).get("in_window"),
                                 (state_back["frame"] or {}).get("in_window")], frame_after_release=now)
        record["ok"] = at_release and any(IN_WINDOW_WORD in line for line in lines_back)
        record["brief"] = (f"while pressed over the side bar: {lines_pressed or 'no line'}; at release: {new or 'no line'}; "
                           f"dragged back: {lines_back or 'no line'}; in_window pressed/released/back={record['in_window']}")

    def focus_report(self, state):
        frame = state["frame"] or {}
        return {"focus": state["focus"], "awake": frame.get("awake"), "in_window": frame.get("in_window"),
                "holds_key_focus": frame.get("holds_key_focus"), "foreground": state["foreground"],
                "foreground_is": state.get("foreground_is"), "active_window": state["active_window"],
                "active_is": state.get("active_is"), "app_state": state["app_state"],
                "host_visible": frame.get("host_visible"), "overlays_visible": frame.get("overlays_visible")}

    def focus_ok(self, report):
        """The keys go to the frame: in the window - the product's own holds_key_focus(); as separate windows - one of the
        frame's windows is Qt's active window. Awake in both."""
        if report["in_window"]:
            return bool(report["awake"]) and bool(report["holds_key_focus"])
        return bool(report["awake"]) and str(report.get("active_is")).startswith(("frame window", "toolbar window"))

    def p11b(self, record):
        self.open_frame()
        self.set_tool("pencil")
        apc.click(self.win, self.sidebar_point(self.geom()))
        time.sleep(SETTLE_S)
        before = self.focus_report(self.snap())
        apc.press_key(self.win, VK_S)
        time.sleep(SETTLE_S)
        after = self.focus_report(self.snap())
        marks = [self.marks()]
        self.stroke()
        marks.append(self.marks())
        record.update(before_S=before, after_S=after, marks=marks)
        record["ok"] = self.focus_ok(after) and marks[1] == marks[0] + 1
        record["brief"] = (f"before S: focus={before['focus']} awake={before['awake']}; after S: focus={after['focus']} "
                           f"active={after['active_is']} awake={after['awake']} holds={after['holds_key_focus']}; "
                           f"first stroke marks {marks[0]}->{marks[1]}")

    def caption_button(self):
        """Centre of the maximize / restore caption button and how this probe knows it."""
        hwnd = self.call(lambda: int(self.player.winId()), "winId")
        point = title_button(hwnd, TITLE_MAXIMIZE)
        if point is not None:
            return point, "WM_GETTITLEBARINFOEX"
        return estimated_title_button(self.win, self.geom()["player"], TITLE_MAXIMIZE), "estimate (Windows gave no rectangle)"

    def p11c(self, record):
        self.open_frame()
        self.click_inside()
        time.sleep(SETTLE_S)
        steps = {"focused": self.focus_report(self.snap())}
        for name, wanted in (("maximized", True), ("restored", False)):
            point, known_by = self.caption_button()
            apc.click(self.win, point)
            time.sleep(SETTLE_S)
            state = self.snap()
            how = f"caption button ({known_by})"
            if state["maximized"] != wanted:        # the button was not where this probe looked: the title bar's double click
                title = title_point(self.geom()["player"])
                apc.click(self.win, title)
                time.sleep(0.09)
                apc.click(self.win, title, settle=0.0)
                time.sleep(SETTLE_S + 0.3)
                state = self.snap()
                how = "title bar double click (the caption button click did not change the window)"
            report = dict(self.focus_report(state), is_maximized=state["maximized"], how=how, clicked=point)
            report["copies_on_enter"] = self.enter_copies()
            steps[name] = report
            time.sleep(0.3)
        record["steps"] = steps
        record["ok"] = all(steps[name]["is_maximized"] == wanted and self.focus_ok(steps[name])
                           and steps[name]["copies_on_enter"] == 1 for name, wanted in (("maximized", True), ("restored", False)))
        record["keys_reach_frame"] = all(steps[name]["is_maximized"] == wanted and steps[name]["copies_on_enter"] == 1
                                         for name, wanted in (("maximized", True), ("restored", False)))
        record["brief"] = f"keys reach the frame={record['keys_reach_frame']}; " + "; ".join(
            f"{name}: max={s.get('is_maximized')} in_window={s['in_window']} focus={s['focus']} "
            f"active={s['active_is']} fg={s['foreground_is']} awake={s['awake']} "
            f"holds={s['holds_key_focus']} enter->copies={s.get('copies_on_enter')}"
            + (f" by {s['how']}" if "how" in s else "") for name, s in steps.items())

    def p11d(self, record):
        from PyQt5.QtWidgets import QApplication

        found = self.open_frame()
        self.click_inside(found)
        time.sleep(SETTLE_S)
        point = self.inside(found)
        right_click(self.win, [point[0] + 30, point[1] + 20])
        time.sleep(0.6)

        def custom_item():
            frame = self.player._screenshot_frame
            menu = frame.phrase_menu
            if menu is None or not menu.isVisible():
                return None
            action = next(a for a in menu.actions() if a.objectName() == "shotPhraseCustom")
            area = menu.actionGeometry(action)
            origin = menu.mapToGlobal(area.center())
            return [origin.x(), origin.y()]

        item = self.call(custom_item, "phrase menu")
        record["menu_item_at"] = item
        if item is None:
            record["ok"] = None
            record["brief"] = "the phrase menu did not open on the real right click"
            record["state"] = self.snap()
            return
        apc.click(self.win, item)
        time.sleep(0.8)

        def dialog_state():
            frame = self.player._screenshot_frame
            dialog = getattr(frame, "_phrase_dialog", None)
            modal = QApplication.activeModalWidget()
            return {"dialog": apc.describe_widget(dialog), "visible": dialog is not None and dialog.isVisible(),
                    "modal": apc.describe_widget(modal), "focus": apc.describe_widget(QApplication.focusWidget())}

        opened = self.call(dialog_state, "dialog")
        apc.press_key(self.win, VK_ESCAPE)
        time.sleep(SETTLE_S)
        closed = self.call(dialog_state, "dialog")
        if closed["visible"]:                    # do not leave a modal dialog behind for the next attempt
            self.call(lambda: self.player._screenshot_frame._phrase_dialog.reject(), "reject dialog")
            time.sleep(0.3)
        report = self.focus_report(self.snap())
        report["copies_on_enter"] = self.enter_copies()
        record.update(dialog_opened=opened, dialog_after_esc=closed, after=report, marks=self.marks())
        record["ok"] = opened["visible"] and not closed["visible"] and self.focus_ok(report) and report["copies_on_enter"] == 1
        record["brief"] = (f"dialog opened={opened['visible']} closed by Esc={not closed['visible']}; after: "
                           f"focus={report['focus']} active={report['active_is']} fg={report['foreground_is']} "
                           f"awake={report['awake']} enter->copies={report['copies_on_enter']}")

    def close_esc(self, record):
        """A real Esc on the frame: the frame closes and (Task 7) its widgets inside the player window are deleted; the
        player keeps working - a real S opens a new frame, real strokes draw."""
        from PyQt5 import sip
        from PyQt5.QtWidgets import QApplication, QWidget

        found = self.open_frame()
        self.click_inside(found)
        time.sleep(SETTLE_S)
        before = self.focus_report(self.snap())

        def hold():
            frame = self.player._screenshot_frame
            bar = frame.drag_source().parentWidget()
            self.held = {"host": [frame.window_host], "toolbar": [bar], "frame windows": list(frame.overlays)}
            return {"host": apc.describe_widget(frame.window_host), "toolbar": apc.describe_widget(bar),
                    "toolbar_is_window": bar.isWindow(), "frame_windows": len(frame.overlays)}

        def after_close():
            held, self.held = self.held, None
            return {"deleted": {name: [widget is None or sip.isdeleted(widget) for widget in widgets]
                                for name, widgets in held.items()},
                    "left_in_player": [apc.describe_widget(widget) for widget in self.player.findChildren(QWidget)
                                       if widget.objectName() in FRAME_WIDGET_NAMES],
                    "frame_closed": self.player._screenshot_frame is None,
                    "focus": apc.describe_widget(QApplication.focusWidget())}

        held = self.call(hold, "hold")
        mark = self.session.capture.mark()
        apc.press_key(self.win, VK_ESCAPE)
        time.sleep(0.8)
        closed = self.call(after_close, "after close")
        lines_close = self.lines(mark)
        mark = self.session.capture.mark()
        apc.press_key(self.win, VK_S)
        time.sleep(0.8)
        self.call(self.watch_activate, "watch activate")
        again = self.snap()
        lines_again = self.lines(mark)
        marks = None
        if again["frame"] is not None:
            self.set_tool("pencil")
            marks = [self.marks()]
            for shift in (0, 14):
                self.stroke(shift)
                marks.append(self.marks())
        frame_again = again["frame"] or {}
        all_deleted = all(all(flags) for flags in closed["deleted"].values()) and not closed["left_in_player"]
        wanted_line = IN_WINDOW_WORD if self.mode == "auto" else OVERLAY_WORD
        record.update(before_esc=before, held=held, after_esc=closed, lines_at_esc=lines_close, after_s=again,
                      lines_at_s=lines_again, marks=marks)
        record["ok"] = bool(closed["frame_closed"] and all_deleted and frame_again.get("open")
                            and frame_again.get("in_window") == (self.mode == "auto")
                            and any(wanted_line in line for line in lines_again) and marks and marks[-1] > marks[0])
        record["brief"] = (f"Esc: frame closed={closed['frame_closed']} deleted={closed['deleted']} still in the player="
                           f"{closed['left_in_player']} focus={closed['focus']}; S again: open={frame_again.get('open')} "
                           f"in_window={frame_again.get('in_window')} lines={lines_again} strokes marks={marks}")

    # ------------------------------------------------------------------------------------------------------- group: capture

    def group_capture(self):
        count = 3 if self.mode == "auto" else 1
        self.times("P12d", count, self.p12d)
        self.times("P12c", count, self.p12c)
        self.attempt("P4", 1, self.p4)

    def p12d(self, record):
        found = self.open_frame()
        self.click_inside(found)
        time.sleep(SETTLE_S)
        before = self.focus_report(self.snap())
        calls_from, frame_calls_from = len(self.fg_calls), len(self.frame_calls)
        first = self.enter_copies(settle=SETTLE_S)
        state = self.snap()
        after = self.focus_report(state)
        calls = [dict(entry, t=None) for entry in self.fg_calls[calls_from:]]
        shown_again = [entry for entry in self.frame_calls[frame_calls_from:] if entry["what"] == "show_again"]
        at_return = self.focus_report(shown_again[-1]["state"]) if shown_again and shown_again[-1].get("state") else None
        second = self.enter_copies(settle=SETTLE_S)
        frame = state["frame"] or {}
        shown = bool(frame.get("open")) and (bool(frame.get("host_visible")) if frame.get("in_window")
                                              else any(frame.get("overlays_visible") or []))
        record.update(before=before, copies_first_enter=first, after_copy=after, frame_shown_again=shown,
                      at_show_again_return=at_return, show_again_calls=len(shown_again),
                      frame_state=frame, foreground_is_ours_in_show_again=[c["value"] for c in calls if c.get("in_show_again")],
                      foreground_at_those_calls=[c.get("foreground") for c in calls if c.get("in_show_again")],
                      copies_second_enter=second)
        record["ok"] = first == 1 and shown and bool(after["awake"]) and second == 1 \
            and record["foreground_is_ours_in_show_again"] == [True]
        at = at_return or {}
        record["brief"] = (f"enter->copies={first}; frame shown again={shown}; when show_again returned: OS foreground="
                           f"{at.get('foreground_is')} Qt active={at.get('active_is')} focus={at.get('focus')} "
                           f"awake={at.get('awake')}; {int(SETTLE_S * 1000)} ms later: OS foreground={after['foreground_is']} "
                           f"Qt active={after['active_is']} focus={after['focus']} awake={after['awake']}; "
                           f"foreground_is_ours() in show_again={record['foreground_is_ours_in_show_again']} (foreground "
                           f"then: {record['foreground_at_those_calls']}); second enter without a click->copies={second}")

    def samples_brief(self, samples):
        parts = []
        for label, state in samples.items():
            frame = (state or {}).get("frame") or {}
            parts.append(f"{label}: fg={(state or {}).get('foreground_is')} app={(state or {}).get('app_state')} "
                         f"active={(state or {}).get('active_is')} open={frame.get('open')} in_window={frame.get('in_window')} "
                         f"host_visible={frame.get('host_visible')} awake={frame.get('awake')} "
                         f"focus={(state or {}).get('focus')}")
        return " | ".join(parts)

    def frame_visible(self, state):
        frame = (state or {}).get("frame") or {}
        return bool(frame.get("open")) and (bool(frame.get("host_visible")) if frame.get("in_window")
                                            else any(frame.get("overlays_visible") or []))

    def p12c(self, record):
        found = self.open_frame()
        self.click_inside(found)
        time.sleep(SETTLE_S)
        content = self.call(lambda: os.path.basename(self.player.filename_a or ""), "file")
        start = self.start_drag()
        apc.glide(self.win, start, self.inside(found), 0.5, 20)
        time.sleep(0.3)
        info, samples = self.end_drag()
        copies = self.enter_copies()
        content_after = self.call(lambda: os.path.basename(self.player.filename_a or ""), "file")
        record.update(drag=info, samples=samples, copies_on_enter_without_click=copies, file_a=[content, content_after])
        ours = all(str((samples[label] or {}).get("foreground", "")).startswith("app:") for label in samples)
        record["ok"] = ours and self.frame_visible(samples["+1000ms"]) and copies == 1 and content == content_after
        record["brief"] = f"{self.samples_brief(samples)} || enter without a click->copies={copies}; file A unchanged={content == content_after}"

    def decode(self, path):
        import cv2
        import numpy as np

        with open(path, "rb") as handle:
            data = np.frombuffer(handle.read(), np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError(f"cv2 could not decode {os.path.basename(path)} ({len(data)} bytes)")
        return image

    def compare(self, name, path, reference):
        """A JPG the product wrote against the frame-less reference (same rectangle, same JPG quality)."""
        import cv2
        import numpy as np

        got = self.decode(path)
        cv2.imwrite(os.path.join(self.out, f"frame_{self.mode}_P4_{name}.png"), got)
        result = {"name": name, "file": os.path.basename(path), "size": [got.shape[1], got.shape[0]],
                  "reference_size": [reference.shape[1], reference.shape[0]], "same_size": got.shape == reference.shape}
        if not result["same_size"]:
            return result
        diff = np.abs(got.astype(np.int16) - reference.astype(np.int16)).max(axis=2)
        ring = np.ones(diff.shape, bool)
        ring[1:-1, 1:-1] = False
        white = (got >= 235).all(axis=2)
        white_reference = (reference >= 235).all(axis=2)
        big = diff > 32
        ys, xs = np.nonzero(big)
        result.update(max_diff=int(diff.max()), pixels_over_32=int(big.sum()),
                      box_over_32=[int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1] if len(xs) else None,
                      outer_ring_mean=[round(float(got[ring].mean()), 1), round(float(reference[ring].mean()), 1)],
                      white_pixels=[int(white.sum()), int(white_reference.sum())],
                      white_on_outer_ring=[int((white & ring).sum()), int(ring.sum())])
        result["frame_in_picture"] = result["pixels_over_32"] > 0
        return result

    def grab_since(self, since):
        """The product's newest screen grab after `since` (the recorder around player._screenshot_grab): the lossless
        picture and when the grab began, counted from the return of the frame's hide_overlays()."""
        entry = self.last_grab
        if entry is None or entry["t"] < since:
            return None, {"seen": False}
        hides = [call for call in self.frame_calls if call["what"] == "hide_overlays" and call["t_done"] <= entry["t"]]
        timing = {"seen": True, "rect": entry["rect"], "grab_took_ms": round((entry["t_done"] - entry["t"]) * 1000, 1),
                  "ms_from_hide_overlays_to_grab": round((entry["t"] - hides[-1]["t_done"]) * 1000, 1) if hides else None,
                  "hide_overlays_took_ms": round((hides[-1]["t_done"] - hides[-1]["t"]) * 1000, 1) if hides else None}
        return entry["array"], timing

    def p4(self, record):
        import cv2
        import numpy as np

        from yesoncheck import player_screenshot

        found = self.open_frame()
        spec, rect = self.call(lambda: (self.player._screenshot_frame.spec, tuple(self.player._screenshot_frame.rect)), "rect")
        self.call(self.player._screenshot_close, "close")
        time.sleep(0.6)
        reference_path = os.path.join(self.out, f"frame_{self.mode}_P4_reference.jpg")

        def reference_grab():
            image = player_screenshot.grab_region(spec, rect).toImage()
            if not image.save(reference_path, "JPG", 95):
                raise RuntimeError("QImage.save could not write the reference JPG")
            return qimage_rgb(image)

        def save_rgb(name, array):
            path = os.path.join(self.out, f"frame_{self.mode}_P4_{name}.png")
            if not cv2.imwrite(path, np.ascontiguousarray(array[:, :, ::-1])):
                raise RuntimeError(f"cv2 could not write {os.path.basename(path)}")
            return os.path.basename(path)

        reference_rgb = self.call(reference_grab, "reference grab")      # the same rectangle with no frame open, lossless
        record["reference"] = {"size": [int(reference_rgb.shape[1]), int(reference_rgb.shape[0])], "rect": list(rect),
                               "quality": 95, "grab_png": save_rgb("reference_grab", reference_rgb)}
        reference = self.decode(reference_path)
        cv2.imwrite(os.path.join(self.out, f"frame_{self.mode}_P4_reference.png"), reference)
        results = record["pictures"] = []

        def again():
            now = self.open_frame()
            if now["frame"] != found["frame"]:
                raise RuntimeError(f"the frame opened at {now['frame']}, the reference was taken at {found['frame']}")
            self.set_tool("move")
            self.click_inside(now)
            time.sleep(SETTLE_S)
            return now

        def one(name, function):
            try:
                now = again()
                state = self.snap()
                since = time.monotonic()
                path = function(now)
                result = self.compare(name, path, reference)             # the JPG the user gets
                grabbed, grab = self.grab_since(since)                   # what the product grabbed from the screen
                if grabbed is not None:
                    grab["png"] = save_rgb(f"{name}_grab", grabbed)
                    grab.update(compare_grab(grabbed, reference_rgb))
                result.update(grab=grab, toolbar_where=now.get("toolbar_where"),
                              in_window_before=(state["frame"] or {}).get("in_window"),
                              marks_in_frame=(state["frame"] or {}).get("marks"),
                              frame_visible_after=self.frame_visible(self.snap()))
            except BaseException:
                result = {"name": name, "harness_error": traceback.format_exc()}
            results.append(result)
            self.call(self.reset_gui, "reset")
            time.sleep(0.4)

        def by_copy(_now):
            from PyQt5.QtWidgets import QApplication

            if self.enter_copies(settle=SETTLE_S) != 1:
                raise RuntimeError("Enter did not produce exactly one copy line")
            files = self.call(lambda: [url.toLocalFile() for url in QApplication.clipboard().mimeData().urls()], "clipboard")
            if not files:
                raise RuntimeError("the clipboard holds no file after the copy")
            return files[0]

        def by_save(_now):
            mark = self.session.capture.mark()
            chord(self.win, VK_CONTROL, VK_S)
            found_lines = self.wait_log(mark, SAVE_WORD, 4.0)
            if not found_lines:
                raise RuntimeError(f"Ctrl+S printed no save line; lines: {self.lines(mark)}")
            time.sleep(SETTLE_S)
            return found_lines[0].split(" — ", 1)[1].strip()

        def by_drag(now):
            start = self.start_drag()
            path = self.watch.info.get("file")
            apc.glide(self.win, start, self.inside(now), 0.5, 20)
            time.sleep(0.3)
            self.end_drag()
            if not path:
                raise RuntimeError("the drag carried no file")
            return path

        one("copy", by_copy)
        one("save", by_save)
        one("drag", by_drag)
        record["toolbar_inside_frame_case"] = "not produced: the toolbar sat " + str(found.get("toolbar_where")) + \
            " the frame at the default place"
        clean = [r.get("frame_in_picture") is False and bool(r.get("same_size")) and (r.get("grab") or {}).get("clean") is True
                 for r in results]
        record["ok"] = all(clean) and all(r.get("frame_visible_after") for r in results)

        def told(r):
            if "harness_error" in r:
                return "HARNESS ERROR"
            g = r.get("grab") or {}
            return (f"in_window={r.get('in_window_before')}; grab {g.get('ms_from_hide_overlays_to_grab')} ms after "
                    f"hide_overlays: max diff={g.get('max_diff')} (2 px band {g.get('band2_max_diff')}, "
                    f"{g.get('band2_pixels_differing')} px differ there; inside {g.get('inner_max_diff')}) white px got/ref="
                    f"{g.get('white_pixels')} box>{CLEAN_LEVELS}={g.get('box_over_limit')}; JPG: same size="
                    f"{r.get('same_size')} max diff={r.get('max_diff')} pixels>32={r.get('pixels_over_32')} "
                    f"box={r.get('box_over_32')}; frame visible after={r.get('frame_visible_after')}")

        record["brief"] = "; ".join(f"{r['name']}: {told(r)}" for r in results)

    # ------------------------------------------------------------------------------------------------------- group: browser

    def group_browser(self):
        self.log = dp.EventLog()
        server = dp.start_server(self.log)
        window = self.geom()["player"]
        x = window[2] + 4
        area = (x, window[1], self.win.screen_w - x - 4, min(660, self.win.screen_h - window[1] - 60))
        process, target = apc.open_browser(self.win, self.log, "edge", server.server_address[1], area, self.session.work,
                                           self.out)
        if not isinstance(target, dict):
            if process is not None:
                apc.stop_browser("edge", process)
            raise RuntimeError(f"no browser page to drop on: {target}")
        self.target = dict(target, process=process)
        self.pids[target["pid"]] = "edge"
        self.pids[process.pid] = "edge"
        self.emit({"item": "browser", "attempt": 0, "mode": self.mode, "group": self.group,
                   "target": {key: value for key, value in target.items() if key != "window"}})
        self.times("P12a_P12b", 3 if self.mode == "auto" else 1, self.p12ab)
        self.times("P11a", 3, self.p11a)

    def p12ab(self, record):
        tag = f"P12a_P12b_{record['attempt']}"
        found = self.open_frame()
        self.click_inside(found)
        time.sleep(SETTLE_S)
        start = self.start_drag()
        apc.glide(self.win, start, self.target["point"], 0.7, 30)
        entered = self.log.wait_for(dp.of(tag, "dragenter"), 4.0)
        time.sleep(0.4)
        info, samples = self.end_drag()
        drop = self.log.wait_for(dp.of(tag, "drop"), 4.0)
        page = dp.public(drop) or {}
        files = page.get("files") or []
        copies_without_click = self.enter_copies(wait=1.5, settle=0.5)
        state_after_enter = self.snap()
        record.update(drag=info, page_dragenter=entered is not None, page_types=page.get("types"),
                      page_files=[{key: entry.get(key) for key in ("name", "size", "type")} for entry in files],
                      samples=samples, copies_on_enter_without_click=copies_without_click,
                      foreground_after_enter=state_after_enter["foreground"])
        browser_front = all(str((samples[label] or {}).get("foreground", "")).startswith("edge:") for label in samples)
        page_ok = len(files) == 1 and str(files[0].get("name", "")).lower().endswith(".jpg") \
            and files[0].get("name") == info.get("file") and files[0].get("size") == info.get("file_size")
        record["p12a_ok"] = browser_front and self.frame_visible(samples["+1000ms"]) and copies_without_click == 0
        record["page_ok"] = page_ok
        # P12b: now click inside the frame
        self.click_inside()
        time.sleep(SETTLE_S)
        clicked = self.focus_report(self.snap())
        copies = self.enter_copies()
        self.set_tool("pencil")
        marks = [self.marks()]
        self.stroke()
        marks.append(self.marks())
        record.update(after_click=clicked, copies_on_enter_after_click=copies, marks=marks)
        record["p12b_ok"] = str(clicked["foreground"]).startswith("app:") and self.focus_ok(clicked) and copies == 1 \
            and marks[1] == marks[0] + 1
        record["ok"] = record["p12a_ok"] and record["p12b_ok"] and page_ok
        record["brief"] = (f"P12a: {self.samples_brief(samples)} || page files={record['page_files']} (drag carried "
                           f"{info.get('file')} {info.get('file_size')} B) enter without a click->copies={copies_without_click}; "
                           f"P12b: after a click fg={clicked['foreground']} focus={clicked['focus']} awake={clicked['awake']} "
                           f"enter->copies={copies} stroke marks {marks[0]}->{marks[1]}")

    def p11a(self, record):
        found = self.open_frame()
        apc.click(self.win, self.target["point"])
        time.sleep(SETTLE_S)
        before = self.focus_report(self.snap())
        self.click_inside(found)
        time.sleep(SETTLE_S)
        after = self.focus_report(self.snap())
        copies = self.enter_copies()
        record.update(browser_in_front=before, after_click=after, copies_on_enter=copies)
        record["ok"] = str(before["foreground"]).startswith("edge:") and self.focus_ok(after) and copies == 1
        record["brief"] = (f"before: fg={before['foreground']} awake={before['awake']}; after the click: fg={after['foreground_is']} "
                           f"active={after['active_is']} focus={after['focus']} awake={after['awake']} "
                           f"holds={after['holds_key_focus']} enter->copies={copies}")

    def out_of_time(self):
        say(f"[fatal] {self.mode}/{self.group}: the child's time limit ({self.args.limit}s) is over - ending the process")
        self.emit({"item": "fatal", "attempt": 0, "mode": self.mode, "group": self.group,
                   "harness_error": f"time limit of {self.args.limit}s reached"})
        sys.stdout.flush()
        os._exit(3)


# ------------------------------------------------------------------------------------------------------------------- child

def child_main(args, win=None, platform="windows"):
    apc.setup_streams()
    faulthandler.enable()
    args.out = os.path.abspath(args.out)
    work = os.path.abspath(args.work)
    from PyQt5.QtWidgets import QDialog

    real_exec = (QDialog.exec_, QDialog.exec)
    session = apc.AppSession(work, name="frame_probe", platform=platform, win=win, qt_messages=True)
    if args.group == "input":
        # P11d needs the product's own phrase dialog to really open (a QInputDialog run with exec_): the harness's guard on
        # QDialog.exec_ is taken off again in this child only. Message boxes stay recorded.
        QDialog.exec_ = lambda dialog, *rest: real_exec[0](dialog, *rest)
        QDialog.exec = lambda dialog, *rest: real_exec[1](dialog, *rest)
    win = session.win
    width = max(440, min(1000, win.screen_w - 464))
    height = max(400, min(720, win.screen_h - 110))
    rect = session.show_player(4, 4, width, height)
    clip = os.path.join(work, "media", apc.CLIP_NAME)
    if not session.player.open_file("A", clip):
        raise RuntimeError("the player did not open the clip")
    session.pump(1.5)
    waited = time.monotonic()
    while apc.sc.running_threads() and time.monotonic() - waited < 60:
        session.pump(0.25)
    say(f"[child {args.mode}/{args.group}] player window {rect}; clip open; dialogs so far: {session.dialogs}")
    with open(args.clip_info, encoding="utf-8") as handle:
        clip_info = json.load(handle)
    probe = Probe(args, session, clip_info)
    worker = threading.Thread(target=probe.run, name="probe-driver", daemon=True)
    limit = threading.Timer(args.limit, probe.out_of_time)
    limit.daemon = True
    limit.start()
    from PyQt5.QtCore import QTimer

    QTimer.singleShot(500, worker.start)
    session.qapp.exec_()
    worker.join(30)
    limit.cancel()
    probe.results.close()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(2 if probe.fatal or worker.is_alive() else 0)


# ------------------------------------------------------------------------------------------------------------------ parent

def drag_full_windows():
    """'Show window contents while dragging': read it, switch it on when it is off, read it again."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
    user32.SystemParametersInfoW.restype = wintypes.BOOL

    def read():
        value = wintypes.BOOL(0)
        if not user32.SystemParametersInfoW(SPI_GETDRAGFULLWINDOWS, 0, ctypes.byref(value), 0):
            raise ctypes.WinError(ctypes.get_last_error())
        return bool(value.value)

    before = read()
    if not before and not user32.SystemParametersInfoW(SPI_SETDRAGFULLWINDOWS, 1, None, SPIF_SENDCHANGE):
        raise ctypes.WinError(ctypes.get_last_error())
    return {"before": before, "switched_on_by_probe": not before, "after": read()}


def parse_plan(text):
    plan = []
    for part in text.split(","):
        mode, group = part.strip().split(":")
        if mode not in MODES or group not in GROUPS or (group == "close" and mode != "auto"):
            raise SystemExit(f"unknown plan entry {part!r}")
        plan.append((mode, group))
    return plan


def close_check(out, base, clip, win=None, exit_wait=75.0):
    """CLOSE_X - the REAL app (python -m yesoncheck.app <clip>: the product's own launch() and its own way out), driven only
    from outside with real input: S (the frame opens in the window), a click in the frame, then a real click on the title
    bar's X. Measured: the exit code, the app's own output (tracebacks), the windows the process showed. Nothing of this
    probe runs inside that process."""
    import psutil

    win = win or apc.extend_win32(dp.Win32())
    work = os.path.join(base, "work_auto_close")
    apc.prepare_work(work, clip)
    # run 2: without a path map the real app's Windows start-up shows a modal "path map error" box (work_paths.json alone
    # is not enough - sidebar_config_paths._offer_path_map_setup) and S never reached the frame. One synthetic share
    # (no real host, nothing is opened through it) makes the start-up quiet, like a configured PC.
    with open(os.path.join(work, "share", ".yesoncheck", "path_map.json"), "w", encoding="utf-8") as handle:
        json.dump({"version": 1, "shares": [{"mac": "/probe_share", "windows": ["\\\\probe-host\\share"]}]}, handle)
    env = apc.isolated_environment(work)
    env.pop("YESONCHECK_SHOT_HOST", None)
    record = {"item": "CLOSE_X", "attempt": 1, "mode": "auto", "group": "close", "ok": None, "steps": []}
    files = {stream: os.path.join(out, f"frame_auto_close_app_{stream}.txt") for stream in ("stdout", "stderr")}
    command = [sys.executable, "-m", "yesoncheck.app", os.path.join(work, "media", apc.CLIP_NAME)]
    began = time.monotonic()
    state = {"process": None, "pids": set()}

    def step(text):
        record["steps"].append(f"{time.monotonic() - began:6.1f}s {text}")
        say(f"[close] {record['steps'][-1]}")

    def text(stream):
        with open(files[stream], encoding="utf-8", errors="replace") as handle:
            return handle.read()

    def pids():
        """The launched process and its children (a venv's python.exe starts the real interpreter as a child)."""
        try:
            root = psutil.Process(state["process"].pid)
            state["pids"] |= {root.pid} | {child.pid for child in root.children(recursive=True)}
        except psutil.NoSuchProcess:
            pass
        return state["pids"]

    def windows():
        known = pids()
        return [info for info in win.top_windows() if info and info["visible"] and info["pid"] in known]

    def main_window():
        big = [info for info in windows() if info["rect"][2] - info["rect"][0] >= 400 and info["rect"][3] - info["rect"][1] > 320]
        return max(big, key=lambda info: (info["rect"][2] - info["rect"][0]) * (info["rect"][3] - info["rect"][1])) if big else None

    def wait(predicate, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            value = predicate()
            if value:
                return value
            if state["process"].poll() is not None:
                return None
            time.sleep(0.2)
        return None

    def shot(name):
        width, height, raw, _pointer = apc.capture_desktop(win)
        path = os.path.join(out, f"frame_auto_close_{name}.png")
        apc.save_png(path, width, height, raw)
        return os.path.basename(path), (width, height, raw)

    def told(infos):
        return [{"class": info["class"], "title": info["title"], "rect": info["rect"]} for info in infos]

    def stop():
        process = state["process"]
        if process is None or process.poll() is not None:
            return
        for target in [psutil.Process(pid) for pid in pids() if psutil.pid_exists(pid)]:
            try:
                target.kill()
            except psutil.NoSuchProcess:
                pass
        process.wait(20)

    try:
        with open(files["stdout"], "wb") as so, open(files["stderr"], "wb") as se:
            state["process"] = process = subprocess.Popen(command, env=env, cwd=apc.ROOT, stdout=so, stderr=se)
        step(f"started python -m yesoncheck.app {apc.CLIP_NAME} (pid {process.pid})")
        window = wait(main_window, 150)
        if window is None:
            raise RuntimeError(f"no main window within 150 s (process exit code so far: {process.poll()}); its windows: "
                               f"{told(windows())}")
        step(f"main window {window['class']} {window['rect']}")
        opened = wait(lambda: "[측정] 열기" in text("stdout"), 60)
        step("the app printed its clip-open line" if opened else "no clip-open line within 60 s - going on")
        time.sleep(2.0)
        window = main_window() or window        # again: whatever was the largest window while the app was starting
        hwnd = window["hwnd"]
        win.place_window(hwnd, 4, 4, min(1000, win.screen_w - 24), min(660, win.screen_h - 100))
        time.sleep(1.0)
        rect = win.window_info(hwnd)["rect"]
        apc.click(win, title_point(rect))
        time.sleep(0.6)
        front = win.window_info(win.user32.GetForegroundWindow())
        record["foreground_before_s"] = {"ours": bool(front) and front["pid"] in pids(), "class": front and front["class"]}
        apc.press_key(win, VK_S)
        in_window = wait(lambda: IN_WINDOW_WORD in text("stdout"), 8)
        record["in_window_line"] = bool(in_window)
        step(f"real S: in-window line={bool(in_window)}")
        time.sleep(0.6)
        name, (width, height, raw) = shot("frame_open")
        seen = analyse(raw, width, height)
        record.update(png_frame_open=name, frames_in_picture=seen["frames"])
        if len(seen["frames"]) == 1:
            left, top, right, bottom = seen["frames"][0]
            apc.click(win, [left + (right - left) // 2, top + (bottom - top) * 2 // 5])
            time.sleep(SETTLE_S)
        record["windows_before_x"] = told(windows())
        record["window_rect"] = rect = win.window_info(hwnd)["rect"]
        point = title_button(hwnd, TITLE_CLOSE)
        record["x_button"] = {"point": point, "known_by": "WM_GETTITLEBARINFOEX"} if point is not None else \
            {"point": estimated_title_button(win, rect, TITLE_CLOSE), "known_by": "estimate (Windows gave no rectangle)"}
        output_before = (text("stdout"), text("stderr"))
        apc.click(win, record["x_button"]["point"])
        clicked = time.monotonic()
        step(f"real click on the title bar's X at {record['x_button']}")
        try:
            record["exit_code"] = process.wait(exit_wait)
            record["seconds_from_x_to_exit"] = round(time.monotonic() - clicked, 1)
            step(f"the process ended by itself: exit code {record['exit_code']} after {record['seconds_from_x_to_exit']} s")
        except subprocess.TimeoutExpired:
            record["exit_code"] = None
            record["windows_still_open"] = told(windows())
            record["png_still_open"] = shot("still_open")[0]
            step(f"still running {exit_wait:g} s after the click - its windows: {record['windows_still_open']}")
        output = (text("stdout"), text("stderr"))
        bad_words = ("Traceback", "Fatal Python error", "QThread: Destroyed", "Windows fatal exception", "Segmentation fault")
        record["bad_output_lines"] = [line for stream in output for line in stream.splitlines()
                                      if any(word in line for word in bad_words)][:20]
        record["screenshot_lines"] = [line for line in output[0].splitlines() if LOG_PREFIX in line]
        record["stdout_after_x"] = output[0][len(output_before[0]):].splitlines()[-40:]
        record["stderr_lines"] = output[1].splitlines()[-60:]
        record["output_files"] = [os.path.basename(path) for path in files.values()]
        record["ok"] = record["exit_code"] == 0 and record["in_window_line"] and not record["bad_output_lines"]
        record["brief"] = (f"in-window line after a real S={record['in_window_line']}; real click on X -> exit code "
                           f"{record['exit_code']} after {record.get('seconds_from_x_to_exit')} s; lines with a traceback / "
                           f"fatal error in the app's output: {len(record['bad_output_lines'])}; windows of the process "
                           f"before the click: {[(w['class'], w['title']) for w in record['windows_before_x']]}")
    except BaseException:
        record["harness_error"] = traceback.format_exc()
        try:
            record["png_at_error"] = shot("error")[0]
        except BaseException:
            record["png_error"] = traceback.format_exc()
    finally:
        try:
            stop()
        except BaseException:
            record["stop_error"] = traceback.format_exc()
    with open(os.path.join(out, "frame_results_auto_close.jsonl"), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    say(f"[auto/close] CLOSE_X #1: ok={record['ok']} {record.get('brief', '')}" +
        ("  HARNESS ERROR\n" + record["harness_error"] if "harness_error" in record else ""))
    return {"exit": 0 if "harness_error" not in record else 2, "app_exit": record.get("exit_code"),
            "seconds": round(time.monotonic() - began, 1)}


def parent_main(args):
    apc.setup_streams()
    out = args.out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    setting = drag_full_windows()
    say(f"[parent] SPI_GETDRAGFULLWINDOWS: {setting}")
    base = os.path.realpath(tempfile.mkdtemp(prefix="frame_probe_", dir=os.environ.get("RUNNER_TEMP") or None))
    media = os.path.join(base, "media_source")
    os.makedirs(media)
    clip = os.path.join(media, apc.CLIP_NAME)
    clip_info = dict(make_pattern_clip(clip), name=apc.CLIP_NAME)
    clip_info_path = os.path.join(base, "clip_info.json")
    with open(clip_info_path, "w", encoding="utf-8") as handle:
        json.dump(clip_info, handle)
    say(f"[parent] synthetic clip: {clip_info}")
    exits = {}
    for mode, group in parse_plan(args.plan):
        name = f"{mode}_{group}"
        if group == "close":
            say("\n[parent] ===== auto / close (the real app, driven from outside) =====")
            exits[name] = close_check(out, base, clip)
            continue
        work = os.path.join(base, f"work_{name}")
        apc.prepare_work(work, clip)
        limit = STARTUP_S + GROUP_S[group]
        env = apc.isolated_environment(work)
        if mode == "overlay":
            env["YESONCHECK_SHOT_HOST"] = "overlay"
        else:
            env.pop("YESONCHECK_SHOT_HOST", None)
        command = [sys.executable, os.path.abspath(__file__), "--child", "--mode", mode, "--group", group, "--work", work,
                   "--out", out, "--clip-info", clip_info_path, "--limit", str(limit)]
        say(f"\n[parent] ===== {mode} / {group} (child time limit {limit}s) =====")
        began = time.monotonic()
        process = subprocess.Popen(command, env=env, cwd=apc.ROOT)
        try:
            code = process.wait(limit + 60)
        except subprocess.TimeoutExpired:
            done = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, text=True,
                                  errors="replace")
            say(f"[parent] {name}: the child ignored its own time limit - taskkill -> {done.returncode} {done.stdout.strip()}")
            code = "killed"
        exits[name] = {"exit": code, "seconds": round(time.monotonic() - began, 1)}
        say(f"[parent] {name}: exit {code} after {exits[name]['seconds']}s")
    with open(os.path.join(out, "frame_exits.json"), "w", encoding="utf-8") as handle:
        json.dump({"label": args.label, "exits": exits, "drag_full_windows": setting, "clip": clip_info}, handle, indent=1)
    render(out)
    return 0 if all(value["exit"] == 0 for value in exits.values()) else 1


# ------------------------------------------------------------------------------------------------------------------- table

def load(out):
    records = []
    for name in sorted(os.listdir(out)):
        if name.startswith("frame_results_") and name.endswith(".jsonl"):
            with open(os.path.join(out, name), encoding="utf-8") as handle:
                records += [json.loads(line) for line in handle if line.strip()]
    return records


def render(out):
    records = load(out)
    lines = ["frame probe (phase 3) - per item and mode: attempts that met the item's criteria / attempts",
             "(ok=None: the harness could not decide - see the record; overlay = the product's escape hatch, the baseline)", ""]
    exits_path = os.path.join(out, "frame_exits.json")
    if os.path.exists(exits_path):
        with open(exits_path, encoding="utf-8") as handle:
            extra = json.load(handle)
        lines += [f"product: {extra.get('label')}", f"drag full windows: {extra['drag_full_windows']}",
                  f"children: {extra['exits']}", ""]
    keys = []
    for record in records:
        key = (record["item"], record["mode"])
        if record["item"] not in ("environment", "browser") and key not in keys:
            keys.append(key)
    for item, mode in sorted(keys):
        rows = [r for r in records if r["item"] == item and r["mode"] == mode]
        good = sum(1 for r in rows if r.get("ok") is True)
        label = f" [{rows[0]['label']}]" if rows[0].get("label") else ""
        lines.append(f"{item:<10} {mode:<8} {good}/{len(rows)}{label}")
        for r in rows:
            problems = []
            if "harness_error" in r:
                problems.append("HARNESS ERROR: " + r["harness_error"].strip().splitlines()[-1])
            if r.get("unhandled"):
                problems.append(f"{len(r['unhandled'])} unhandled exception(s)")
            if r.get("dialogs"):
                problems.append(f"dialogs: {r['dialogs']}")
            errors = [line for line in r.get("stderr", []) if "Traceback" in line or "Error" in line]
            if errors:
                problems.append(f"stderr: {errors[:3]}")
            lines.append(f"    #{r['attempt']} ok={r.get('ok')}: {r.get('brief', '')}" +
                         ("".join(f"\n        ! {p}" for p in problems)))
        lines.append("")
    text = "\n".join(lines)
    with open(os.path.join(out, "frame_table.txt"), "w", encoding="utf-8") as handle:
        handle.write(text + "\n")
    say(text)


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="frame_probe_out")
    parser.add_argument("--plan", default=DEFAULT_PLAN)
    parser.add_argument("--label", default="", help="which product commit is measured (goes into the table's first lines)")
    parser.add_argument("--render")
    parser.add_argument("--child", action="store_true")
    parser.add_argument("--mode", choices=MODES)
    parser.add_argument("--group", choices=GROUPS)
    parser.add_argument("--work")
    parser.add_argument("--clip-info")
    parser.add_argument("--limit", type=float, default=600)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.render:
        apc.setup_streams()
        render(os.path.abspath(args.render))
        return 0
    if args.child:
        return child_main(args)
    return parent_main(args)


if __name__ == "__main__":
    sys.exit(main())
