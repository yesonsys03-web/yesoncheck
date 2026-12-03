"""'QuickTime과 같은 색'(Mac)의 GL 쪽: RECT 텍스처(IOSurface)를 3D LUT로 색 변환하는 GLSL 1.20 프로그램과 LUT 3D 텍스처.

그리기 코드(gl_video_item)가 부르는 작은 함수들이다 — 프로그램 만들기(build_program), LUT 올리기(upload_lut), 한 면을 그리는 동안 켜고(begin) 끄기(end),
그리기가 끝난 뒤 상태 되돌리기(restore). 전역 상태는 없다: 프로그램·텍스처 이름은 부른 쪽이 들고 있다가 컨텍스트가 죽으면 버린다.
유닛 0은 영상(RECT), 유닛 1은 LUT(3D). 셰이더 컴파일·링크 실패는 드라이버의 정보 글을 담아 ColorShaderError로 올린다 — 삼키지 않는다.

LUT 모양은 (n, n, n, 3) uint16, 축은 B·G·R(R이 가장 빠름 = 3D 텍스처의 s·t·r 차례). 격자 보정 c·(N−1)/N + 0.5/N은 값 0과 1이
격자 점의 중심에 닿게 한다.

배율(gain — 2026-12-03, H.264 치우침 보정): 비디오 범위 8비트 H.264는 VideoToolbox가 RGB로 줄 때 정확한 값보다 약 1.0046배 밝게 준다(결정적 —
mac_h264_gain이 그 Mac에서 재서 ColorSlot.gain()으로 내줌). 그 면은 LUT를 찾기 직전에 셰이더가 채널마다 배율을 곱한다 — CPU 쪽 픽셀 일 0을
지키려면(IOSurface를 그대로 묶음) 셰이더뿐이다. 흰 끝(254.5/255 이상 — 8비트 255)은 곱하지 않고 그대로 둔다(step으로 가름 — 1.0 float 같음 비교에
기대지 않음): 곱하면 k·255 ≈ 253.8이라 순백과 255로 잘린 채널이 254가 된다(스파이크 — LUT 마지막 마디만 고정하면 마지막 칸이 휨). 유니폼 초기값이 1.0이라 배율 1인 면(ProRes 등)은 set_gain을 부르지 않고
GL 호출이 예전과 같다 — 부른 쪽(gl_video_item)은 값이 바뀔 때만 set_gain을 부르고 프로그램을 만들거나 버릴 때 기억한 값을 1.0으로 되돌린다.
"""

import ctypes

import numpy as np

from yesoncheck.gl_bindings import (
    GL_CLAMP_TO_EDGE,
    GL_LINEAR,
    GL_RGB,
    GL_TEXTURE_MAG_FILTER,
    GL_TEXTURE_MIN_FILTER,
    GL_TEXTURE_WRAP_S,
    GL_TEXTURE_WRAP_T,
    GL_UNPACK_ALIGNMENT,
    GLBindingError,
)
from yesoncheck.gl_surface import GL_TEXTURE_RECTANGLE_ARB

GL_TEXTURE_3D = 0x806F
GL_TEXTURE0 = 0x84C0
GL_TEXTURE1 = 0x84C1
GL_RGB16 = 0x8054
GL_UNSIGNED_SHORT = 0x1403
GL_TEXTURE_WRAP_R = 0x8072
GL_FRAGMENT_SHADER = 0x8B30
GL_COMPILE_STATUS = 0x8B81
GL_LINK_STATUS = 0x8B82

INFO_LOG_SIZE = 2000

# 대상(텍스처 종류)별 프래그먼트 셰이더 — PR 1은 RECT 하나(PR 2가 GL_TEXTURE_2D를 같은 틀에 더함).
FRAGMENT_SOURCES = {
    GL_TEXTURE_RECTANGLE_ARB: b"""#version 120
#extension GL_ARB_texture_rectangle : enable
uniform sampler2DRect src;
uniform sampler3D lut;
uniform float gain = 1.0;
const float N = 65.0;
const float WHITE = 254.5 / 255.0;
void main() {
    vec3 c = texture2DRect(src, gl_TexCoord[0].st).rgb;
    c = mix(c * gain, c, step(WHITE, c));
    gl_FragColor = vec4(texture3D(lut, c * (N - 1.0) / N + 0.5 / N).rgb, 1.0);
}
""",
}

# 그린 뒤 상태 복원 — 이 차례 그대로 (시험이 씀)
RESTORE_CALLS = [
    ("glUseProgram", (0,)),
    ("glActiveTexture", (GL_TEXTURE1,)),
    ("glBindTexture", (GL_TEXTURE_3D, 0)),
    ("glActiveTexture", (GL_TEXTURE0,)),
]


class ColorShaderError(GLBindingError):
    """색 변환 셰이더를 만들지 못했을 때(컴파일·링크 실패, 없는 대상) — 드라이버의 정보 글이 메시지에 들어 있다."""


def _info_log(read_log, name):
    log = ctypes.create_string_buffer(INFO_LOG_SIZE)
    read_log(name, INFO_LOG_SIZE, None, log)
    return log.value.decode("utf-8", "replace")


def build_program(gl, target):
    """target(텍스처 종류)용 셰이더 프로그램을 만들어 이름을 돌려준다. 끝나면 현재 프로그램은 0, 유니폼은 src=유닛 0·lut=유닛 1."""
    if target not in FRAGMENT_SOURCES:
        raise ColorShaderError(f"색 변환 셰이더가 없는 텍스처 대상입니다: 0x{target:04X}")
    status = (ctypes.c_int * 1)()
    shader = gl.glCreateShader(GL_FRAGMENT_SHADER)
    sources = (ctypes.c_char_p * 1)(FRAGMENT_SOURCES[target])
    gl.glShaderSource(shader, 1, sources, None)
    gl.glCompileShader(shader)
    gl.glGetShaderiv(shader, GL_COMPILE_STATUS, status)
    if not status[0]:
        raise ColorShaderError(f"셰이더 컴파일 실패: {_info_log(gl.glGetShaderInfoLog, shader)}")
    program = gl.glCreateProgram()
    gl.glAttachShader(program, shader)
    gl.glLinkProgram(program)
    gl.glGetProgramiv(program, GL_LINK_STATUS, status)
    if not status[0]:
        raise ColorShaderError(f"셰이더 링크 실패: {_info_log(gl.glGetProgramInfoLog, program)}")
    loc_src = gl.glGetUniformLocation(program, b"src")
    loc_lut = gl.glGetUniformLocation(program, b"lut")
    gl.glUseProgram(program)
    gl.glUniform1i(loc_src, 0)
    gl.glUniform1i(loc_lut, 1)
    gl.glUseProgram(0)
    gl.check_error("셰이더 준비")
    return program


def upload_lut(gl, lut):
    """LUT(n, n, n, 3 uint16, C 연속)를 유닛 1의 3D 텍스처로 올리고 그 이름을 돌려준다. 끝나면(실패해도) 바인딩·정렬·활성 유닛을 되돌린다."""
    if lut.ndim != 4 or lut.dtype != np.uint16 or lut.shape[3] != 3 or not (lut.shape[0] == lut.shape[1] == lut.shape[2]):
        raise ValueError(f"LUT는 (n, n, n, 3) uint16이어야 합니다: shape={lut.shape} dtype={lut.dtype}")
    if not lut.flags["C_CONTIGUOUS"]:
        raise ValueError("LUT는 C 연속 배열이어야 합니다")
    n = lut.shape[0]
    names = (ctypes.c_uint * 1)()
    gl.glGenTextures(1, names)
    name = names[0]
    try:
        gl.glActiveTexture(GL_TEXTURE1)
        gl.glBindTexture(GL_TEXTURE_3D, name)
        for parameter, value in (
            (GL_TEXTURE_MIN_FILTER, GL_LINEAR),
            (GL_TEXTURE_MAG_FILTER, GL_LINEAR),
            (GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE),
            (GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE),
            (GL_TEXTURE_WRAP_R, GL_CLAMP_TO_EDGE),
        ):
            gl.glTexParameteri(GL_TEXTURE_3D, parameter, value)
        gl.glPixelStorei(GL_UNPACK_ALIGNMENT, 1)
        gl.glTexImage3D(GL_TEXTURE_3D, 0, GL_RGB16, n, n, n, 0, GL_RGB, GL_UNSIGNED_SHORT, lut.ctypes.data)
    finally:
        gl.glPixelStorei(GL_UNPACK_ALIGNMENT, 4)
        gl.glBindTexture(GL_TEXTURE_3D, 0)
        gl.glActiveTexture(GL_TEXTURE0)
    gl.check_error("LUT 올리기")
    return name


def begin(gl, program, lut_texture):
    """프로그램을 켜고 LUT를 유닛 1에 건다 (활성 유닛은 0으로 되돌림)."""
    gl.glUseProgram(program)
    gl.glActiveTexture(GL_TEXTURE1)
    gl.glBindTexture(GL_TEXTURE_3D, lut_texture)
    gl.glActiveTexture(GL_TEXTURE0)
    gl.check_error("색 변환 켜기")


def set_gain(gl, program, gain):
    """(begin 뒤 — program이 켜져 있음) 유니폼 gain에 배율을 건다. 프로그램에 그 유니폼이 없으면(위치 < 0) ColorShaderError — 걸지 않은 채 그리지 않음."""
    location = gl.glGetUniformLocation(program, b"gain")
    if location < 0:
        raise ColorShaderError(f"색 변환 셰이더에 유니폼 gain이 없습니다(위치 {location}) — 배율을 걸지 못했습니다")
    gl.glUniform1f(location, gain)
    gl.check_error("배율 걸기")


def end(gl):
    """프로그램을 끈다 (고정 기능으로 돌아감)."""
    gl.glUseProgram(0)


def restore(gl):
    """그리기가 끝난 뒤 GL 상태 되돌리기 — RESTORE_CALLS 차례 그대로."""
    for name, args in RESTORE_CALLS:
        getattr(gl, name)(*args)
