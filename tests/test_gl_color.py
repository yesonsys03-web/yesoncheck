import numpy as np, pytest
from tests.test_gl_video_item import RecordingGL
from yesoncheck import gl_color
from yesoncheck.gl_bindings import GL_CLAMP_TO_EDGE, GL_LINEAR, GL_RGB, GL_TEXTURE_MAG_FILTER, GL_TEXTURE_MIN_FILTER, GL_TEXTURE_WRAP_S, GL_TEXTURE_WRAP_T, GL_UNPACK_ALIGNMENT
from yesoncheck.gl_surface import GL_TEXTURE_RECTANGLE_ARB as RECT

class ShaderGL(RecordingGL):
    """셰이더 호출도 기록 — 만들기는 이름(셰이더 30·프로그램 40), 상태 배열은 ok(1/0), 유니폼 위치 src 0·lut 1."""
    def __init__(self, compile_ok=1, link_ok=1):
        super().__init__(); self.compile_ok, self.link_ok = compile_ok, link_ok
    def __getattr__(self, name):
        record = super().__getattr__(name)
        def call(*args):
            record(*args)
            if name == "glCreateShader": return 30
            if name == "glCreateProgram": return 40
            if name == "glGetUniformLocation": return {b"src": 0, b"lut": 1}[args[1]]
            if name == "glGetShaderiv": args[2][0] = self.compile_ok
            if name == "glGetProgramiv": args[2][0] = self.link_ok
        return call

def names(gl): return [n for n, _ in gl.calls]

def test_constants_follow_the_gl_headers():
    assert (gl_color.GL_TEXTURE_3D, gl_color.GL_TEXTURE0, gl_color.GL_TEXTURE1, gl_color.GL_RGB16, gl_color.GL_UNSIGNED_SHORT,
            gl_color.GL_TEXTURE_WRAP_R, gl_color.GL_FRAGMENT_SHADER, gl_color.GL_COMPILE_STATUS, gl_color.GL_LINK_STATUS) == (
            0x806F, 0x84C0, 0x84C1, 0x8054, 0x1403, 0x8072, 0x8B30, 0x8B81, 0x8B82)

def test_rect_source_follows_the_spec():
    src = gl_color.FRAGMENT_SOURCES[RECT].decode()
    assert src.startswith("#version 120") and "sampler2DRect src" in src and "sampler3D lut" in src
    assert "const float N = 65.0;" in src and "texture3D(lut, c * (N - 1.0) / N + 0.5 / N)" in src
    assert set(gl_color.FRAGMENT_SOURCES) == {RECT}

def test_build_program_sets_units_and_leaves_program_zero():
    gl = ShaderGL()
    assert gl_color.build_program(gl, RECT) == 40
    assert names(gl) == ["glCreateShader", "glShaderSource", "glCompileShader", "glGetShaderiv", "glCreateProgram",
                         "glAttachShader", "glLinkProgram", "glGetProgramiv", "glGetUniformLocation", "glGetUniformLocation",
                         "glUseProgram", "glUniform1i", "glUniform1i", "glUseProgram", "check_error"]
    assert gl.calls[-5:] == [("glUseProgram", (40,)), ("glUniform1i", (0, 0)), ("glUniform1i", (1, 1)), ("glUseProgram", (0,)),
                             ("check_error", ("셰이더 준비",))]

@pytest.mark.parametrize("compile_ok, link_ok, word", [(0, 1, "컴파일"), (1, 0, "링크")])
def test_build_program_failure_is_loud(compile_ok, link_ok, word):
    gl = ShaderGL(compile_ok, link_ok)
    with pytest.raises(gl_color.ColorShaderError, match=f"셰이더 {word} 실패"):
        gl_color.build_program(gl, RECT)
    assert ("glUseProgram", (40,)) not in gl.calls

def test_build_program_failure_carries_the_driver_log():
    class LogGL(ShaderGL):
        def __getattr__(self, name):
            call = super().__getattr__(name)
            if name != "glGetShaderInfoLog":
                return call
            def with_log(shader, size, length, buffer):
                call(shader, size, length, buffer)
                buffer.value = b"0:3: syntax error"
            return with_log
    with pytest.raises(gl_color.ColorShaderError, match="0:3: syntax error"):
        gl_color.build_program(LogGL(compile_ok=0), RECT)

def test_color_shader_error_is_a_gl_binding_error():
    from yesoncheck.gl_bindings import GLBindingError
    assert issubclass(gl_color.ColorShaderError, GLBindingError)

def test_unknown_target_is_an_error():
    gl = ShaderGL()
    with pytest.raises(gl_color.ColorShaderError):
        gl_color.build_program(gl, 0x0DE1)
    assert gl.calls == []

def test_upload_lut_order_and_restore_even_on_failure():
    lut = np.zeros((65, 65, 65, 3), np.uint16); gl = ShaderGL()
    assert gl_color.upload_lut(gl, lut) == 5
    T3 = gl_color.GL_TEXTURE_3D
    assert gl.calls[1:] == [("glActiveTexture", (gl_color.GL_TEXTURE1,)), ("glBindTexture", (T3, 5)),
        ("glTexParameteri", (T3, GL_TEXTURE_MIN_FILTER, GL_LINEAR)), ("glTexParameteri", (T3, GL_TEXTURE_MAG_FILTER, GL_LINEAR)),
        ("glTexParameteri", (T3, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)), ("glTexParameteri", (T3, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)),
        ("glTexParameteri", (T3, gl_color.GL_TEXTURE_WRAP_R, GL_CLAMP_TO_EDGE)), ("glPixelStorei", (GL_UNPACK_ALIGNMENT, 1)),
        ("glTexImage3D", (T3, 0, gl_color.GL_RGB16, 65, 65, 65, 0, GL_RGB, gl_color.GL_UNSIGNED_SHORT, lut.ctypes.data)),
        ("glPixelStorei", (GL_UNPACK_ALIGNMENT, 4)), ("glBindTexture", (T3, 0)), ("glActiveTexture", (gl_color.GL_TEXTURE0,)),
        ("check_error", ("LUT 올리기",))]
    assert gl.calls[0][0] == "glGenTextures" and gl.calls[0][1][0] == 1
    gl = ShaderGL(); gl.fail_on = "glTexImage3D"
    with pytest.raises(RuntimeError):
        gl_color.upload_lut(gl, lut)
    assert gl.calls[-3:] == [("glPixelStorei", (GL_UNPACK_ALIGNMENT, 4)), ("glBindTexture", (T3, 0)), ("glActiveTexture", (gl_color.GL_TEXTURE0,))]

@pytest.mark.parametrize("bad", [np.zeros((65, 65, 65, 3), np.uint8), np.zeros((64, 65, 65, 3), np.uint16),
                                 np.zeros((65, 65, 65, 3), np.uint16)[..., ::-1]])
def test_upload_lut_rejects_bad_arrays(bad):
    gl = ShaderGL()
    with pytest.raises(ValueError):
        gl_color.upload_lut(gl, bad)
    assert gl.calls == []

def test_begin_end_restore():
    gl = ShaderGL(); gl_color.begin(gl, 40, 9); gl_color.end(gl); gl_color.restore(gl)
    assert gl.calls == [("glUseProgram", (40,)), ("glActiveTexture", (gl_color.GL_TEXTURE1,)), ("glBindTexture", (gl_color.GL_TEXTURE_3D, 9)),
                        ("glActiveTexture", (gl_color.GL_TEXTURE0,)), ("check_error", ("색 변환 켜기",)), ("glUseProgram", (0,)),
                        *gl_color.RESTORE_CALLS]
    assert gl_color.RESTORE_CALLS == [("glUseProgram", (0,)), ("glActiveTexture", (gl_color.GL_TEXTURE1,)),
                                      ("glBindTexture", (gl_color.GL_TEXTURE_3D, 0)), ("glActiveTexture", (gl_color.GL_TEXTURE0,))]

# ---------------------------------------------------------------- H.264 배율 (LUT 앞에서 곱함 — 255는 그대로)

class GainGL(ShaderGL):
    """ShaderGL + 유니폼 위치 gain 2 (gain_location으로 바꿈 — 음수면 '없는 유니폼')."""
    gain_location = 2
    def __getattr__(self, name):
        if name != "glGetUniformLocation":
            return super().__getattr__(name)
        def location(program, uniform):
            self.calls.append((name, (program, uniform)))
            return {b"src": 0, b"lut": 1, b"gain": self.gain_location}[uniform]
        return location

def test_rect_source_has_gain_uniform_and_white_pin():
    src = gl_color.FRAGMENT_SOURCES[RECT].decode()
    assert "uniform float gain = 1.0;" in src and "const float WHITE = 254.5 / 255.0;" in src
    lines = [line.strip() for line in src.splitlines()]
    read = lines.index("vec3 c = texture2DRect(src, gl_TexCoord[0].st).rgb;")
    assert lines[read + 1] == "c = mix(c * gain, c, step(WHITE, c));"
    assert lines[read + 2] == "gl_FragColor = vec4(texture3D(lut, c * (N - 1.0) / N + 0.5 / N).rgb, 1.0);"

def test_set_gain_calls():
    gl = GainGL()
    gl_color.set_gain(gl, 40, 0.995)
    assert gl.calls == [("glGetUniformLocation", (40, b"gain")), ("glUniform1f", (2, 0.995)), ("check_error", ("배율 걸기",))]

def test_missing_gain_uniform_is_loud():
    gl = GainGL(); gl.gain_location = -1
    with pytest.raises(gl_color.ColorShaderError, match="gain"):
        gl_color.set_gain(gl, 40, 0.995)
    assert "glUniform1f" not in names(gl)
