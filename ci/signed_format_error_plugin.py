# -*- coding: utf-8 -*-
"""Probe 2c what-if (diagnostic branch only) - a pytest plugin, loaded with `-p signed_format_error_plugin` (PYTHONPATH=ci).

Measured on the Windows runner (run 50230872632, Python 3.10.22): ctypes.FormatError takes a C int, so the unsigned form of a
failure HRESULT (0x80070057 = 2147942487) raises OverflowError, while the same HRESULT as the signed number (-2147024809)
gives the text ('The parameter is incorrect.'). yesoncheck/windows_shell_drag.py _check passes the unsigned form; seven
tests that go through _check fail on Windows with that OverflowError.

What if _check handed over the signed number? This plugin does not touch the product: for this one pytest process it puts
a wrapper in place of ctypes.FormatError that turns a value >= 2**31 into the signed number and calls the real function.
Everything else is the real thing. At the end it prints how often it was called and what the product's _check says for
E_INVALIDARG with the wrapper in place.

Second line of the summary (the eighth failure of that run, tests/test_screenshot_drag.py line 842: (200, 199) == (200, 198)):
the height this Qt gives a 555x550 picture scaled to width 200 - what the product's drag_pixmap does - next to Python's
round() of the same ratio, which is what the test expects. Measured only; nothing is changed for it.
"""
import ctypes
import os

if not hasattr(ctypes, "FormatError"):
    raise RuntimeError("signed_format_error_plugin is for Windows: this Python's ctypes has no FormatError")

_real_format_error = ctypes.FormatError
calls = []          # (value given, value handed to the real function)


def _signed_format_error(*args):
    if not args:
        return _real_format_error()
    code = args[0]
    signed = code - (1 << 32) if isinstance(code, int) and code >= (1 << 31) else code
    calls.append((code, signed))
    return _real_format_error(signed)


ctypes.FormatError = _signed_format_error


def pytest_terminal_summary(terminalreporter):
    lines = []
    converted = [code for code, signed in calls if code != signed]
    lines.append(f"[what-if] ctypes.FormatError wrapper: {len(calls)} call(s), {len(converted)} of them with a value "
                 f">= 2**31 turned into the signed number: {sorted({f'0x{code:08X}' for code in converted})}")
    from yesoncheck import windows_shell_drag

    try:
        windows_shell_drag._check(-2147024809, "probe step", "probe_shot_f0001.jpg")
    except BaseException as exc:
        lines.append(f"[what-if] windows_shell_drag._check(E_INVALIDARG, ...) with the wrapper raises {type(exc).__name__}: {exc}")
    else:
        lines.append("[what-if] windows_shell_drag._check(E_INVALIDARG, ...) with the wrapper did not raise")
    from PyQt5.QtCore import QT_VERSION_STR, Qt
    from PyQt5.QtGui import QImage

    for width, height in ((555, 550), (336, 189)):
        scaled = QImage(width, height, QImage.Format_RGB32).scaledToWidth(min(200, width), Qt.SmoothTransformation)
        exact = height * min(200, width) / width
        lines.append(f"[what-if] Qt {QT_VERSION_STR}: a {width}x{height} picture scaledToWidth(200) is "
                     f"{scaled.width()}x{scaled.height()}; exact height {exact:.3f}, Python round() {round(exact)}")
    for line in lines:
        terminalreporter.write_line(line)
    target = os.environ.get("WHATIF_SUMMARY_FILE")
    if target:                                      # the same lines into the artifact (the terminal summary is not in the junit file)
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
