"""(Mac) PyObjC lazy 모듈의 import 잠금과 이름 미리 찾기 — 쓰는 곳별 이름 묶음(PYOBJC_NAMES)과 prefetch.

PyObjC의 lazy 모듈(Quartz·CoreMedia·AVFoundation·Foundation·AppKit)은 처음 쓰는 이름을 그때 찾아 내부 사전에서 빼는데 스레드 안전하지 않다
(아래 PYOBJC_NAMES 설명). 그래서 PyObjC를 쓰는 제품 모듈은 모두 이 모듈의 같은 잠금(_IMPORT_LOCK) 아래에서 import하고 자기 이름 묶음을
처음에 한 번 미리 찾는다 — 네이티브 캡처는 mac_native_source._pyobjc()가(이 잠금 아래, 샘플 버퍼 메타데이터 등록과 함께), 색·배율·소리
재생기·열기 창은 prefetch("<모듈 이름>"). 불변식: 어떤 이름이든 처음 찾기는 늘 이 잠금 아래.

작은 모듈로 따로 둔 까닭: 소리 재생기(창마다)·색·열기 창은 네이티브 재생이 꺼진 창에서도 PyObjC를 쓰는데, 잠금·묶음이 mac_native_source에
있으면 그 모듈(cv2·네이티브 캡처)을 불러오게 됨 — 전역 제약 'native_wanted()가 거짓이면 mac_native_source는 import도 안 함'. 이 모듈은
표준 라이브러리만 쓰고(Qt·cv2·PyObjC 없음 — PyObjC는 prefetch 안에서 늦게) Windows에서도 import된다.

프레임워크에 넘기는 설정 사전은 cf_values로 순수 CF 값의 불변 사본을 만들어 넘긴다(2026-12-04): 파이썬 사전을 그대로 넘기면 PyObjC가 파이썬
값의 대리 객체(OC_PythonDictionary·OC_BuiltinPythonNumber)로 넘기고, 프레임워크는 그 사전을 쥐고 있다가 자기 GCD 스레드에서 나중에(픽셀
버퍼를 만들 때마다) 값을 읽는데 읽을 때마다 GIL이 필요함 — 인터프리터 정리 중이면 CPython이 그 스레드를 pthread_exit로 끝내고 dispatch 큐
안이라 프로세스가 죽는다(CI Apple Silicon의 종료 코드; 파이썬 스레드를 기다리는 app.finish_native_threads로는 막지 못함).
"""
import importlib
import threading

_IMPORT_LOCK = threading.Lock()  # PyObjC import·첫 이름 찾기의 잠금 (프로세스에 하나 — 두 스레드의 첫 동시 import가 멈춘 일도 있음)

# 이 앱이 PyObjC lazy 모듈에서 쓰는 이름 — 쓰는 곳(제품 모듈)별 묶음 → {PyObjC 모듈: 이름}. 묶음마다 그 모듈이 처음 PyObjC를 쓸 때
# _IMPORT_LOCK 아래 한 번 getattr해 둔다(prefetch — 이 모듈의 묶음은 mac_native_source._pyobjc()가). 불변식: 어느 스레드가 어떤 이름을 처음 쓰든 그 처음 찾기는
# 늘 잠금 아래(같은 이름이 두 묶음에 있어도 됨 — 먼저 온 쪽이 잠금 아래에서 찾음).
# 왜: lazy 모듈은 처음 쓰는 이름을 그때 찾아 내부 사전에서 빼는데(objc/_lazyimport.py의 funcmap.pop) 스레드 안전하지 않아, 두 스레드가 같은
# 이름을 처음으로 동시에 찾으면 한쪽이 KeyError('CMSampleBufferGetImageBuffer' 등) — 색을 켠 채 H.264 파일과 함께 켠 앱에서 깨우기(LUT
# 스레드)와 첫 파일 열기(읽기 스레드)가 그렇게 다퉈 파일 열기가 실패했음. 미리 찾은 이름은 모듈 vars()에 들어가 그 뒤로는 늦은 찾기가 없음.
# 쓰는 곳별로 나눈 까닭: 이름 하나에 0.3~1ms라 한꺼번에 찾으면 첫 frameworks()에 약 40ms — 색이 꺼진 창의 첫 ProRes 열기(GUI)가 쓰지도
# 않는 색·배율·소리 이름 값을 치르지 않게. 지금 코드가 실제로 쓰는 이름만 (없는 이름은 찾다 실패해 그대로 올림 — 조용히 넘기지 않음).
# 소스가 쓰는 이름 = 그 모듈의 묶음은 tests/test_pyobjc_prefetch.py가 소스를 훑어 지킴 — PyObjC 이름을 새로 쓰면 그 모듈의 묶음에 더할 것.
PYOBJC_NAMES = {
    "mac_native_source": {  # 열기·읽기·hw 조회 — mac_native_source._pyobjc()가 (색이 꺼진 첫 ProRes 열기에도 얹힘)
        "AVFoundation": ("AVAssetReader", "AVAssetReaderStatusCompleted", "AVAssetReaderStatusReading", "AVAssetReaderTrackOutput",
                         "AVMediaTypeVideo", "AVURLAsset", "AVURLAssetPreferPreciseDurationAndTimingKey"),
        "CoreMedia": ("CMFormatDescriptionGetMediaSubType", "CMSampleBufferGetImageBuffer", "CMSampleBufferGetPresentationTimeStamp",
                      "CMTimeAdd", "CMTimeMake", "CMTimeRangeMake", "kCMTimeFlags_Indefinite", "kCMTimeFlags_NegativeInfinity",
                      "kCMTimeFlags_PositiveInfinity", "kCMTimeFlags_Valid", "kCMTimePositiveInfinity"),
        "Foundation": ("CFPropertyListCreateDeepCopy", "NSURL", "kCFPropertyListImmutable"),
        "Quartz": ("CVPixelBufferGetBaseAddress", "CVPixelBufferGetBytesPerRow", "CVPixelBufferGetHeight", "CVPixelBufferGetIOSurface",
                   "CVPixelBufferGetPixelFormatType", "CVPixelBufferGetWidth", "CVPixelBufferLockBaseAddress",
                   "CVPixelBufferUnlockBaseAddress", "kCVPixelBufferIOSurfacePropertiesKey", "kCVPixelBufferLock_ReadOnly",
                   "kCVPixelBufferPixelFormatTypeKey", "kCVPixelFormatType_32BGRA"),
        "VideoToolbox": ("VTIsHardwareDecodeSupported",),  # 래퍼가 있을 때만 (선택 모듈)
    },
    "mac_colorsync": {  # 색 기준·모니터·ColorSync LUT
        "AppKit": ("NSScreen",),
        "CoreMedia": ("CMFormatDescriptionGetExtensions",),
        "Quartz": ("CFDataCreate", "CGBitmapContextCreate", "CGBitmapContextCreateImage", "CGColorSpaceCopyICCData",
                   "CGColorSpaceCopyName", "CGColorSpaceCreateWithName", "CGContextDrawImage", "CGContextSetBlendMode",
                   "CGContextSetInterpolationQuality", "CGDataProviderCopyData", "CGDataProviderCreateWithCFData",
                   "CGDisplayCopyColorSpace", "CGDisplayIsBuiltin", "CGDisplayVendorNumber", "CGGetDisplaysWithPoint",
                   "CGGetOnlineDisplayList", "CGImageCreate", "CGImageGetBytesPerRow", "CGImageGetDataProvider", "CGMainDisplayID",
                   "CVImageBufferCreateColorSpaceFromAttachments", "kCGBitmapByteOrder16Little", "kCGBlendModeCopy",
                   "kCGColorSpaceCoreMedia709", "kCGColorSpaceITUR_709", "kCGImageAlphaNoneSkipLast", "kCGInterpolationNone",
                   "kCGRenderingIntentDefault"),
    },
    "mac_h264_gain": {  # H.264 배율 재기 (깨우기 클립 420v·32BGRA)
        "AVFoundation": ("AVAssetReader", "AVAssetReaderTrackOutput", "AVMediaTypeVideo", "AVURLAsset"),
        "CoreMedia": ("CMSampleBufferGetImageBuffer",),
        "Foundation": ("CFPropertyListCreateDeepCopy", "NSURL", "kCFPropertyListImmutable"),
        "Quartz": ("CVPixelBufferGetBaseAddress", "CVPixelBufferGetBaseAddressOfPlane", "CVPixelBufferGetBytesPerRow",
                   "CVPixelBufferGetBytesPerRowOfPlane", "CVPixelBufferGetHeight", "CVPixelBufferGetHeightOfPlane",
                   "CVPixelBufferGetPixelFormatType", "CVPixelBufferGetPlaneCount", "CVPixelBufferGetWidth",
                   "CVPixelBufferGetWidthOfPlane", "CVPixelBufferIsPlanar", "CVPixelBufferLockBaseAddress",
                   "CVPixelBufferUnlockBaseAddress", "kCVPixelBufferIOSurfacePropertiesKey", "kCVPixelBufferLock_ReadOnly",
                   "kCVPixelBufferPixelFormatTypeKey", "kCVPixelFormatType_32BGRA", "kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange"),
    },
    "mac_sound_player": {  # AVPlayer 소리 재생기
        "AVFoundation": ("AVMediaTypeAudio", "AVMediaTypeVideo", "AVPlayer", "AVPlayerActionAtItemEndPause", "AVPlayerItem",
                         "AVPlayerItemDidPlayToEndTimeNotification", "AVPlayerItemStatusFailed", "AVPlayerItemStatusReadyToPlay",
                         "AVPlayerStatusFailed"),
        "CoreMedia": ("CMTimeGetSeconds", "CMTimeMake", "kCMTimeZero"),
        "Foundation": ("NSNotificationCenter", "NSOperationQueue", "NSURL"),
    },
    "mac_seek_fetcher": {  # 빠른 탐색 부품 (AVPlayer + AVPlayerItemVideoOutput)
        "AVFoundation": ("AVMediaTypeAudio", "AVPlayer", "AVPlayerActionAtItemEndPause", "AVPlayerItem", "AVPlayerItemStatusFailed",
                         "AVPlayerItemStatusReadyToPlay", "AVPlayerItemVideoOutput"),
        "CoreMedia": ("kCMTimeZero",),
        "Foundation": ("CFPropertyListCreateDeepCopy", "kCFPropertyListImmutable"),  # cf_values
        "Quartz": ("kCVPixelBufferIOSurfacePropertiesKey", "kCVPixelBufferPixelFormatTypeKey", "kCVPixelFormatType_32BGRA"),
    },
    "mac_open_panel": {  # 폴더·파일 열기 창
        "AppKit": ("NSModalResponseOK", "NSOpenPanel"),
    },
}
_PREFETCHED = set()  # 미리 찾기를 끝낸 묶음 — 잠금 아래에서 다 찾은 뒤에만 넣으므로 잠금 없이 읽어도 됨(그리기 길에서 매번 불려도 비용 없음)


def _prefetch_names(module, names):
    """(_IMPORT_LOCK 안) names를 module에서 getattr — 늦은 찾기를 잠금 아래에서 끝냄. 없는 이름은 AttributeError 그대로."""
    for name in names:
        getattr(module, name)


def cf_values(foundation, value):
    """value(파이썬 사전 등 plist로 옮길 수 있는 값)의 순수 CF/NS 불변 깊은 사본(CFPropertyListCreateDeepCopy) — 프레임워크가 호출 뒤에도
    쥐는 설정 사전에 쓸 것(모듈 설명). foundation: PyObjC Foundation 모듈(부르는 쪽의 묶음에 두 이름이 미리 찾아져 있어야 함 — 소스 스캔은
    이 함수를 부르는 모듈의 묶음으로 셈). plist로 옮기지 못하는 값이 있으면 CF가 None을 주므로 ValueError(값의 repr)로 크게 실패."""
    copied = foundation.CFPropertyListCreateDeepCopy(None, value, foundation.kCFPropertyListImmutable)
    if copied is None:
        raise ValueError(f"순수 CF 값(plist)으로 옮기지 못하는 설정입니다: {value!r}")
    return copied


def prefetch(user):
    """쓰는 곳 user(제품 모듈 이름 — PYOBJC_NAMES의 열쇠)의 PyObjC 모듈을 불러와 그 묶음의 이름을 미리 찾음 → {모듈 이름: 모듈}. 처음에만
    _IMPORT_LOCK 아래에서 import·getattr(PYOBJC_NAMES 설명), 그 뒤는 잠금 없이 모듈만 돌려줌. 그 모듈이 PyObjC를 처음 쓰기 전에 부를 것.
    PyObjC가 없으면 ModuleNotFoundError, 이름이 없으면 AttributeError 그대로(그 묶음은 끝난 것으로 치지 않음 — 다음에 다시 시도·실패)."""
    groups = PYOBJC_NAMES[user]
    if user not in _PREFETCHED:
        with _IMPORT_LOCK:
            if user not in _PREFETCHED:
                for module_name, names in groups.items():
                    _prefetch_names(importlib.import_module(module_name), names)
                _PREFETCHED.add(user)
    return {module_name: importlib.import_module(module_name) for module_name in groups}
