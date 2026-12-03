"""PyObjC 늦은 이름 찾기의 스레드 다툼 (mac_native_source.PYOBJC_NAMES·_pyobjc·import_prefetched).

PyObjC의 lazy 모듈(Quartz·CoreMedia·AVFoundation·Foundation·AppKit …)은 처음 쓰는 이름을 그때 찾고 내부 사전에서 빼는데 스레드 안전하지
않음 — 두 스레드가 같은 이름을 처음으로 동시에 찾으면 한쪽이 KeyError(예: 'CMSampleBufferGetImageBuffer'). 색을 켠 채 H.264 파일과 함께
앱을 켜면 깨우기(LUT 스레드)와 사용자 파일 열기(읽기 스레드)가 같은 때 돌아 사용자 파일이 '영상을 열 수 없음(네이티브)'이 됐음(진짜 앱
9번 중 4번). 고침: 앱이 쓰는 이름을 모두 import 잠금 아래 한 번 미리 찾아 둠 — 그 뒤로는 늦은 찾기가 없음.
"""
import ast
import os
import pathlib
import re
import subprocess
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE = PROJECT_ROOT / "yesoncheck"
RUNS = 20  # 새 프로세스 수 — 고치기 전에는 이 Mac에서 20번 모두 실패(재현은 매번 겹침)
PARALLEL = 5

# 소스에서 PyObjC 모듈을 가리키는 이름(받는 쪽 글자 그대로 → 모듈). 새 별칭을 쓰면 여기에 더할 것 — 모르는 받는 쪽은 시험이 실패함.
PYOBJC_RECEIVERS = {
    "Q": "Quartz", "_quartz()": "Quartz", "fw.Quartz": "Quartz",
    "CM": "CoreMedia", "fw.CoreMedia": "CoreMedia", "self._CM": "CoreMedia", "self._cm": "CoreMedia",
    "AVF": "AVFoundation", "fw.AVFoundation": "AVFoundation", "self._av": "AVFoundation",
    "fw.Foundation": "Foundation", "foundation": "Foundation",
    "AppKit": "AppKit",
    "fw.VideoToolbox": "VideoToolbox",
}
# PyObjC가 아닌 받는 쪽(ctypes로 묶은 C 함수 — 늦은 찾기가 없음)
NOT_PYOBJC_RECEIVERS = {"cf", "self.cf", "ctypes", "self._cgl", "ctypes.CDLL(VIDEOTOOLBOX_FRAMEWORK)"}
PYOBJC_MODULES = {"Quartz", "CoreMedia", "AVFoundation", "Foundation", "AppKit", "VideoToolbox"}
# 프레임워크 이름의 모양 (CMSampleBuffer…·kCVPixel…·NSURL·AVPlayer …)
FRAMEWORK_NAME = re.compile(r"^(?:k[A-Z]|(?:CM|CV|CG|CF|AV|NS|VT)[A-Z])")


def used_names():
    """제품 소스(yesoncheck/*.py)가 PyObjC 모듈에서 쓰는 이름 → {모듈: {이름}} (AST — 주석·글은 보지 않음). 모르는 받는 쪽은 AssertionError."""
    used, unknown = {}, []
    for path in sorted(PACKAGE.glob("*.py")):
        with warnings.catch_warnings():  # 소스의 낡은 이스케이프 경고는 이 시험의 일이 아님
            warnings.simplefilter("ignore", DeprecationWarning)
            tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in PYOBJC_MODULES:
                used.setdefault(node.module.split(".")[0], set()).update(alias.name for alias in node.names)
            if not isinstance(node, ast.Attribute) or not FRAMEWORK_NAME.match(node.attr) or node.attr in PYOBJC_MODULES:
                continue
            receiver = ast.unparse(node.value)
            if receiver in NOT_PYOBJC_RECEIVERS:
                continue
            if receiver not in PYOBJC_RECEIVERS:
                unknown.append(f"{path.name}: {receiver}.{node.attr}")
                continue
            used.setdefault(PYOBJC_RECEIVERS[receiver], set()).add(node.attr)
    assert not unknown, f"PyObjC 모듈인지 모르는 받는 쪽 — PYOBJC_RECEIVERS나 NOT_PYOBJC_RECEIVERS에 더할 것: {unknown}"
    return used


def run_python(code):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, env=env, capture_output=True, text=True,
                          encoding="utf-8", timeout=300, check=False)


def run_many(code):
    """새 프로세스 RUNS번(PARALLEL개씩 함께) → 결과 목록."""
    with ThreadPoolExecutor(PARALLEL) as pool:
        return list(pool.map(lambda _: run_python(code), range(RUNS)))


def failed_runs(results):
    return [r.stdout[-1500:] + r.stderr[-1500:] for r in results if r.returncode != 0 or "FAILS 0" not in r.stdout]


# ---------------------------------------------------------------- 소스의 이름 ⊆ 목록 (PyObjC 없이도 돎)


def test_every_pyobjc_name_the_source_uses_is_prefetched():
    """깨지는 변경: 새 코드가 PyObjC 이름을 하나 더 쓰는데 목록에 넣지 않음 — 그 이름은 늦게 찾아져 두 스레드가 다툴 수 있음."""
    from yesoncheck import mac_native_source

    listed = mac_native_source.PYOBJC_NAMES
    used = used_names()
    assert set(used) <= set(listed), (set(used), set(listed))
    missing = {module: sorted(names - set(listed[module])) for module, names in used.items() if names - set(listed[module])}
    assert not missing, f"목록(mac_native_source.PYOBJC_NAMES)에 없는 이름: {missing}"


def test_the_list_has_no_names_the_source_does_not_use():
    """목록은 지금 코드가 실제로 쓰는 이름만 — 쓰지 않는 이름은 다른 macOS·PyObjC에 없을 때 열기를 막을 뿐(찾다 실패하면 그대로 올림)."""
    from yesoncheck import mac_native_source

    used = used_names()
    extra = {module: sorted(set(names) - used.get(module, set()))
             for module, names in mac_native_source.PYOBJC_NAMES.items() if set(names) - used.get(module, set())}
    assert not extra, extra


def test_pyobjc_modules_are_imported_only_under_the_prefetch_lock():
    """PyObjC lazy 모듈은 mac_native_source(_pyobjc·import_prefetched — 같은 잠금 아래 import + 이름 미리 찾기)에서만 import.

    깨지는 변경: 다른 모듈이 `import AppKit`·`from AppKit import NSScreen`으로 직접 불러 씀 — 그 이름은 잠금 밖에서 처음 찾아져 다른 스레드의
    미리 찾기와 다툴 수 있음(목록에 이름이 있어도)."""
    direct = []
    for path in sorted(PACKAGE.glob("*.py")):
        if path.name == "mac_native_source.py":
            continue
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                direct += [f"{path.name}: import {a.name}" for a in node.names if a.name.split(".")[0] in PYOBJC_MODULES]
            elif isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in PYOBJC_MODULES:
                direct.append(f"{path.name}: from {node.module} import …")
    assert not direct, direct


def test_asking_to_prefetch_an_unlisted_name_is_an_error():
    """import_prefetched의 이름은 목록 안에서만 — 목록 밖 이름을 몰래 미리 찾으면 목록이 한 곳이 아니게 됨(위 스캔 시험은 목록만 봄)."""
    from yesoncheck import mac_native_source

    module = type("Fake", (), {"NSScreen": object()})
    with pytest.raises(ValueError, match="NSNoSuchName"):
        mac_native_source._prefetch(module, "AppKit", ("NSScreen", "NSNoSuchName"))


def test_the_scan_sees_the_names_of_the_reported_failure():
    """스캔 자체의 확인 — 진짜 앱의 트레이스백에 나온 이름들을 찾음 (스캔이 비면 위 시험이 늘 통과하므로)."""
    used = used_names()
    assert {"CMSampleBufferGetImageBuffer", "CMSampleBufferGetPresentationTimeStamp"} <= used["CoreMedia"]
    assert "CVPixelBufferGetIOSurface" in used["Quartz"]
    assert {"NSScreen", "NSOpenPanel"} <= used["AppKit"]
    assert {"AVPlayer", "AVMediaTypeVideo"} <= used["AVFoundation"]


# ---------------------------------------------------------------- 진짜 PyObjC (Mac)


def test_frameworks_leaves_no_lazy_lookup_behind():
    """frameworks()(와 import_prefetched("AppKit")) 뒤에는 목록의 모든 이름이 이미 모듈의 vars()에 들어 있음 — 늦은 찾기가 끝남. 새 프로세스.

    깨지는 변경: _pyobjc()에서 미리 찾기를 뺌 — 이름이 처음 쓰일 때(어느 스레드에서든) 찾아져 다툼이 되살아남."""
    pytest.importorskip("AVFoundation")
    result = run_python(
        "from yesoncheck import mac_native_source as m\n"
        "fw = m.frameworks()\n"
        "mods = {'AVFoundation': fw.AVFoundation, 'CoreMedia': fw.CoreMedia, 'Foundation': fw.Foundation, 'Quartz': fw.Quartz}\n"
        "if fw.VideoToolbox is not None:\n"
        "    mods['VideoToolbox'] = fw.VideoToolbox\n"
        "missing = sorted(f'{k}.{n}' for k, mod in mods.items() for n in m.PYOBJC_NAMES[k] if n not in vars(mod))\n"
        "print('FRAMEWORKS', missing)\n"
        "appkit = m.import_prefetched('AppKit')\n"
        "print('APPKIT', sorted(n for n in m.PYOBJC_NAMES['AppKit'] if n not in vars(appkit)))\n")
    assert result.returncode == 0, result.stderr
    assert "FRAMEWORKS []" in result.stdout, result.stdout
    assert "APPKIT []" in result.stdout, result.stdout


def test_a_name_missing_on_this_system_fails_loudly():
    """목록의 이름을 이 PyObjC에서 찾지 못하면 조용히 넘기지 않고 그대로 올림 — 열기는 NativeCaptureError(원인 사슬에 AttributeError)."""
    pytest.importorskip("AVFoundation")
    result = run_python(
        "from yesoncheck import mac_decoder_warmup, mac_native_source as m\n"
        "m.PYOBJC_NAMES['CoreMedia'] = m.PYOBJC_NAMES['CoreMedia'] + ('CMNoSuchFunctionForTest',)\n"
        "try:\n"
        "    m.NativeVTCapture(mac_decoder_warmup.clip_path(), mac_decoder_warmup.clip_probe())\n"
        "except m.NativeCaptureError as e:\n"
        "    print('ERROR', type(e.__cause__).__name__, 'CMNoSuchFunctionForTest' in str(e))\n")
    assert result.returncode == 0, result.stderr
    assert "ERROR AttributeError True" in result.stdout, result.stdout + result.stderr


def test_two_threads_opening_native_captures_at_once_never_race():
    """재현(진짜 앱의 버그): 새 프로세스에서 두 스레드가 동시에(Barrier) 깨우기 클립을 NativeVTCapture로 열고 몇 장 읽음 — RUNS번 모두 실패 0.
    고치기 전에는 이 Mac에서 20번 중 20번 KeyError('CMSampleBufferGetImageBuffer'·'CMFormatDescriptionGetMediaSubType' …)로 한쪽이 실패."""
    pytest.importorskip("AVFoundation")
    code = (
        "import threading, traceback\n"
        "from yesoncheck import mac_decoder_warmup\n"
        "from yesoncheck.mac_native_source import NativeVTCapture\n"
        "barrier = threading.Barrier(2)\n"
        "fails = []\n"
        "def run():\n"
        "    try:\n"
        "        barrier.wait()\n"
        "        cap = NativeVTCapture(mac_decoder_warmup.clip_path(), mac_decoder_warmup.clip_probe())\n"
        "        try:\n"
        "            for _ in range(4):\n"
        "                ok, frame = cap.read()\n"
        "                assert ok and frame is not None\n"
        "        finally:\n"
        "            cap.release()\n"
        "    except BaseException as e:\n"
        "        fails.append(''.join(traceback.format_exception(e)))\n"
        "threads = [threading.Thread(target=run) for _ in range(2)]\n"
        "[t.start() for t in threads]\n"
        "[t.join() for t in threads]\n"
        "print('FAILS', len(fails))\n"
        "print('\\n'.join(fails))\n")
    failed = failed_runs(run_many(code))
    assert not failed, f"{len(failed)}/{RUNS}번 실패:\n" + "\n----\n".join(failed[:3])


def test_two_threads_first_lookups_right_after_frameworks_never_race():
    """더 직접적인 재현: frameworks() 직후 두 스레드가 소스가 쓰는 모든 이름(AppKit 빼고 — frameworks() 묶음)을 동시에 getattr — RUNS번 모두 실패 0."""
    pytest.importorskip("AVFoundation")
    names = {module: sorted(found) for module, found in used_names().items() if module not in ("AppKit", "VideoToolbox")}
    code = (
        "import threading, traceback\n"
        "from yesoncheck import mac_native_source as m\n"
        "fw = m.frameworks()\n"
        f"names = {names!r}\n"
        "barrier = threading.Barrier(2)\n"
        "fails = []\n"
        "def run():\n"
        "    try:\n"
        "        barrier.wait()\n"
        "        for module, found in names.items():\n"
        "            for name in found:\n"
        "                getattr(getattr(fw, module), name)\n"
        "    except BaseException as e:\n"
        "        fails.append(''.join(traceback.format_exception(e)))\n"
        "threads = [threading.Thread(target=run) for _ in range(2)]\n"
        "[t.start() for t in threads]\n"
        "[t.join() for t in threads]\n"
        "print('FAILS', len(fails))\n"
        "print('\\n'.join(fails))\n")
    failed = failed_runs(run_many(code))
    assert not failed, f"{len(failed)}/{RUNS}번 실패:\n" + "\n----\n".join(failed[:3])
