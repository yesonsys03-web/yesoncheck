"""'QuickTime과 같은 색'(Mac)을 VideoFrameItem의 면 그리기에 건 것 — 가짜 GL(셰이더 호출도 기록)·가짜 ColorSync 함수로 호출 순서·상태 복원·
실패 폴백을 본다. 끈 길은 바뀌기 전 코드의 GL 호출 목록과 글자 그대로 같고 색 함수가 하나도 불리지 않아야 한다(스펙 G4).
진짜 GL 그리기·ColorSync는 여기서 보지 않는다(실기 확인 몫)."""

import threading
from types import SimpleNamespace

import numpy as np
import pytest
from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QOpenGLContext, QTransform
from PyQt5.QtWidgets import QApplication

from tests.test_gl_color import GainGL, ShaderGL
from tests.test_gl_video_item import (  # noqa: F401 — 픽스처(gl_contexts·recording_gl·shown)도 이 이름으로 가져와야 pytest가 찾음
    BEGIN, CORNERS, END, ENTRY, FINISH, UNIT, FakeCGL, FakeDevice, FakeGLPainter, Owner, gl_contexts, new_texture, normalized,
    paint_gl, pixels, quad, recording_gl, rgb, rgb_storage, rgb_upload, scissor, setup, shown, surface_bind,
)
from yesoncheck import frame_handles, gl_bindings, gl_color, gl_surface, gl_video_item, mac_color, mac_colorsync
from yesoncheck.gl_bindings import GL_TEXTURE_2D
from yesoncheck.gl_surface import GL_TEXTURE_RECTANGLE_ARB as RECT
from yesoncheck.gl_video_item import VideoFrameItem

T3 = gl_color.GL_TEXTURE_3D


class Slot:
    """mac_native_source.ColorSlot 대역 — basis()·gain()이 부를 때마다 셈(배율은 기본 1.0)."""
    def __init__(self, key, gain=1.0):
        self.key, self.calls = key, 0
        self.gain_value, self.gain_calls = gain, 0

    def gain(self):
        self.gain_calls += 1
        return self.gain_value

    def basis(self):
        self.calls += 1
        return mac_color.ColorBasis(self.key, self.key, space=("공간", self.key))


def native_c(slot, surface=0x5000, w=4, h=2, pad=16):
    handle = frame_handles.NativeHandle(iosurface=surface, width=w, height=h, index=0, keepalive=Owner(), color=slot)
    return frame_handles.wrap_native(memoryview(np.zeros((h, w * 4 + pad), np.uint8)).toreadonly(), handle)


class GlobalDevice(FakeDevice):
    """페인트 장치 대역 + mapToGlobal(논리 점 → 전역 점) — 뷰포트 왼쪽 위가 화면의 origin."""
    origin = QPoint(1000, 100)

    def mapToGlobal(self, p):
        return p + self.origin


def qapp_process_events():
    QApplication.processEvents()
    QApplication.processEvents()


@pytest.fixture
def color_item(qapp, gl_contexts, shown, monkeypatch):
    """스트림 아이템 + ShaderGL(셰이더 호출도 기록, 프로그램 40) + 색 설정 켬(darwin) + 가짜 ColorSync(모니터 77·주 모니터 1).
    gl_contexts가 bind를 RecordingGL로 바꾸므로 그 뒤에 ShaderGL로 다시 바꾼다. _prepare(2D 텍스처 5)는 미리 — 면 텍스처는 6부터."""
    gl = ShaderGL()
    monkeypatch.setattr(gl_bindings, "bind", lambda ctx: gl)
    bound = []
    monkeypatch.setattr(gl_bindings, "bind_shader", lambda ctx, fns: bound.append(ctx))
    monkeypatch.setattr(gl_surface, "bind_cgl", lambda: FakeCGL(gl))
    monkeypatch.delenv("YESONCHECK_MAC_COLOR", raising=False)
    monkeypatch.setattr("sys.platform", "darwin")
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    displays, at = {}, []
    monkeypatch.setattr(mac_colorsync, "display_at", lambda x, y: at.append((x, y)) or displays.get((x, y), 77))
    monkeypatch.setattr(mac_colorsync, "main_display", lambda: 1)
    monkeypatch.setattr(mac_colorsync, "display_space", lambda d: ("모니터", d))
    built = []
    monkeypatch.setattr(mac_colorsync, "build_lut",
                        lambda src, dst: built.append((src, dst)) or np.zeros((65, 65, 65, 3), np.uint16))
    # 끝 수정 5: 모니터의 HDR 여부(기본 False — 모니터 → True/False/None 또는 예외)·HDR 기준·가짜 시계(gl_video_item.time.monotonic)
    hdr, hdr_asked, hdr_bases, clock = {}, [], [], [1000.0]

    def display_hdr(display):
        hdr_asked.append(display)
        value = hdr.get(display, False)
        if isinstance(value, BaseException):
            raise value
        return value
    monkeypatch.setattr(mac_colorsync, "display_hdr", display_hdr)
    monkeypatch.setattr(mac_colorsync, "hdr_basis", lambda: hdr_bases.append(1) or mac_color.ColorBasis(
        mac_color.HDR_BASIS_KEY, "ITUR_709", space=("공간", "ITUR_709")))
    monkeypatch.setattr(gl_video_item, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    item = VideoFrameItem(stream=True)
    item.setTransformationMode(Qt.SmoothTransformation)
    painter = FakeGLPainter(gl, QTransform(10, 0, 0, 10, 20, 10), width=100, height=50, dpr=2.0)
    painter.dev = GlobalDevice(100, 50, 2.0)  # FakeGLPainter.device()가 돌려주는 속성
    item._prepare(gl_contexts.current)
    gl.calls.clear()

    def paint():
        gl.calls.clear()
        paint_gl(item, painter)
        return normalized(gl.calls)

    return SimpleNamespace(item=item, gl=gl, paint=paint, at=at, built=built, bound=bound, displays=displays, painter=painter,
                           contexts=gl_contexts, shown=shown, hdr=hdr, hdr_asked=hdr_asked, hdr_bases=hdr_bases, clock=clock)


def colored_quad(name, lut, coords, corners=CORNERS):
    return [("glUseProgram", (40,)), ("glActiveTexture", (gl_color.GL_TEXTURE1,)), ("glBindTexture", (T3, lut)),
            ("glActiveTexture", (gl_color.GL_TEXTURE0,)), ("check_error", ("색 변환 켜기",)),
            *quad(RECT, name, coords, corners), ("glUseProgram", (0,))]


def drawn_luts(calls):
    """그리기 단계(glViewport 뒤)에서 유닛 1에 건 LUT 이름들 — upload_lut의 바인드(만들 때)는 뺌."""
    start = next(i for i, (n, _) in enumerate(calls) if n == "glViewport")
    return [args[1] for n, args in calls[start:] if n == "glBindTexture" and args[0] == T3 and args[1]]


def program_when_quad_drawn(calls):
    """면 사각형(glBegin)을 그릴 때 켜져 있던 프로그램 — 그 앞의 마지막 glUseProgram 값(없으면 0)."""
    i = calls.index(("glBegin", (gl_bindings.GL_QUADS,)))
    used = [args[0] for n, args in calls[:i] if n == "glUseProgram"]
    return used[-1] if used else 0


# ---------------------------------------------------------------- 켠 길


def test_native_surface_is_drawn_through_the_lut_and_state_is_restored(color_item, capsys):
    frame = native_c(Slot("K709"))
    color_item.item.set_surface(frame)
    calls = color_item.paint()
    assert calls[:2] == [BEGIN, ENTRY]
    tail = [*colored_quad(6, 7, pixels(4, 2)), *gl_color.RESTORE_CALLS, ("check_error", ("색 변환 뒤",)), *END, FINISH]
    assert calls[-len(tail):] == tail
    assert color_item.bound == [color_item.contexts.current] and color_item.at == [(1050, 125)]
    assert color_item.built == [(("공간", "K709"), ("모니터", 77))]
    assert color_item.item.color_failure_count == 0 and color_item.shown == []
    out = capsys.readouterr().out
    assert "[색] LUT 만듦: K709 → 모니터 77 " in out and out.rstrip().endswith("ms")


def test_lut_is_uploaded_after_the_surface_is_bound_and_before_the_quad(color_item):
    frame = native_c(Slot("K709"))
    color_item.item.set_surface(frame)
    calls = color_item.paint()
    names = [n for n, _ in calls]
    assert names.index("CGLTexImageIOSurface2D") < names.index("glCreateShader") < names.index("glTexImage3D") < names.index("glViewport")


def test_second_paint_reuses_program_lut_and_display(color_item):
    slot = Slot("K709")
    color_item.item.set_surface(native_c(slot))
    color_item.paint()
    calls = color_item.paint()
    names = [n for n, _ in calls]
    assert "glCreateShader" not in names and "glTexImage3D" not in names and len(color_item.at) == 1 and len(color_item.built) == 1
    assert len(color_item.bound) == 1 and drawn_luts(calls) == [7]


def test_wipe_sides_use_their_own_basis(color_item):
    a, b = native_c(Slot("K709"), 0x5000), native_c(Slot("ICC:abc"), 0x6000)
    color_item.item.set_sides(a, b, "xy", (0.25, 0.5))
    calls = color_item.paint()
    assert drawn_luts(calls) == [8, 9, 9]  # 면 텍스처 6·7 다음 LUT 8(A)·9(B) — A 한 번, B는 상자 둘에 자기 LUT
    assert [k for k, _ in color_item.built] == [("공간", "K709"), ("공간", "ICC:abc")]


def mixed_wipe_off_calls(a, b, native_first):
    """섞인 와이프(한 면 네이티브 + 한 면 RGB)를 색 없이 그린 GL 호출 — 기존 test_set_sides_mixed_native_and_rgb_draws_both·test_off_wipe_draws_exactly_the_old_calls와
    같은 목록(면 0 = A, 1 = B; 면 텍스처 6·7)."""
    if native_first:
        load = [*new_texture(RECT, 6), *surface_bind(6, a), *new_texture(GL_TEXTURE_2D, 7), *rgb_storage(7, b), *rgb_upload(7, b)]
        quads = [*quad(RECT, 6, pixels(4, 2)), *scissor((30, 0, 170, 100)), *quad(GL_TEXTURE_2D, 7, UNIT)]
    else:
        load = [*new_texture(GL_TEXTURE_2D, 6), *rgb_storage(6, a), *rgb_upload(6, a), *new_texture(RECT, 7), *surface_bind(7, b)]
        quads = [*quad(GL_TEXTURE_2D, 6, UNIT), *scissor((30, 0, 170, 100)), *quad(RECT, 7, pixels(4, 2))]
    return [BEGIN, ENTRY, *load, *setup(), *quads, *END, FINISH]


MIXED_LOG = "[색] 와이프의 한쪽이 변환되지 않는 영상이라 양쪽 모두 변환 없이 그립니다"
BOTH_LOG = "[색] 와이프 양쪽 모두 변환함"


@pytest.mark.parametrize("native_first", [True, False])
def test_mixed_wipe_draws_both_sides_unconverted(color_item, capsys, native_first):
    """한 면만 변환할 수 있는 와이프(네이티브 + RGB — 양쪽 방향)는 그 그림의 두 면 모두 변환 없이: GL 호출이 꺼진 길과 글자 그대로 같음
    (와이프 선에 파일에 없는 색 차이를 만들지 않음 — 사용자 결정 12-03). 실패가 아님: 색 실패·오류 창·색 걸쇠 없음."""
    native, flat = native_c(Slot("K709")), rgb(2, 4)
    a, b = (native, flat) if native_first else (flat, native)
    color_item.item.set_sides(a, b, "x", 0.25)
    assert color_item.paint() == mixed_wipe_off_calls(a, b, native_first)
    assert color_item.at == [] and color_item.built == [] and color_item.bound == []
    assert color_item.item.color_failure_count == 0 and not color_item.item.color_failed and color_item.shown == []
    assert capsys.readouterr().out.count(MIXED_LOG) == 1


@pytest.mark.parametrize("leave", ["wipe_off", "b_native"])
def test_mixed_wipe_notifies_once_on_enter_and_once_on_leave(color_item, capsys, leave):
    """들어갈 때 기록·콜백(True) 한 번(두 번 그려도 한 번), 와이프를 끄거나 B가 네이티브로 바뀌면 다음 그림부터 변환 + 기록·콜백(False) 한 번."""
    seen = []
    color_item.item.set_wipe_mixed_callback(seen.append)
    a = native_c(Slot("K709"))
    color_item.item.set_sides(a, rgb(2, 4), "x", 0.25)
    color_item.paint()
    color_item.paint()
    qapp_process_events()
    assert seen == [True]
    if leave == "wipe_off":
        color_item.item.set_sides(a, None, None, 0.0)
    else:
        color_item.item.set_sides(a, native_c(Slot("K709"), 0x6000), "x", 0.25)
    calls = color_item.paint()
    color_item.paint()
    qapp_process_events()
    assert seen == [True, False] and ("glUseProgram", (40,)) in calls and drawn_luts(calls)
    out = capsys.readouterr().out
    assert out.count(MIXED_LOG) == 1 and out.count(BOTH_LOG) == 1
    assert color_item.item.color_failure_count == 0 and color_item.shown == []


def test_black_wipe_and_no_wipe_are_not_mixed(color_item, capsys):
    """B가 없어 검게 그리는 와이프(면 하나만 그림)·와이프가 꺼진 그림은 지금처럼 — 네이티브 A를 변환, 알림 없음."""
    seen = []
    color_item.item.set_wipe_mixed_callback(seen.append)
    color_item.item.set_sides(native_c(Slot("K709")), None, "x", 0.25)
    assert drawn_luts(color_item.paint()) == [7]
    color_item.item.set_sides(native_c(Slot("K709")), rgb(2, 4), None, 0.0)  # 와이프 꺼짐 — B는 쥐지도 그리지도 않음
    assert drawn_luts(color_item.paint()) == [7]
    qapp_process_events()
    assert seen == [] and MIXED_LOG not in capsys.readouterr().out


def test_mixed_wipe_with_color_off_says_nothing(color_item, monkeypatch, capsys):
    monkeypatch.setenv("YESONCHECK_MAC_COLOR", "off")
    seen = []
    color_item.item.set_wipe_mixed_callback(seen.append)
    color_item.item.set_sides(native_c(Slot("K709")), rgb(2, 4), "x", 0.25)
    color_item.paint()
    qapp_process_events()
    assert seen == [] and "[색]" not in capsys.readouterr().out


def test_wipe_mixed_callback_must_be_callable_and_its_error_does_not_escape(color_item, capfd):
    with pytest.raises(TypeError):
        color_item.item.set_wipe_mixed_callback(42)

    def bad(mixed):
        raise RuntimeError("콜백 실패")
    color_item.item.set_wipe_mixed_callback(bad)
    color_item.item.set_sides(native_c(Slot("K709")), rgb(2, 4), "x", 0.25)
    color_item.paint()
    qapp_process_events()
    assert "와이프 섞임 콜백이 실패했습니다" in capfd.readouterr().err and color_item.item.failure_count == 0


def test_side_color_is_the_handles_slot(qapp):
    slot = Slot("K709")
    assert gl_video_item._side("A", native_c(slot)).color is slot
    assert gl_video_item._side("A", rgb(2, 4)).color is None


# ---------------------------------------------------------------- 끈 길 = 예전 GL 호출 그대로 (스펙 G4)


@pytest.mark.parametrize("off", ["env", "pref", "failed"])
def test_off_draws_exactly_the_old_calls(color_item, monkeypatch, off):
    frame = native_c(Slot("K709"))
    if off == "env":
        monkeypatch.setenv("YESONCHECK_MAC_COLOR", "off")
    elif off == "pref":
        mac_color.set_preferred(False, mac_color.SOURCE_PREFS)
    else:
        mac_color.fail_session("x")
    color_item.item.set_surface(frame)
    assert color_item.paint() == [BEGIN, ENTRY, *new_texture(RECT, 6), *surface_bind(6, frame), *setup(),
                                  *quad(RECT, 6, pixels(4, 2)), *END, FINISH]
    assert color_item.at == [] and color_item.built == [] and color_item.bound == []


def test_off_wipe_draws_exactly_the_old_calls(color_item, monkeypatch):
    """기존 test_set_sides_mixed_native_and_rgb_draws_both와 같은 목록 — 와이프에서도 색 코드가 한 줄도 끼지 않음."""
    monkeypatch.setenv("YESONCHECK_MAC_COLOR", "off")
    a, b = native_c(Slot("K709")), rgb(2, 4)
    color_item.item.set_sides(a, b, "x", 0.25)
    assert color_item.paint() == [
        BEGIN, ENTRY,
        *new_texture(RECT, 6), *surface_bind(6, a),
        *new_texture(GL_TEXTURE_2D, 7), *rgb_storage(7, b), *rgb_upload(7, b),
        *setup(), *quad(RECT, 6, pixels(4, 2)),
        *scissor((30, 0, 170, 100)), *quad(GL_TEXTURE_2D, 7, UNIT),
        *END, FINISH,
    ]


@pytest.mark.parametrize("off", ["env", "pref", "failed"])
def test_off_calls_no_color_function_at_all(color_item, monkeypatch, off):
    """끈 길은 셰이더·LUT·ColorSync·모니터 조회·색 기준을 하나도 부르지 않음 — 부르면 실패하는 대역으로 바꿔 증명(mapToGlobal 포함)."""
    called = []

    def trap(name):
        def f(*args, **kwargs):
            called.append(name)
            raise AssertionError(f"끈 길에서 {name}을 부름")
        return f

    for module, names in ((gl_color, ("build_program", "upload_lut", "begin", "end", "restore")),
                          (gl_bindings, ("bind_shader",)),
                          (mac_colorsync, ("display_at", "main_display", "display_space", "build_lut"))):
        for name in names:
            monkeypatch.setattr(module, name, trap(f"{module.__name__}.{name}"))
    monkeypatch.setattr(mac_color.LUTS, "get", trap("LUTS.get"))
    monkeypatch.setattr(GlobalDevice, "mapToGlobal", trap("mapToGlobal"))
    monkeypatch.setattr(Slot, "basis", trap("Slot.basis"))
    if off == "env":
        monkeypatch.setenv("YESONCHECK_MAC_COLOR", "off")
    elif off == "pref":
        mac_color.set_preferred(False, mac_color.SOURCE_PREFS)
    else:
        mac_color.fail_session("x")
    color_item.item.set_sides(native_c(Slot("K709")), native_c(Slot("K709"), 0x6000), "xy", (0.25, 0.5))
    calls = color_item.paint()
    assert called == [] and calls[-1] == FINISH and color_item.item.failure_count == 0
    assert color_item.item.color_failure_count == 0


def test_set_frame_path_is_never_converted(color_item):
    """set_frame(RGB 길 — _draw_native)은 PR 1에서 변환 없음: 켜져 있어도 모니터 조회도 하지 않음."""
    color_item.item.set_frame(rgb(2, 4))
    calls = color_item.paint()
    assert color_item.at == [] and color_item.bound == [] and "glUseProgram" not in [n for n, _ in calls]


def test_off_after_on_draws_exactly_the_old_calls(color_item):
    frame = native_c(Slot("K709"))
    color_item.item.set_surface(frame)
    color_item.paint()
    mac_color.set_preferred(False, mac_color.SOURCE_PREFS)
    # 같은 손잡이 — _load_side의 바인드만(다시 묶지 않음, 기존 test_rebind_only_when_handle_changes와 같은 모양)
    assert color_item.paint() == [BEGIN, ENTRY, ("glBindTexture", (RECT, 6)), *setup(), *quad(RECT, 6, pixels(4, 2)), *END, FINISH]


# ---------------------------------------------------------------- 모니터


def test_moving_to_another_display_binds_that_displays_lut(color_item):
    color_item.item.set_surface(native_c(Slot("K709")))
    color_item.paint()
    GlobalDevice.origin, color_item.displays[(3050, 125)] = QPoint(3000, 100), 88
    try:
        calls = color_item.paint()
    finally:
        GlobalDevice.origin = QPoint(1000, 100)
    assert color_item.built[-1] == (("공간", "K709"), ("모니터", 88))
    assert drawn_luts(calls) == [8]


def test_center_outside_every_display_keeps_previous_display(color_item, capsys):
    color_item.item.set_surface(native_c(Slot("K709")))
    color_item.paint()
    color_item.displays[(1050, 125)] = None
    GlobalDevice.origin = QPoint(1001, 100)
    try:
        color_item.displays[(1051, 125)] = None
        color_item.paint()
        color_item.paint()
    finally:
        GlobalDevice.origin = QPoint(1000, 100)
    assert len(color_item.built) == 1 and color_item.item.color_failure_count == 0
    assert capsys.readouterr().out.count("모니터를 고를 점(창이 속한 화면의 가운데, 없으면 뷰포트 가운데)이 어느 모니터 위도 아니어서 모니터 77의 색으로 그림") == 1


def test_center_outside_every_display_at_first_uses_main_display(color_item, capsys):
    color_item.displays[(1050, 125)] = None
    color_item.item.set_surface(native_c(Slot("K709")))
    color_item.paint()
    assert color_item.built == [(("공간", "K709"), ("모니터", 1))]
    assert capsys.readouterr().out.count("모니터를 고를 점(창이 속한 화면의 가운데, 없으면 뷰포트 가운데)이 어느 모니터 위도 아니어서 모니터 1의 색으로 그림") == 1


def test_lut_textures_beyond_the_cache_size_are_deleted(color_item, monkeypatch):
    """이 컨텍스트의 LUT 텍스처는 LUT_CACHE_SIZE까지 — 넘으면 가장 오래 안 쓴 이름을 glDeleteTextures(native painting 안)."""
    monkeypatch.setattr(mac_color, "LUT_CACHE_SIZE", 1)
    color_item.item.set_surface(native_c(Slot("K709")))
    color_item.paint()
    GlobalDevice.origin, color_item.displays[(3050, 125)] = QPoint(3000, 100), 88
    try:
        calls = color_item.paint()
    finally:
        GlobalDevice.origin = QPoint(1000, 100)
    deletes = [args for n, args in color_item.gl.calls if n == "glDeleteTextures"]
    assert len(deletes) == 1 and deletes[0][0] == 1 and deletes[0][1][0] == 7
    names = [n for n, _ in calls]
    assert BEGIN[0] in names and names.index("glDeleteTextures") < names.index(FINISH[0])


# ---------------------------------------------------------------- 컨텍스트


def test_context_loss_rebuilds_program_and_luts(color_item):
    color_item.item.set_surface(native_c(Slot("K709")))
    color_item.paint()
    color_item.contexts.current.aboutToBeDestroyed.emit()  # 컨텍스트가 죽음 (gl_contexts 대역 — 진짜 QOpenGLContext의 신호)
    color_item.contexts.current = QOpenGLContext()  # 다음 paint는 새 컨텍스트에서
    names = [n for n, _ in color_item.paint()]
    assert names.count("glCreateShader") == 1 and names.count("glTexImage3D") == 1
    assert len(color_item.built) == 1  # LUT 배열은 프로세스 캐시에서 — 다시 만들지 않음
    assert len(color_item.bound) == 2 and color_item.bound[1] is color_item.contexts.current  # 새 컨텍스트에서 셰이더 함수를 다시 묶음


def test_context_switch_rebuilds_program_and_luts(color_item):
    color_item.item.set_surface(native_c(Slot("K709")))
    color_item.paint()
    color_item.contexts.current = QOpenGLContext()  # 죽지 않은 다른 컨텍스트로 (_prepare가 넘어감)
    names = [n for n, _ in color_item.paint()]
    assert names.count("glCreateShader") == 1 and names.count("glTexImage3D") == 1 and len(color_item.bound) == 2


# ---------------------------------------------------------------- 실패 — 영상은 그리고 한 번 크게 (영상 걸쇠와 별개)


@pytest.mark.parametrize("where", ["shader", "lut", "basis", "display", "begin", "center"])
def test_lut_failure_draws_unconverted_and_reports_once(color_item, monkeypatch, capsys, where):
    def raise_(exc):
        raise exc

    def fail_begin():
        record = color_item.gl.check_error

        def check_error(where_):
            record(where_)
            if where_ == "색 변환 켜기":
                raise gl_bindings.GLBindingError("가짜 GL 오류 @ 색 변환 켜기")
        color_item.gl.check_error = check_error

    errors = {
        "shader": lambda: setattr(color_item.gl, "compile_ok", 0),
        "lut": lambda: monkeypatch.setattr(mac_colorsync, "build_lut", lambda s, d: raise_(RuntimeError("ColorSync"))),
        "basis": lambda: monkeypatch.setattr(Slot, "basis", lambda self: raise_(mac_color.ColorConversionError("확장"))),
        "display": lambda: monkeypatch.setattr(mac_colorsync, "display_at",
                                               lambda x, y: raise_(mac_color.ColorConversionError("모니터"))),
        "begin": fail_begin,
        "center": lambda: monkeypatch.setattr(GlobalDevice, "mapToGlobal", lambda self, p: raise_(RuntimeError("mapToGlobal"))),
    }
    errors[where]()
    reasons = []
    color_item.item.set_color_failure_callback(reasons.append)
    frame = native_c(Slot("K709"))
    color_item.item.set_surface(frame)
    calls = color_item.paint()
    second = color_item.paint()
    qapp_process_events()
    assert ("glEnd", ()) in calls and calls[-1] == FINISH  # 영상은 그려짐
    assert program_when_quad_drawn(calls) == 0  # 변환 없이(프로그램 0으로) 그린 사각형
    assert "glUseProgram" not in [n for n, _ in second]  # 걸쇠 — 다음 paint는 색 코드를 타지 않음
    assert color_item.item.color_failure_count == 1 and color_item.item.color_failed
    assert not color_item.item.latched and color_item.item.failure_count == 0
    assert len(color_item.shown) == 1 and color_item.shown[0].startswith(mac_color.FAILURE_LINE) and len(reasons) == 1
    assert reasons[0] in color_item.shown[0]
    err = capsys.readouterr().err
    assert err.count("[색] 색 변환 실패 — 이 창은 변환 없이 그립니다") == 1 and "Traceback" in err


def test_begin_failure_turns_program_off_before_the_unconverted_quad(color_item):
    record = color_item.gl.check_error

    def check_error(where):
        record(where)
        if where == "색 변환 켜기":
            raise gl_bindings.GLBindingError("가짜")
    color_item.gl.check_error = check_error
    color_item.item.set_surface(native_c(Slot("K709")))
    calls = color_item.paint()
    i = calls.index(("check_error", ("색 변환 켜기",)))
    assert calls[i + 1:i + 1 + len(gl_color.RESTORE_CALLS)] == gl_color.RESTORE_CALLS
    assert calls[i + 1 + len(gl_color.RESTORE_CALLS):][:len(quad(RECT, 6, pixels(4, 2)))] == quad(RECT, 6, pixels(4, 2))


def test_wipe_failure_on_b_converts_neither_side(color_item, monkeypatch):
    """B의 기준을 못 정하면 그 그림은 통째로 변환 없이 — A만 QuickTime 색이고 B는 아닌 반쪽 그림을 보이지 않음."""
    class BadSlot(Slot):
        def basis(self):
            raise mac_color.ColorConversionError("B 확장")
    color_item.item.set_sides(native_c(Slot("K709")), native_c(BadSlot("x"), 0x6000), "x", 0.5)
    calls = color_item.paint()
    assert drawn_luts(calls) == [] and ("check_error", ("색 변환 켜기",)) not in calls  # 어느 면에도 변환을 켜지 않음
    assert color_item.item.color_failure_count == 1 and not color_item.item.latched


def test_native_side_without_color_slot_is_a_color_failure(color_item):
    color_item.item.set_surface(native_c(None))
    calls = color_item.paint()
    assert calls[-1] == FINISH and ("glEnd", ()) in calls
    assert color_item.item.color_failure_count == 1 and not color_item.item.latched


def test_restore_failure_is_a_color_failure_and_old_restore_still_runs(color_item, monkeypatch):
    def broken(gl):
        raise RuntimeError("복원 실패")
    monkeypatch.setattr(gl_color, "restore", broken)
    color_item.item.set_surface(native_c(Slot("K709")))
    calls = color_item.paint()
    assert calls[-(len(END) + 1):] == [*END, FINISH]
    assert color_item.item.color_failure_count == 1 and not color_item.item.latched


def test_bad_toggle_value_is_a_color_failure_not_a_blank_video(color_item, monkeypatch):
    """app.launch가 시작 때 막지만 — paint 안에서 토글이 나빠도 영상은 그리고 색 실패로 한 번 알림."""
    monkeypatch.setenv("YESONCHECK_MAC_COLOR", "maybe")
    color_item.item.set_surface(native_c(Slot("K709")))
    calls = color_item.paint()
    assert ("glEnd", ()) in calls and color_item.item.color_failure_count == 1 and not color_item.item.latched


def test_reset_color_failure_tries_again(color_item, monkeypatch):
    repaints = []
    monkeypatch.setattr(color_item.item, "update", lambda *a: repaints.append(a))
    color_item.gl.compile_ok = 0
    color_item.item.set_surface(native_c(Slot("K709")))
    color_item.paint()
    color_item.gl.compile_ok = 1
    repaints.clear()
    color_item.item.reset_color_failure()
    assert not color_item.item.color_failed and repaints == [()]
    assert ("glUseProgram", (40,)) in color_item.paint()
    assert color_item.item.color_failure_count == 1


def test_color_failure_callback_must_be_callable(qapp):
    item = VideoFrameItem(stream=True)
    with pytest.raises(TypeError):
        item.set_color_failure_callback(42)
    item.set_color_failure_callback(None)


def test_color_failure_callback_error_does_not_escape(color_item, capfd):
    def bad(reason):
        raise RuntimeError("콜백 실패")
    color_item.gl.compile_ok = 0
    color_item.item.set_color_failure_callback(bad)
    color_item.item.set_surface(native_c(Slot("K709")))
    color_item.paint()
    qapp_process_events()
    assert color_item.item.color_failure_count == 1 and "색 변환 실패 콜백이 실패했습니다" in capfd.readouterr().err  # _last_resort — 원래 stderr


def test_waits_for_prebuild_instead_of_drawing_unconverted(color_item):
    gate = threading.Event()
    mac_color.LUTS.start_prebuild(
        lambda c: (gate.wait(5), c.put(mac_color.LutKey("K709", 77), np.ones((65, 65, 65, 3), np.uint16))))
    threading.Timer(0.05, gate.set).start()
    color_item.item.set_surface(native_c(Slot("K709")))
    calls = color_item.paint()
    assert color_item.built == [] and ("glUseProgram", (40,)) in calls


class QuadErrorGL(ShaderGL):
    """ShaderGL + GL 오류 상태: 프로그램 40이 켜진 채 glBegin하면 GL_INVALID_OPERATION을 남기고(그 사각형은 그려지지 않는 드라이버를 흉내),
    다음 check_error가 그 오류를 올리고 비움(glGetError처럼)."""
    def __init__(self):
        super().__init__()
        self.program, self.error = 0, None

    def __getattr__(self, name):
        call = super().__getattr__(name)

        def tracked(*args):
            result = call(*args)
            if name == "glUseProgram":
                self.program = args[0]
            if name == "glBegin" and self.program == 40:
                self.error = "GL_INVALID_OPERATION"
            return result
        return tracked

    def check_error(self, where):
        super().check_error(where)
        if self.error:
            error, self.error = self.error, None
            raise gl_bindings.GLBindingError(f"{error} @ {where}")


def test_gl_error_from_the_converted_quad_is_a_color_failure_not_a_blank_video(color_item, monkeypatch):
    """셰이더로 그린 사각형이 남긴 GL 오류(begin의 확인 뒤에 생김)는 색 실패 — 영상 걸쇠·디코더 폴백 콜백으로 가지 않음."""
    color_item.gl.__class__ = QuadErrorGL
    color_item.gl.program, color_item.gl.error = 0, None
    natives = []
    color_item.item.set_failure_callback(natives.append)
    color_item.item.set_surface(native_c(Slot("K709")))
    calls = color_item.paint()
    qapp_process_events()
    assert calls[-1] == FINISH and ("check_error", ("draw sides",)) in calls
    assert color_item.item.color_failure_count == 1 and color_item.item.color_failed
    assert not color_item.item.latched and color_item.item.failure_count == 0 and natives == []
    assert len(color_item.shown) == 1 and color_item.shown[0].startswith(mac_color.FAILURE_LINE)


def test_gl_error_after_the_converted_quad_repaints_unconverted(color_item, monkeypatch):
    """그 그림은 아무것도 못 그렸을 수 있음 — 멈춘 화면이어도 다음 프레임을 기다리지 않고 Qt 루프에서 다시 그리기를 예약하고, 그 그림은
    프로그램 0으로(색 코드 없이) 사각형을 그림."""
    color_item.gl.__class__ = QuadErrorGL
    color_item.gl.program, color_item.gl.error = 0, None
    color_item.item.set_surface(native_c(Slot("K709")))
    repaints = []
    monkeypatch.setattr(color_item.item, "update", lambda *a: repaints.append(color_item.paint()))
    color_item.paint()
    assert repaints == []  # paint 안에서 바로 다시 그리지 않음
    qapp_process_events()
    assert len(repaints) == 1
    again = repaints[0]
    assert again == [BEGIN, ENTRY, ("glBindTexture", (RECT, 6)), *setup(), *quad(RECT, 6, pixels(4, 2)), *END, FINISH]
    assert color_item.item.color_failure_count == 1 and not color_item.item.latched


# ---------------------------------------------------------------- 모니터가 바뀌었는지 (그리기 밖 — 창을 옮길 때, F2)


def test_painted_display_is_the_monitor_of_the_last_converted_paint_without_gl(color_item):
    """painted_display — 마지막으로 변환해 그린 모니터(아직 없으면 None). 읽기만 — 모니터 조회·GL 없음 (표면 새로 만들기 판정은 이것에 기대지 않음)."""
    item = color_item.item
    assert item.painted_display is None and color_item.at == []
    item.set_surface(native_c(Slot("K709")))
    color_item.paint()
    color_item.gl.calls.clear()
    at = list(color_item.at)
    assert item.painted_display == 77 and color_item.at == at and color_item.gl.calls == []


class TwoFlagsGL(QuadErrorGL):
    """QuadErrorGL과 같지만 셰이더로 그린 사각형이 오류 깃발을 burst만큼(기본 **둘**) 남김(glGetError는 한 번에 하나씩 비움 — 드라이버가 여러 오류를 쌓는 경우)."""
    burst = ("GL_INVALID_OPERATION", "GL_INVALID_VALUE")
    def __getattr__(self, name):
        call = ShaderGL.__getattr__(self, name)

        def tracked(*args):
            result = call(*args)
            if name == "glUseProgram":
                self.program = args[0]
            if name == "glBegin" and self.program == 40:
                self.flags = list(self.burst)
            return result
        return tracked

    def check_error(self, where):
        ShaderGL.check_error(self, where)
        if getattr(self, "flags", None):
            raise gl_bindings.GLBindingError(f"{self.flags.pop(0)} @ {where}")


def test_every_gl_error_flag_after_the_converted_quad_is_one_color_failure(color_item):
    """'색 변환 뒤'에서 남은 깃발을 모두 읽어 색 실패 하나로 — 둘째 깃발이 check_error("draw sides")로 가면 영상 걸쇠 + 디코더 폴백(가장 나쁜 결과)."""
    color_item.gl.__class__ = TwoFlagsGL
    color_item.gl.program, color_item.gl.flags = 0, []
    natives, reasons = [], []
    color_item.item.set_failure_callback(natives.append)
    color_item.item.set_color_failure_callback(reasons.append)
    color_item.item.set_surface(native_c(Slot("K709")))
    calls = color_item.paint()
    qapp_process_events()
    assert calls[-1] == FINISH and calls.count(("check_error", ("색 변환 뒤",))) == 3  # 둘을 읽고 비었음을 확인
    assert color_item.item.color_failure_count == 1 and not color_item.item.latched and color_item.item.failure_count == 0
    assert natives == [] and len(reasons) == 1
    assert "GL_INVALID_OPERATION" in reasons[0] and "GL_INVALID_VALUE" in reasons[0]


def test_gl_error_drain_is_bounded(color_item, monkeypatch):
    """깃발이 끝없이 남아도(드라이버가 같은 오류를 계속 냄) 한도(COLOR_ERROR_DRAIN_LIMIT)까지만 읽고 색 실패로."""
    color_item.gl.__class__ = TwoFlagsGL
    color_item.gl.program, color_item.gl.flags, color_item.gl.burst = 0, [], ("E",) * 100
    color_item.item.set_surface(native_c(Slot("K709")))
    calls = color_item.paint()
    qapp_process_events()  # 예약된 창을 이 시험 안에서 비움
    assert calls.count(("check_error", ("색 변환 뒤",))) == gl_video_item.COLOR_ERROR_DRAIN_LIMIT
    assert color_item.item.color_failure_count == 1 and color_item.shown[0].startswith(mac_color.FAILURE_LINE)


# ---------------------------------------------------------------- LUT의 목적지 = 창이 속한 화면 (F10)


class FakeScreen:
    """QScreen 대역 — geometry()는 전역 논리 좌표의 화면 사각형."""
    def __init__(self, rect):
        self._rect = rect

    def geometry(self):
        return self._rect


class FakeHandle:
    def __init__(self, screen):
        self._screen = screen

    def screen(self):
        return self._screen


class FakeWindow:
    def __init__(self, handle):
        self._handle = handle

    def windowHandle(self):  # noqa: N802 (Qt 이름)
        return self._handle


class WindowedDevice(GlobalDevice):
    """GlobalDevice(뷰포트 가운데 (1050, 125)) + window() — 창 핸들이 속한 화면을 줌."""
    window_obj = None

    def window(self):
        return self.window_obj


def test_lut_destination_is_the_screen_the_window_belongs_to(color_item):
    """표면의 색공간 표지는 창이 속한 화면을 따름 — 뷰포트 가운데 점이 다른 모니터 좌표에 있어도 창의 화면(그 가운데 점)의 모니터로 LUT."""
    from PyQt5.QtCore import QRect
    device = WindowedDevice(100, 50, 2.0)
    device.window_obj = FakeWindow(FakeHandle(FakeScreen(QRect(2560, 0, 1920, 1080))))
    color_item.painter.dev = device
    color_item.displays[(3519, 539)] = 88  # QRect(2560, 0, 1920, 1080).center() — Qt의 center는 (x + w/2 − 1 반올림) 규칙
    color_item.item.set_surface(native_c(Slot("K709")))
    color_item.paint()
    assert color_item.at == [(3519, 539)] and color_item.built == [(("공간", "K709"), ("모니터", 88))]


@pytest.mark.parametrize("missing", ["handle", "screen", "window"])
def test_without_window_handle_or_screen_falls_back_to_the_viewport_center(color_item, missing):
    device = WindowedDevice(100, 50, 2.0)
    device.window_obj = {"handle": FakeWindow(None), "screen": FakeWindow(FakeHandle(None)), "window": None}[missing]
    color_item.painter.dev = device
    color_item.item.set_surface(native_c(Slot("K709")))
    color_item.paint()
    assert color_item.at == [(1050, 125)]


def test_window_screen_center_reads_the_real_qt_window(qapp):
    """진짜 위젯: 보이지 않은 최상위 창은 핸들이 없어 None(→ 뷰포트 가운데), 보인 창은 그 화면 가운데."""
    from PyQt5.QtWidgets import QWidget
    top = QWidget()
    child = QWidget(top)
    assert gl_video_item.window_screen_center(child) is None
    top.show()
    try:
        center = top.windowHandle().screen().geometry().center()
        assert gl_video_item.window_screen_center(child) == (center.x(), center.y())
    finally:
        top.close()


# ---------------------------------------------------------------- HDR 모드 모니터 (끝 수정 5 — F15·F16)

K = mac_color.DEFAULT_BASIS_KEY
H = mac_color.HDR_BASIS_KEY
FILE_SPACE = ("공간", K)
HDR_SPACE = ("공간", "ITUR_709")


def on_display(color_item, origin, display):
    """뷰포트 가운데가 그 모니터에 놓이게 GlobalDevice.origin을 옮김 (부른 쪽이 finally로 되돌림)."""
    GlobalDevice.origin = origin
    color_item.displays[(origin.x() + 50, origin.y() + 25)] = display


def test_hdr_display_draws_the_default_basis_through_itur_709(color_item, capsys):
    """깨지는 변경: HDR 모드 모니터에서도 CoreMedia709 LUT(QuickTime과 최대 21 차이) · 열쇠만 바꾸고 파일 공간으로 만듦(F16 변이 ④)."""
    color_item.hdr[77] = True
    color_item.item.set_surface(native_c(Slot(K)))
    calls = color_item.paint()
    assert color_item.built == [(HDR_SPACE, ("모니터", 77))] and drawn_luts(calls) == [7]
    assert color_item.item.painted_basis == H and color_item.item.painted_display == 77
    assert f"[색] LUT 만듦: ITUR_709 → 모니터 77 " in capsys.readouterr().out
    assert color_item.item.color_failure_count == 0


def test_sdr_display_keeps_coremedia709(color_item, capsys):
    color_item.item.set_surface(native_c(Slot(K)))
    color_item.paint()
    assert color_item.built == [(FILE_SPACE, ("모니터", 77))] and color_item.hdr_bases == []
    assert color_item.item.painted_basis == K
    assert f"[색] LUT 만듦: {K} → 모니터 77 " in capsys.readouterr().out  # Slot의 라벨 = 열쇠 (파일 기준의 라벨 그대로)


def test_icc_basis_on_hdr_display_keeps_its_key_and_file_space(color_item):
    """ICC·다른 태그의 기준은 HDR에서도 그대로 (재지 못함)."""
    color_item.hdr[77] = True
    color_item.item.set_surface(native_c(Slot("ICC:abc")))
    color_item.paint()
    assert color_item.built == [(("공간", "ICC:abc"), ("모니터", 77))] and color_item.hdr_bases == []
    assert color_item.item.painted_basis == "ICC:abc"


def test_prebuilt_hdr_lut_is_used_without_building_or_making_the_hdr_space(color_item):
    """앱 시작 때 미리 만든 (ITUR_709, 모니터) LUT를 씀 — 그때 ColorSync·색공간 만들기 0번."""
    color_item.hdr[77] = True
    mac_color.LUTS.put(mac_color.LutKey(H, 77), np.zeros((65, 65, 65, 3), np.uint16))
    color_item.item.set_surface(native_c(Slot(K)))
    calls = color_item.paint()
    assert color_item.built == [] and color_item.hdr_bases == [] and drawn_luts(calls) == [7]


@pytest.mark.parametrize("first_hdr", [False, True])
def test_moving_between_sdr_and_hdr_displays_switches_the_key(color_item, first_hdr):
    color_item.hdr.update({77: first_hdr, 88: not first_hdr})
    color_item.item.set_surface(native_c(Slot(K)))
    color_item.paint()
    try:
        on_display(color_item, QPoint(3000, 100), 88)
        color_item.paint()
        assert color_item.item.painted_basis == (K if first_hdr else H)
        GlobalDevice.origin = QPoint(1000, 100)
        back = color_item.paint()
    finally:
        GlobalDevice.origin = QPoint(1000, 100)
    first = (HDR_SPACE if first_hdr else FILE_SPACE, ("모니터", 77))
    second = (FILE_SPACE if first_hdr else HDR_SPACE, ("모니터", 88))
    assert color_item.built == [first, second]  # 되돌아와서는 이 컨텍스트의 옛 텍스처 — 다시 만들지 않음
    assert drawn_luts(back) == [7] and color_item.item.painted_basis == (H if first_hdr else K)


def test_hdr_is_rechecked_only_after_the_interval_and_a_change_is_logged_once(color_item, capsys):
    """깨지는 변경: 그림마다 NSScreen 조회(F16 변이 ③) · 바뀐 HDR 모드를 따라가지 않음 · 바뀔 때 기록이 없음/되풀이됨."""
    color_item.item.set_surface(native_c(Slot(K)))
    color_item.paint()
    color_item.clock[0] += 0.5
    color_item.paint()
    color_item.clock[0] += 0.49
    color_item.paint()
    assert color_item.hdr_asked == [77]  # 1초 안의 그림은 조회 0번
    color_item.hdr[77] = True
    color_item.clock[0] += 0.01  # 처음 잰 때부터 1.0초
    calls = color_item.paint()
    assert color_item.hdr_asked == [77, 77] and color_item.built[-1] == (HDR_SPACE, ("모니터", 77)) and drawn_luts(calls) == [8]
    color_item.paint()
    color_item.hdr[77] = False
    color_item.clock[0] += 1.0
    calls = color_item.paint()
    assert len(color_item.built) == 2 and drawn_luts(calls) == [7]  # CoreMedia709 텍스처를 다시 씀
    out = capsys.readouterr().out
    assert out.count("[색] 모니터 77 HDR 모드 켜짐 — 기본 기준 ITUR_709") == 1
    assert out.count("[색] 모니터 77 HDR 모드 꺼짐 — 기본 기준 CoreMedia709") == 1


def test_screen_not_found_at_first_is_sdr_with_one_log_line(color_item, capsys):
    color_item.hdr[77] = None
    color_item.item.set_surface(native_c(Slot(K)))
    for _ in range(3):
        color_item.paint()
        color_item.clock[0] += 1.0
    assert color_item.hdr_asked == [77, 77, 77] and color_item.built == [(FILE_SPACE, ("모니터", 77))]
    assert color_item.item.color_failure_count == 0
    assert capsys.readouterr().out.count("[색] 모니터 77의 화면을 찾지 못해 HDR 아님으로 봄") == 1


def test_screen_not_found_later_keeps_the_previous_value(color_item, capsys):
    color_item.hdr[77] = True
    color_item.item.set_surface(native_c(Slot(K)))
    color_item.paint()
    color_item.hdr[77] = None
    color_item.clock[0] += 1.0
    calls = color_item.paint()
    assert drawn_luts(calls) == [7] and color_item.item.painted_basis == H and len(color_item.built) == 1
    out = capsys.readouterr().out
    assert "HDR 아님으로 봄" not in out and "HDR 모드 꺼짐" not in out


def test_screen_not_found_is_logged_once_per_display(color_item, capsys):
    """'찾지 못함' 기록은 앞 값이 없는 모니터마다 한 줄."""
    color_item.hdr.update({77: None, 88: None})
    color_item.item.set_surface(native_c(Slot(K)))
    color_item.paint()
    try:
        on_display(color_item, QPoint(3000, 100), 88)
        color_item.paint()
    finally:
        GlobalDevice.origin = QPoint(1000, 100)
    out = capsys.readouterr().out
    assert out.count("[색] 모니터 77의 화면을 찾지 못해 HDR 아님으로 봄") == 1
    assert out.count("[색] 모니터 88의 화면을 찾지 못해 HDR 아님으로 봄") == 1


def test_display_hdr_failure_is_a_color_failure(color_item, capsys):
    color_item.hdr[77] = RuntimeError("NSScreen")
    color_item.item.set_surface(native_c(Slot(K)))
    calls = color_item.paint()
    second = color_item.paint()
    qapp_process_events()
    assert ("glEnd", ()) in calls and calls[-1] == FINISH and program_when_quad_drawn(calls) == 0
    assert "glUseProgram" not in [n for n, _ in second]
    assert color_item.item.color_failure_count == 1 and not color_item.item.latched and color_item.item.failure_count == 0
    assert len(color_item.shown) == 1 and color_item.shown[0].startswith(mac_color.FAILURE_LINE) and "NSScreen" in color_item.shown[0]
    assert "Traceback" in capsys.readouterr().err


def test_hdr_basis_failure_is_a_color_failure(color_item, monkeypatch):
    color_item.hdr[77] = True
    monkeypatch.setattr(mac_colorsync, "hdr_basis", lambda: (_ for _ in ()).throw(mac_color.ColorConversionError("ITUR_709")))
    color_item.item.set_surface(native_c(Slot(K)))
    calls = color_item.paint()
    qapp_process_events()
    assert program_when_quad_drawn(calls) == 0 and color_item.item.color_failure_count == 1 and not color_item.item.latched
    assert len(color_item.shown) == 1


def test_wipe_sides_both_follow_the_hdr_rule_with_one_lookup(color_item):
    color_item.hdr[77] = True
    color_item.item.set_sides(native_c(Slot(K), 0x5000), native_c(Slot(K), 0x6000), "xy", (0.25, 0.5))
    calls = color_item.paint()
    assert drawn_luts(calls) == [8, 8, 8] and color_item.built == [(HDR_SPACE, ("모니터", 77))] and color_item.hdr_asked == [77]


def test_wipe_with_icc_b_on_hdr_display_converts_only_the_default_side(color_item):
    color_item.hdr[77] = True
    color_item.item.set_sides(native_c(Slot(K), 0x5000), native_c(Slot("ICC:abc"), 0x6000), "xy", (0.25, 0.5))
    color_item.paint()
    assert color_item.built == [(HDR_SPACE, ("모니터", 77)), (("공간", "ICC:abc"), ("모니터", 77))]


@pytest.mark.parametrize("off", ["env", "pref", "failed"])
def test_off_never_asks_for_hdr(color_item, monkeypatch, off):
    """깨지는 변경: 끈 길에서 display_hdr·hdr_basis를 부름(F16 변이 ⑤)."""
    def trap(*args):
        raise AssertionError("끈 길에서 HDR 조회")
    monkeypatch.setattr(mac_colorsync, "display_hdr", trap)
    monkeypatch.setattr(mac_colorsync, "hdr_basis", trap)
    if off == "env":
        monkeypatch.setenv("YESONCHECK_MAC_COLOR", "off")
    elif off == "pref":
        mac_color.set_preferred(False, mac_color.SOURCE_PREFS)
    else:
        mac_color.fail_session("x")
    color_item.item.set_surface(native_c(Slot(K)))
    calls = color_item.paint()
    assert calls[-1] == FINISH and color_item.item.color_failure_count == 0 and color_item.item.painted_basis is None


def test_painted_basis_is_none_until_a_converted_paint(color_item):
    item = color_item.item
    assert item.painted_basis is None
    mac_color.set_preferred(False, mac_color.SOURCE_PREFS)
    item.set_surface(native_c(Slot(K)))
    color_item.paint()
    assert item.painted_basis is None
    mac_color.set_preferred(True, mac_color.SOURCE_PREFS)
    color_item.paint()
    assert item.painted_basis == K


# ---------------------------------------------------------------- H.264 배율 (LUT 앞에서 곱함 — 값이 바뀔 때만 유니폼)

H264_GAIN = 0.995


@pytest.fixture
def gain_item(color_item):
    """color_item + 유니폼 gain 위치 2(GainGL — 나머지 기록은 ShaderGL 그대로). 아이템·painter·CGL이 이미 쥔 가짜 GL을 그대로 쓰려고 클래스만 바꿈."""
    color_item.gl.__class__ = GainGL
    return color_item


def gain_calls(gain=H264_GAIN):
    return [("glGetUniformLocation", (40, b"gain")), ("glUniform1f", (2, gain)), ("check_error", ("배율 걸기",))]


def uniform_sets(calls):
    return [args for n, args in calls if n == "glUniform1f"]


def test_gain_one_draws_exactly_the_old_calls(gain_item):
    """배율 1인 면(ProRes 등)은 위치도 묻지 않고 유니폼도 걸지 않음 — 셰이더의 초기값(1.0)에 기댐, GL 호출은 예전 그대로."""
    slot = Slot("K709")
    gain_item.item.set_surface(native_c(slot))
    calls = gain_item.paint()
    tail = [*colored_quad(6, 7, pixels(4, 2)), *gl_color.RESTORE_CALLS, ("check_error", ("색 변환 뒤",)), *END, FINISH]
    assert calls[-len(tail):] == tail
    assert ("glGetUniformLocation", (40, b"gain")) not in calls and uniform_sets(calls) == []
    assert slot.gain_calls == 1


def test_h264_side_sets_gain_after_begin_and_before_quad(gain_item):
    gain_item.item.set_surface(native_c(Slot("K709", H264_GAIN)))
    calls = gain_item.paint()
    begin = colored_quad(6, 7, pixels(4, 2))[:5]  # 프로그램·LUT 켜기 … check_error("색 변환 켜기")
    tail = [*begin, *gain_calls(), *quad(RECT, 6, pixels(4, 2)), ("glUseProgram", (0,)),
            *gl_color.RESTORE_CALLS, ("check_error", ("색 변환 뒤",)), *END, FINISH]
    assert calls[-len(tail):] == tail
    assert gain_item.item.color_failure_count == 0


def test_gain_is_set_only_when_it_changes(gain_item):
    item = gain_item.item
    item.set_surface(native_c(Slot("K709", H264_GAIN)))
    assert uniform_sets(gain_item.paint()) == [(2, H264_GAIN)]
    second = gain_item.paint()
    assert uniform_sets(second) == [] and ("glGetUniformLocation", (40, b"gain")) not in second
    # 와이프 A 0.995 · B 1.0 ("xy" — B 상자 둘): 사각형마다 그 면의 값, 바뀔 때만
    item.set_sides(native_c(Slot("K709", H264_GAIN), 0x5000), native_c(Slot("K709"), 0x6000), "xy", (0.25, 0.5))
    assert uniform_sets(gain_item.paint()) == [(2, 1.0)]  # A는 이미 0.995 — B 첫 상자만, 둘째 상자는 같은 값
    assert uniform_sets(gain_item.paint()) == [(2, H264_GAIN), (2, 1.0)]


@pytest.mark.parametrize("how", ["loss", "switch"])
def test_context_loss_resets_the_gain(gain_item, how):
    """새 컨텍스트의 새 프로그램은 유니폼이 초기값(1.0) — 기억한 값도 1.0으로 되돌려 다시 건다."""
    gain_item.item.set_surface(native_c(Slot("K709", H264_GAIN)))
    gain_item.paint()
    if how == "loss":
        gain_item.contexts.current.aboutToBeDestroyed.emit()
    gain_item.contexts.current = QOpenGLContext()
    calls = gain_item.paint()
    assert [n for n, _ in calls].count("glCreateShader") == 1 and uniform_sets(calls) == [(2, H264_GAIN)]


def test_rebuilt_program_after_a_color_failure_resets_the_gain(gain_item, monkeypatch):
    """색 걸쇠를 풀고 프로그램을 다시 만들면(같은 컨텍스트) 그 프로그램의 유니폼도 초기값 — 다시 건다."""
    monkeypatch.setattr(gain_item.item, "update", lambda *a: None)
    gain_item.item.set_surface(native_c(Slot("K709", H264_GAIN)))
    gain_item.paint()
    gain_item.item._color_program = None  # 다시 만들 자리 (컨텍스트는 그대로)
    calls = gain_item.paint()
    assert [n for n, _ in calls].count("glCreateShader") == 1 and uniform_sets(calls) == [(2, H264_GAIN)]


@pytest.mark.parametrize("next_gain", [1.0, H264_GAIN], ids=["prores", "h264"])
def test_after_a_failed_gain_set_the_next_paint_sets_it_again(gain_item, monkeypatch, next_gain):
    """유니폼은 걸렸는데 check_error("배율 걸기")가 올림(색 실패) → 걸쇠를 푼 뒤(같은 프로그램) 다음 그림은 값이 무엇이든 다시 건다 — 기억(_gain_set)이
    옛 값으로 남으면 ProRes 면(1.0)이 0.995배로 그려짐(조용한 틀린 색).

    깨지는 변경: set_gain을 부르기 전에 기억을 '모름'으로 두지 않으면 prores 줄이 [](다시 걸지 않음)."""
    monkeypatch.setattr(gain_item.item, "update", lambda *a: None)
    gl = gain_item.gl
    real = gl.check_error
    fail = ["배율 걸기"]

    def check_error(where):
        real(where)
        if where in fail:
            fail.remove(where)
            raise gl_bindings.GLBindingError(f"가짜 GL 오류 @ {where}")

    gl.check_error = check_error
    item = gain_item.item
    item.set_surface(native_c(Slot("K709", H264_GAIN)))
    first = gain_item.paint()
    qapp_process_events()
    assert uniform_sets(first) == [(2, H264_GAIN)] and item.color_failure_count == 1
    program = item._color_program
    item.reset_color_failure()
    item.set_surface(native_c(Slot("K709", next_gain), 0x7000))
    calls = gain_item.paint()
    assert item._color_program == program and uniform_sets(calls) == [(2, next_gain)]
    assert uniform_sets(gain_item.paint()) == []  # 성공한 뒤로는 바뀔 때만


@pytest.mark.parametrize("where", ["location", "gain"])
def test_gain_failure_is_a_color_failure(gain_item, where):
    """유니폼 gain이 없음(위치 −1)·배율을 못 구함(gain() 예외) — 색 실패 한 번, 영상은 변환 없이 그려짐(영상 걸쇠 아님)."""
    class BadSlot(Slot):
        def gain(self):
            raise RuntimeError("배율을 재지 못함")
    if where == "location":
        gain_item.gl.gain_location = -1
        slot = Slot("K709", H264_GAIN)
    else:
        slot = BadSlot("K709")
    item = gain_item.item
    item.set_surface(native_c(slot))
    calls = gain_item.paint()
    qapp_process_events()
    assert ("glEnd", ()) in calls and calls[-1] == FINISH and program_when_quad_drawn(calls) == 0
    assert uniform_sets(calls) == []
    assert item.color_failure_count == 1 and item.color_failed and not item.latched and item.failure_count == 0
    assert len(gain_item.shown) == 1 and gain_item.shown[0].startswith(mac_color.FAILURE_LINE)


@pytest.mark.parametrize("off", ["env", "pref", "failed"])
def test_off_never_asks_for_gain(gain_item, monkeypatch, off):
    if off == "env":
        monkeypatch.setenv("YESONCHECK_MAC_COLOR", "off")
    elif off == "pref":
        mac_color.set_preferred(False, mac_color.SOURCE_PREFS)
    else:
        mac_color.fail_session("x")
    a, b = Slot("K709", H264_GAIN), Slot("K709", H264_GAIN)
    gain_item.item.set_sides(native_c(a, 0x5000), native_c(b, 0x6000), "xy", (0.25, 0.5))
    calls = gain_item.paint()
    assert calls[-1] == FINISH and a.gain_calls == 0 and b.gain_calls == 0 and uniform_sets(calls) == []
