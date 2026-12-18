#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Diagnostic probe (Windows only, never merged): what does a Chromium page receive when a PyQt5 window drags a file into it?

  python ci/drop_probe.py --out probe_out

What it does on a real Windows desktop (the GitHub-hosted runner):
  1. serves one local page (127.0.0.1, ephemeral port) whose dragenter/dragover handlers accept a copy and whose drop handler
     POSTs what the DataTransfer held (types, items, files + readable byte count, text/uri-list, ...);
  2. opens that page in Microsoft Edge and, if installed, Google Chrome (--app mode, fresh profile) and finds the real window
     rectangle with Win32;
  3. shows a small PyQt5 window (Qt platform "windows") that starts one drag variant when the left button goes down on it;
  4. drives the mouse with SendInput from a helper thread: press on the source, stepped moves to the page, pause, release;
  5. prints one JSON line per attempt and a final table, and saves desktop screenshots into --out.

Variants:
  qt_app         QDrag with yesoncheck.screenshot_drag.drag_mime(image, path) + drag_pixmap(image), exec_(Qt.CopyAction)
  qt_urls_only   QDrag whose mime holds only setUrls([file URL])
  shell          SHCreateDataObject(parent PIDL, child PIDL of the JPG) + SHDoDragDrop(hwnd, obj, NULL, DROPEFFECT_COPY, &effect)
  qt_image_only  QDrag whose mime holds only setImageData(image)
Two more Qt mimes repeat what the earlier diagnostic build (branch diag/windows-drag-variants) sent, to see what a page got then:
  qt_urls_marker       file URL + the app's marker format                (that build's variant 2, "no image")
  qt_filenamew_marker  registered format "FileNameW" + the app's marker  (that build's variant 4, "file name only")

Exit code: 0 when at least one variant produced a page `drop` report (the measurement is meaningful), 1 when no drag ever
reached a page drop (mechanics failure - the table says nothing), 2 on a probe error. The exit code encodes no hypothesis.

Everything here is synthetic: a drawn test image, invented file names, the runner's own desktop.
"""
import argparse
import ctypes
import faulthandler
import http.server
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import uuid
import zlib
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

VARIANTS = ("qt_app", "qt_urls_only", "shell", "qt_image_only", "qt_urls_marker", "qt_filenamew_marker")
FILENAMEW_FORMAT = 'application/x-qt-windows-mime;value="FileNameW"'     # Qt on Windows offers this as the registered format "FileNameW"
KOREAN_VARIANTS = ("qt_app", "qt_urls_only", "shell")      # variants also run once with the Korean file name
FILE_NAMES = {"ascii": "probe_shot_f0001.jpg", "korean": "시험_그림_f0001.jpg"}

SOURCE_RECT = (30, 200, 240, 180)       # x, y, w, h of the PyQt5 source window (client area)
BROWSER_RECT = (300, 30, 690, 640)      # x, y, w, h asked of the browser window (the real rectangle is read back)

READY_TIMEOUT_S = 60.0          # page "ready" ping after launching a browser
PRESS_TIMEOUT_S = 3.0           # source window's mousePressEvent after the synthetic button-down
ENTER_TIMEOUT_S = 3.0           # page dragenter after the cursor arrived over the page
RETURN_TIMEOUT_S = 10.0         # drag call returning after the synthetic button-up
DROP_TIMEOUT_S = 6.0            # page drop report after the drag call returned
TIME_LIMIT_S = 540              # whole probe: dump every thread's stack and exit

DROP_ACTIONS = {0: "IgnoreAction", 1: "CopyAction", 2: "MoveAction", 4: "LinkAction", 0x8002: "TargetMoveAction"}
DROP_EFFECTS = {0: "DROPEFFECT_NONE", 1: "DROPEFFECT_COPY", 2: "DROPEFFECT_MOVE", 4: "DROPEFFECT_LINK"}
HRESULTS = {0x00000000: "S_OK", 0x00040100: "DRAGDROP_S_DROP", 0x00040101: "DRAGDROP_S_CANCEL"}
STANDARD_FORMATS = {1: "CF_TEXT", 2: "CF_BITMAP", 3: "CF_METAFILEPICT", 4: "CF_SYLK", 5: "CF_DIF", 6: "CF_TIFF",
                    7: "CF_OEMTEXT", 8: "CF_DIB", 9: "CF_PALETTE", 10: "CF_PENDATA", 11: "CF_RIFF", 12: "CF_WAVE",
                    13: "CF_UNICODETEXT", 14: "CF_ENHMETAFILE", 15: "CF_HDROP", 16: "CF_LOCALE", 17: "CF_DIBV5"}
CLIPBOARD_KEY = "same mime on the OLE clipboard (OleGetClipboard)"
CLIPBOARD_CAVEAT = ("Qt variants: the Windows-side list is read from the same QMimeData put on the OLE clipboard, not from the drag's "
                    "own data object. Two possible differences: the OS may add formats it synthesizes itself on the clipboard (CF_TEXT/"
                    "CF_OEMTEXT/CF_LOCALE, CF_BITMAP...), and Qt 5's drag data object (QWindowsDropDataObject) withholds CF_UNICODETEXT/"
                    "CF_TEXT/UniformResourceLocator(W) when the mime's only format is a list of local-file URLs (qt_urls_only).")
WIDE_TEXT_FORMATS = ("FileNameW", "UniformResourceLocatorW")
ANSI_TEXT_FORMATS = ("FileName", "UniformResourceLocator")

PAGE = r"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>drop-probe-__BROWSER__</title>
<style>
  html, body { margin: 0; height: 100%; overflow: hidden; font: 14px sans-serif; }
  #zone { position: fixed; left: 0; top: 0; right: 0; bottom: 0; display: flex; align-items: center; justify-content: center;
          background: #e8f0fe; border: 6px dashed #3b6fd8; box-sizing: border-box; }
  #zone.over { background: #c8f7c5; }
</style>
</head>
<body>
<div id="zone"><div id="log">drop probe (__BROWSER__): waiting</div></div>
<script>
(function () {
  var browser = '__BROWSER__';
  var zone = document.getElementById('zone');
  var logEl = document.getElementById('log');
  var depth = 0, overCount = 0, seq = 0;
  var KNOWN = ['Files', 'text/uri-list', 'text/plain', 'text/html'];

  function post(obj) {
    obj.browser = browser;
    obj.seq = ++seq;
    obj.t_page_ms = Math.round(performance.now());
    return fetch('/event', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(obj)})
      .catch(function (err) { logEl.textContent = 'POST /event failed: ' + err; });
  }

  function describe(dt) {
    var out = {};
    out.types = Array.from(dt.types);
    out.items = Array.from(dt.items).map(function (it) { return {kind: it.kind, type: it.type}; });
    out.effectAllowed = dt.effectAllowed;
    out.dropEffect = dt.dropEffect;
    out.files_length = dt.files.length;
    return out;
  }

  function guarded(name, fn) {
    return function (e) {
      try { fn(e); }
      catch (err) { post({kind: 'error', where: name, message: String(err && err.stack || err)}); }
    };
  }

  window.addEventListener('error', function (e) { post({kind: 'error', where: 'window.onerror', message: String(e.message)}); });
  window.addEventListener('unhandledrejection', function (e) { post({kind: 'error', where: 'unhandledrejection', message: String(e.reason)}); });

  document.addEventListener('dragenter', guarded('dragenter', function (e) {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
    depth++;
    if (depth === 1) {
      overCount = 0;
      zone.className = 'over';
      var rep = describe(e.dataTransfer);
      rep.kind = 'dragenter';
      post(rep);
    }
  }));

  document.addEventListener('dragover', guarded('dragover', function (e) {
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
    overCount++;
  }));

  document.addEventListener('dragleave', guarded('dragleave', function (e) {
    depth--;
    if (depth <= 0) {
      depth = 0;
      zone.className = '';
      post({kind: 'dragleave', overCount: overCount});
    }
  }));

  document.addEventListener('drop', guarded('drop', function (e) {
    e.preventDefault();
    depth = 0;
    zone.className = '';
    var dt = e.dataTransfer;
    var rep = describe(dt);            // everything read from dt must be read now: it is emptied when this handler returns
    rep.overCount = overCount;
    rep.clientX = e.clientX;
    rep.clientY = e.clientY;
    rep.uri_list = dt.getData('text/uri-list');
    rep.text_plain = dt.getData('text/plain');
    rep.text_html_length = dt.getData('text/html').length;
    rep.other_data_lengths = {};
    rep.types.forEach(function (t) { if (KNOWN.indexOf(t) < 0) rep.other_data_lengths[t] = dt.getData(t).length; });
    rep.item_files = Array.from(dt.items).map(function (it) {
      if (it.kind !== 'file') return null;
      var f = it.getAsFile();
      return f ? {name: f.name, size: f.size, type: f.type} : 'getAsFile() returned null';
    });
    var files = Array.from(dt.files);
    rep.files = files.map(function (f) { return {name: f.name, size: f.size, type: f.type}; });
    var sync = JSON.parse(JSON.stringify(rep));
    sync.kind = 'drop_sync';
    post(sync);
    Promise.all(files.map(function (f, i) {
      return f.arrayBuffer().then(function (buf) {
        rep.files[i].byteLength = buf.byteLength;
        rep.files[i].head_hex = Array.from(new Uint8Array(buf.slice(0, 4))).map(function (b) { return ('0' + b.toString(16)).slice(-2); }).join('');
      }, function (err) { rep.files[i].read_error = String(err); });
    })).then(function () {
      rep.kind = 'drop';
      logEl.textContent = 'drop: ' + rep.types.join(', ') + ' / files ' + rep.files.length;
      post(rep);
    });
  }));

  post({kind: 'ready', innerWidth: window.innerWidth, innerHeight: window.innerHeight, outerWidth: window.outerWidth,
        outerHeight: window.outerHeight, screenX: window.screenX, screenY: window.screenY,
        devicePixelRatio: window.devicePixelRatio, userAgent: navigator.userAgent});
})();
</script>
</body>
</html>
"""


def say(*parts, **kwargs):
    print(*parts, flush=True, **kwargs)


# ---------------------------------------------------------------------------------------------------------------- page events

class EventLog:
    """What the page POSTed (thread-safe). Each event is tagged with the attempt that was current when it arrived."""

    def __init__(self):
        self._cond = threading.Condition()
        self._events = []
        self._attempt = None

    def set_attempt(self, tag):
        with self._cond:
            self._attempt = tag

    def add(self, event):
        with self._cond:
            event["_attempt"] = self._attempt
            event["_t"] = round(time.monotonic(), 3)
            self._events.append(event)
            self._cond.notify_all()

    def find(self, predicate):
        with self._cond:
            return [event for event in self._events if predicate(event)]

    def wait_for(self, predicate, timeout):
        """First event matching predicate, waiting up to timeout seconds; None when none came."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                for event in self._events:
                    if predicate(event):
                        return event
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(remaining)


def of(tag, kind):
    return lambda event: event.get("_attempt") == tag and event.get("kind") == kind


def public(event):
    """A page event without the probe's bookkeeping keys."""
    if event is None:
        return None
    return {key: value for key, value in event.items() if not key.startswith("_") and key not in ("browser", "seq")}


def start_server(log):
    class Handler(http.server.BaseHTTPRequestHandler):
        def _send(self, status, body=b"", content_type="text/plain; charset=utf-8"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/":
                self._send(404, b"not found")
                return
            browser = urllib.parse.parse_qs(parsed.query).get("browser", ["unknown"])[0]
            browser = re.sub(r"[^a-z0-9_]", "", browser.lower()) or "unknown"
            self._send(200, PAGE.replace("__BROWSER__", browser).encode("utf-8"), "text/html; charset=utf-8")

        def do_POST(self):
            if self.path != "/event":
                self._send(404, b"not found")
                return
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            event = json.loads(body.decode("utf-8"))        # a bad body raises: socketserver prints the traceback
            if not isinstance(event, dict):
                raise ValueError(f"/event body is not a JSON object: {body[:200]!r}")
            log.add(event)
            self._send(204)

        def log_message(self, fmt, *args):      # request lines are noise - the probe prints the page events itself
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="probe-http", daemon=True).start()
    return server


# ------------------------------------------------------------------------------------------------------------------ PNG file

def write_png(path, width, height, bgra):
    """Write 32-bit BGRA rows (top-down) as an RGB PNG - stdlib only."""
    if len(bgra) != width * height * 4:
        raise ValueError(f"expected {width * height * 4} bytes of BGRA, got {len(bgra)}")
    rgb = bytearray(width * height * 3)
    rgb[0::3] = bgra[2::4]
    rgb[1::3] = bgra[1::4]
    rgb[2::3] = bgra[0::4]
    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    with open(path, "wb") as handle:
        handle.write(b"\x89PNG\r\n\x1a\n")
        handle.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)))
        handle.write(chunk(b"IDAT", zlib.compress(bytes(raw), 6)))
        handle.write(chunk(b"IEND", b""))


# --------------------------------------------------------------------------------------------------------------------- Win32

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", INPUTUNION)]


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hCursor", ctypes.c_void_p),
                ("ptScreenPos", wintypes.POINT)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


class FORMATETC(ctypes.Structure):
    _fields_ = [("cfFormat", wintypes.WORD), ("ptd", ctypes.c_void_p), ("dwAspect", wintypes.DWORD),
                ("lindex", wintypes.LONG), ("tymed", wintypes.DWORD)]


class STGMEDIUM(ctypes.Structure):
    _fields_ = [("tymed", wintypes.DWORD), ("handle", ctypes.c_void_p), ("pUnkForRelease", ctypes.c_void_p)]


def guid(text):
    return GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


def hresult_text(hr):
    code = hr & 0xFFFFFFFF
    name = HRESULTS.get(code)
    return f"0x{code:08X}" + (f" {name}" if name else "")


def check_hr(hr, what):
    if hr < 0:
        raise OSError(f"{what} failed: {hresult_text(hr)} {ctypes.FormatError(hr)}")
    return hr


def _proto(dll, name, restype, *argtypes):
    function = getattr(dll, name)
    function.restype = restype
    function.argtypes = list(argtypes)
    return function


class Win32:
    """The Win32 calls the probe needs (ctypes). Built only on Windows."""

    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1
    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_ABSOLUTE = 0x8000
    KEYEVENTF_KEYUP = 0x0002
    VK_ESCAPE = 0x1B
    GA_ROOT = 2
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040
    SRCCOPY = 0x00CC0020
    CAPTUREBLT = 0x40000000
    CURSOR_SHOWING = 0x0001
    DI_NORMAL = 0x0003
    DATADIR_GET = 1
    DVASPECT_CONTENT = 1
    TYMED_HGLOBAL = 1
    CF_HDROP = 15
    DROPEFFECT_COPY = 1

    def __init__(self):
        void_p, c_int, c_long = ctypes.c_void_p, ctypes.c_int, ctypes.c_long
        DWORD, UINT, BOOL = wintypes.DWORD, wintypes.UINT, wintypes.BOOL
        self.user32 = u = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = g = ctypes.WinDLL("gdi32", use_last_error=True)
        self.kernel32 = k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.shell32 = s = ctypes.WinDLL("shell32", use_last_error=True)
        self.ole32 = o = ctypes.WinDLL("ole32", use_last_error=True)
        self.shcore = ctypes.WinDLL("shcore", use_last_error=True)
        self.WNDENUMPROC = ctypes.WINFUNCTYPE(BOOL, void_p, wintypes.LPARAM)

        _proto(self.shcore, "SetProcessDpiAwareness", c_long, c_int)
        _proto(u, "GetSystemMetrics", c_int, c_int)
        _proto(u, "GetDpiForSystem", UINT)
        _proto(u, "SendInput", UINT, UINT, ctypes.POINTER(INPUT), c_int)
        _proto(u, "GetCursorPos", BOOL, ctypes.POINTER(wintypes.POINT))
        _proto(u, "WindowFromPoint", void_p, wintypes.POINT)
        _proto(u, "GetAncestor", void_p, void_p, UINT)
        _proto(u, "EnumWindows", BOOL, self.WNDENUMPROC, wintypes.LPARAM)
        _proto(u, "EnumChildWindows", BOOL, void_p, self.WNDENUMPROC, wintypes.LPARAM)
        _proto(u, "GetWindowThreadProcessId", DWORD, void_p, ctypes.POINTER(DWORD))
        _proto(u, "IsWindowVisible", BOOL, void_p)
        _proto(u, "GetWindowTextW", c_int, void_p, ctypes.c_wchar_p, c_int)
        _proto(u, "GetClassNameW", c_int, void_p, ctypes.c_wchar_p, c_int)
        _proto(u, "GetWindowRect", BOOL, void_p, ctypes.POINTER(wintypes.RECT))
        _proto(u, "SetWindowPos", BOOL, void_p, void_p, c_int, c_int, c_int, c_int, UINT)
        _proto(u, "GetClipboardFormatNameW", c_int, UINT, ctypes.c_wchar_p, c_int)
        _proto(u, "GetDC", void_p, void_p)
        _proto(u, "ReleaseDC", c_int, void_p, void_p)
        _proto(u, "GetCursorInfo", BOOL, ctypes.POINTER(CURSORINFO))
        _proto(u, "DrawIconEx", BOOL, void_p, c_int, c_int, void_p, c_int, c_int, UINT, void_p, UINT)
        _proto(g, "CreateCompatibleDC", void_p, void_p)
        _proto(g, "CreateCompatibleBitmap", void_p, void_p, c_int, c_int)
        _proto(g, "SelectObject", void_p, void_p, void_p)
        _proto(g, "BitBlt", BOOL, void_p, c_int, c_int, c_int, c_int, void_p, c_int, c_int, DWORD)
        _proto(g, "GetDIBits", c_int, void_p, void_p, UINT, UINT, void_p, ctypes.POINTER(BITMAPINFO), UINT)
        _proto(g, "DeleteObject", BOOL, void_p)
        _proto(g, "DeleteDC", BOOL, void_p)
        _proto(k, "GetCurrentProcessId", DWORD)
        _proto(k, "ProcessIdToSessionId", BOOL, DWORD, ctypes.POINTER(DWORD))
        _proto(k, "GlobalSize", ctypes.c_size_t, void_p)
        _proto(k, "GlobalLock", void_p, void_p)
        _proto(k, "GlobalUnlock", BOOL, void_p)
        _proto(s, "IsUserAnAdmin", BOOL)
        _proto(s, "SHParseDisplayName", c_long, ctypes.c_wchar_p, void_p, ctypes.POINTER(void_p), wintypes.ULONG,
               ctypes.POINTER(wintypes.ULONG))
        _proto(s, "SHCreateDataObject", c_long, void_p, UINT, ctypes.POINTER(void_p), void_p, ctypes.POINTER(GUID),
               ctypes.POINTER(void_p))
        try:
            self.SHDoDragDrop = s.SHDoDragDrop
            self.shdodragdrop_export = "by name"
        except AttributeError:
            self.SHDoDragDrop = s[88]
            self.shdodragdrop_export = "by ordinal 88 (shell32 has no export named SHDoDragDrop)"
        self.SHDoDragDrop.restype = c_long
        self.SHDoDragDrop.argtypes = [void_p, void_p, void_p, DWORD, ctypes.POINTER(DWORD)]
        _proto(s, "DragQueryFileW", UINT, void_p, UINT, ctypes.c_wchar_p, UINT)
        _proto(o, "CoTaskMemFree", None, void_p)
        _proto(o, "ReleaseStgMedium", None, ctypes.POINTER(STGMEDIUM))
        _proto(o, "OleGetClipboard", c_long, ctypes.POINTER(void_p))

        self.dpi_awareness_hr = self.shcore.SetProcessDpiAwareness(2)     # per-monitor: every coordinate below is physical px
        self.screen_w = u.GetSystemMetrics(0)
        self.screen_h = u.GetSystemMetrics(1)
        self.cursor_mismatches = 0

    # -- environment

    def environment(self):
        session = wintypes.DWORD(0)
        if not self.kernel32.ProcessIdToSessionId(self.kernel32.GetCurrentProcessId(), ctypes.byref(session)):
            raise ctypes.WinError(ctypes.get_last_error())
        return {"SetProcessDpiAwareness(2)": hresult_text(self.dpi_awareness_hr),
                "screen_px": [self.screen_w, self.screen_h], "system_dpi": self.user32.GetDpiForSystem(),
                "session_id": session.value, "is_admin": bool(self.shell32.IsUserAnAdmin()),
                "mouse_buttons_swapped": bool(self.user32.GetSystemMetrics(23)),
                "SHDoDragDrop export": self.shdodragdrop_export}

    # -- synthetic input

    def _send(self, item):
        if self.user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(INPUT)) != 1:
            raise ctypes.WinError(ctypes.get_last_error(), "SendInput inserted no event (blocked input?)")

    def _mouse(self, flags, dx=0, dy=0):
        item = INPUT(type=self.INPUT_MOUSE)
        item.u.mi = MOUSEINPUT(dx, dy, 0, flags, 0, 0)
        self._send(item)

    def cursor_pos(self):
        point = wintypes.POINT()
        if not self.user32.GetCursorPos(ctypes.byref(point)):
            raise ctypes.WinError(ctypes.get_last_error())
        return [point.x, point.y]

    def move_to(self, x, y):
        """Absolute move on the primary screen (0..65535 across the screen), then check where the cursor really is."""
        nx = (x * 65535 + (self.screen_w - 1) // 2) // (self.screen_w - 1)
        ny = (y * 65535 + (self.screen_h - 1) // 2) // (self.screen_h - 1)
        self._mouse(self.MOUSEEVENTF_MOVE | self.MOUSEEVENTF_ABSOLUTE, nx, ny)
        got = self.cursor_pos()
        if abs(got[0] - x) > 1 or abs(got[1] - y) > 1:
            self.cursor_mismatches += 1
            if self.cursor_mismatches <= 5:
                say(f"[input] cursor is at {got} after an absolute move to {[x, y]} (mismatch #{self.cursor_mismatches})")

    def left_down(self):
        self._mouse(self.MOUSEEVENTF_LEFTDOWN)

    def left_up(self):
        self._mouse(self.MOUSEEVENTF_LEFTUP)

    def press_escape(self):
        for flags in (0, self.KEYEVENTF_KEYUP):
            item = INPUT(type=self.INPUT_KEYBOARD)
            item.u.ki = KEYBDINPUT(self.VK_ESCAPE, 0, flags, 0, 0)
            self._send(item)

    # -- windows

    def window_info(self, hwnd):
        if not hwnd:
            return None
        pid = wintypes.DWORD(0)
        self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        title = ctypes.create_unicode_buffer(256)
        self.user32.GetWindowTextW(hwnd, title, 256)
        cls = ctypes.create_unicode_buffer(256)
        self.user32.GetClassNameW(hwnd, cls, 256)
        rect = wintypes.RECT()
        self.user32.GetWindowRect(hwnd, ctypes.byref(rect))
        return {"hwnd": hwnd, "pid": pid.value, "class": cls.value, "title": title.value,
                "rect": [rect.left, rect.top, rect.right, rect.bottom], "visible": bool(self.user32.IsWindowVisible(hwnd))}

    def _enumerate(self, call):
        found = []

        def collect(hwnd, _lparam):
            found.append(hwnd)
            return True

        callback = self.WNDENUMPROC(collect)
        call(callback)
        return [self.window_info(hwnd) for hwnd in found]

    def top_windows(self):
        return self._enumerate(lambda callback: self.user32.EnumWindows(callback, 0))

    def child_windows(self, parent):
        return self._enumerate(lambda callback: self.user32.EnumChildWindows(parent, callback, 0))

    def describe_point(self, x, y):
        hwnd = self.user32.WindowFromPoint(wintypes.POINT(x, y))
        root = self.user32.GetAncestor(hwnd, self.GA_ROOT) if hwnd else None
        return {"window": self.window_info(hwnd), "root": self.window_info(root)}

    def place_window(self, hwnd, x, y, w, h):
        if not self.user32.SetWindowPos(hwnd, None, x, y, w, h, self.SWP_NOACTIVATE | self.SWP_SHOWWINDOW):
            raise ctypes.WinError(ctypes.get_last_error())

    # -- screenshot (GDI, callable from any thread - also while the GUI thread sits inside a drag)

    def grab_png(self, path):
        u, g = self.user32, self.gdi32
        w, h = self.screen_w, self.screen_h
        screen = u.GetDC(None)
        if not screen:
            raise OSError("GetDC(NULL) failed")
        memory = g.CreateCompatibleDC(screen)
        bitmap = g.CreateCompatibleBitmap(screen, w, h)
        try:
            previous = g.SelectObject(memory, bitmap)
            if not g.BitBlt(memory, 0, 0, w, h, screen, 0, 0, self.SRCCOPY | self.CAPTUREBLT):
                raise ctypes.WinError(ctypes.get_last_error())
            cursor = CURSORINFO(cbSize=ctypes.sizeof(CURSORINFO))
            if u.GetCursorInfo(ctypes.byref(cursor)) and cursor.flags & self.CURSOR_SHOWING:
                u.DrawIconEx(memory, cursor.ptScreenPos.x, cursor.ptScreenPos.y, cursor.hCursor, 0, 0, 0, None, self.DI_NORMAL)
            g.SelectObject(memory, previous)
            info = BITMAPINFO()
            info.bmiHeader = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            pixels = ctypes.create_string_buffer(w * h * 4)
            if g.GetDIBits(memory, bitmap, 0, h, pixels, ctypes.byref(info), 0) != h:
                raise OSError("GetDIBits did not return every scan line")
        finally:
            g.DeleteObject(bitmap)
            g.DeleteDC(memory)
            u.ReleaseDC(None, screen)
        write_png(path, w, h, pixels.raw)

    # -- COM (IDataObject through the vtable)

    @staticmethod
    def _method(pointer, index, restype, argtypes, *args):
        vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        function = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])
        return function(pointer, *args)

    def release(self, pointer):
        if pointer:
            self._method(pointer, 2, wintypes.ULONG, [])

    def format_name(self, cf):
        if cf in STANDARD_FORMATS:
            return STANDARD_FORMATS[cf]
        name = ctypes.create_unicode_buffer(256)
        if self.user32.GetClipboardFormatNameW(cf, name, 256):
            return name.value
        return f"#{cf}"

    def hglobal_bytes(self, data_object, cf):
        """IDataObject::GetData(cf, TYMED_HGLOBAL) -> bytes."""
        fmt = FORMATETC(cf, None, self.DVASPECT_CONTENT, -1, self.TYMED_HGLOBAL)
        medium = STGMEDIUM()
        check_hr(self._method(data_object, 3, ctypes.c_long, [ctypes.POINTER(FORMATETC), ctypes.POINTER(STGMEDIUM)],
                              ctypes.byref(fmt), ctypes.byref(medium)), f"IDataObject::GetData({self.format_name(cf)})")
        try:
            size = self.kernel32.GlobalSize(medium.handle)
            address = self.kernel32.GlobalLock(medium.handle)
            if not address:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                return ctypes.string_at(address, size)
            finally:
                self.kernel32.GlobalUnlock(medium.handle)
        finally:
            self.ole32.ReleaseStgMedium(ctypes.byref(medium))

    def hdrop_paths(self, data_object):
        fmt = FORMATETC(self.CF_HDROP, None, self.DVASPECT_CONTENT, -1, self.TYMED_HGLOBAL)
        medium = STGMEDIUM()
        check_hr(self._method(data_object, 3, ctypes.c_long, [ctypes.POINTER(FORMATETC), ctypes.POINTER(STGMEDIUM)],
                              ctypes.byref(fmt), ctypes.byref(medium)), "IDataObject::GetData(CF_HDROP)")
        try:
            paths = []
            for index in range(self.shell32.DragQueryFileW(medium.handle, 0xFFFFFFFF, None, 0)):
                name = ctypes.create_unicode_buffer(1024)
                self.shell32.DragQueryFileW(medium.handle, index, name, 1024)
                paths.append(name.value)
            return paths
        finally:
            self.ole32.ReleaseStgMedium(ctypes.byref(medium))

    def data_object_formats(self, data_object):
        """What an IDataObject offers: EnumFormatEtc(DATADIR_GET) with format names, plus the file/URL strings it carries."""
        enumerator = ctypes.c_void_p()
        check_hr(self._method(data_object, 8, ctypes.c_long, [wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)],
                              self.DATADIR_GET, ctypes.byref(enumerator)), "IDataObject::EnumFormatEtc")
        formats = []
        try:
            while True:
                fmt = FORMATETC()
                fetched = wintypes.ULONG(0)
                hr = check_hr(self._method(enumerator, 3, ctypes.c_long,
                                           [wintypes.ULONG, ctypes.POINTER(FORMATETC), ctypes.POINTER(wintypes.ULONG)],
                                           1, ctypes.byref(fmt), ctypes.byref(fetched)), "IEnumFORMATETC::Next")
                if hr != 0 or fetched.value != 1:
                    break
                formats.append({"cf": fmt.cfFormat, "name": self.format_name(fmt.cfFormat), "tymed": fmt.tymed})
                if fmt.ptd:
                    self.ole32.CoTaskMemFree(fmt.ptd)
        finally:
            self.release(enumerator)
        carried = {}
        for entry in formats:
            name = entry["name"]
            try:
                if entry["cf"] == self.CF_HDROP:
                    carried[name] = self.hdrop_paths(data_object)
                elif name in WIDE_TEXT_FORMATS:
                    carried[name] = self.hglobal_bytes(data_object, entry["cf"]).decode("utf-16-le", "replace").split("\x00")[0]
                elif name in ANSI_TEXT_FORMATS:
                    carried[name] = self.hglobal_bytes(data_object, entry["cf"]).split(b"\x00")[0].decode("mbcs", "replace")
            except OSError as exc:
                carried[name] = f"GetData failed: {exc}"
        return {"formats": [entry["name"] for entry in formats], "tymed": {e["name"]: e["tymed"] for e in formats},
                "carried": carried}

    def shell_data_object(self, path):
        """SHCreateDataObject(parent folder PIDL, [child PIDL of the file]) -> (IDataObject*, [PIDLs to free afterwards])."""
        folder = ctypes.c_void_p()
        check_hr(self.shell32.SHParseDisplayName(os.path.dirname(path), None, ctypes.byref(folder), 0, None),
                 "SHParseDisplayName(folder)")
        item = ctypes.c_void_p()
        check_hr(self.shell32.SHParseDisplayName(path, None, ctypes.byref(item), 0, None), "SHParseDisplayName(file)")
        last = address = item.value                 # the file's own SHITEMID = the last one in its absolute ITEMIDLIST
        while True:
            size = ctypes.c_ushort.from_address(address).value
            if size == 0:
                break
            last = address
            address += size
        children = (ctypes.c_void_p * 1)(last)
        data_object = ctypes.c_void_p()
        check_hr(self.shell32.SHCreateDataObject(folder, 1, children, None, ctypes.byref(guid("0000010e-0000-0000-C000-000000000046")),
                                                 ctypes.byref(data_object)), "SHCreateDataObject")
        return data_object, [folder, item]

    def free_pidls(self, pidls):
        for pidl in pidls:
            self.ole32.CoTaskMemFree(pidl)

    def shell_drag(self, hwnd, path):
        """The shell drag: SHCreateDataObject + SHDoDragDrop(hwnd, obj, NULL, DROPEFFECT_COPY, &effect). Blocks until dropped."""
        data_object, pidls = self.shell_data_object(path)
        try:
            effect = wintypes.DWORD(0)
            hr = self.SHDoDragDrop(hwnd, data_object, None, self.DROPEFFECT_COPY, ctypes.byref(effect))
        finally:
            self.release(data_object)
            self.free_pidls(pidls)
        return {"api": "SHDoDragDrop", "hresult": hresult_text(hr), "effect": effect.value,
                "effect_name": DROP_EFFECTS.get(effect.value, "?")}

    def clipboard_data_object_formats(self):
        """Formats of the object now on the OLE clipboard (OleGetClipboard) - the OS may list formats it synthesizes itself."""
        data_object = ctypes.c_void_p()
        check_hr(self.ole32.OleGetClipboard(ctypes.byref(data_object)), "OleGetClipboard")
        try:
            return self.data_object_formats(data_object)
        finally:
            self.release(data_object)


# ------------------------------------------------------------------------------------------------------------------- Qt side

def build_qt(win, files):
    """The source window and the GUI-thread helpers. PyQt5 is imported here, after QT_QPA_PLATFORM is set."""
    from PyQt5.QtCore import QByteArray, QMimeData, QObject, Qt, QUrl, pyqtSignal
    from PyQt5.QtGui import QColor, QDrag, QImage, QPainter, QPen
    from PyQt5.QtWidgets import QApplication, QLabel, QWidget

    from yesoncheck import screenshot_drag, screenshot_files

    def test_image():
        image = QImage(640, 360, QImage.Format_RGB32)
        image.fill(QColor(40, 90, 160))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(40, 40, 200, 120, QColor(230, 200, 40))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(200, 60, 60))
        painter.drawEllipse(330, 90, 220, 180)
        painter.setPen(QPen(QColor(255, 255, 255), 6))
        painter.drawLine(20, 340, 620, 200)
        painter.end()
        return image

    image = test_image()
    for path in files.values():
        os.makedirs(os.path.dirname(path), exist_ok=False)
        if not image.save(path, "JPG", 92):
            raise RuntimeError(f"could not write the test JPG {path} (Qt JPEG plugin missing?)")

    def qt_mime(variant, path):
        if variant == "qt_app":
            return screenshot_drag.drag_mime(image, path)       # the app's own function, unchanged
        mime = QMimeData()
        if variant == "qt_urls_only":
            mime.setUrls([QUrl.fromLocalFile(path)])
        elif variant == "qt_image_only":
            mime.setImageData(image)
        elif variant == "qt_urls_marker":
            mime.setUrls([QUrl.fromLocalFile(path)])
            mime.setData(screenshot_files.OWN_DRAG_FORMAT, QByteArray(b"1"))
        elif variant == "qt_filenamew_marker":
            mime.setData(FILENAMEW_FORMAT, QByteArray((path + "\0").encode("utf-16-le")))
            mime.setData(screenshot_files.OWN_DRAG_FORMAT, QByteArray(b"1"))
        else:
            raise ValueError(f"not a Qt variant: {variant}")
        return mime

    def start_drag(widget, variant, path):
        """Start the variant's drag (blocks until the button is released) and return what the drag call returned."""
        if variant == "shell":
            return win.shell_drag(int(widget.winId()), path)
        drag = QDrag(widget)
        drag.setMimeData(qt_mime(variant, path))
        if variant == "qt_app":
            drag.setPixmap(screenshot_drag.drag_pixmap(image))  # as player_screenshot._screenshot_finish_drag does
        result = int(drag.exec_(Qt.CopyAction))
        return {"api": "QDrag.exec_(Qt.CopyAction)", "value": result, "name": DROP_ACTIONS.get(result, "?")}

    def source_dump(variant, path):
        """What the variant's data object offers on the source side (GUI thread)."""
        if variant == "shell":
            data_object, pidls = win.shell_data_object(path)
            try:
                return {"IDataObject (SHCreateDataObject)": win.data_object_formats(data_object)}
            finally:
                win.release(data_object)
                win.free_pidls(pidls)
        # The drag's own IDataObject lives inside Qt. The nearest thing that can be listed from here is the same mime put on
        # the OLE clipboard: Qt converts it with the same format converters. It is NOT the drag object - see CLIPBOARD_CAVEAT.
        mime = qt_mime(variant, path)
        dump = {"QMimeData.formats()": list(mime.formats())}
        clipboard = QApplication.clipboard()
        clipboard.setMimeData(mime)         # the clipboard owns the mime now
        try:
            dump[CLIPBOARD_KEY] = win.clipboard_data_object_formats()
        except OSError:                     # the Qt format list above is still worth printing
            dump[CLIPBOARD_KEY] = {"error": traceback.format_exc()}
            print(traceback.format_exc(), file=sys.stderr, flush=True)
        finally:
            clipboard.clear()
        return dump

    class Bridge(QObject):
        """Runs callables on the GUI thread (queued from the helper thread)."""
        run = pyqtSignal(object)

        def __init__(self):
            super().__init__()
            self.run.connect(self._run, Qt.QueuedConnection)

        def _run(self, function):
            function()                      # gui_call's wrapper: never raises

    class SourceWindow(QWidget):
        def __init__(self):
            super().__init__(None, Qt.Window | Qt.WindowStaysOnTopHint)
            self.setWindowTitle("drop-probe-source")
            self.label = QLabel("idle", self)
            self.label.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.label.setWordWrap(True)
            self.label.setGeometry(8, 8, SOURCE_RECT[2] - 16, SOURCE_RECT[3] - 16)
            self.armed = None               # (variant, path, AttemptState) while an attempt waits for the press

        def arm(self, variant, path, state):
            self.armed = (variant, path, state)
            self.label.setText(f"{variant}\n{os.path.basename(path)}")

        def disarm(self):
            self.armed = None
            self.label.setText("idle")

        def mousePressEvent(self, event):
            # An exception leaving a PyQt5 virtual ends the process (qFatal) - everything is caught and printed here.
            try:
                if event.button() != Qt.LeftButton or self.armed is None:
                    return
                variant, path, state = self.armed
                if state.pressed.is_set():
                    return
                state.pressed.set()
                try:
                    state.result = start_drag(self, variant, path)      # the button is still held: this blocks
                except BaseException:
                    state.error = traceback.format_exc()
                    print(state.error, file=sys.stderr, flush=True)
                finally:
                    state.done.set()
            except BaseException:
                traceback.print_exc()
                sys.stderr.flush()

    return Bridge, SourceWindow, source_dump


class AttemptState:
    def __init__(self):
        self.pressed = threading.Event()    # mousePressEvent reached the source window
        self.done = threading.Event()       # the drag call returned
        self.result = None
        self.error = None


def gui_call(bridge, function, what, timeout=20.0):
    """Run function() on the GUI thread and return its value; a GUI thread that does not answer is a TimeoutError."""
    box = {}
    finished = threading.Event()

    def wrapper():
        try:
            box["value"] = function()
        except BaseException as exc:
            box["error"] = exc
        finally:
            finished.set()

    bridge.run.emit(wrapper)
    if not finished.wait(timeout):
        raise TimeoutError(f"the GUI thread did not finish '{what}' within {timeout:.0f}s")
    if "error" in box:
        raise box["error"]
    return box.get("value")


# ---------------------------------------------------------------------------------------------------------------- the probe

class StuckDrag(Exception):
    """The drag call never returned - the GUI thread is blocked, nothing more can be measured."""


class Probe:
    def __init__(self, args, win, app, bridge, window, source_dump, files, log, port, work):
        self.args = args
        self.win = win
        self.app = app
        self.bridge = bridge
        self.window = window
        self.source_dump = source_dump
        self.files = files
        self.log = log
        self.port = port
        self.work = work
        self.lines = []             # one dict per attempt
        self.problems = []          # probe-level problems (a browser that never became ready, ...)
        self.source_dumps = {}
        self.shot_index = 0
        self.fatal = None
        self.running = None         # (name, process) of the browser now open
        self.results_file = open(os.path.join(args.out, "results.jsonl"), "w", encoding="utf-8")

    # -- output

    def emit(self, record):
        text = json.dumps(record, ensure_ascii=False)
        say(text)
        self.results_file.write(text + "\n")
        self.results_file.flush()

    def screenshot(self, name):
        self.shot_index += 1
        path = os.path.join(self.args.out, f"{self.shot_index:02d}_{name}.png")
        self.win.grab_png(path)
        say(f"[screenshot] {os.path.basename(path)}")

    # -- browsers

    def find_browsers(self):
        env = os.environ
        places = {
            "edge": [(env.get("ProgramFiles(x86)"), r"Microsoft\Edge\Application\msedge.exe"),
                     (env.get("ProgramFiles"), r"Microsoft\Edge\Application\msedge.exe")],
            "chrome": [(env.get("ProgramFiles"), r"Google\Chrome\Application\chrome.exe"),
                       (env.get("ProgramFiles(x86)"), r"Google\Chrome\Application\chrome.exe"),
                       (env.get("LOCALAPPDATA"), r"Google\Chrome\Application\chrome.exe")],
        }
        found = []
        for name in self.args.browsers:
            paths = [os.path.join(base, tail) for base, tail in places[name] if base]
            exe = next((path for path in paths if os.path.isfile(path)), None)
            say(f"[browser] {name}: {exe or 'not installed (looked in ' + ', '.join(paths) + ')'}")
            if exe:
                found.append((name, exe))
        return found

    def hide_edge_first_run(self):
        """HKLM policy HideFirstRunExperience=1 for Edge. Not being able to write it is printed, and the probe goes on:
        whether first-run UI got in the way shows in the screenshots and in 'under_target_point'."""
        import winreg
        try:
            with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Edge", 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, "HideFirstRunExperience", 0, winreg.REG_DWORD, 1)
            say("[browser] edge: policy HideFirstRunExperience=1 written")
        except OSError:
            say("[browser] edge: could not write the HideFirstRunExperience policy - going on without it:")
            traceback.print_exc()
            sys.stderr.flush()

    def launch(self, name, exe):
        if name == "edge":
            self.hide_edge_first_run()
        x, y, w, h = BROWSER_RECT
        url = f"http://127.0.0.1:{self.port}/?browser={name}"
        command = [exe, f"--app={url}", f"--user-data-dir={os.path.join(self.work, 'profile_' + name)}",
                   "--no-first-run", "--no-default-browser-check", f"--window-position={x},{y}", f"--window-size={w},{h}",
                   "--disable-sync", "--disable-background-networking", "--disable-component-update", "--disable-default-apps",
                   "--disable-extensions", "--disable-popup-blocking", "--disable-search-engine-choice-screen",
                   "--disable-features=Translate", "--disable-gpu"]
        say(f"[browser] {name}: launching {' '.join(command)}")
        errors = open(os.path.join(self.args.out, f"browser_{name}_stderr.log"), "wb")
        return subprocess.Popen(command, stdout=errors, stderr=errors, stdin=subprocess.DEVNULL)

    def stop(self, name, process):
        done = subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, text=True, errors="replace")
        say(f"[browser] {name}: taskkill /PID {process.pid} /T /F -> {done.returncode} {(done.stdout + done.stderr).strip()[:300]}")
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            say(f"[browser] {name}: process {process.pid} still alive 10s after taskkill")

    def locate(self, name, process):
        """The browser's real window (by process id; the page title is the cross-check) and the point to drop on."""
        title = f"drop-probe-{name}"
        deadline = time.monotonic() + 15.0
        while True:
            windows = [w for w in self.win.top_windows()
                       if w["visible"] and w["class"].startswith("Chrome_WidgetWin") and (w["pid"] == process.pid or title in w["title"])
                       and w["rect"][2] - w["rect"][0] > 100 and w["rect"][3] - w["rect"][1] > 100]
            if windows or time.monotonic() > deadline:
                break
            time.sleep(0.25)
        for w in windows:
            say(f"[browser] {name}: candidate window {json.dumps(w, ensure_ascii=False)} (launched pid {process.pid})")
        if not windows:
            visible = [w for w in self.win.top_windows() if w["visible"] and w["title"]]
            raise RuntimeError(f"no visible Chrome_WidgetWin window of pid {process.pid} or titled '{title}' within 15s; "
                               f"visible titled windows: {json.dumps(visible, ensure_ascii=False)}")
        window = max(windows, key=lambda w: (title in w["title"], (w["rect"][2] - w["rect"][0]) * (w["rect"][3] - w["rect"][1])))
        x, y, w, h = BROWSER_RECT
        planned = [x, y, x + w, y + h]
        if max(abs(a - b) for a, b in zip(window["rect"], planned)) > 12:
            say(f"[browser] {name}: window is at {window['rect']}, asked {planned} - moving it with SetWindowPos")
            self.win.place_window(window["hwnd"], x, y, w, h)
            time.sleep(0.7)
            window = self.win.window_info(window["hwnd"])
        children = [c for c in self.win.child_windows(window["hwnd"]) if c["class"] == "Chrome_RenderWidgetHostHWND" and c["visible"]]
        area = max(children, key=lambda c: (c["rect"][2] - c["rect"][0]) * (c["rect"][3] - c["rect"][1])) if children else window
        left, top, right, bottom = area["rect"]
        point = [(left + right) // 2, (top + bottom) // 2 + (0 if children else 15)]
        say(f"[browser] {name}: window rect {window['rect']} (pid {window['pid']}, title {window['title']!r}); "
            f"page area {area['class']} {area['rect']}; drop point {point}")
        return {"window": window, "area": area, "point": point}

    # -- one attempt

    def attempt(self, browser, target, variant, label, number, hover_shot):
        win, log = self.win, self.log
        path = self.files[label]
        tag = f"{browser}/{variant}/{label}/{number}"
        state = AttemptState()
        log.set_attempt(tag)
        gui_call(self.bridge, lambda: self.window.arm(variant, path, state), "arm the source window")
        sx, sy = self.source_point
        tx, ty = target["point"]
        line = {"variant": variant, "browser": browser, "attempt": number, "file": os.path.basename(path), "file_label": label}
        notes = []
        reason = None
        entered = None
        waited = 0.0

        win.move_to(sx, sy)
        time.sleep(0.25)
        line["under_source_point"] = point_text(win.describe_point(sx, sy))
        line["under_target_point"] = point_text(win.describe_point(tx, ty))
        started = time.monotonic()
        win.left_down()
        if not state.pressed.wait(PRESS_TIMEOUT_S):
            win.left_up()
            reason = f"the source window got no left-button press within {PRESS_TIMEOUT_S:.0f}s of the synthetic button-down"
        else:
            time.sleep(0.2)                                 # the GUI thread is now inside the drag call
            for step in range(1, 7):
                win.move_to(sx + 4 * step, sy + 2 * step)
                time.sleep(0.03)
            x0, y0 = sx + 24, sy + 12
            for step in range(1, 31):
                win.move_to(x0 + (tx - x0) * step // 30, y0 + (ty - y0) * step // 30)
                time.sleep(0.015)
            deadline = time.monotonic() + ENTER_TIMEOUT_S
            nudge = 0
            while entered is None and not state.done.is_set() and time.monotonic() < deadline:
                nudge += 1
                win.move_to(tx + nudge % 3 - 1, ty + (nudge // 3) % 3 - 1)
                entered = log.wait_for(of(tag, "dragenter"), 0.1)
            for nudge in range(6):                          # hover: dragover keeps firing, the page's answer reaches the browser
                win.move_to(tx + nudge % 2, ty)
                time.sleep(0.1)
            if hover_shot:
                self.screenshot(f"{browser}_{variant}_{label}_hover")
            line["cursor_before_release"] = win.cursor_pos()
            if state.done.is_set():
                notes.append("the drag call returned before the synthetic button-up")
            win.left_up()
            if not state.done.wait(RETURN_TIMEOUT_S):
                win.left_up()
                win.press_escape()
                if not state.done.wait(5.0):
                    line.update({"drag_result": None, "page_dragenter_types": None, "page_drop": None,
                                 "reason": f"the drag call did not return within {RETURN_TIMEOUT_S + 5:.0f}s of the button-up "
                                           f"(a second button-up and Esc were sent)"})
                    self.lines.append(line)
                    self.emit(line)
                    self.screenshot(f"{browser}_{variant}_{label}_{number}_stuck")
                    raise StuckDrag(line["reason"])
                notes.append("the drag call returned only after a second button-up and Esc")
        line["seconds"] = round(time.monotonic() - started, 2)

        drop = None
        if reason is None:
            if state.error:
                reason = "the drag call raised: " + state.error.strip().splitlines()[-1]
                line["drag_error"] = state.error
            # The page answers a release with a drop (accepted: `drop_sync` at once, `drop` after reading the files) or with
            # `dragleave` (refused). A page that never saw the drag gets a short wait; after a dragleave one more second is
            # given to a drop that may still be on its way.
            def kinds(*wanted):
                return lambda event: event.get("_attempt") == tag and event.get("kind") in wanted

            waited = DROP_TIMEOUT_S if entered else 2.0
            ending = log.wait_for(kinds("drop_sync", "drop", "dragleave"), waited)
            if ending is not None and ending.get("kind") == "dragleave":
                ending = log.wait_for(kinds("drop_sync", "drop"), 1.0)
            drop = log.wait_for(of(tag, "drop"), DROP_TIMEOUT_S if ending is not None else 0)
            if drop is None:
                partial = log.find(of(tag, "drop_sync"))
                if partial:
                    drop = partial[-1]
                    notes.append(f"only the synchronous drop report arrived (no file-read report within {waited:.0f}s)")
        if drop is not None and drop.get("kind") == "drop":
            log.wait_for(of(tag, "drop_sync"), 0.5)     # the two drop reports travel on separate connections: let both land
        events = log.find(lambda event: event.get("_attempt") == tag)
        enters = [event for event in events if event.get("kind") == "dragenter"]
        if drop is None and reason is None:
            if enters:
                left = any(event.get("kind") == "dragleave" for event in events)
                reason = ("the page saw dragenter, then dragleave instead of drop (the drop was refused or cancelled)" if left
                          else f"the page saw dragenter but neither drop nor dragleave within {waited:.0f}s of the drag call returning")
            else:
                reason = f"the page saw no dragenter within {ENTER_TIMEOUT_S:.0f}s of hovering (the drag never reached the page)"
        line["drag_result"] = state.result
        line["page_dragenter_types"] = enters[0].get("types") if enters else None
        line["page_dragenter"] = public(enters[0]) if enters else None
        line["page_drop"] = public(drop)
        line["reason"] = reason
        line["page_events"] = [event.get("kind") for event in events]
        page_errors = [public(event) for event in events if event.get("kind") == "error"]
        if page_errors:
            line["page_errors"] = page_errors
        if notes:
            line["notes"] = notes
        gui_call(self.bridge, self.window.disarm, "disarm the source window")
        self.lines.append(line)
        self.emit(line)
        if drop is None:
            self.screenshot(f"{browser}_{variant}_{label}_{number}_no_drop")
        time.sleep(0.3)

    # -- whole run

    def run(self):
        """Helper-thread body: never raises; ends the Qt loop when done (or exits hard if the GUI thread is stuck in a drag)."""
        try:
            self._run()
        except StuckDrag as exc:
            self.fatal = f"StuckDrag: {exc}"
            say(f"[fatal] {self.fatal}")
            self.finish()
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(2)                     # the GUI thread cannot leave the drag call: a normal exit would hang
        except BaseException:
            self.fatal = traceback.format_exc()
            print(self.fatal, file=sys.stderr, flush=True)
        self.bridge.run.emit(self.app.quit)

    def _run(self):
        win = self.win
        self.source_point = gui_call(self.bridge, self._source_point, "read the source window's position")
        self.emit({"environment": dict(win.environment(), **gui_call(self.bridge, self._qt_environment, "read Qt's screen"))})
        self.emit({"layout": {"source_press_point": self.source_point, "source_rect_asked": list(SOURCE_RECT),
                              "source_window_rect": win.window_info(self.source_hwnd)["rect"],
                              "browser_rect_asked": list(BROWSER_RECT), "coordinates": "physical pixels, primary screen"}})
        for variant in self.args.variants:
            for label in (("ascii", "korean") if variant in KOREAN_VARIANTS else ("ascii",)):
                try:
                    dump = gui_call(self.bridge, lambda: self.source_dump(variant, self.files[label]), "dump the source data object")
                except Exception:
                    dump = {"error": traceback.format_exc()}
                    print(dump["error"], file=sys.stderr, flush=True)
                self.source_dumps[(variant, label)] = dump
                self.emit({"source_data_object": {"variant": variant, "file": os.path.basename(self.files[label]), **dump}})
        self.emit({"source_data_object_note": CLIPBOARD_CAVEAT})

        first_shot = True
        for name, exe in self.find_browsers():
            process = self.launch(name, exe)
            self.running = (name, process)
            try:
                ready = self.log.wait_for(lambda event: event.get("kind") == "ready" and event.get("browser") == name, READY_TIMEOUT_S)
                if ready is None:
                    problem = (f"{name}: the page did not report ready within {READY_TIMEOUT_S:.0f}s "
                               f"(browser process exit code so far: {process.poll()})")
                    say(f"[problem] {problem}")
                    self.problems.append(problem)
                    self.screenshot(f"{name}_not_ready")
                    continue
                self.emit({"page_ready": dict(public(ready), browser=name)})
                time.sleep(1.0)
                try:
                    target = self.locate(name, process)
                except RuntimeError as exc:
                    say(f"[problem] {name}: {exc}")
                    self.problems.append(f"{name}: {exc}")
                    self.screenshot(f"{name}_window_not_found")
                    continue
                gui_call(self.bridge, self.window.raise_, "raise the source window")
                time.sleep(0.3)
                if first_shot:
                    self.screenshot("before_first_drag")
                    first_shot = False
                for variant in self.args.variants:
                    for number in range(1, self.args.attempts + 1):
                        self.attempt(name, target, variant, "ascii", number, hover_shot=number == 1)
                for variant in self.args.variants:
                    if variant in KOREAN_VARIANTS:
                        self.attempt(name, target, variant, "korean", 1, hover_shot=False)
            finally:
                self.running = None
                self.stop(name, process)
        if win.cursor_mismatches:
            say(f"[input] {win.cursor_mismatches} absolute moves left the cursor more than 1px from the asked point")

    def _source_point(self):
        self.source_hwnd = int(self.window.winId())
        center = self.window.mapToGlobal(self.window.rect().center())
        return [center.x(), center.y()]

    def _qt_environment(self):
        from PyQt5.QtCore import PYQT_VERSION_STR, QT_VERSION_STR
        screen = self.app.primaryScreen()
        geometry = screen.geometry()
        return {"python": sys.version.split()[0], "windows": sys.getwindowsversion()[:3], "PyQt5": PYQT_VERSION_STR,
                "Qt": QT_VERSION_STR, "qt_platform": self.app.platformName(),
                "qt_screen": [geometry.x(), geometry.y(), geometry.width(), geometry.height()],
                "qt_device_pixel_ratio": screen.devicePixelRatio(), "qt_logical_dpi": screen.logicalDotsPerInch()}

    def out_of_time(self):
        """Whole-probe limit (timer thread): say what every thread was waiting for, print the table so far, exit 2."""
        self.fatal = f"the probe did not finish within {TIME_LIMIT_S}s - the stack of every thread was printed to stderr"
        say(f"[fatal] {self.fatal}")
        faulthandler.dump_traceback(all_threads=True)
        try:
            if self.running:
                self.stop(*self.running)
            self.finish()
        except BaseException:
            traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(2)

    # -- final table

    def finish(self):
        table = render_table(self.lines, self.problems, self.fatal)
        say("")
        say(table)
        with open(os.path.join(self.args.out, "table.txt"), "w", encoding="utf-8") as handle:
            handle.write(table + "\n")
        self.results_file.close()

    def exit_code(self):
        if self.fatal:
            return 2
        return 0 if any(line.get("page_drop") for line in self.lines) else 1


def point_text(found):
    """One line for a describe_point() result."""
    window, root = found["window"], found["root"]
    if window is None or root is None:
        return "no window at this point"
    return f"{window['class']} in {root['class']} pid {root['pid']} {root['title']!r}"


def short(value, limit):
    text = str(value)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def drag_result_text(result, brief=False):
    if result is None:
        return "-"
    if "value" in result:
        return f"{result['value']} {result['name']}"
    if brief:
        return f"{result['hresult'].split(' ', 1)[-1]} effect={result['effect']} {result['effect_name'].replace('DROPEFFECT_', '')}"
    return f"{result['hresult']} effect={result['effect']} {result['effect_name']}"


def types_text(types):
    return ",".join(types) if types else "(no types)"


def files_text(drop):
    if not drop or not drop.get("files"):
        return "-"
    parts = []
    for item in drop["files"]:
        read = f"read {item['byteLength']}B head {item.get('head_hex')}" if "byteLength" in item else f"read FAILED {item.get('read_error', 'no report')}"
        parts.append(f"{item['name']} size {item['size']} type {item['type'] or '-'} {read}")
    return "; ".join(parts)


def files_brief(drop):
    if not drop or not drop.get("files"):
        return "-"
    return "; ".join(f"{item['size']}B read {item.get('byteLength', 'FAILED')}" for item in drop["files"])


def render_table(lines, problems, fatal):
    out = ["=" * 150, "DROP PROBE - what the page's drop event saw (one row per attempt)", "=" * 150]
    header = f"{'browser':<7} {'variant':<20} {'file':<7} {'#':<2} {'drag call returned':<30} {'dragenter types':<32} {'drop types':<32} {'files in drop'}"
    out += [header, "-" * len(header)]
    for line in lines:
        drop = line.get("page_drop")
        enter = line.get("page_dragenter_types")
        out.append(f"{line['browser']:<7} {line['variant']:<20} {line['file_label']:<7} {line['attempt']:<2} "
                   f"{short(drag_result_text(line.get('drag_result'), brief=True), 30):<30} "
                   f"{short(types_text(enter) if enter is not None else 'no dragenter', 32):<32} "
                   f"{short(types_text(drop.get('types')) if drop else 'NO DROP', 32):<32} "
                   f"{files_brief(drop)}")
    out += ["", "Details per attempt", "-" * 150]
    for line in lines:
        drop = line.get("page_drop")
        out.append(f"[{line['browser']}] {line['variant']} #{line['attempt']} ({line['file']})")
        out.append(f"    drag call : {drag_result_text(line.get('drag_result'))}")
        out.append(f"    dragenter : {line.get('page_dragenter')}")
        if drop:
            out.append(f"    types     : {drop.get('types')}   effectAllowed={drop.get('effectAllowed')} dropEffect={drop.get('dropEffect')}")
            out.append(f"    items     : {['%s:%s' % (item['kind'], item['type']) for item in drop.get('items', [])]}")
            out.append(f"    files     : {files_text(drop)}")
            out.append(f"    uri_list  : {drop.get('uri_list')!r}")
            out.append(f"    text_plain: {drop.get('text_plain')!r}   text_html length: {drop.get('text_html_length')}   other: {drop.get('other_data_lengths')}")
        else:
            out.append(f"    NO DROP   : {line.get('reason')}")
        if line.get("notes"):
            out.append(f"    notes     : {line['notes']}")
        if line.get("page_errors"):
            out.append(f"    page errs : {line['page_errors']}")
    if problems:
        out += ["", "Problems"] + [f"    {problem}" for problem in problems]
    if fatal:
        out += ["", "FATAL", fatal]
    drops = sum(1 for line in lines if line.get("page_drop"))
    out += ["", f"attempts: {len(lines)}, with a page drop report: {drops}"]
    return "\n".join(out)


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True, help="folder for results.jsonl, table.txt and the screenshots")
    parser.add_argument("--attempts", type=int, default=2, help="attempts per variant and browser (default 2)")
    parser.add_argument("--browsers", default="edge,chrome", help="comma list out of edge,chrome (missing ones are skipped)")
    parser.add_argument("--variants", default=",".join(VARIANTS), help="comma list out of " + ",".join(VARIANTS))
    args = parser.parse_args(argv)
    args.browsers = [name for name in args.browsers.split(",") if name]
    args.variants = [name for name in args.variants.split(",") if name]
    for name in args.browsers:
        if name not in ("edge", "chrome"):
            parser.error(f"unknown browser {name!r}")
    for name in args.variants:
        if name not in VARIANTS:
            parser.error(f"unknown variant {name!r}")
    return args


def main(argv=None):
    args = parse_args(argv)
    if sys.platform != "win32":
        print("drop_probe.py measures Windows drags: it runs only on Windows (the CI runner).", file=sys.stderr)
        return 2
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    faulthandler.enable()
    os.environ["QT_QPA_PLATFORM"] = "windows"       # a real desktop window, never offscreen
    return run_probe(args, Win32())                 # Win32() sets the DPI awareness before Qt starts


def run_probe(args, win):
    args.out = os.path.abspath(args.out)
    os.makedirs(args.out, exist_ok=True)
    shots = os.path.join(os.environ["LOCALAPPDATA"], "DropProbe", "screenshots")     # same kind of place as the app's folder
    if os.path.exists(shots):
        shutil.rmtree(shots)
    files = {"ascii": os.path.join(shots, "a", FILE_NAMES["ascii"]), "korean": os.path.join(shots, "b", FILE_NAMES["korean"])}
    work = os.path.realpath(os.path.join(os.environ.get("RUNNER_TEMP") or os.environ["TEMP"], f"drop_probe_{os.getpid()}"))
    os.makedirs(work)

    from PyQt5.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    Bridge, SourceWindow, source_dump = build_qt(win, files)
    bridge = Bridge()
    window = SourceWindow()
    window.setGeometry(*SOURCE_RECT)
    window.show()
    window.raise_()

    log = EventLog()
    server = start_server(log)
    probe = Probe(args, win, app, bridge, window, source_dump, files, log, server.server_address[1], work)
    worker = threading.Thread(target=probe.run, name="probe-driver", daemon=True)
    limit = threading.Timer(TIME_LIMIT_S, probe.out_of_time)
    limit.daemon = True
    limit.start()
    from PyQt5.QtCore import QTimer
    QTimer.singleShot(800, worker.start)            # let the source window show first
    app.exec_()
    worker.join(30)
    limit.cancel()
    if worker.is_alive():
        probe.fatal = "the driver thread was still running 30s after the Qt loop ended"
    probe.finish()
    server.shutdown()
    return probe.exit_code()


if __name__ == "__main__":
    sys.exit(main())
