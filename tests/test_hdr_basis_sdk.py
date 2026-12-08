"""색 기준 둘(mac_colorsync.hdr_basis·default_basis)이 이름 붙은 색공간 없이, 실행 파일의 링크 SDK 판과 무관하게 맞는 값인지 — 진짜 ColorSync.

기본 기준(SDR 모니터 — 예전 이름 붙은 kCGColorSpaceCoreMedia709): 그 상수는 macOS 15부터만 있어(CGColorSpace.h의 API_AVAILABLE(macos(15.0)))
macOS 12~14에서는 이름을 찾는 순간 AttributeError — 2.3.0의 색 변환·모니터 조회가 모두 죽었음. 그래서 709 원색 + 감마 502/256(CoreMedia709
ICC의 curv 값) + 검정 가까이의 직선(기울기 1/16 — ColorSync가 그 curv에 거는 것을 그대로 적음)을 직접 만든 ICC로 만든다.

HDR 기준(아래):

까닭(2026-12-08 조사): 예전 기준인 이름 붙은 kCGColorSpaceITUR_709를 ColorSync는 실행 파일이 링크된 SDK에 따라 다르게 바꿈 — SDK 15 이상
(개발용 파이썬)은 순수 감마 2.4(QuickTime Player의 HDR 모드 모니터 화면 값과 ±1), SDK 14.5 이하(PyInstaller 부트로더 — 빌드한 앱)는 BT.709
역 OETF라 회색 8·16·32·64·128·192가 20·31·48·79·140·198로 밝아짐. 모니터에 기대지 않게 sRGB 색공간으로 바꾼 값을 닫힌 식
round(255 · sRGB 인코드((v/255)^2.4))와 채널마다 ±1로 본다(709와 sRGB는 원색이 같아 채널이 따로 옮겨짐 — 유채색 표본도).

옛 SDK는 지금 파이썬 실행 파일의 사본에 vtool로 빌드 판 표기만 SDK 14.5로 바꾸고(ad hoc 서명) 그 하위 프로세스에서 잰다. vtool·codesign이
없으면, 또는 사본이 뜨지 못하는 파이썬(예: 프레임워크 빌드)이면 까닭을 적고 건너뜀 — 사본이 떴는데 값이 틀리면 실패.
빌드한 앱 안의 같은 대조는 smoke_test.hdr_basis_matches(진짜 부트로더 SDK 14.5).
"""

import itertools
import json
import os
import shutil
import site
import subprocess
import sys
import types

import pytest

from yesoncheck import mac_color

Quartz = pytest.importorskip("Quartz", reason="PyObjC 없음 — ColorSync 시험은 Mac lock을 설치한 환경(두 Mac CI job)에서")

from yesoncheck import mac_colorsync  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAMMA = 2.4
DEFAULT_GAMMA = 502 / 256  # kCGColorSpaceCoreMedia709 ICC의 rTRC: curv 1칸 0x01F6 (u8Fixed8) = 1.9609375 — 2026-12-08 이 Mac에서 읽음
DEFAULT_TOE_SLOPE = 16  # 그 curv를 ColorSync가 그릴 때 검정 가까이의 직선 L = x/16 (이 Mac 실측 — 기울기 15·17·32면 이름 붙은 공간과 차 1~4)
TOLERANCE = 1
LEVELS = (0, 4, 16, 32, 64, 128, 192, 255)
COLOURS = [(v, v, v) for v in range(256)] + [c for c in itertools.product(LEVELS, repeat=3) if len(set(c)) > 1]
REPORT_GRAYS = (8, 16, 32, 64, 128, 192)
OLD_SDK = "14.5"
SUBPROCESS_TIMEOUT_S = 120


def srgb_encode(linear):
    return 12.92 * linear if linear <= 0.0031308 else 1.055 * linear ** (1 / 2.4) - 0.055


def expected(v):
    """기준(709 원색 + 감마 2.4)의 값 v를 sRGB로 바꾼 8비트 값 — 닫힌 식."""
    return round(255 * srgb_encode((v / 255) ** GAMMA))


def expected_default(v):
    """기본 기준(709 원색 + 감마 502/256, 검정 가까이는 직선 x/16)의 값 v를 sRGB로 — 닫힌 식."""
    x = v / 255
    return round(255 * srgb_encode(max(x ** DEFAULT_GAMMA, x / DEFAULT_TOE_SLOPE)))


def convert_to_srgb(space, colours):
    """space의 8비트 색들을 이름 붙은 sRGB 공간의 8비트로 (ColorSync — 보간 없이·복사 혼합) → [(r, g, b)]. 제품 코드와 따로 둔 시험의 변환."""
    n = len(colours)
    pixels = bytes(itertools.chain.from_iterable((r, g, b, 255) for r, g, b in colours))
    provider = Quartz.CGDataProviderCreateWithCFData(Quartz.CFDataCreate(None, pixels, len(pixels)))
    image = Quartz.CGImageCreate(n, 1, 8, 32, n * 4, space, Quartz.kCGImageAlphaNoneSkipLast, provider, None, False,
                                 Quartz.kCGRenderingIntentDefault)
    assert image is not None, "CGImageCreate가 None"
    srgb = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
    ctx = Quartz.CGBitmapContextCreate(None, n, 1, 8, n * 4, srgb, Quartz.kCGImageAlphaNoneSkipLast)
    assert ctx is not None, "CGBitmapContextCreate가 None"
    Quartz.CGContextSetInterpolationQuality(ctx, Quartz.kCGInterpolationNone)
    Quartz.CGContextSetBlendMode(ctx, Quartz.kCGBlendModeCopy)
    Quartz.CGContextDrawImage(ctx, ((0, 0), (n, 1)), image)
    out = Quartz.CGBitmapContextCreateImage(ctx)
    raw = memoryview(Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(out))).tobytes()
    return [tuple(raw[4 * i:4 * i + 3]) for i in range(n)]


NAMED_ITUR_709 = "kCGColorSpaceITUR_709"  # 시험만 찾는 이름 (제품 코드는 찾지 않음) — 대조군과 ICC 바이트를 얻으려고
CONTROL_GRAY = 128
CONTROL_OLD, CONTROL_NEW = 140, 121  # 이름 붙은 ITUR_709의 회색 128 → sRGB: SDK 14.5 이하 / 15 이상 (2026-12-08 이 Mac 실측)
CONTROL_SLACK = 3


def format_description(extensions):
    """tests/test_mac_colorsync.py의 format_description과 같은 꼴 — 320×180 'apch' 형식 설명."""
    import CoreMedia

    status, fd = CoreMedia.CMVideoFormatDescriptionCreate(None, 0x61706368, 320, 180, extensions, None)
    assert status == 0, status
    return fd


def named_itur_709_icc_extensions():
    """이름 붙은 kCGColorSpaceITUR_709의 ICC 바이트를 실행 때 얻어(저장소에 넣지 않음) 형식 설명 확장의 ICC 열쇠로."""
    data = bytes(Quartz.CGColorSpaceCopyICCData(Quartz.CGColorSpaceCreateWithName(getattr(Quartz, NAMED_ITUR_709))))
    return {Quartz.kCVImageBufferICCProfileKey: Quartz.CFDataCreate(None, data, len(data))}


def measure():
    """이 프로세스에서 잰 값 — 하위 프로세스도 이 함수를 부름(JSON으로 내보냄):
    hdr·default = 두 기준을 sRGB로 바꾼 값, icc709 = ICC가 이름 붙은 ITUR_709 바이트인 형식 설명의 기준(값·열쇠·공간이 만든 것인지),
    control = 대조군 — 이름 붙은 ITUR_709의 회색 128 → sRGB (그 상수가 없는 OS면 None)."""
    named = getattr(Quartz, NAMED_ITUR_709, None)
    control = convert_to_srgb(Quartz.CGColorSpaceCreateWithName(named), [(CONTROL_GRAY,) * 3])[0][0] if named is not None else None
    icc709 = mac_colorsync.basis_from_format_description(format_description(named_itur_709_icc_extensions()))
    icc709_data = Quartz.CGColorSpaceCopyICCData(icc709.space)
    return {"hdr": convert_to_srgb(mac_colorsync.hdr_basis().space, COLOURS),
            "default": convert_to_srgb(mac_colorsync.default_basis().space, COLOURS),
            "icc709": convert_to_srgb(icc709.space, COLOURS), "icc709_key": icc709.key,
            "icc709_generated": icc709_data is not None and bytes(icc709_data) == mac_colorsync.hdr_icc(),
            "control": control}


def mismatches(got, closed=expected):
    return [(c, g, tuple(closed(v) for v in c)) for c, g in zip(COLOURS, got)
            if max(abs(a - closed(v)) for a, v in zip(g, c)) > TOLERANCE]


def assert_closed_form(got, where, closed, what):
    gray = {c[0]: g[0] for c, g in zip(COLOURS, got) if len(set(c)) == 1}
    bad = mismatches(got, closed)
    assert not bad, (f"{where}: {what} → sRGB가 닫힌 식과 ±{TOLERANCE} 밖 {len(bad)}색 — 회색 {list(REPORT_GRAYS)} → "
                     f"{[gray[v] for v in REPORT_GRAYS]} (기대 {[closed(v) for v in REPORT_GRAYS]}); 처음 몇 색 (색, 받은 값, 기대 값): {bad[:8]}")


def assert_gamma24(got, where):
    assert_closed_form(got, where, expected, "hdr_basis(감마 2.4)")


def assert_default(got, where):
    assert_closed_form(got, where, expected_default, "default_basis(감마 502/256 + 직선 x/16)")


# ---- 지금 프로세스 ----

def test_expected_closed_form_anchors():
    """닫힌 식 자체의 닻 — 조사 기록의 맞는 값(SDK 15 이상 프로세스의 ITUR_709 → LG)과는 다른 목적지라 숫자가 다름: sRGB 목적지의 값."""
    assert [expected(v) for v in (0, 255)] == [0, 255]
    assert expected(128) < 128  # 감마 2.4는 sRGB(≈2.2)보다 어두움


def test_hdr_basis_matches_gamma24_in_this_process():
    assert_gamma24(measure()["hdr"], "지금 프로세스")


def test_file_with_named_itur_709_icc_uses_the_generated_hdr_basis():
    """지금 프로세스: ICC가 이름 붙은 ITUR_709 바이트인 형식 설명 → hdr_basis와 같은 공간(만든 ICC)·같은 열쇠."""
    basis = mac_colorsync.basis_from_format_description(format_description(named_itur_709_icc_extensions()))
    assert basis.key == mac_color.HDR_BASIS_KEY
    assert Quartz.CGColorSpaceCopyName(basis.space) is None
    assert bytes(Quartz.CGColorSpaceCopyICCData(basis.space)) == mac_colorsync.hdr_icc()


def test_file_with_named_coremedia709_icc_uses_the_generated_default_basis():
    """깨지는 변경: ICC가 이름 붙은 kCGColorSpaceCoreMedia709 바이트인 형식 설명 — 첨부가 그 이름 붙은 공간을 줌(macOS 15 이상; 2026-12-08 이 Mac
    실측 — 첨부로 그 이름이 나오는 꼴은 이것과 709/709 태그뿐이고 709/709는 basis_choice가 첨부 전에 기본으로 보냄) — 그 공간이
    DEFAULT_BASIS_KEY로 캐시에 들어가 한 열쇠에 공간이 둘. 그 상수가 없는 OS(12~14)에서는 건너뜀(바이트를 얻을 수 없음)."""
    name = getattr(Quartz, "kCGColorSpaceCoreMedia709", None)
    if name is None:
        pytest.skip("이 OS에는 kCGColorSpaceCoreMedia709가 없음 — 그 바이트로 파일을 흉내 낼 수 없음")
    data = bytes(Quartz.CGColorSpaceCopyICCData(Quartz.CGColorSpaceCreateWithName(name)))
    basis = mac_colorsync.basis_from_format_description(
        format_description({Quartz.kCVImageBufferICCProfileKey: Quartz.CFDataCreate(None, data, len(data))}))
    assert basis.key == mac_color.DEFAULT_BASIS_KEY and basis.label == "CoreMedia709"
    assert Quartz.CGColorSpaceCopyName(basis.space) is None
    assert bytes(Quartz.CGColorSpaceCopyICCData(basis.space)) == mac_colorsync.default_icc()


def test_default_basis_matches_closed_form_in_this_process():
    """깨지는 변경: 기본 기준의 감마·직선이 CoreMedia709와 달라짐(예: 직선 없이 순수 감마 — 어두운 회색 4·8이 sRGB 3·6 대신 1·4)."""
    assert_default(measure()["default"], "지금 프로세스")


class _QuartzWithout(types.ModuleType):
    """진짜 Quartz를 그대로 넘기되 hidden의 이름만 AttributeError — 그 상수가 없는 macOS(12~14의 kCGColorSpaceCoreMedia709)를 흉내."""

    def __init__(self, real, hidden):
        super().__init__(real.__name__)
        self._real, self._hidden = real, frozenset(hidden)

    def __getattr__(self, name):
        if name in self._hidden:
            raise AttributeError(name)
        return getattr(self._real, name)


def test_color_works_without_coremedia709_constant(monkeypatch):
    """깨지는 변경: 제품 코드가 kCGColorSpaceCoreMedia709를 찾음(mac_pyobjc 묶음·default_basis) — macOS 12~14에는 그 상수가 없어
    (CGColorSpace.h: API_AVAILABLE(macos(15.0))) 2.3.0에서 색 변환·창 이동 때 모니터 조회가 'AttributeError: kCGColorSpaceCoreMedia709'로 죽었음.
    제품이 이름을 얻는 길 그대로: mac_pyobjc.prefetch가 importlib.import_module("Quartz")로 받는 모듈을 바꿔 끼우고 미리 찾기를 처음부터.
    둘째 오류 창의 길인 basis_from_format_description(태그 없는 형식 확장 → default_basis)도 같은 흉내 아래에서 부르고, 미리 만들기 스레드가 끝났는지 봄."""
    from yesoncheck import mac_pyobjc

    monkeypatch.setitem(sys.modules, "Quartz", _QuartzWithout(Quartz, {"kCGColorSpaceCoreMedia709"}))
    monkeypatch.setattr(mac_pyobjc, "_PREFETCHED", set())
    modules = mac_pyobjc.prefetch("mac_colorsync")
    assert isinstance(modules["Quartz"], _QuartzWithout)
    assert mac_colorsync.default_basis().space is not None
    assert mac_colorsync.hdr_basis().space is not None
    untagged = mac_colorsync.basis_from_format_description(format_description({}))
    assert untagged.key == mac_color.DEFAULT_BASIS_KEY and untagged.space is not None
    main = mac_colorsync.main_display()
    bounds = Quartz.CGDisplayBounds(main)
    assert mac_colorsync.display_at(bounds.origin.x + 1, bounds.origin.y + 1) == main
    cache = mac_color.LutCache(capacity=8)
    thread = cache.start_prebuild(mac_colorsync.prebuild_default)
    thread.join(60)
    assert not thread.is_alive(), "미리 만들기 스레드가 60초 안에 끝나지 않음"
    assert cache.prebuild_error is None, cache.prebuild_error


@pytest.mark.parametrize("make, name", [(mac_colorsync.hdr_basis, mac_color.HDR_BASIS_NAME),
                                        (mac_colorsync.default_basis, mac_color.DEFAULT_BASIS_NAME)], ids=["hdr", "default"])
def test_basis_failure_is_a_color_conversion_error(monkeypatch, make, name):
    """깨지는 변경: ICC로 색공간을 만들지 못했을 때(None) 조용히 이름 붙은 공간으로 넘어가거나 None을 기준으로 돌려줌 — 두 기준 모두."""
    monkeypatch.setattr(Quartz, "CGColorSpaceCreateWithICCData", lambda data: None)
    with pytest.raises(mac_color.ColorConversionError, match=name):
        make()


# ---- SDK 14.5로 표기한 파이썬 사본 ----

def patched_python(tmp_path, sdk):
    """지금 파이썬 실행 파일의 사본(빌드 판 표기만 macOS 10.15 / SDK sdk) → (명령 머리, 환경). vtool·codesign이 없거나 사본이 뜨지 못하면 건너뜀.
    uv의 CPython은 @rpath/libpython…dylib을 실행 파일 옆 ../lib에서 찾으므로 사본을 <tmp>/bin에 두고 <tmp>/lib을 진짜 prefix의 lib에 잇는다."""
    if sys.platform != "darwin":
        pytest.skip("macOS 전용 (vtool·Mach-O 빌드 판 표기)")
    for tool in ("vtool", "codesign"):
        if shutil.which(tool) is None:
            pytest.skip(f"{tool}이(가) 없어 SDK 표기를 바꾼 파이썬 사본을 만들 수 없음")
    real = os.path.realpath(sys.executable)
    prefix = os.path.dirname(os.path.dirname(real))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    os.symlink(os.path.join(prefix, "lib"), tmp_path / "lib")
    copy = str(bin_dir / os.path.basename(real))
    for command in (["vtool", "-set-build-version", "macos", "10.15", sdk, "-replace", "-output", copy, real],
                    ["codesign", "-s", "-", "-f", copy]):
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT_S)
    paths = [p for p in site.getsitepackages() if os.path.isdir(p)] + [ROOT]
    env = dict(os.environ, PYTHONHOME=prefix, PYTHONPATH=os.pathsep.join(paths), PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONSTARTUP", None)
    trivial = subprocess.run([copy, "-c", "print('ok')"], env=env, capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT_S)
    if trivial.returncode != 0 or trivial.stdout.strip() != "ok":
        pytest.skip(f"SDK {sdk}로 표기한 파이썬 사본이 뜨지 못함 (이 파이썬은 사본으로 옮길 수 없는 꼴 — {real}): "
                    f"종료 코드 {trivial.returncode}, stderr {trivial.stderr.strip()[-400:]!r}")
    return [copy], env


def measure_in(command, env):
    code = "import json; from tests.test_hdr_basis_sdk import measure; print(json.dumps(measure()))"
    result = subprocess.run(command + ["-c", code], cwd=ROOT, env=env, capture_output=True, text=True,
                            timeout=SUBPROCESS_TIMEOUT_S)
    assert result.returncode == 0, f"하위 프로세스 실패 (종료 코드 {result.returncode}):\n{result.stderr}"
    return {k: [tuple(c) for c in v] if isinstance(v, list) else v for k, v in json.loads(result.stdout.strip().splitlines()[-1]).items()}


def check_control(control):
    """대조군: 사본이 이 환경에서 정말 옛 SDK로 다뤄지는지 — 이름 붙은 ITUR_709의 회색 128이 140 쪽이면 갈림(시험 진행), 121 쪽이면
    이 환경은 SDK 표기로 갈리지 않아 아래 시험이 아무것도 증명하지 못하므로 건너뜀, 그 밖이면 실패. 어느 경우였는지 출력."""
    if control is None:
        print(f"[대조군] 이 OS에는 {NAMED_ITUR_709}가 없음 — 대조군 없이 진행")
        return
    if abs(control - CONTROL_OLD) <= CONTROL_SLACK:
        print(f"[대조군] 이름 붙은 ITUR_709 회색 {CONTROL_GRAY} → sRGB {control} (옛 SDK 쪽 {CONTROL_OLD}) — 이 환경은 SDK 표기로 갈림, 시험 진행")
        return
    if abs(control - CONTROL_NEW) <= CONTROL_SLACK:
        print(f"[대조군] 이름 붙은 ITUR_709 회색 {CONTROL_GRAY} → sRGB {control} (새 SDK 쪽 {CONTROL_NEW}) — 건너뜀")
        pytest.skip(f"이 환경은 SDK 표기로 갈리지 않음 — SDK {OLD_SDK}로 표기한 사본에서도 이름 붙은 ITUR_709 회색 {CONTROL_GRAY}이 {control} "
                    f"(옛 SDK면 {CONTROL_OLD} 쪽)")
    pytest.fail(f"대조군 값이 두 쪽 어디에도 가깝지 않음: 이름 붙은 ITUR_709 회색 {CONTROL_GRAY} → sRGB {control} "
                f"(옛 SDK {CONTROL_OLD} · 새 SDK {CONTROL_NEW} ± {CONTROL_SLACK})")


@pytest.fixture(scope="module")
def old_sdk_measure(tmp_path_factory):
    """SDK 14.5로 표기한 파이썬 사본에서 measure()를 한 번 — 여러 시험이 함께 씀(사본이 뜨지 못하거나 대조군이 갈리지 않으면 모두 건너뜀)."""
    command, env = patched_python(tmp_path_factory.mktemp("old_sdk"), OLD_SDK)
    measured = measure_in(command, env)
    check_control(measured["control"])
    return measured


def test_hdr_basis_matches_gamma24_under_old_sdk(old_sdk_measure):
    """깨지는 변경: hdr_basis가 이름 붙은 kCGColorSpaceITUR_709로 돌아감 — SDK 14.5 프로세스(빌드한 앱)에서 회색 8·16·32 … 가
    20·31·48 … 쪽으로(BT.709 역 OETF) 밝아짐."""
    assert_gamma24(old_sdk_measure["hdr"], f"SDK {OLD_SDK}로 표기한 파이썬 사본")


def test_default_basis_matches_closed_form_under_old_sdk(old_sdk_measure):
    assert_default(old_sdk_measure["default"], f"SDK {OLD_SDK}로 표기한 파이썬 사본")


def test_file_with_named_itur_709_icc_uses_the_generated_hdr_basis_under_old_sdk(old_sdk_measure):
    """깨지는 변경: ICC가 이름 붙은 ITUR_709로 알아보이는 파일의 기준이 그 이름 붙은 공간 그대로 — 열쇠가 HDR_BASIS_KEY와 같아 한 열쇠에 공간이
    둘(LUT 캐시는 먼저 만든 쪽을 둠)이고, 빌드한 앱(SDK 14.5)에서는 그 공간이 회색 8·32·128 → 20·48·140으로 밝음."""
    m = old_sdk_measure
    assert_gamma24(m["icc709"], f"SDK {OLD_SDK}로 표기한 파이썬 사본 — ICC가 이름 붙은 ITUR_709인 파일")
    assert m["icc709_key"] == mac_color.HDR_BASIS_KEY
    assert m["icc709_generated"], "그 파일의 기준 공간이 hdr_basis의 ICC(hdr_icc)가 아님 — 한 열쇠에 공간이 둘"


def test_check_control_skips_when_the_copy_is_not_treated_as_old():
    with pytest.raises(pytest.skip.Exception, match="SDK 표기로 갈리지 않음"):
        check_control(CONTROL_NEW)
    check_control(CONTROL_OLD)  # 갈림 — 그대로 진행
    with pytest.raises(pytest.fail.Exception, match="어디에도 가깝지 않음"):
        check_control(90)
