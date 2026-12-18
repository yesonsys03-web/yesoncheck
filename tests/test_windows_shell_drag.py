"""Windows 셸 끌기 모듈 (windows_shell_drag — ctypes, Qt 없음).

- 어느 OS에서나: 가짜 shell32로 부르는 차례·넘기는 값·PIDL 놓기·데이터 객체 놓기(예외 때도)·결과 값 규칙·실패 글(단계·HRESULT·파일)을 봄.
  메모리에 만든 가짜 COM 객체로 함수표 부르기(Release 2번·GetData 3번)와 넘기는 FORMATETC. 끌리는 모양(set_drag_image)은 가짜 끌기
  도우미(메모리의 COM 객체 둘 + 가짜 ole32·gdi32)로 부르는 차례·인자·단계별 실패의 뒷정리. 구조체 크기(64비트)와 IID의 바이트 차례.
- Windows에서만(CI): 진짜 셸로 한글 이름 JPG의 데이터 객체를 만들어 CF_HDROP이 그 파일 하나를 내는지, 없는 경로는 예외인지, 진짜 끌기
  도우미가 그 객체에 작은 그림을 받는지. 진짜 끌기(SHDoDragDrop — 놓일 때까지 돌아오지 않는 모달 루프)는 어떤 시험도 부르지 않음.
  실패 HRESULT의 오류 글(_check)도 대역 없이 진짜 ctypes.FormatError로 하나 — Windows 밖의 대역은 진짜만큼 엄격하게(strict_format_error).
"""

import ctypes
import inspect
import os
import sys
import threading

import pytest
from PIL import Image

from yesoncheck import windows_shell_drag

DROP, CANCEL = windows_shell_drag.DRAGDROP_S_DROP, windows_shell_drag.DRAGDROP_S_CANCEL
FULL, PARENT, CHILD, OBJECT, HGLOBAL, BITMAP = 0x1000, 0x2000, 0x1010, 0xDA7A, 0xABC0, 0xB17
IID_BYTES = bytes.fromhex("0e010000 0000 0000 c000 000000000046")     # {0000010e-0000-0000-C000-000000000046}의 메모리 차례
HELPER_CLSID_BYTES = bytes.fromhex("8a275746 1b41 d211 839a 00c04fd918d0")    # CLSID_DragDropHelper {4657278A-411B-11D2-839A-00C04FD918D0}
HELPER_IID_BYTES = bytes.fromhex("86f75bde 7a47 d211 839d 00c04fd918d0")      # IID_IDragSourceHelper {DE5BF786-477A-11D2-839D-00C04FD918D0}
HELPER2_IID_BYTES = bytes.fromhex("0d7de083 5f0c 6341 bf1a 60b274051e40")     # IID_IDragSourceHelper2 {83E07D0D-0C5F-4163-BF1A-60B274051E40}
E_FAIL, E_INVALIDARG = -2147467259, -2147024809                               # 0x80004005 · 0x80070057
IMAGE = windows_shell_drag.DragImage(8, 4, bytes(range(128)))                 # 폭 8 · 높이 4 — 행마다 32바이트(BGRA)
SHOT = r"C:\shots\스크린샷.jpg"


def strict_format_error(code):
    """ctypes.FormatError의 대역 — 진짜 것처럼 인자를 부호 있는 C int로 읽음(CPython: PyArg_ParseTuple "|i:FormatError"). 그 범위 밖
    (부호 없는 HRESULT 0x80000000 이상 등)이면 진짜 것과 같은 OverflowError — 대역이 진짜보다 너그러우면 Windows에서만 터지는 버그를
    이쪽 실행이 못 봄. 글도 진짜 것 그대로: Windows의 C long은 32비트라 "i"의 범위 검사보다 앞의 PyLong_AsLong이 먼저 넘침을 알림
    (CI Windows 러너에서 ctypes.FormatError(0x80070057)가 낸 글 — 64비트 long인 곳의 "signed integer is greater than maximum"이 아님)."""
    if not -2 ** 31 <= code <= 2 ** 31 - 1:
        raise OverflowError("Python int too large to convert to C long")
    return f"<설명 {code}>"


@pytest.fixture(autouse=True)
def format_error(monkeypatch):
    """HRESULT의 설명(ctypes.FormatError)은 Windows에만 있음 — 밖에서는 진짜만큼 엄격한 대역을 채워 넣음(Windows에서는 진짜 것이 돎)."""
    if not hasattr(ctypes, "FormatError"):
        monkeypatch.setattr(ctypes, "FormatError", strict_format_error, raising=False)


def test_strict_format_error_refuses_what_the_real_one_refuses():
    """대역의 엄격함을 잠금 — 부호 없는 HRESULT·C int 범위 밖은 진짜와 같은 OverflowError(같은 글), 부호 있는 값은 설명."""
    for code in (0x80070057, 2 ** 31, -2 ** 31 - 1):
        with pytest.raises(OverflowError, match="^Python int too large to convert to C long$"):
            strict_format_error(code)
    assert [strict_format_error(code) for code in (E_INVALIDARG, -2 ** 31, 2 ** 31 - 1)] == [
        f"<설명 {E_INVALIDARG}>", f"<설명 {-2 ** 31}>", f"<설명 {2 ** 31 - 1}>"]


class FakeShell32:
    """shell32 대역 — 부른 차례를 적고 정해 둔 값을 돌려줌. 진짜 ctypes처럼 NULL 포인터는 None, HRESULT는 정수 그대로(create는
    SHCreateDataObject가 돌려줄 값, drag는 SHDoDragDrop의 (값, 효과))."""

    def __init__(self, full=FULL, parent=PARENT, removed=1, child=CHILD, data_object=OBJECT, create=0, drag=(DROP, 1), files=()):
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
        if self.create >= 0:
            out._obj.value = self.data_object        # byref(c_void_p)의 원래 객체
        return self.create

    def SHDoDragDrop(self, hwnd, data_object, source, allowed, effect):
        self.calls.append(("SHDoDragDrop", hwnd, data_object, source, allowed))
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


@pytest.fixture
def attached(monkeypatch):
    """set_drag_image 대역 — 받은 (데이터 객체, 끌리는 모양, 경로)들 (진짜는 COM 끌기 도우미를 부름)."""
    calls = []
    monkeypatch.setattr(windows_shell_drag, "set_drag_image", lambda *args: calls.append(args))
    return calls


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


def test_create_data_object_names_the_step_the_hresult_and_the_file_and_frees_both(monkeypatch):
    fake = use_shell32(monkeypatch, create=E_INVALIDARG)
    with pytest.raises(OSError) as caught:
        windows_shell_drag.create_data_object(SHOT)
    assert all(part in str(caught.value) for part in ("SHCreateDataObject", "0x80070057", SHOT))
    assert freed(fake) == [PARENT, FULL]


# --- 끌기 ---

def test_drag_file_drags_copy_only_with_the_default_source_and_releases_the_object(monkeypatch, released, attached):
    fake = use_shell32(monkeypatch, drag=(DROP, 1))
    assert windows_shell_drag.drag_file(SHOT, IMAGE) == (DROP, 1)
    # 창 핸들 NULL(끌리는 모양은 도우미가 데이터 객체에 실음)·끌기 원본 NULL(셸의 기본 원본)·허용 효과는 복사만
    assert fake.calls[-1] == ("SHDoDragDrop", None, OBJECT, None, 1) and freed(fake) == [PARENT, FULL]
    assert attached == [(OBJECT, IMAGE, SHOT)] and released == [OBJECT]
    assert (DROP, CANCEL, windows_shell_drag.DROPEFFECT_COPY) == (0x00040100, 0x00040101, 1)


def test_drag_file_cancelled_reports_no_effect(monkeypatch, released, attached):
    use_shell32(monkeypatch, drag=(CANCEL, None))
    assert windows_shell_drag.drag_file(SHOT, IMAGE) == (CANCEL, 0)
    assert released == [OBJECT]


def test_drag_file_names_the_step_the_hresult_and_the_file_and_still_releases(monkeypatch, released, attached):
    use_shell32(monkeypatch, drag=(E_FAIL, None))
    with pytest.raises(OSError) as caught:
        windows_shell_drag.drag_file(SHOT, IMAGE)
    assert all(part in str(caught.value) for part in ("SHDoDragDrop", "0x80004005", SHOT))
    assert released == [OBJECT]


def test_drag_file_refuses_a_result_that_is_neither_drop_nor_cancel(monkeypatch, released, attached):
    use_shell32(monkeypatch, drag=(0, 1))                  # 문서에 없는 성공 값 — 놓음인지 취소인지 어림하지 않음
    with pytest.raises(OSError, match="0x00000000"):
        windows_shell_drag.drag_file(SHOT, IMAGE)
    assert released == [OBJECT]


def test_drag_file_without_a_data_object_does_not_drag(monkeypatch, released, attached):
    fake = use_shell32(monkeypatch, full=None)
    with pytest.raises(OSError, match="스크린샷.jpg"):
        windows_shell_drag.drag_file(SHOT, IMAGE)
    assert released == [] and attached == [] and not [call for call in fake.calls if call[0] == "SHDoDragDrop"]


def test_drag_file_without_the_drag_image_does_not_drag(monkeypatch, released):
    """끌리는 모양을 붙이지 못하면 기본 모양으로 끌지 않음 — 그 예외 그대로, 데이터 객체는 놓음."""
    fake = use_shell32(monkeypatch)

    def broken(*args):
        raise OSError("끌기 도우미 실패")

    monkeypatch.setattr(windows_shell_drag, "set_drag_image", broken)
    with pytest.raises(OSError, match="끌기 도우미 실패"):
        windows_shell_drag.drag_file(SHOT, IMAGE)
    assert released == [OBJECT] and not [call for call in fake.calls if call[0] == "SHDoDragDrop"]


@pytest.mark.parametrize("width, height, size", [(2, 2, 15), (2, 2, 17), (0, 2, 0), (2, 0, 0), (-1, 1, 4)])
def test_drag_image_refuses_bytes_that_do_not_match_its_size(width, height, size):
    with pytest.raises(ValueError, match="BGRA"):
        windows_shell_drag.DragImage(width, height, bytes(size))
    assert windows_shell_drag.DragImage(2, 2, bytes(16)) == windows_shell_drag.DragImage(2, 2, bytes(16))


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


# --- 끌리는 모양: 끌기 도우미 (가짜 COM 객체 둘 + 가짜 ole32·gdi32) ---

class FakeDragHelper:
    """끌기 도우미 대역 — 메모리에 만든 COM 객체 둘(IDragSourceHelper: QueryInterface 0번·InitializeFromBitmap 3번,
    IDragSourceHelper2: SetFlags 5번)과 ole32(CoCreateInstance)·gdi32(CreateDIBSection·DeleteObject) 노릇. 부른 차례를 events에 적고
    answers(단계 이름 → 돌려줄 HRESULT, 없으면 0)대로 답함. release도 바꿔 놓은 포인터를 같은 목록에. events에 shell32 대역의 calls를
    넘기면 셸 호출과 한 줄로 섞여 적힘."""

    def __init__(self, monkeypatch, functype, answers=None, bitmap=BITMAP, gives_bits=True, events=None):
        self.events = [] if events is None else events
        self.answers = dict(answers or {})
        self.bitmap, self.gives_bits = bitmap, gives_bits
        self.pixels = None
        self.wrong = []
        query = functype(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(self._query)
        initialize = functype(ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(windows_shell_drag.SHDRAGIMAGE),
                              ctypes.c_void_p)(self._initialize)
        set_flags = functype(ctypes.c_int32, ctypes.c_void_p, ctypes.c_uint32)(self._set_flags)
        self.helper, keep = fake_com_object([query] + other_slots(functype, 2, self.wrong) + [initialize]
                                            + other_slots(functype, 2, self.wrong))
        self.helper2, keep2 = fake_com_object(other_slots(functype, 5, self.wrong) + [set_flags])
        self._keep = (keep, keep2)
        monkeypatch.setattr(windows_shell_drag, "_ole32", lambda: self)
        monkeypatch.setattr(windows_shell_drag, "_gdi32", lambda: self)
        monkeypatch.setattr(windows_shell_drag, "release", lambda pointer: self.events.append(("Release", pointer)))

    def named(self, *names):
        return [event for event in self.events if event[0] in names]

    def CoCreateInstance(self, clsid, outer, context, iid, out):
        self.events.append(("CoCreateInstance", bytes(clsid), outer, context, bytes(iid)))
        hr = self.answers.get("CoCreateInstance", 0)
        if hr >= 0:
            out._obj.value = self.helper
        return hr

    def _query(self, this, iid, out):
        self.events.append(("QueryInterface", this, ctypes.string_at(iid, 16)))
        hr = self.answers.get("QueryInterface", 0)
        if hr >= 0:
            out[0] = self.helper2
        return hr

    def _set_flags(self, this, flags):
        self.events.append(("SetFlags", this, flags))
        return self.answers.get("SetFlags", 0)

    def CreateDIBSection(self, dc, info, usage, bits, section, offset):
        header = info._obj.bmiHeader
        self.events.append(("CreateDIBSection", dc, (header.biSize, header.biWidth, header.biHeight, header.biPlanes, header.biBitCount,
                                                     header.biCompression), usage, section, offset))
        if self.gives_bits:
            self.pixels = ctypes.create_string_buffer(header.biWidth * -header.biHeight * 4)
            bits._obj.value = ctypes.addressof(self.pixels)
        return self.bitmap

    def DeleteObject(self, handle):
        self.events.append(("DeleteObject", handle))
        return 1

    def _initialize(self, this, info, data_object):
        image = info.contents
        self.events.append(("InitializeFromBitmap", this, (image.cx, image.cy, image.x, image.y, image.hbmpDragImage, image.crColorKey),
                            data_object, self.pixels.raw))
        return self.answers.get("InitializeFromBitmap", 0)


def test_set_drag_image_allows_the_drop_text_then_gives_the_helper_a_top_down_bitmap(monkeypatch, functype):
    rig = FakeDragHelper(monkeypatch, functype)
    windows_shell_drag.set_drag_image(OBJECT, IMAGE, SHOT)
    assert rig.events == [
        ("CoCreateInstance", HELPER_CLSID_BYTES, None, 1, HELPER_IID_BYTES),      # CLSCTX_INPROC_SERVER · IDragSourceHelper
        ("QueryInterface", rig.helper, HELPER2_IID_BYTES),
        ("SetFlags", rig.helper2, 1),                                              # DSH_ALLOWDROPDESCRIPTIONTEXT — 그림을 넘기기 전에
        ("Release", rig.helper2),
        ("CreateDIBSection", None, (40, 8, -4, 1, 32, 0), 0, None, 0),             # 32비트 · 높이 음수(위에서 아래로) · BI_RGB
        # 크기 8×4 · 잡는 자리 (폭//2, 높이*3//4) · 비트맵 · 색 열쇠 없음(0xFFFFFFFF) → 데이터 객체에. 그때 픽셀은 이미 복사돼 있음
        ("InitializeFromBitmap", rig.helper, (8, 4, 4, 3, BITMAP, 0xFFFFFFFF), OBJECT, bytes(range(128))),
        ("Release", rig.helper)]                                                   # 비트맵은 도우미 것 — 지우지 않음
    assert rig.wrong == []


@pytest.mark.parametrize("broken, word, let_go, deleted", [
    (dict(answers={"CoCreateInstance": E_FAIL}), "CoCreateInstance", [], []),
    (dict(answers={"QueryInterface": E_FAIL}), "QueryInterface", ["helper"], []),
    (dict(answers={"SetFlags": E_FAIL}), "SetFlags", ["helper2", "helper"], []),
    (dict(bitmap=None, gives_bits=False), "CreateDIBSection", ["helper2", "helper"], []),
    (dict(gives_bits=False), "CreateDIBSection", ["helper2", "helper"], [BITMAP]),      # 손잡이는 왔는데 픽셀 자리가 없음
    (dict(answers={"InitializeFromBitmap": E_FAIL}), "InitializeFromBitmap", ["helper2", "helper"], [BITMAP]),
], ids=["create-helper", "helper2", "set-flags", "no-bitmap", "no-bits", "initialize"])
def test_drag_file_fails_loudly_at_each_drag_image_step_and_cleans_up(monkeypatch, functype, broken, word, let_go, deleted):
    """끌리는 모양의 어느 단계가 실패해도 기본 모양으로 끌지 않음 — 단계·HRESULT·파일을 든 예외, 비트맵은 도우미에 넘기지 못한 때만 지움,
    얻은 COM 포인터와 데이터 객체는 모두 놓음."""
    fake = use_shell32(monkeypatch)
    rig = FakeDragHelper(monkeypatch, functype, events=fake.calls, **broken)
    with pytest.raises(OSError) as caught:
        windows_shell_drag.drag_file(SHOT, IMAGE)
    assert word in str(caught.value) and SHOT in str(caught.value)
    if "answers" in broken:
        assert "0x80004005" in str(caught.value)
    pointers = {"helper": rig.helper, "helper2": rig.helper2}
    assert rig.named("Release") == [("Release", pointers[name]) for name in let_go] + [("Release", OBJECT)]
    assert rig.named("DeleteObject") == [("DeleteObject", handle) for handle in deleted]
    assert rig.named("SHDoDragDrop") == [] and rig.wrong == []


@pytest.mark.parametrize("step", ["SHDRAGIMAGE", "_com_method"])
def test_set_drag_image_deletes_the_bitmap_when_handing_it_over_fails_before_the_call(monkeypatch, functype, step):
    """비트맵을 만든 뒤 InitializeFromBitmap을 부르기 전(넘길 구조체 채우기·그 함수 찾기)에 실패해도 그 비트맵을 지움 — 도우미가 받지
    않은 비트맵. 예외는 그대로, 도우미 포인터는 놓음."""
    rig = FakeDragHelper(monkeypatch, functype)
    real = windows_shell_drag._com_method

    def broken(*args, **kwargs):
        raise RuntimeError(f"{step} 실패")

    if step == "SHDRAGIMAGE":
        monkeypatch.setattr(windows_shell_drag, "SHDRAGIMAGE", broken)
    else:
        monkeypatch.setattr(windows_shell_drag, "_com_method", lambda this, slot, *rest: (
            broken() if slot == windows_shell_drag.INITIALIZE_FROM_BITMAP_SLOT else real(this, slot, *rest)))
    with pytest.raises(RuntimeError, match=f"{step} 실패"):
        windows_shell_drag.set_drag_image(OBJECT, IMAGE, SHOT)
    assert [event[0] for event in rig.events] == [
        "CoCreateInstance", "QueryInterface", "SetFlags", "Release", "CreateDIBSection", "DeleteObject", "Release"]
    assert rig.named("DeleteObject") == [("DeleteObject", BITMAP)]
    assert rig.named("Release") == [("Release", rig.helper2), ("Release", rig.helper)] and rig.wrong == []


class FakeDll:
    """ctypes.WinDLL이 돌려주는 것의 대역 — 함수 이름마다 argtypes·restype을 받아 두는 빈 칸."""

    def __init__(self):
        self.functions = {}

    def __getattr__(self, name):
        return self.functions.setdefault(name, type("Function", (), {})())


@pytest.mark.parametrize("opener, library, function, restype", [
    ("_shell32", "shell32", "SHDoDragDrop", ctypes.c_int32),
    ("_ole32", "ole32", "CoCreateInstance", ctypes.c_int32),
    ("_gdi32", "gdi32", "CreateDIBSection", ctypes.c_void_p),
])
def test_each_dll_is_opened_once_per_process(monkeypatch, opener, library, function, restype):
    """shell32·ole32·gdi32는 처음 쓸 때 한 번만 열고 형식을 정함 — 끌기마다 WinDLL을 새로 열지 않음."""
    loads = []
    monkeypatch.setattr(windows_shell_drag, f"{opener}_dll", None)       # 묶어 둔 것 없이 시작 — 끝나면 monkeypatch가 앞 값으로
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: loads.append((args, kwargs)) or FakeDll(), raising=False)
    first = getattr(windows_shell_drag, opener)()
    assert getattr(windows_shell_drag, opener)() is first
    assert loads == [((library,), {})]
    assert getattr(first, function).restype is restype


def test_drag_file_attaches_the_image_between_making_the_object_and_dragging_it(monkeypatch, functype):
    fake = use_shell32(monkeypatch, drag=(DROP, 1))
    rig = FakeDragHelper(monkeypatch, functype, events=fake.calls)
    assert windows_shell_drag.drag_file(SHOT, IMAGE) == (DROP, 1)
    assert [call[0] for call in fake.calls] == [
        "ILCreateFromPathW", "ILClone", "ILRemoveLastID", "ILFindLastID", "SHCreateDataObject", "ILFree", "ILFree",
        "CoCreateInstance", "QueryInterface", "SetFlags", "Release", "CreateDIBSection", "InitializeFromBitmap", "Release",
        "SHDoDragDrop", "Release"]
    assert rig.named("Release") == [("Release", rig.helper2), ("Release", rig.helper), ("Release", OBJECT)]
    assert rig.named("DeleteObject") == [] and rig.wrong == []


def test_com_structures_have_the_64_bit_windows_layout():
    if ctypes.sizeof(ctypes.c_void_p) != 8:
        pytest.skip("64비트 배치만 봄")
    drag_image, header = windows_shell_drag.SHDRAGIMAGE, windows_shell_drag.BITMAPINFOHEADER
    assert ctypes.sizeof(drag_image) == 32                # SIZE(8) + POINT(8) + HBITMAP(8) + COLORREF(4) + 채움 4
    assert [getattr(drag_image, name).offset for name in ("cx", "cy", "x", "y", "hbmpDragImage", "crColorKey")] == [0, 4, 8, 12, 16, 24]
    assert ctypes.sizeof(header) == 40
    assert [getattr(header, name).offset for name in (
        "biSize", "biWidth", "biHeight", "biPlanes", "biBitCount", "biCompression", "biSizeImage", "biXPelsPerMeter",
        "biYPelsPerMeter", "biClrUsed", "biClrImportant")] == [0, 4, 8, 12, 14, 16, 20, 24, 28, 32, 36]
    assert ctypes.sizeof(windows_shell_drag.BITMAPINFO) == 52 and windows_shell_drag.BITMAPINFO.bmiColors.offset == 40
    formatetc, medium = windows_shell_drag.FORMATETC, windows_shell_drag.STGMEDIUM
    assert ctypes.sizeof(formatetc) == 32
    assert [getattr(formatetc, name).offset for name in ("cfFormat", "ptd", "dwAspect", "lindex", "tymed")] == [0, 8, 16, 20, 24]
    assert ctypes.sizeof(medium) == 24
    assert [getattr(medium, name).offset for name in ("tymed", "hGlobal", "pUnkForRelease")] == [0, 8, 16]


def test_iid_is_in_guid_memory_order():
    assert bytes(windows_shell_drag._iid(windows_shell_drag.IID_IDATAOBJECT)) == IID_BYTES


def test_check_passes_success_values_and_raises_on_negative_ones():
    assert [windows_shell_drag._check(value, "단계", SHOT) for value in (0, 1, DROP, CANCEL)] == [0, 1, DROP, CANCEL]
    with pytest.raises(OSError) as caught:
        windows_shell_drag._check(E_INVALIDARG, "어느 단계", SHOT)
    assert all(part in str(caught.value) for part in ("어느 단계", "0x80070057", SHOT))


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
def test_real_drag_helper_takes_a_small_image_for_the_data_object(tmp_path):
    """진짜 끌기 도우미(CLSID_DragDropHelper)가 진짜 셸 데이터 객체에 작은 그림을 받음 — 어느 단계도 실패(음수 HRESULT → OSError) 없이.
    끌기는 실행하지 않음. ctypes로 옮겨 적은 함수표 자리·구조체·GDI 호출이 진짜 Windows에서 맞는지를 CI가 봄."""
    path = tmp_path / "스크린샷_테스트.jpg"
    Image.new("RGB", (64, 48), (200, 40, 40)).save(str(path), "JPEG")
    image = windows_shell_drag.DragImage(64, 48, bytes([40, 40, 200, 255]) * (64 * 48))

    def body():
        data_object = windows_shell_drag.create_data_object(str(path))
        try:
            windows_shell_drag.set_drag_image(data_object, image, str(path))
            return windows_shell_drag.hdrop_paths(data_object)         # 모양을 실은 뒤에도 파일은 그 하나
        finally:
            windows_shell_drag.release(data_object)

    [got] = in_ole_thread(body)
    assert os.path.basename(got) == "스크린샷_테스트.jpg"


@windows_only
def test_real_shell_refuses_a_path_that_does_not_exist(tmp_path):
    missing = str(tmp_path / "없는_파일.jpg")
    with pytest.raises(OSError, match="없는_파일"):
        in_ole_thread(lambda: windows_shell_drag.create_data_object(missing))


@pytest.mark.skipif(sys.platform != "win32", reason="진짜 ctypes.FormatError는 Windows에만 있음")
def test_real_format_error_gives_check_its_step_hresult_and_file():
    """대역 없이 진짜 ctypes.FormatError로 — 실패 HRESULT(함수가 돌려준 부호 있는 음수 그대로)에서 _check가 단계·16진 값·파일이 든 OSError를
    냄. 진짜 FormatError는 인자를 부호 있는 C int로 읽어, 부호 없는 값(0x80070057)을 넘기면 단계도 파일도 없는 OverflowError — Windows
    밖에서는 진짜 것을 부를 수 없으므로 실패 길의 진짜 설명은 이 시험이 봄."""
    assert inspect.isbuiltin(ctypes.FormatError)                        # 채워 넣은 대역이 아님
    with pytest.raises(OSError) as caught:
        windows_shell_drag._check(E_INVALIDARG, "어느 단계", SHOT)
    assert all(part in str(caught.value) for part in ("어느 단계", "0x80070057", SHOT))
