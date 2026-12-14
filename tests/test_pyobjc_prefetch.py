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
# PyObjC가 아닌 받는 쪽(ctypes로 묶은 C 함수 — 늦은 찾기가 없음). coregraphics: mac_screen_access의 ctypes CoreGraphics 손잡이
NOT_PYOBJC_RECEIVERS = {"cf", "self.cf", "ctypes", "self._cgl", "ctypes.CDLL(VIDEOTOOLBOX_FRAMEWORK)", "coregraphics"}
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


# AVFoundation -11821(Cannot Decode)로 리더가 죽은 도중 실패의 원인 줄 머리 (mac_native_source._reader_outcome·_reader_state의 글 그대로)
CANNOT_DECODE = 'AVAssetReader가 정상 끝이 아닙니다: status=failed error=Error Domain=AVFoundationErrorDomain Code=-11821 "Cannot Decode"'


def cannot_decode_only(result):
    """two_threads 회차의 실패 사유가 정확히 AVFoundation -11821(Cannot Decode)뿐인가 — 그 회차는 두 스레드가 열기·첫 몇 장 읽기(이름
    찾기가 일어나는 곳)를 마친 뒤 리더가 디코드에 실패한 것이라 이름 미리 찾기 경합과 무관(컨트롤러 판정 2026-12-09 — CI Apple Silicon
    가상 머신의 VideoToolbox로 보임, 실제 M1에서 나는지는 모름). 참이려면 모두: 종료 코드 0 · 'FAILS n'(n ≥ 1) · 스레드의 실패 n개가 모두
    맨 AssertionError(본문의 read가 False — 캡처가 죽음) · stderr의 네이티브 도중 실패 기록도 n개이고 원인 줄이 모두 CANNOT_DECODE로 시작 ·
    stderr 어디에도 KeyError·AttributeError 없음. 하나라도 어긋나면(경합의 증거·열기 실패·다른 원인·비정상 종료) 거짓 — 그 회차는 실패로 셈."""
    from yesoncheck.mac_native_source import NATIVE_FAILURE_HEADLINE

    found = re.search(r"^FAILS (\d+)$", result.stdout, re.M)
    if result.returncode != 0 or found is None or int(found.group(1)) < 1:
        return False
    failures = int(found.group(1))
    heads = [line for line in result.stdout[found.end():].splitlines() if line and not line.startswith(" ")]
    if heads != ["Traceback (most recent call last):", "AssertionError"] * failures:
        return False
    if "KeyError" in result.stderr or "AttributeError" in result.stderr:
        return False
    reports = result.stderr.split(NATIVE_FAILURE_HEADLINE)[1:]
    reasons = [re.search(r"^원인: (.*)$", report, re.M) for report in reports]
    return len(reports) == failures and all(reason is not None and reason.group(1).startswith(CANNOT_DECODE) for reason in reasons)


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


def test_two_threads_opening_native_captures_at_once_never_race(capsys):
    """재현(진짜 앱의 버그): 새 프로세스에서 두 스레드가 동시에(Barrier) 깨우기 클립을 NativeVTCapture로 열고 몇 장 읽음 — RUNS번 모두 실패 0.
    고치기 전에는 이 Mac에서 20번 중 20번 KeyError('CMSampleBufferGetImageBuffer'·'CMFormatDescriptionGetMediaSubType' …)로 한쪽이 실패.

    사유가 정확히 AVFoundation -11821(Cannot Decode)뿐인 회차(cannot_decode_only — CI Apple Silicon에서 20번 중 1~2번, 리더가 3장을 준 뒤
    죽음: 48044772701·48172434328)는 경합과 무관한 것으로 따로 세고 그 수를 CI 기록에 크게 찍음 — 건너뜀·통과로 숨기지 않음(컨트롤러 판정
    2026-12-09; 사용자 결정으로 그 디코드 오류는 실제 M1에서 보일 때까지 둠). 경합의 증거(KeyError·AttributeError·열기 실패·멈춤·비정상
    종료)는 그대로 실패, -11821만인 회차가 절반을 넘으면(cannot_decode_too_often — 모든 회차 포함) 미룬 제품 문제가 잦아진 것으로 실패."""
    pytest.importorskip("AVFoundation")
    code = two_threads(NATIVE_OPEN.format(name="first"), NATIVE_OPEN.format(name="second"))
    results = run_many(code)
    cannot_decode = [result for result in results if cannot_decode_only(result)]
    failed = failed_runs([result for result in results if not cannot_decode_only(result)])
    if cannot_decode:
        reasons = "\n".join(re.findall(r"^원인: .*$", cannot_decode[0].stderr, re.M))
        with capsys.disabled():
            print(f"\n[!! -11821] {len(cannot_decode)}/{RUNS}번은 AVFoundation -11821(Cannot Decode)만으로 실패 — 이름 찾기 경합과 무관한 디코드 "
                  f"실패로 따로 셈(절반 {RUNS // 2}번까지는 실패로 치지 않음). 첫 회차의 원인:\n{reasons}")
    assert not failed, (f"{len(failed)}/{RUNS}번 실패 (-11821만으로 실패한 {len(cannot_decode)}번은 따로 셈):\n"
                        + "\n----\n".join(failed[:3]))
    too_often = cannot_decode_too_often(len(cannot_decode))
    assert too_often is None, too_often


def cannot_decode_too_often(count):
    """-11821만으로 실패한 회차 수 count의 판정 → 실패 글(절반을 넘으면 — count > RUNS // 2) 또는 None. 그 디코드 오류는 실제 M1에서 보일
    때까지 미룬 제품 문제(사용자 결정 2026-12-09)라 따로 세지만, 잦아지면 시험이 조용히 흡수하지 않고 크게 실패함(컨트롤러 판정
    2026-12-09 — CI에서 본 빈도 1~2/20이면 p=0.1에서 절반을 넘을 확률 ≈ 10⁻⁵이라 새 흔들림이 되지 않음). 모든 회차면 경합을 본 회차도 없음."""
    if count <= RUNS // 2:
        return None
    return (f"{count}/{RUNS}번이 AVFoundation -11821(Cannot Decode)만으로 실패 — 절반({RUNS // 2}번)을 넘음: 실제 M1에서 보일 때까지 미룬 "
            f"제품 문제(사용자 결정 2026-12-09)가 잦아졌습니다" + (" (모든 회차라 경합을 본 회차도 없음)" if count >= RUNS else ""))


@pytest.mark.parametrize("count, fails", [(0, False), (1, False), (RUNS // 2, False), (RUNS // 2 + 1, True), (RUNS, True)])
def test_cannot_decode_fails_only_past_half(count, fails):
    """-11821만인 회차의 상한(PyObjC 없이도 돎): 절반 정확히는 통과, 절반 + 1부터 실패하고 글에 그 수와 미룬 제품 문제의 뜻 — 모든 회차도
    같은 규칙으로 실패. 깨지는 변경: 상한 없음(잦아져도 조용히 흡수) / 상한을 절반 이하로 당김(CI 빈도 1~2/20에서 새 흔들림)."""
    message = cannot_decode_too_often(count)
    assert (message is not None) is fails, message
    if fails:
        assert f"{count}/{RUNS}번" in message and "미룬 제품 문제(사용자 결정 2026-12-09)가 잦아졌습니다" in message


def _run(returncode=0, stdout="FAILS 0\n\n", stderr=""):
    return subprocess.CompletedProcess(["python"], returncode, stdout, stderr)


def _thread_failure(exception="AssertionError"):
    return f'Traceback (most recent call last):\n  File "<string>", line 8, in run\n  File "<string>", line 30, in second\n{exception}\n'


def _death(reason):
    from yesoncheck.mac_native_source import NATIVE_FAILURE_HEADLINE, NATIVE_LOG_PREFIX

    return (f"{NATIVE_LOG_PREFIX} {NATIVE_FAILURE_HEADLINE}.\n파일: /tmp/warmup.mp4\n원인: {reason}\n(0번 프레임부터 연 리더가 3장을 준 뒤)\n\n"
            '읽던 곳 (가장 최근 호출이 마지막):\n  File "threading.py", line 973, in _bootstrap\n')


DECODE_REASON = (CANNOT_DECODE + ' UserInfo={NSLocalizedFailureReason=The media data could not be decoded. It may be damaged., '
                 'NSUnderlyingError=0x6000 {Error Domain=NSOSStatusErrorDomain Code=-12137 "(null)"}}')


@pytest.mark.parametrize("run, expected", [
    (_run(stdout="FAILS 1\n" + _thread_failure() + "\n", stderr=_death(DECODE_REASON)), True),  # CI 48044772701 첫 회차의 꼴
    (_run(stdout="FAILS 2\n" + _thread_failure() + "\n" + _thread_failure() + "\n", stderr=_death(DECODE_REASON) * 2), True),
    (_run(), False),  # 실패 없음 — 따로 셀 것도 없음
    (_run(returncode=-11, stdout="FAILS 1\n" + _thread_failure() + "\n", stderr=_death(DECODE_REASON)), False),  # 비정상 종료
    (_run(stdout="FAILS 1\n" + _thread_failure("KeyError: 'CMSampleBufferGetImageBuffer'") + "\n"), False),  # 경합 그 자체
    (_run(stdout="FAILS 2\n" + _thread_failure() + "\n" + _thread_failure("AttributeError: x") + "\n",
          stderr=_death(DECODE_REASON)), False),  # 한쪽은 -11821, 다른 쪽은 다른 예외
    (_run(stdout="FAILS 1\n" + _thread_failure() + "\n",
          stderr=_death("읽기 스레드에서 예외: KeyError: 'CMSampleBufferGetImageBuffer'")), False),  # 읽기 스레드의 경합으로 죽음
    (_run(stdout="FAILS 2\n" + _thread_failure() + "\n" + _thread_failure() + "\n", stderr=_death(DECODE_REASON)), False),  # 기록 하나 모자람
    (_run(stdout="FAILS 1\n" + _thread_failure() + "\n", stderr=_death("리더가 334번 프레임 앞에서 끝났습니다")), False),  # 다른 원인
    # 올바른 -11821 죽음 기록 + stderr 다른 곳의 경합 흔적(검토 M3) — 기록 하나만 보면 -11821뿐으로 보임
    (_run(stdout="FAILS 1\n" + _thread_failure() + "\n", stderr=_death(DECODE_REASON) + "Exception in thread Thread-3:\n"
          + _thread_failure("KeyError: 'CMFormatDescriptionGetMediaSubType'")), False),
    (_run(stdout="FAILS 1\n" + _thread_failure() + "\n", stderr=_thread_failure(
        "AttributeError: module 'CoreMedia' has no attribute 'CMSampleBufferGetImageBuffer'") + _death(DECODE_REASON)), False),
])
def test_cannot_decode_only_counts_just_the_decode_failure(run, expected):
    """따로 세는 것은 사유가 -11821뿐인 회차만 — 경합의 증거가 하나라도 있으면 그대로 실패로 셈 (PyObjC 없이도 돎). 깨지는 변경: 실패한
    회차를 모두 -11821로 봄(경합이 숨음) / -11821 회차를 실패로 봄(경합과 무관한 디코드 실패로 이 시험이 흔들림)."""
    assert cannot_decode_only(run) is expected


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
