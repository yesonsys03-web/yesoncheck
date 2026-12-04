"""PyObjC 늦은 이름 찾기의 스레드 다툼 (mac_pyobjc.PYOBJC_NAMES·prefetch, mac_native_source._pyobjc).

PyObjC의 lazy 모듈(Quartz·CoreMedia·AVFoundation·Foundation·AppKit …)은 처음 쓰는 이름을 그때 찾고 내부 사전에서 빼는데 스레드 안전하지
않음 — 두 스레드가 같은 이름을 처음으로 동시에 찾으면 한쪽이 KeyError(예: 'CMSampleBufferGetImageBuffer'). 색을 켠 채 H.264 파일과 함께
앱을 켜면 깨우기(LUT 스레드)와 사용자 파일 열기(읽기 스레드)가 같은 때 돌아 사용자 파일이 '영상을 열 수 없음(네이티브)'이 됐음(진짜 앱
9번 중 4번). 고침: PyObjC를 쓰는 모듈마다 자기 이름 묶음을 import 잠금 아래 한 번 미리 찾아 둠(네이티브 캡처는 _pyobjc, 나머지는 prefetch)
— 불변식: 어떤 이름이든 처음 찾기는 늘 잠금 아래. 묶음으로 나눈 까닭은 색이 꺼진 창의 첫 ProRes 열기가 색·배율·소리 이름 값을 치르지 않게.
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


def parse(path):
    with warnings.catch_warnings():  # 소스의 낡은 이스케이프 경고는 이 시험의 일이 아님
        warnings.simplefilter("ignore", DeprecationWarning)
        return ast.parse(path.read_text(encoding="utf-8"))


def used_names():
    """제품 소스(yesoncheck/*.py)가 PyObjC 모듈에서 쓰는 이름 → {소스 모듈 이름: {PyObjC 모듈: {이름}}} (AST — 주석·글은 보지 않음).
    모르는 받는 쪽은 AssertionError."""
    used, unknown, cf_callers = {}, [], set()
    for path in sorted(PACKAGE.glob("*.py")):
        for node in ast.walk(parse(path)):
            if isinstance(node, ast.Call) and ast.unparse(node.func).split(".")[-1] == "cf_values":
                cf_callers.add(path.stem)
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("getattr", "hasattr", "setattr")
                    and node.args and ast.unparse(node.args[0]) in PYOBJC_RECEIVERS):  # 글자 이름으로 찾으면 스캔이 이름을 모름
                unknown.append(f"{path.name}: {ast.unparse(node)} — 글자 이름으로 찾는 꼴(스캔이 이름을 모름) — 속성으로 직접 쓸 것")
            if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in PYOBJC_MODULES:
                used.setdefault(path.stem, {}).setdefault(node.module.split(".")[0], set()).update(a.name for a in node.names)
            if not isinstance(node, ast.Attribute) or not FRAMEWORK_NAME.match(node.attr) or node.attr in PYOBJC_MODULES:
                continue
            receiver = ast.unparse(node.value)
            if receiver in NOT_PYOBJC_RECEIVERS:
                continue
            if receiver not in PYOBJC_RECEIVERS:
                unknown.append(f"{path.name}: {receiver}.{node.attr}")
                continue
            used.setdefault(path.stem, {}).setdefault(PYOBJC_RECEIVERS[receiver], set()).add(node.attr)
    assert not unknown, f"PyObjC 모듈인지 모르는 받는 쪽 — PYOBJC_RECEIVERS나 NOT_PYOBJC_RECEIVERS에 더할 것: {unknown}"
    # mac_pyobjc.cf_values는 부르는 쪽이 넘긴 Foundation에서 이름을 찾음 — 그 이름은 cf_values를 부르는 모듈마다의 묶음에 있어야 함
    for module, names in used.pop("mac_pyobjc", {}).items():
        for caller in cf_callers - {"mac_pyobjc"}:
            used.setdefault(caller, {}).setdefault(module, set()).update(names)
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


def two_threads(first, second):
    """새 프로세스 코드: 두 스레드가 Barrier로 함께 출발해 first·second(본문 글)를 돌리고 실패 수를 'FAILS n'으로 찍음."""
    return (
        "import threading, traceback\n"
        "barrier = threading.Barrier(2)\n"
        "fails = []\n"
        "def guarded(body):\n"
        "    def run():\n"
        "        try:\n"
        "            barrier.wait()\n"
        "            body()\n"
        "        except BaseException as e:\n"
        "            fails.append(''.join(traceback.format_exception(e)))\n"
        "    return run\n"
        f"{first}\n{second}\n"
        "threads = [threading.Thread(target=guarded(f)) for f in (first, second)]\n"
        "[t.start() for t in threads]\n"
        "[t.join() for t in threads]\n"
        "print('FAILS', len(fails))\n"
        "print('\\n'.join(fails))\n")


NATIVE_OPEN = (
    "def {name}():\n"
    "    from yesoncheck import mac_decoder_warmup\n"
    "    from yesoncheck.mac_native_source import NativeVTCapture\n"
    "    cap = NativeVTCapture(mac_decoder_warmup.clip_path(), mac_decoder_warmup.clip_probe())\n"
    "    try:\n"
    "        for _ in range(4):\n"
    "            ok, frame = cap.read()\n"
    "            assert ok and frame is not None\n"
    "    finally:\n"
    "        cap.release()\n")


# ---------------------------------------------------------------- 소스의 이름 = 묶음 (PyObjC 없이도 돎)


def test_every_pyobjc_name_a_module_uses_is_in_its_own_group():
    """모듈마다 '그 소스가 쓰는 이름 ⊆ 그 모듈의 묶음'. 깨지는 변경: 새 코드가 PyObjC 이름을 하나 더 쓰는데 묶음에 넣지 않음 — 그 이름은
    잠금 밖에서 처음 찾아져 다른 스레드와 다툴 수 있음. 묶음이 없는 모듈이 PyObjC를 쓰기 시작해도 실패."""
    from yesoncheck import mac_pyobjc

    groups = mac_pyobjc.PYOBJC_NAMES
    used = used_names()
    assert set(used) <= set(groups), f"PYOBJC_NAMES에 묶음이 없는 모듈: {set(used) - set(groups)}"
    missing = {f"{user}.{module}": sorted(names - set(groups[user].get(module, ())))
               for user, by_module in used.items() for module, names in by_module.items() if names - set(groups[user].get(module, ()))}
    assert not missing, f"묶음에 없는 이름: {missing}"


def test_groups_have_no_names_their_module_does_not_use():
    """묶음은 그 모듈이 지금 쓰는 이름만 — 쓰지 않는 이름은 그 모듈의 첫 PyObjC 쓰임에 값만 얹고, 다른 macOS·PyObjC에 없으면 열기를 막음."""
    from yesoncheck import mac_pyobjc

    used = used_names()
    extra = {f"{user}.{module}": sorted(set(names) - used.get(user, {}).get(module, set()))
             for user, by_module in mac_pyobjc.PYOBJC_NAMES.items() for module, names in by_module.items()
             if set(names) - used.get(user, {}).get(module, set())}
    assert not extra, extra


def test_pyobjc_modules_are_imported_only_under_the_prefetch_lock():
    """PyObjC lazy 모듈은 mac_native_source._pyobjc·mac_pyobjc.prefetch( — 같은 잠금 아래 import + 이름 미리 찾기)에서만 import.

    깨지는 변경: 다른 모듈이 `import AppKit`·`from AppKit import NSScreen`으로 직접 불러 씀 — 그 이름은 잠금 밖에서 처음 찾아져 다른 스레드의
    미리 찾기와 다툴 수 있음(묶음에 이름이 있어도)."""
    direct = []
    for path in sorted(PACKAGE.glob("*.py")):
        if path.name in ("mac_native_source.py", "mac_pyobjc.py"):
            continue
        for node in ast.walk(parse(path)):
            if isinstance(node, ast.Import):
                direct += [f"{path.name}: import {a.name}" for a in node.names if a.name.split(".")[0] in PYOBJC_MODULES]
            elif isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in PYOBJC_MODULES:
                direct.append(f"{path.name}: from {node.module} import …")
    assert not direct, direct


def test_every_other_user_calls_prefetch_with_its_own_group():
    """mac_native_source 밖의 묶음 주인은 소스에 prefetch("<자기 이름>")를 부름 (진입 시험이 닿지 않는 열기 창까지 — 진짜 창을 띄우지 않음)."""
    from yesoncheck import mac_pyobjc

    for user in set(mac_pyobjc.PYOBJC_NAMES) - {"mac_native_source"}:
        calls = [node for node in ast.walk(parse(PACKAGE / f"{user}.py"))
                 if isinstance(node, ast.Call) and ast.unparse(node.func).endswith("prefetch")
                 and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == user]
        assert calls, user


def test_the_scan_sees_the_names_of_the_reported_failure():
    """스캔 자체의 확인 — 진짜 앱의 트레이스백에 나온 이름들을 찾음 (스캔이 비면 위 시험이 늘 통과하므로)."""
    used = used_names()
    assert {"CMSampleBufferGetImageBuffer", "CMSampleBufferGetPresentationTimeStamp"} <= used["mac_native_source"]["CoreMedia"]
    assert "CVPixelBufferGetIOSurface" in used["mac_native_source"]["Quartz"]
    assert "NSScreen" in used["mac_colorsync"]["AppKit"] and "NSOpenPanel" in used["mac_open_panel"]["AppKit"]
    assert {"AVPlayer", "AVMediaTypeVideo"} <= used["mac_sound_player"]["AVFoundation"]


# ---------------------------------------------------------------- 진짜 PyObjC (Mac)


def test_frameworks_prefetches_only_the_native_group_and_each_user_its_own():
    """새 프로세스: frameworks() 뒤에는 네이티브 묶음이 모두 모듈 vars()에 있고(늦은 찾기 끝) 다른 묶음에만 있는 이름은 아직 없음(색이 꺼진
    첫 ProRes 열기가 그 값을 치르지 않음) — prefetch(주인) 뒤에는 그 묶음도 모두 vars()에.

    깨지는 변경: _pyobjc()에서 미리 찾기를 뺌 / frameworks()가 모든 묶음을 한꺼번에 찾음(첫 열기에 약 40ms)."""
    pytest.importorskip("AVFoundation")
    result = run_python(
        "import importlib\n"
        "from yesoncheck import mac_native_source as m, mac_pyobjc as p\n"
        "fw = m.frameworks()\n"
        "def missing(user):\n"
        "    return sorted(f'{k}.{n}' for k, names in p.PYOBJC_NAMES[user].items() if not (k == 'VideoToolbox' and fw.VideoToolbox is None)\n"
        "                  for n in names if n not in vars(importlib.import_module(k)))\n"
        "print('NATIVE', missing('mac_native_source'))\n"
        "others = {f'{k}.{n}' for u in p.PYOBJC_NAMES if u != 'mac_native_source' for k, ns in p.PYOBJC_NAMES[u].items() for n in ns}\n"
        "native = {f'{k}.{n}' for k, ns in p.PYOBJC_NAMES['mac_native_source'].items() for n in ns}\n"
        "early = sorted(x for x in others - native if x.split('.')[1] in vars(importlib.import_module(x.split('.')[0])))\n"
        "print('EARLY', early)\n"
        "for user in sorted(p.PYOBJC_NAMES):\n"
        "    if user != 'mac_native_source':\n"
        "        p.prefetch(user)\n"
        "        print('USER', user, missing(user))\n")
    assert result.returncode == 0, result.stderr
    assert "NATIVE []" in result.stdout, result.stdout
    assert "EARLY []" in result.stdout, result.stdout
    for user in ("mac_colorsync", "mac_h264_gain", "mac_sound_player", "mac_open_panel"):
        assert f"USER {user} []" in result.stdout, result.stdout


def test_each_users_real_entry_prefetches_its_group():
    """새 프로세스: 모듈이 PyObjC를 처음 쓰는 진짜 진입(색 기준 default_basis·모니터 display_hdr, 배율 decode_clip_patches, 소리 재생기
    _pyobjc) 뒤에 그 묶음이 vars()에 있음 — 진입이 prefetch를 거름. 깨지는 변경: 진입이 prefetch 없이 frameworks()만 부름."""
    pytest.importorskip("AVFoundation")
    result = run_python(
        "import importlib\n"
        "from yesoncheck import mac_pyobjc as p, mac_colorsync, mac_h264_gain, mac_sound_player\n"
        "def missing(user):\n"
        "    return sorted(f'{k}.{n}' for k, names in p.PYOBJC_NAMES[user].items() for n in names\n"
        "                  if n not in vars(importlib.import_module(k)))\n"
        "mac_colorsync.default_basis()\n"
        "print('mac_colorsync', missing('mac_colorsync'))\n"
        "mac_h264_gain.decode_clip_patches()\n"
        "print('mac_h264_gain', missing('mac_h264_gain'))\n"
        "mac_sound_player._pyobjc()\n"
        "print('mac_sound_player', missing('mac_sound_player'))\n"
        "print('DONE', sorted(p._PREFETCHED))\n")
    assert result.returncode == 0, result.stderr
    for user in ("mac_colorsync", "mac_h264_gain", "mac_sound_player"):
        assert f"{user} []" in result.stdout, result.stdout
    assert "DONE ['mac_colorsync', 'mac_h264_gain', 'mac_sound_player']" in result.stdout, result.stdout


def test_a_name_missing_on_this_system_fails_loudly():
    """묶음의 이름을 이 PyObjC에서 찾지 못하면 조용히 넘기지 않고 그대로 올림 — 열기는 NativeCaptureError(원인 사슬에 AttributeError),
    prefetch는 AttributeError(그 묶음은 끝난 것으로 치지 않음)."""
    pytest.importorskip("AVFoundation")
    result = run_python(
        "from yesoncheck import mac_decoder_warmup, mac_native_source as m, mac_pyobjc as p\n"
        "native = p.PYOBJC_NAMES['mac_native_source']\n"
        "native['CoreMedia'] = native['CoreMedia'] + ('CMNoSuchFunctionForTest',)\n"
        "try:\n"
        "    m.NativeVTCapture(mac_decoder_warmup.clip_path(), mac_decoder_warmup.clip_probe())\n"
        "except m.NativeCaptureError as e:\n"
        "    print('ERROR', type(e.__cause__).__name__, 'CMNoSuchFunctionForTest' in str(e))\n"
        "sound = p.PYOBJC_NAMES['mac_sound_player']\n"
        "sound['CoreMedia'] = sound['CoreMedia'] + ('CMNoSuchFunctionForTest',)\n"
        "try:\n"
        "    p.prefetch('mac_sound_player')\n"
        "except AttributeError as e:\n"
        "    print('PREFETCH', 'mac_sound_player' in p._PREFETCHED)\n")
    assert result.returncode == 0, result.stderr
    assert "ERROR AttributeError True" in result.stdout, result.stdout + result.stderr
    assert "PREFETCH False" in result.stdout, result.stdout + result.stderr


def test_two_threads_opening_native_captures_at_once_never_race():
    """재현(진짜 앱의 버그): 새 프로세스에서 두 스레드가 동시에(Barrier) 깨우기 클립을 NativeVTCapture로 열고 몇 장 읽음 — RUNS번 모두 실패 0.
    고치기 전에는 이 Mac에서 20번 중 20번 KeyError('CMSampleBufferGetImageBuffer'·'CMFormatDescriptionGetMediaSubType' …)로 한쪽이 실패."""
    pytest.importorskip("AVFoundation")
    code = two_threads(NATIVE_OPEN.format(name="first"), NATIVE_OPEN.format(name="second"))
    failed = failed_runs(run_many(code))
    assert not failed, f"{len(failed)}/{RUNS}번 실패:\n" + "\n----\n".join(failed[:3])


def test_two_threads_first_lookups_right_after_frameworks_never_race():
    """더 직접적인 재현: frameworks() 직후 두 스레드가 mac_native_source가 쓰는 모든 이름을 동시에 getattr — RUNS번 모두 실패 0."""
    pytest.importorskip("AVFoundation")
    names = {module: sorted(found) for module, found in used_names()["mac_native_source"].items() if module != "VideoToolbox"}
    lookups = (
        "from yesoncheck import mac_native_source as m\n"
        "fw = m.frameworks()\n"
        f"names = {names!r}\n"
        "def first():\n"
        "    for module, found in names.items():\n"
        "        for n in found:\n"
        "            getattr(getattr(fw, module), n)\n")
    code = two_threads(lookups, "second = first\n")
    failed = failed_runs(run_many(code))
    assert not failed, f"{len(failed)}/{RUNS}번 실패:\n" + "\n----\n".join(failed[:3])


LUT_THREAD = (  # 색이 켜진 채 켠 창의 LUT 미리 만들기 스레드가 차례로 하는 진짜 호출들 (app.start_color_prebuild → prebuild_default →
    # after: mac_decoder_warmup.run_in_background = warm_up + mac_h264_gain.gain()의 재기) — 실패를 삼키는 run_in_background 대신 그 안의 호출을 바로
    "def first():\n"
    "    from yesoncheck import mac_colorsync, mac_decoder_warmup, mac_h264_gain\n"
    "    class Cache:\n"
    "        def put(self, key, lut):\n"
    "            pass\n"
    "    mac_colorsync.prebuild_default(Cache())\n"
    "    mac_decoder_warmup.warm_up()\n"
    "    mac_h264_gain.decode_clip_patches()\n")


def test_lut_thread_alongside_native_open_never_races():
    """여러 묶음이 겹치는 재현(진짜 앱의 차례): 새 프로세스에서 한 스레드는 LUT 스레드의 일(prebuild_default — 색 묶음, 깨우기 — 네이티브
    묶음, 배율 재기 — 배율 묶음), 다른 스레드는 사용자 파일의 네이티브 열기·읽기를 동시에 — RUNS번 모두 실패 0. 묶음 사이에 같은 이름
    (CMSampleBufferGetImageBuffer·CVPixelBuffer… — 네이티브와 배율)이 있어도 먼저 온 쪽이 잠금 아래에서 찾음.
    고치기 전(a206da3)에는 이 Mac에서 실패함(보고서 — 깨우기와 열기의 다툼)."""
    pytest.importorskip("AVFoundation")
    code = two_threads(LUT_THREAD, NATIVE_OPEN.format(name="second"))
    failed = failed_runs(run_many(code))
    assert not failed, f"{len(failed)}/{RUNS}번 실패:\n" + "\n----\n".join(failed[:3])


def test_users_outside_native_do_not_import_mac_native_source():
    """새 프로세스(YESONCHECK_MAC_NATIVE=off): 소리 재생기·색·열기 창의 PyObjC 길(mac_pyobjc.prefetch)이 mac_native_source(네이티브 캡처)도
    cv2도 불러오지 않음 — 전역 제약 'native_wanted()가 거짓이면 mac_native_source는 import도 안 함'. 열기 창은 진짜 창을 띄우지 않고 그 묶음만.
    깨지는 변경: 이름 묶음·잠금이 mac_native_source에 있어 소리 재생기(창마다 만듦)가 그것을 불러옴."""
    pytest.importorskip("AVFoundation")
    env = dict(os.environ, YESONCHECK_MAC_NATIVE="off")
    code = (
        "import sys\n"
        "from yesoncheck import mac_sound_player, mac_colorsync\n"
        "mac_sound_player._pyobjc()\n"
        "print('SOUND', 'yesoncheck.mac_native_source' in sys.modules)\n"
        "mac_colorsync.default_basis(); mac_colorsync.display_hdr(mac_colorsync.main_display())\n"
        "print('COLOR', 'yesoncheck.mac_native_source' in sys.modules)\n"
        "from yesoncheck import mac_pyobjc\n"
        "mac_pyobjc.prefetch('mac_open_panel')\n"
        "print('PANEL', 'yesoncheck.mac_native_source' in sys.modules, 'cv2' in sys.modules)\n"
        "from yesoncheck import mac_native_gate\n"  # 끝에 — 게이트는 movie_pipe_source(cv2)를 불러오므로 위의 cv2 단언을 가리지 않게
        "print('WANTED', mac_native_gate.native_wanted())\n")
    result = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, env=dict(env, PYTHONIOENCODING="utf-8"),
                            capture_output=True, text=True, encoding="utf-8", timeout=300, check=False)
    assert result.returncode == 0, result.stderr
    assert "WANTED False" in result.stdout, result.stdout
    assert "SOUND False" in result.stdout and "COLOR False" in result.stdout, result.stdout
    assert "PANEL False False" in result.stdout, result.stdout  # mac_native_source도 cv2도 안 불림


def test_frozen_import_check_still_sees_appkit():
    """check_frozen_imports의 'Mac 앱이 꼭 쓰는 모듈'(AppKit) 가드가 살아 있음: AppKit은 import 문이 아니라 mac_pyobjc.prefetch의
    importlib로만 불려 source_imports()에 없으므로, exercise_app이 PyObjC 모듈 이름(pyobjc_modules)도 불러 봐야 빠졌을 때 '건너뛴 줄'이 생김."""
    import check_frozen_imports as cfi

    with warnings.catch_warnings():  # source_imports가 소스를 파싱할 때의 낡은 이스케이프 경고는 이 시험의 일이 아님
        warnings.simplefilter("ignore", DeprecationWarning)
        assert "AppKit" not in cfi.source_imports()  # 이 시험이 있는 까닭
    assert {"AppKit", "AVFoundation", "CoreMedia", "Foundation", "Quartz"} <= set(cfi.pyobjc_modules())
    assert "VideoToolbox" not in cfi.pyobjc_modules()  # 선택 모듈 — 빌드에 넣지 않음
    loop = [node for node in ast.walk(ast.parse(open(cfi.__file__, encoding="utf-8").read()))
            if isinstance(node, ast.FunctionDef) and node.name == "exercise_app"][0]
    assert "source_imports() + pyobjc_modules()" in ast.unparse(loop)
