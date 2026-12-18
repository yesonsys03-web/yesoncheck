"""Windows 셸 끌기 모듈 (windows_shell_drag — ctypes, Qt 없음).

- 어느 OS에서나: 가짜 shell32로 부르는 차례·넘기는 값·PIDL 놓기·데이터 객체 놓기(예외 때도)·결과 값 규칙을 봄. 메모리에 만든 가짜 COM
  객체로 함수표 부르기(Release 2번·GetData 3번)와 넘기는 FORMATETC. 구조체 크기(64비트)와 IID의 바이트 차례.
- Windows에서만(CI): 진짜 셸로 한글 이름 JPG의 데이터 객체를 만들어 CF_HDROP이 그 파일 하나를 내는지, 없는 경로는 예외인지.
  진짜 끌기(SHDoDragDrop — 놓일 때까지 돌아오지 않는 모달 루프)는 어떤 시험도 부르지 않음.
"""

import ctypes
import os
import sys
import threading

import pytest
from PIL import Image

from yesoncheck import windows_shell_drag

DROP, CANCEL = windows_shell_drag.DRAGDROP_S_DROP, windows_shell_drag.DRAGDROP_S_CANCEL
FULL, PARENT, CHILD, OBJECT, HGLOBAL = 0x1000, 0x2000, 0x1010, 0xDA7A, 0xABC0
IID_BYTES = bytes.fromhex("0e010000 0000 0000 c000 000000000046")     # {0000010e-0000-0000-C000-000000000046}의 메모리 차례


class FakeShell32:
    """shell32 대역 — 부른 차례를 적고 정해 둔 값을 돌려줌. 진짜 ctypes처럼 NULL 포인터는 None, HRESULT 음수는 OSError(drag·create에 예외를 넣음)."""

    def __init__(self, full=FULL, parent=PARENT, removed=1, child=CHILD, data_object=OBJECT, create=None, drag=(DROP, 1), files=()):
        self.full, self.parent, self.removed, self.child = full, parent, removed, child
        self.data_object, self.create, self.drag, self.files = data_object, create, drag, list(files)
        self.calls = []

    def ILCreateFromPathW(self, path):
        self.calls.append(("ILCreateFromPathW", path))
        return self.full

    def ILClone(self, pidl):
        self.calls.append(("ILClone", pidl))
        return self.parent

    def ILRemoveLastID(self, pidl):
        self.calls.append(("ILRemoveLastID", pidl))
        return self.removed

    def ILFindLastID(self, pidl):
        self.calls.append(("ILFindLastID", pidl))
        return self.child

    def ILFree(self, pidl):
        self.calls.append(("ILFree", pidl))

    def SHCreateDataObject(self, folder, count, children, inner, iid, out):
        self.calls.append(("SHCreateDataObject", folder, count, list(children), inner, bytes(iid)))
        if self.create is not None:
            raise self.create
        out._obj.value = self.data_object            # byref(c_void_p)의 원래 객체
        return 0

    def SHDoDragDrop(self, hwnd, data_object, source, allowed, effect):
        self.calls.append(("SHDoDragDrop", hwnd, data_object, source, allowed))
        if isinstance(self.drag, Exception):
            raise self.drag
        hr, value = self.drag
        if value is not None:                         # 취소면 진짜 함수는 *pdwEffect를 건드리지 않음
            effect._obj.value = value
        return hr

    def DragQueryFileW(self, hdrop, index, buffer, size):
        self.calls.append(("DragQueryFileW", hdrop, index, None if buffer is None else size))
        if index == 0xFFFFFFFF:
            return len(self.files)
        if buffer is not None:
            assert size == len(self.files[index]) + 1          # 끝의 NUL 자리까지
            buffer.value = self.files[index]
        return len(self.files[index])


def use_shell32(monkeypatch, **answers):
    fake = FakeShell32(**answers)
    monkeypatch.setattr(windows_shell_drag, "_shell32", lambda: fake)
    return fake


@pytest.fixture
def released(monkeypatch):
    """release 대역 — 놓은 데이터 객체들 (진짜는 COM 함수표를 부름)."""
    objects = []
    monkeypatch.setattr(windows_shell_drag, "release", objects.append)
    return objects


def freed(fake):
    return [call[1] for call in fake.calls if call[0] == "ILFree"]


# --- 데이터 객체 만들기 ---

def test_create_data_object_builds_parent_and_child_and_frees_both(monkeypatch):
    fake = use_shell32(monkeypatch)
    assert windows_shell_drag.create_data_object(r"C:\shots\스크린샷.jpg") == OBJECT
    assert fake.calls == [
        ("ILCreateFromPathW", r"C:\shots\스크린샷.jpg"),
        ("ILClone", FULL), ("ILRemoveLastID", PARENT),        # 부모 = 전체의 사본에서 마지막 칸을 뗀 것
        ("ILFindLastID", FULL),                                # 자식 = 전체 안의 마지막 칸 (전체가 살아 있는 동안만 — 따로 놓지 않음)
        ("SHCreateDataObject", PARENT, 1, [CHILD], None, IID_BYTES),
        ("ILFree", PARENT), ("ILFree", FULL)]


@pytest.mark.parametrize("broken, expected_freed", [
    (dict(full=None), []),                    # 없는 경로 — 셸이 항목을 만들지 못함
    (dict(parent=None), [FULL]),
    (dict(removed=0), [PARENT, FULL]),
    (dict(child=None), [PARENT, FULL]),
    (dict(data_object=None), [PARENT, FULL]),  # 성공이라면서 객체가 없음
], ids=["path", "clone", "remove-last", "find-last", "no-object"])
def test_create_data_object_fails_loudly_with_the_path_and_frees_what_it_made(monkeypatch, broken, expected_freed):
    fake = use_shell32(monkeypatch, **broken)
    with pytest.raises(OSError, match="없는_파일"):
        windows_shell_drag.create_data_object(r"C:\shots\없는_파일.jpg")
    assert freed(fake) == expected_freed
    if "data_object" not in broken:
        assert not [call for call in fake.calls if call[0] == "SHCreateDataObject"]


def test_create_data_object_lets_the_shell_error_through_and_frees_both(monkeypatch):
    fake = use_shell32(monkeypatch, create=OSError(-2147024809, "The parameter is incorrect"))
    with pytest.raises(OSError, match="parameter is incorrect"):
        windows_shell_drag.create_data_object(r"C:\shots\a.jpg")
    assert freed(fake) == [PARENT, FULL]


# --- 끌기 ---

def test_drag_file_drags_copy_only_with_the_default_source_and_releases_the_object(monkeypatch, released):
    fake = use_shell32(monkeypatch, drag=(DROP, 1))
    assert windows_shell_drag.drag_file(r"C:\shots\a.jpg") == (DROP, 1)
    # 창 핸들 NULL(셸의 기본 끌기 모양)·끌기 원본 NULL(셸의 기본 원본)·허용 효과는 복사만
    assert fake.calls[-1] == ("SHDoDragDrop", None, OBJECT, None, 1) and freed(fake) == [PARENT, FULL]
    assert released == [OBJECT]
    assert (DROP, CANCEL, windows_shell_drag.DROPEFFECT_COPY) == (0x00040100, 0x00040101, 1)


def test_drag_file_cancelled_reports_no_effect(monkeypatch, released):
    use_shell32(monkeypatch, drag=(CANCEL, None))
    assert windows_shell_drag.drag_file(r"C:\shots\a.jpg") == (CANCEL, 0)
    assert released == [OBJECT]


def test_drag_file_lets_a_shell_failure_through_and_still_releases(monkeypatch, released):
    use_shell32(monkeypatch, drag=OSError(-2147467259, "Unspecified error"))
    with pytest.raises(OSError, match="Unspecified error"):
        windows_shell_drag.drag_file(r"C:\shots\a.jpg")
    assert released == [OBJECT]


def test_drag_file_refuses_a_result_that_is_neither_drop_nor_cancel(monkeypatch, released):
    use_shell32(monkeypatch, drag=(0, 1))                  # 문서에 없는 성공 값 — 놓음인지 취소인지 어림하지 않음
    with pytest.raises(OSError, match="0x00000000"):
        windows_shell_drag.drag_file(r"C:\shots\a.jpg")
    assert released == [OBJECT]


def test_drag_file_without_a_data_object_does_not_drag(monkeypatch, released):
    fake = use_shell32(monkeypatch, full=None)
    with pytest.raises(OSError, match="a.jpg"):
        windows_shell_drag.drag_file(r"C:\shots\a.jpg")
    assert released == [] and not [call for call in fake.calls if call[0] == "SHDoDragDrop"]


# --- COM 함수표 · 구조체 (진짜 메모리, 가짜 객체) ---

@pytest.fixture
def functype(monkeypatch):
    """COM 함수의 ctypes 틀 — Windows 밖에는 WINFUNCTYPE·HRESULT가 없어 같은 호출 규약(x64에는 하나)의 것으로 채움."""
    made = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
    monkeypatch.setattr(ctypes, "WINFUNCTYPE", made, raising=False)
    monkeypatch.setattr(ctypes, "HRESULT", getattr(ctypes, "HRESULT", ctypes.c_int32), raising=False)
    return made


def fake_com_object(methods):
    """메모리에 만든 COM 객체 — 첫 칸이 함수표 주소, 함수표는 칸마다 함수 주소. (객체 주소, 살려 둘 것들)을 돌려줌."""
    table = (ctypes.c_void_p * len(methods))(*[ctypes.cast(method, ctypes.c_void_p).value for method in methods])
    head = ctypes.c_void_p(ctypes.addressof(table))
    return ctypes.addressof(head), (table, head, methods)


def other_slots(functype, count, wrong):
    """부르면 안 되는 함수표 칸들 — 불리면 wrong에 적음(ctypes 콜백 안의 예외는 시험까지 올라오지 않음)."""
    slot = functype(ctypes.c_uint32, ctypes.c_void_p)
    return [slot(lambda this: wrong.append(this) or 0) for _ in range(count)]


def test_release_calls_the_third_vtable_entry_with_the_object(functype):
    calls, wrong = [], []
    release = functype(ctypes.c_uint32, ctypes.c_void_p)(lambda this: calls.append(this) or 0)
    this, _keep = fake_com_object(other_slots(functype, 2, wrong) + [release] + other_slots(functype, 1, wrong))
    windows_shell_drag.release(this)
    assert calls == [this] and wrong == []


def test_hdrop_paths_asks_for_cf_hdrop_and_releases_the_medium(monkeypatch, functype):
    asked, let_go, wrong = [], [], []

    def get_data(this, wanted, medium):
        f = wanted.contents
        asked.append((this, f.cfFormat, f.ptd, f.dwAspect, f.lindex, f.tymed))
        medium.contents.tymed = 1
        medium.contents.hGlobal = HGLOBAL
        return 0

    slot = functype(ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(windows_shell_drag.FORMATETC),
                    ctypes.POINTER(windows_shell_drag.STGMEDIUM))(get_data)
    this, _keep = fake_com_object(other_slots(functype, 3, wrong) + [slot] + other_slots(functype, 1, wrong))
    fake = use_shell32(monkeypatch, files=[r"C:\shots\스크린샷_테스트.jpg", r"C:\shots\b.jpg"])

    class FakeOle32:
        def ReleaseStgMedium(self, medium):
            let_go.append(medium._obj.hGlobal)

    monkeypatch.setattr(windows_shell_drag, "_ole32", FakeOle32)
    assert windows_shell_drag.hdrop_paths(this) == [r"C:\shots\스크린샷_테스트.jpg", r"C:\shots\b.jpg"]
    assert asked == [(this, 15, None, 1, -1, 1)]          # CF_HDROP · ptd NULL · DVASPECT_CONTENT · lindex -1 · TYMED_HGLOBAL
    assert [call[:3] for call in fake.calls] == [("DragQueryFileW", HGLOBAL, 0xFFFFFFFF),
                                                 ("DragQueryFileW", HGLOBAL, 0), ("DragQueryFileW", HGLOBAL, 0),
                                                 ("DragQueryFileW", HGLOBAL, 1), ("DragQueryFileW", HGLOBAL, 1)]
    assert let_go == [HGLOBAL] and wrong == []


def test_com_structures_have_the_64_bit_windows_layout():
    if ctypes.sizeof(ctypes.c_void_p) != 8:
        pytest.skip("64비트 배치만 봄")
    formatetc, medium = windows_shell_drag.FORMATETC, windows_shell_drag.STGMEDIUM
    assert ctypes.sizeof(formatetc) == 32
    assert [getattr(formatetc, name).offset for name in ("cfFormat", "ptd", "dwAspect", "lindex", "tymed")] == [0, 8, 16, 20, 24]
    assert ctypes.sizeof(medium) == 24
    assert [getattr(medium, name).offset for name in ("tymed", "hGlobal", "pUnkForRelease")] == [0, 8, 16]


def test_iid_is_in_guid_memory_order():
    assert bytes(windows_shell_drag._iid(windows_shell_drag.IID_IDATAOBJECT)) == IID_BYTES


# --- 진짜 Windows 셸 (Windows CI) ---

def in_ole_thread(body, timeout=60.0):
    """새 스레드에서 OleInitialize → body() → OleUninitialize(짝 맞춤) — 결과를 돌려주고 예외는 그대로 다시 올림.
    새 스레드인 까닭: 시험은 offscreen 플랫폼이라 Qt가 OLE를 초기화하지 않았고, 앞 시험들이 주 스레드의 COM 상태를 어떻게 남겼는지에
    기대지 않게(새 스레드 = 새 아파트). 돌아오지 않으면 CI 전체가 멎는 대신 이 시험만 실패."""
    ole32 = ctypes.WinDLL("ole32")
    ole32.OleInitialize.argtypes = [ctypes.c_void_p]
    ole32.OleInitialize.restype = ctypes.HRESULT             # 음수(실패)는 OSError
    ole32.OleUninitialize.argtypes = []
    ole32.OleUninitialize.restype = None
    box = {}

    def run():
        try:
            ole32.OleInitialize(None)
            try:
                box["result"] = body()
            finally:
                ole32.OleUninitialize()
        except BaseException as exc:      # 시험 스레드로 그대로 넘김
            box["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout)
    assert not thread.is_alive(), f"셸 호출이 {timeout:.0f}초 안에 돌아오지 않음"
    if "error" in box:
        raise box["error"]
    return box["result"]


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="진짜 Windows 셸(shell32·ole32)을 부름")


@windows_only
def test_real_shell_data_object_gives_the_korean_named_file_as_cf_hdrop(tmp_path):
    path = tmp_path / "스크린샷_테스트.jpg"
    Image.new("RGB", (8, 6), (200, 40, 40)).save(str(path), "JPEG")

    def body():
        data_object = windows_shell_drag.create_data_object(str(path))
        try:
            return windows_shell_drag.hdrop_paths(data_object)
        finally:
            windows_shell_drag.release(data_object)

    [got] = in_ole_thread(body)                              # 꼭 하나
    assert os.path.basename(got) == "스크린샷_테스트.jpg"      # 한글 이름은 글자 그대로
    # 폴더 쪽은 같은 파일인지만: 셸은 긴 이름·디스크의 대소문자로 돌려주는데 임시 폴더는 짧은 이름(8.3)·다른 대소문자로 올 수 있음
    assert os.path.normcase(os.path.realpath(got)) == os.path.normcase(os.path.realpath(str(path)))


@windows_only
def test_real_shell_refuses_a_path_that_does_not_exist(tmp_path):
    missing = str(tmp_path / "없는_파일.jpg")
    with pytest.raises(OSError, match="없는_파일"):
        in_ole_thread(lambda: windows_shell_drag.create_data_object(missing))
