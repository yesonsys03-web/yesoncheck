# -*- coding: utf-8 -*-
"""Windows 셸의 끌기 — 파일 하나를 탐색기가 파일을 끌 때와 같은 셸 데이터 객체로, 셸의 끌기 루프로 끎 (ctypes — Qt 없음, 어느 OS에서나 import됨).

까닭(2026-12-18, 설계 §7.12): Qt의 OLE 끌기(QDrag)로 끈 스크린샷 JPG가 Chromium 기반 채팅 창에 들어가지 않음 — 탐색기에서 끈 같은
파일은 들어가고, 끌기 내용을 다섯 갈래로 바꿔 봐도 같음 → 끌기 객체·끌기 원본을 Windows 셸의 것으로.

- create_data_object(path): ILCreateFromPathW → 부모 = ILClone + ILRemoveLastID, 자식 = ILFindLastID →
  SHCreateDataObject(부모, 1, [자식], NULL, IID_IDataObject). IDataObject 포인터 값(int) — 다 쓰면 release.
- set_drag_image(data_object, image, path): 그 객체에 끌리는 모양(DragImage — Qt 없는 값: 폭·높이·BGRA 바이트)을 셸의 끌기 도우미
  (CLSID_DragDropHelper)로 실음 — IDragSourceHelper2::SetFlags(DSH_ALLOWDROPDESCRIPTIONTEXT: 받는 쪽의 글 '+ 복사'를 보임) →
  IDragSourceHelper::InitializeFromBitmap(32비트 DIB). 이것이 없으면 셸의 기본 모양(약 102×102의 흰 타일 — 프로세스의 첫 끌기는 빈
  타일, 그 뒤는 일반 JPEG 아이콘)이라 무엇을 끄는지 보이지 않음(2026-12-18 Windows 러너 실측; 이 둘을 부르면 첫 끌기부터 미리보기와
  글이 보이고 받는 쪽이 받는 것은 그대로 파일).
- drag_file(path, image): 객체를 만들고 끌리는 모양을 실은 뒤 SHDoDragDrop(NULL, 객체, NULL, DROPEFFECT_COPY) — 놓거나 취소할 때까지
  돌아오지 않음(OLE의 모달 루프). (hr, effect)를 돌려줌: hr은 DRAGDROP_S_DROP·DRAGDROP_S_CANCEL(둘 다 양수인 성공 값) 중 하나,
  effect는 받는 쪽이 한 일(취소면 0). 끌기 원본 NULL = 셸의 기본 끌기 원본. 창 핸들 NULL = 끌리는 모양을 창에 묻지 않음(모양은 데이터
  객체에 실려 있고, Qt 창은 그 물음(DI_GETDRAGIMAGE)에 답하지 않음 — 끄는 동안 닫힐 수 있는 창에 기대지 않음).
- hdrop_paths(data_object): (시험·진단용 — 앱의 끌기 길은 부르지 않음) 그 객체가 CF_HDROP으로 내는 파일 경로들.

경로는 Windows 꼴(역슬래시)의 절대 경로, MAX_PATH 안(ILCreateFromPathW의 한도).
실패는 그대로 예외(OSError) — 어느 단계인지·값·어느 파일인지를 글에: HRESULT 음수(_check — 16진 값과 Windows의 설명), IL* 함수의
NULL, 비트맵을 만들지 못함, 알 수 없는 끌기 결과. 다른 끌기 방법으로도, 끌리는 모양 없는 끌기로도 바꾸지 않음.
COM: 부르는 스레드가 OLE를 초기화한 단일 스레드 아파트여야 함 — 앱에서는 Qt의 Windows 플랫폼 플러그인이 GUI 스레드에서 OleInitialize를
해 둠(여기서는 부르지 않음). offscreen 플랫폼의 시험은 스스로 OleInitialize/OleUninitialize.
ctypes의 WinDLL·WINFUNCTYPE·FormatError는 Windows에만 있어 함수 안에서만 씀. 구조체는 폭이 정해진 형식으로(Mac의 c_ulong은 8바이트).
HRESULT를 돌려주는 함수의 반환 형식은 32비트 정수 — ctypes.HRESULT(음수면 ctypes가 단계·파일 없는 OSError를 냄)를 쓰지 않고 _check가 봄
(hdrop_paths의 GetData만 예전 그대로 ctypes.HRESULT).
"""

import ctypes
import uuid
from dataclasses import dataclass

DROPEFFECT_NONE = 0
DROPEFFECT_COPY = 1
DRAGDROP_S_DROP = 0x00040100        # 놓음 (성공 값 — 양수)
DRAGDROP_S_CANCEL = 0x00040101      # 취소 (성공 값 — 양수)
IID_IDATAOBJECT = "{0000010e-0000-0000-C000-000000000046}"
CF_HDROP = 15
DVASPECT_CONTENT = 1
TYMED_HGLOBAL = 1
QUERYINTERFACE_SLOT = 0             # IUnknown::QueryInterface의 함수표 자리 (QueryInterface 0 · AddRef 1 · Release 2)
RELEASE_SLOT = 2                    # IUnknown::Release
GETDATA_SLOT = 3                    # IDataObject::GetData — IUnknown 셋 바로 다음
FILE_COUNT = 0xFFFFFFFF             # DragQueryFileW의 iFile — 파일 수를 물음
CLSCTX_INPROC_SERVER = 1
CLSID_DRAGDROPHELPER = "{4657278A-411B-11D2-839A-00C04FD918D0}"
IID_IDRAGSOURCEHELPER = "{DE5BF786-477A-11D2-839D-00C04FD918D0}"
IID_IDRAGSOURCEHELPER2 = "{83E07D0D-0C5F-4163-BF1A-60B274051E40}"
INITIALIZE_FROM_BITMAP_SLOT = 3     # IDragSourceHelper::InitializeFromBitmap — IUnknown 셋 바로 다음 (InitializeFromWindow는 4)
SET_FLAGS_SLOT = 5                  # IDragSourceHelper2::SetFlags — IDragSourceHelper의 둘 다음
DSH_ALLOWDROPDESCRIPTIONTEXT = 0x1  # 끌리는 모양 옆에 받는 쪽의 글('+ 복사')을 보이게
COLOR_KEY_NONE = 0xFFFFFFFF         # SHDRAGIMAGE.crColorKey — 투명으로 칠 색 없음(비트맵의 알파 그대로)
BI_RGB = 0
DIB_RGB_COLORS = 0


@dataclass(frozen=True)
class DragImage:
    """끌리는 모양 — 폭·높이(픽셀)와 픽셀 바이트: 위에서 아래로, 행마다 폭×4바이트(B·G·R·A 차례, 행 사이 채움 없음).
    크기와 바이트 수가 맞지 않으면 ValueError."""
    width: int
    height: int
    bgra: bytes

    def __post_init__(self):
        if self.width < 1 or self.height < 1 or len(self.bgra) != self.width * self.height * 4:
            raise ValueError(f"끌리는 모양은 폭·높이가 1 이상이고 BGRA 바이트가 폭×높이×4여야 함 — 폭 {self.width} · 높이 {self.height} · "
                             f"{len(self.bgra)}바이트")


class SHDRAGIMAGE(ctypes.Structure):
    """shobjidl_core.h SHDRAGIMAGE — sizeDragImage(cx, cy)·ptOffset(x, y — 그림 안에서 포인터가 잡는 자리)·hbmpDragImage·crColorKey.
    64비트에서 32바이트(끝 4바이트 채움)."""
    _fields_ = [("cx", ctypes.c_int32), ("cy", ctypes.c_int32), ("x", ctypes.c_int32), ("y", ctypes.c_int32),
                ("hbmpDragImage", ctypes.c_void_p), ("crColorKey", ctypes.c_uint32)]


class BITMAPINFOHEADER(ctypes.Structure):
    """wingdi.h BITMAPINFOHEADER — 40바이트."""
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32), ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32)]


class BITMAPINFO(ctypes.Structure):
    """wingdi.h BITMAPINFO — 머리 + 색 자리(32비트 BI_RGB는 쓰지 않음; 러너에서 잰 탐침과 같은 크기로 둠)."""
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", ctypes.c_uint32 * 3)]


class FORMATETC(ctypes.Structure):
    """objidl.h FORMATETC — 64비트에서 32바이트(cfFormat 뒤 6바이트 채움)."""
    _fields_ = [("cfFormat", ctypes.c_uint16), ("ptd", ctypes.c_void_p), ("dwAspect", ctypes.c_uint32),
                ("lindex", ctypes.c_int32), ("tymed", ctypes.c_uint32)]


class STGMEDIUM(ctypes.Structure):
    """objidl.h STGMEDIUM — 가운데 union은 포인터 하나(여기서는 hGlobal만 씀). 64비트에서 24바이트."""
    _fields_ = [("tymed", ctypes.c_uint32), ("hGlobal", ctypes.c_void_p), ("pUnkForRelease", ctypes.c_void_p)]


_shell32_dll = None


def _shell32():
    """인자·반환 형식을 정한 shell32 (전역 ctypes.windll을 바꾸지 않게 따로 불러옴; 시험이 바꿈). 형식을 모두 적는 까닭: 적지 않으면
    ctypes가 포인터를 32비트 int로 다뤄 64비트 주소가 잘림."""
    global _shell32_dll
    if _shell32_dll is None:
        from ctypes import wintypes

        dll = ctypes.WinDLL("shell32")
        dll.ILCreateFromPathW.argtypes = [wintypes.LPCWSTR]
        dll.ILCreateFromPathW.restype = ctypes.c_void_p                 # PIDLIST_ABSOLUTE — 못 만들면 NULL
        dll.ILClone.argtypes = [ctypes.c_void_p]
        dll.ILClone.restype = ctypes.c_void_p
        dll.ILRemoveLastID.argtypes = [ctypes.c_void_p]
        dll.ILRemoveLastID.restype = wintypes.BOOL
        dll.ILFindLastID.argtypes = [ctypes.c_void_p]
        dll.ILFindLastID.restype = ctypes.c_void_p                      # 넘긴 목록 안을 가리킴 — 따로 놓지 않음
        dll.ILFree.argtypes = [ctypes.c_void_p]
        dll.ILFree.restype = None
        dll.SHCreateDataObject.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p,
                                           ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        dll.SHCreateDataObject.restype = ctypes.c_int32                 # HRESULT — _check가 봄
        dll.SHDoDragDrop.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                                     ctypes.POINTER(wintypes.DWORD)]
        dll.SHDoDragDrop.restype = ctypes.c_int32                       # HRESULT — _check가 봄 (놓음·취소는 양수)
        dll.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
        dll.DragQueryFileW.restype = wintypes.UINT
        _shell32_dll = dll
    return _shell32_dll


_ole32_dll = None
_gdi32_dll = None


def _ole32():
    """CoCreateInstance(끌기 도우미)·ReleaseStgMedium(hdrop_paths)의 형식을 정한 ole32 — 처음 쓸 때 한 번만 엶 (시험이 바꿈)."""
    global _ole32_dll
    if _ole32_dll is None:
        from ctypes import wintypes

        dll = ctypes.WinDLL("ole32")
        dll.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                         ctypes.POINTER(ctypes.c_void_p)]
        dll.CoCreateInstance.restype = ctypes.c_int32                   # HRESULT — _check가 봄
        dll.ReleaseStgMedium.argtypes = [ctypes.POINTER(STGMEDIUM)]
        dll.ReleaseStgMedium.restype = None
        _ole32_dll = dll
    return _ole32_dll


def _gdi32():
    """CreateDIBSection·DeleteObject의 형식을 정한 gdi32 (끌리는 모양의 비트맵) — 처음 쓸 때 한 번만 엶 (시험이 바꿈)."""
    global _gdi32_dll
    if _gdi32_dll is None:
        from ctypes import wintypes

        dll = ctypes.WinDLL("gdi32")
        dll.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
                                         ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, wintypes.DWORD]
        dll.CreateDIBSection.restype = ctypes.c_void_p                  # HBITMAP — 못 만들면 NULL
        dll.DeleteObject.argtypes = [ctypes.c_void_p]
        dll.DeleteObject.restype = wintypes.BOOL
        _gdi32_dll = dll
    return _gdi32_dll


def _iid(text: str):
    """GUID 글 → 메모리의 16바이트(Data1·2·3은 리틀 엔디언) — REFIID로 넘길 버퍼."""
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _com_method(this: int, slot: int, restype, *argtypes):
    """COM 인터페이스 포인터(this — 주소 값)의 함수표 slot번째 함수. 부를 때 첫 인자로 this를 넘김."""
    table = ctypes.cast(ctypes.c_void_p(this), ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]   # 객체의 첫 칸 = 함수표 주소
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(table[slot])


def _check(hr: int, step: str, path: str) -> int:
    """HRESULT가 음수(실패)면 OSError — 어느 단계인지·값(16진)·Windows의 설명·어느 파일인지. 아니면 그 값 그대로.
    설명은 부호 있는 값 그대로 물음: ctypes.FormatError는 인자를 부호 있는 C int로 읽어, 부호 없는 값(0x8…)을 넘기면 OverflowError."""
    if hr < 0:
        raise OSError(f"{step} 실패 — HRESULT 0x{hr & 0xFFFFFFFF:08X} ({ctypes.FormatError(hr)}): {path}")
    return hr


def release(pointer: int) -> None:
    """IUnknown::Release — COM 포인터(create_data_object가 준 데이터 객체, 끌기 도우미)의 참조 하나를 놓음."""
    from ctypes import wintypes

    _com_method(pointer, RELEASE_SLOT, wintypes.ULONG)(pointer)


def create_data_object(path: str) -> int:
    """있는 파일 하나의 셸 데이터 객체(IDataObject 포인터 값) — 탐색기가 그 파일을 끌 때와 같은 셸 항목 데이터. 다 쓰면 release.
    셸이 그 경로의 항목을 만들지 못하거나(없는 파일 등) SHCreateDataObject가 실패하면(HRESULT 음수) OSError(경로 포함)."""
    shell32 = _shell32()
    full = shell32.ILCreateFromPathW(path)
    if not full:
        raise OSError(f"Windows 셸이 이 경로의 항목을 만들지 못함 (ILCreateFromPathW가 NULL — 없는 파일이거나 MAX_PATH를 넘는 경로?): {path}")
    try:
        parent = shell32.ILClone(full)
        if not parent:
            raise OSError(f"셸 항목 목록을 복사하지 못함 (ILClone이 NULL): {path}")
        try:
            if not shell32.ILRemoveLastID(parent):
                raise OSError(f"부모 폴더의 셸 항목을 얻지 못함 (ILRemoveLastID 실패): {path}")
            child = shell32.ILFindLastID(full)
            if not child:
                raise OSError(f"파일의 셸 항목을 얻지 못함 (ILFindLastID가 NULL): {path}")
            children = (ctypes.c_void_p * 1)(child)
            data_object = ctypes.c_void_p()
            _check(shell32.SHCreateDataObject(parent, 1, children, None, _iid(IID_IDATAOBJECT), ctypes.byref(data_object)),
                   "SHCreateDataObject", path)
        finally:
            shell32.ILFree(parent)
    finally:
        shell32.ILFree(full)
    if not data_object.value:
        raise OSError(f"SHCreateDataObject가 성공이라면서 객체를 주지 않음: {path}")
    return data_object.value


def _drag_bitmap(image: DragImage, path: str) -> int:
    """끌리는 모양의 픽셀을 담은 32비트 DIB(HBITMAP 값) — 높이를 음수로 줘 위에서 아래로(DragImage의 행 차례 그대로).
    만들지 못하면 OSError(반쯤 만든 것은 지움)."""
    gdi32 = _gdi32()
    info = BITMAPINFO()
    info.bmiHeader = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), image.width, -image.height, 1, 32, BI_RGB)
    bits = ctypes.c_void_p()
    bitmap = gdi32.CreateDIBSection(None, ctypes.byref(info), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
    if not bitmap or not bits.value:
        if bitmap:
            gdi32.DeleteObject(bitmap)
        raise OSError(f"끌리는 모양의 비트맵을 만들지 못함 (CreateDIBSection — 손잡이 {bitmap}, 픽셀 자리 {bits.value}, "
                      f"{image.width}×{image.height}): {path}")
    ctypes.memmove(bits, image.bgra, len(image.bgra))
    return bitmap


def set_drag_image(data_object: int, image: DragImage, path: str) -> None:
    """데이터 객체에 끌리는 모양을 실음 — 셸의 끌기 도우미로: CoCreateInstance(CLSID_DragDropHelper) → IDragSourceHelper2를 얻어
    SetFlags(DSH_ALLOWDROPDESCRIPTIONTEXT — 그림을 넘기기 전에) → 픽셀을 복사한 32비트 DIB → IDragSourceHelper::InitializeFromBitmap
    (크기 · 잡는 자리 = 폭의 가운데·높이의 3/4 · 비트맵 · 색 열쇠 없음). 넘기는 데 성공하면 비트맵은 도우미 것(지우지 않음), 넘기지
    못했으면 여기서 지움. 얻은 COM 포인터는 어느 길로 끝나도 놓음. 어느 단계든 실패하면 OSError(단계·값·path — path는 글에만 씀) —
    셸의 기본 모양으로 넘어가지 않음."""
    helper = ctypes.c_void_p()
    _check(_ole32().CoCreateInstance(_iid(CLSID_DRAGDROPHELPER), None, CLSCTX_INPROC_SERVER, _iid(IID_IDRAGSOURCEHELPER),
                                     ctypes.byref(helper)), "끌기 도우미 만들기(CoCreateInstance — CLSID_DragDropHelper)", path)
    try:
        helper2 = ctypes.c_void_p()
        query = _com_method(helper.value, QUERYINTERFACE_SLOT, ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
        _check(query(helper.value, _iid(IID_IDRAGSOURCEHELPER2), ctypes.byref(helper2)),
               "끌기 도우미의 IDragSourceHelper2 얻기(QueryInterface)", path)
        try:
            set_flags = _com_method(helper2.value, SET_FLAGS_SLOT, ctypes.c_int32, ctypes.c_uint32)
            _check(set_flags(helper2.value, DSH_ALLOWDROPDESCRIPTIONTEXT), "IDragSourceHelper2::SetFlags", path)
        finally:
            release(helper2.value)
        bitmap = _drag_bitmap(image, path)
        try:
            info = SHDRAGIMAGE(image.width, image.height, image.width // 2, image.height * 3 // 4, bitmap, COLOR_KEY_NONE)
            initialize = _com_method(helper.value, INITIALIZE_FROM_BITMAP_SLOT, ctypes.c_int32, ctypes.POINTER(SHDRAGIMAGE),
                                     ctypes.c_void_p)
            _check(initialize(helper.value, ctypes.byref(info), data_object), "IDragSourceHelper::InitializeFromBitmap", path)
        except BaseException:
            _gdi32().DeleteObject(bitmap)       # 도우미가 받지 않은 비트맵 — 받았으면 도우미 것이라 지우지 않음
            raise
    finally:
        release(helper.value)


def drag_file(path: str, image: DragImage):
    """파일 하나를 끌리는 모양 image와 함께 셸의 끌기로 끎(복사만 허용) — 놓거나 취소할 때까지 돌아오지 않음. (hr, effect): hr은
    DRAGDROP_S_DROP 또는 DRAGDROP_S_CANCEL, effect는 받는 쪽이 알린 DROPEFFECT(취소면 0). 그 둘이 아닌 hr은 OSError(놓음인지
    취소인지 어림하지 않음). 끌리는 모양을 싣지 못하면 끌지 않고 그 예외. 데이터 객체는 어떻게 끝나든 놓음."""
    from ctypes import wintypes

    shell32 = _shell32()
    data_object = create_data_object(path)
    try:
        set_drag_image(data_object, image, path)
        effect = wintypes.DWORD(DROPEFFECT_NONE)        # 취소면 셸이 건드리지 않음
        hr = _check(shell32.SHDoDragDrop(None, data_object, None, DROPEFFECT_COPY, ctypes.byref(effect)), "SHDoDragDrop", path)
    finally:
        release(data_object)
    if hr not in (DRAGDROP_S_DROP, DRAGDROP_S_CANCEL):
        raise OSError(f"SHDoDragDrop이 놓음(0x{DRAGDROP_S_DROP:08X})도 취소(0x{DRAGDROP_S_CANCEL:08X})도 아닌 값을 돌려줌: "
                      f"0x{hr:08X} (효과 {effect.value}) — {path}")
    return hr, effect.value


def hdrop_paths(data_object: int) -> list:
    """(시험·진단용 — 앱의 끌기 길은 부르지 않음) 데이터 객체가 CF_HDROP으로 내는 파일 경로들: IDataObject::GetData(CF_HDROP,
    TYMED_HGLOBAL) → DragQueryFileW로 수와 경로 → ReleaseStgMedium. 그 형식을 내지 않으면 GetData의 OSError."""
    shell32 = _shell32()
    wanted = FORMATETC(CF_HDROP, None, DVASPECT_CONTENT, -1, TYMED_HGLOBAL)
    medium = STGMEDIUM()
    get_data = _com_method(data_object, GETDATA_SLOT, ctypes.HRESULT, ctypes.POINTER(FORMATETC), ctypes.POINTER(STGMEDIUM))
    get_data(data_object, ctypes.byref(wanted), ctypes.byref(medium))
    try:
        if medium.tymed != TYMED_HGLOBAL or not medium.hGlobal:
            raise OSError(f"CF_HDROP이 메모리 손잡이로 오지 않음 (tymed {medium.tymed}, hGlobal {medium.hGlobal})")
        paths = []
        for index in range(shell32.DragQueryFileW(medium.hGlobal, FILE_COUNT, None, 0)):
            length = shell32.DragQueryFileW(medium.hGlobal, index, None, 0)         # 끝의 NUL을 뺀 글자 수
            buffer = ctypes.create_unicode_buffer(length + 1)
            shell32.DragQueryFileW(medium.hGlobal, index, buffer, length + 1)
            paths.append(buffer.value)
        return paths
    finally:
        _ole32().ReleaseStgMedium(ctypes.byref(medium))
