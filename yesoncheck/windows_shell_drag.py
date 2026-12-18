# -*- coding: utf-8 -*-
"""Windows 셸의 끌기 — 파일 하나를 탐색기가 파일을 끌 때와 같은 셸 데이터 객체로, 셸의 끌기 루프로 끎 (ctypes — Qt 없음, 어느 OS에서나 import됨).

까닭(2026-12-18, 설계 §7.12): Qt의 OLE 끌기(QDrag)로 끈 스크린샷 JPG가 Chromium 기반 채팅 창에 들어가지 않음 — 탐색기에서 끈 같은
파일은 들어가고, 끌기 내용을 다섯 갈래로 바꿔 봐도 같음 → 끌기 객체·끌기 원본을 Windows 셸의 것으로.

- create_data_object(path): ILCreateFromPathW → 부모 = ILClone + ILRemoveLastID, 자식 = ILFindLastID →
  SHCreateDataObject(부모, 1, [자식], NULL, IID_IDataObject). IDataObject 포인터 값(int) — 다 쓰면 release.
- drag_file(path): 그 객체로 SHDoDragDrop(NULL, 객체, NULL, DROPEFFECT_COPY) — 놓거나 취소할 때까지 돌아오지 않음(OLE의 모달 루프).
  (hr, effect)를 돌려줌: hr은 DRAGDROP_S_DROP·DRAGDROP_S_CANCEL(둘 다 양수인 성공 값) 중 하나, effect는 받는 쪽이 한 일(취소면 0).
  끌기 원본 NULL = 셸의 기본 끌기 원본. 창 핸들 NULL = 끌리는 모양을 창에 묻지 않고 셸의 기본 파일 모양으로(창 핸들은 끌리는 모양을
  얻는 데만 쓰이고, Qt 창은 그 물음(DI_GETDRAGIMAGE)에 답하지 않아 어느 쪽이든 같은 모양 — 끄는 동안 닫힐 수 있는 창에 기대지 않음).
- hdrop_paths(data_object): (시험·진단용 — 앱의 끌기 길은 부르지 않음) 그 객체가 CF_HDROP으로 내는 파일 경로들.

경로는 Windows 꼴(역슬래시)의 절대 경로, MAX_PATH 안(ILCreateFromPathW의 한도).
실패는 그대로 예외 — HRESULT 음수는 ctypes가 OSError로, IL* 함수의 NULL·알 수 없는 끌기 결과는 여기서 OSError로(경로·값을 넣어).
다른 끌기 방법으로 바꾸지 않음.
COM: 부르는 스레드가 OLE를 초기화한 단일 스레드 아파트여야 함 — 앱에서는 Qt의 Windows 플랫폼 플러그인이 GUI 스레드에서 OleInitialize를
해 둠(여기서는 부르지 않음). offscreen 플랫폼의 시험은 스스로 OleInitialize/OleUninitialize.
ctypes의 WinDLL·HRESULT·WINFUNCTYPE은 Windows에만 있어 함수 안에서만 씀. 구조체는 폭이 정해진 형식으로(Mac의 c_ulong은 8바이트).
"""

import ctypes
import uuid

DROPEFFECT_NONE = 0
DROPEFFECT_COPY = 1
DRAGDROP_S_DROP = 0x00040100        # 놓음 (성공 값 — 양수)
DRAGDROP_S_CANCEL = 0x00040101      # 취소 (성공 값 — 양수)
IID_IDATAOBJECT = "{0000010e-0000-0000-C000-000000000046}"
CF_HDROP = 15
DVASPECT_CONTENT = 1
TYMED_HGLOBAL = 1
RELEASE_SLOT = 2                    # IUnknown::Release의 함수표 자리 (QueryInterface 0 · AddRef 1 · Release 2)
GETDATA_SLOT = 3                    # IDataObject::GetData — IUnknown 셋 바로 다음
FILE_COUNT = 0xFFFFFFFF             # DragQueryFileW의 iFile — 파일 수를 물음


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
        dll.SHCreateDataObject.restype = ctypes.HRESULT
        dll.SHDoDragDrop.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                                     ctypes.POINTER(wintypes.DWORD)]
        dll.SHDoDragDrop.restype = ctypes.HRESULT
        dll.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
        dll.DragQueryFileW.restype = wintypes.UINT
        _shell32_dll = dll
    return _shell32_dll


def _ole32():
    """ReleaseStgMedium의 형식을 정한 ole32 (hdrop_paths만 씀; 시험이 바꿈)."""
    dll = ctypes.WinDLL("ole32")
    dll.ReleaseStgMedium.argtypes = [ctypes.POINTER(STGMEDIUM)]
    dll.ReleaseStgMedium.restype = None
    return dll


def _iid(text: str):
    """GUID 글 → 메모리의 16바이트(Data1·2·3은 리틀 엔디언) — REFIID로 넘길 버퍼."""
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _com_method(this: int, slot: int, restype, *argtypes):
    """COM 인터페이스 포인터(this — 주소 값)의 함수표 slot번째 함수. 부를 때 첫 인자로 this를 넘김."""
    table = ctypes.cast(ctypes.c_void_p(this), ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]   # 객체의 첫 칸 = 함수표 주소
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(table[slot])


def release(data_object: int) -> None:
    """IUnknown::Release — create_data_object가 준 참조 하나를 놓음."""
    from ctypes import wintypes

    _com_method(data_object, RELEASE_SLOT, wintypes.ULONG)(data_object)


def create_data_object(path: str) -> int:
    """있는 파일 하나의 셸 데이터 객체(IDataObject 포인터 값) — 탐색기가 그 파일을 끌 때와 같은 셸 항목 데이터. 다 쓰면 release.
    셸이 그 경로의 항목을 만들지 못하면(없는 파일 등) OSError(경로 포함), SHCreateDataObject의 실패(HRESULT 음수)는 ctypes의 OSError."""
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
            shell32.SHCreateDataObject(parent, 1, children, None, _iid(IID_IDATAOBJECT), ctypes.byref(data_object))
        finally:
            shell32.ILFree(parent)
    finally:
        shell32.ILFree(full)
    if not data_object.value:
        raise OSError(f"SHCreateDataObject가 성공이라면서 객체를 주지 않음: {path}")
    return data_object.value


def drag_file(path: str):
    """파일 하나를 셸의 끌기로 끎(복사만 허용) — 놓거나 취소할 때까지 돌아오지 않음. (hr, effect): hr은 DRAGDROP_S_DROP 또는
    DRAGDROP_S_CANCEL, effect는 받는 쪽이 알린 DROPEFFECT(취소면 0). 그 둘이 아닌 hr은 OSError(놓음인지 취소인지 어림하지 않음).
    데이터 객체는 어떻게 끝나든 놓음."""
    from ctypes import wintypes

    shell32 = _shell32()
    data_object = create_data_object(path)
    try:
        effect = wintypes.DWORD(DROPEFFECT_NONE)        # 취소면 셸이 건드리지 않음
        hr = shell32.SHDoDragDrop(None, data_object, None, DROPEFFECT_COPY, ctypes.byref(effect))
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
