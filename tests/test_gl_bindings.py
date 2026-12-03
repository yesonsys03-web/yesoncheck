import ctypes
import pytest
from PyQt5.QtGui import QSurfaceFormat
from yesoncheck import gl_bindings

class StubFormat:
    def __init__(self, profile):
        self._profile = profile
    def profile(self):
        return self._profile

class StubContext:
    def __init__(self, es=False, missing=(), missing_value=0, profile=QSurfaceFormat.NoProfile):
        self.es, self.missing, self.missing_value, self.profile = es, set(missing), missing_value, profile
        self.asked = []
    def isOpenGLES(self):
        return self.es
    def format(self):
        return StubFormat(self.profile)
    def getProcAddress(self, name):
        self.asked.append(name)
        # 없는 함수: 진짜 PyQt5는 None을 돌려준다 (0도 "없음"으로 다룸); 있는 함수는 가짜 주소 — 호출하지 않음
        return self.missing_value if name.decode() in self.missing else 0x1000

class GetIntegervContext(StubContext):
    """glGetIntegerv만 진짜 ctypes 콜백 주소를 돌려주는 스텁 — bind()의 실제 읽기 경로를 태운다 (다른 함수는 호출되지 않음)."""
    def __init__(self, callback):
        super().__init__()
        self.callback = ctypes.CFUNCTYPE(None, ctypes.c_uint, ctypes.POINTER(ctypes.c_int))(callback)  # 시험 동안 살아 있게 들고 있음
    def getProcAddress(self, name):
        address = super().getProcAddress(name)
        if name == b"glGetIntegerv":
            return ctypes.cast(self.callback, ctypes.c_void_p).value
        return address

def test_bind_resolves_every_function_by_name(monkeypatch):
    monkeypatch.setattr(gl_bindings, "_read_max_texture_size", lambda fns: 16384)
    ctx = StubContext()
    fns = gl_bindings.bind(ctx)
    assert sorted(n.decode() for n in ctx.asked) == sorted(gl_bindings.FUNCTIONS)
    assert fns.max_texture_size == 16384
    assert isinstance(fns.glTexSubImage2D, ctypes._CFuncPtr)

@pytest.mark.parametrize("missing_value", [None, 0])
def test_bind_names_the_missing_function(missing_value):
    with pytest.raises(gl_bindings.GLBindingError) as error:
        gl_bindings.bind(StubContext(missing=["glTexSubImage2D"], missing_value=missing_value))
    assert "glTexSubImage2D" in str(error.value)

def test_bind_rejects_es_context():
    with pytest.raises(gl_bindings.GLBindingError) as error:
        gl_bindings.bind(StubContext(es=True))
    assert "YESONCHECK_VIDEO_ITEM=pixmap" in str(error.value)

def test_bind_rejects_core_profile_context():
    with pytest.raises(gl_bindings.GLBindingError, match="core profile") as error:
        gl_bindings.bind(StubContext(profile=QSurfaceFormat.CoreProfile))
    assert "YESONCHECK_VIDEO_ITEM=pixmap" in str(error.value)

def test_check_error_raises_with_place(monkeypatch):
    monkeypatch.setattr(gl_bindings, "_read_max_texture_size", lambda fns: 1)
    fns = gl_bindings.bind(StubContext())
    monkeypatch.setattr(fns, "glGetError", lambda: 0x0502)
    with pytest.raises(gl_bindings.GLBindingError, match="0x0502 @ upload"):
        fns.check_error("upload")
    monkeypatch.setattr(fns, "glGetError", lambda: 0)
    fns.check_error("upload")  # 오류 없음 — 예외 없음

def test_glortho_takes_doubles():
    assert gl_bindings.FUNCTIONS["glOrtho"][1] == [ctypes.c_double] * 6

def test_bind_reads_texture_limit_through_glgetintegerv():
    asked = []
    def fill(pname, out):  # ctypes 콜백 안의 예외는 삼켜지므로 단언은 밖에서 — 여기서는 기록만
        asked.append(pname)
        out[0] = 8192
    assert gl_bindings.bind(GetIntegervContext(fill)).max_texture_size == 8192
    assert asked == [gl_bindings.GL_MAX_TEXTURE_SIZE]

def test_bind_rejects_zero_texture_limit():
    def leave_zero(pname, out):
        pass  # 컨텍스트가 current가 아니면 GL은 값을 채우지 않는다
    with pytest.raises(gl_bindings.GLBindingError, match=r"GL_MAX_TEXTURE_SIZE=0.*current"):
        gl_bindings.bind(GetIntegervContext(leave_zero))

# ---------------------------------------------------------------- 셰이더 함수 (QuickTime과 같은 색 — 켠 길에서만 묶음)

_U, _I, _P = ctypes.c_uint, ctypes.c_int, ctypes.c_void_p
EXPECTED_SHADER_SIGNATURES = {
    "glActiveTexture": (None, [_U]),
    "glTexImage3D": (None, [_U, _I, _I, _I, _I, _I, _I, _U, _U, _P]),
    "glCreateShader": (_U, [_U]),
    "glShaderSource": (None, [_U, _I, ctypes.POINTER(ctypes.c_char_p), _P]),
    "glCompileShader": (None, [_U]),
    "glGetShaderiv": (None, [_U, _U, ctypes.POINTER(_I)]),
    "glGetShaderInfoLog": (None, [_U, _I, _P, ctypes.c_char_p]),
    "glCreateProgram": (_U, []),
    "glAttachShader": (None, [_U, _U]),
    "glLinkProgram": (None, [_U]),
    "glGetProgramiv": (None, [_U, _U, ctypes.POINTER(_I)]),
    "glGetProgramInfoLog": (None, [_U, _I, _P, ctypes.c_char_p]),
    "glUseProgram": (None, [_U]),
    "glGetUniformLocation": (_I, [_U, ctypes.c_char_p]),
    "glUniform1i": (None, [_I, _I]),
    "glUniform1f": (None, [_I, ctypes.c_float]),
}

def test_shader_function_signatures_are_pinned():
    assert gl_bindings.SHADER_FUNCTIONS == EXPECTED_SHADER_SIGNATURES
    assert len(gl_bindings.SHADER_FUNCTIONS) == 16

def test_bind_does_not_ask_for_shader_functions(monkeypatch):
    monkeypatch.setattr(gl_bindings, "_read_max_texture_size", lambda fns: 1)
    ctx = StubContext(); gl_bindings.bind(ctx)
    assert not {n.decode() for n in ctx.asked} & set(gl_bindings.SHADER_FUNCTIONS)

def test_bind_shader_adds_all_sixteen(monkeypatch):
    monkeypatch.setattr(gl_bindings, "_read_max_texture_size", lambda fns: 1)
    fns = gl_bindings.bind(StubContext()); ctx = StubContext()
    gl_bindings.bind_shader(ctx, fns)
    assert len(gl_bindings.SHADER_FUNCTIONS) == 16
    assert sorted(n.decode() for n in ctx.asked) == sorted(gl_bindings.SHADER_FUNCTIONS)
    assert all(isinstance(getattr(fns, n), ctypes._CFuncPtr) for n in gl_bindings.SHADER_FUNCTIONS)

def test_bind_shader_names_the_missing_function_and_adds_nothing(monkeypatch):
    monkeypatch.setattr(gl_bindings, "_read_max_texture_size", lambda fns: 1)
    fns = gl_bindings.bind(StubContext())
    with pytest.raises(gl_bindings.GLBindingError, match="glTexImage3D"):
        gl_bindings.bind_shader(StubContext(missing=["glTexImage3D"]), fns)
    assert not hasattr(fns, "glUseProgram")
    assert not hasattr(fns, "glActiveTexture")
