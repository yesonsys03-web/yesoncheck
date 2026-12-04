"""(Mac) H.264 RGB 배율 자가 보정 — 그 Mac의 VideoToolbox가 비디오 범위 8비트 H.264를 32BGRA로 줄 때 곱해지는 치우침을 재서 되돌릴 배율.

왜: 'QuickTime과 같은 색 (Mac)'을 켠 창의 H.264가 QuickTime보다 대개 +1(규칙은 h264_gain 모듈 설명). 배율은 이 Intel Mac에서 0.99543이지만
다른 Mac·Apple Silicon·다른 macOS는 모름 → 앱에 넣어 둔 깨우기 클립(decoder_warmup/h264_warmup.mov — 32px 면 50개, 709 태그,
8x8dct 없이 인코드)을 그 Mac의 VideoToolbox로 420v와 32BGRA로 한 번씩 풀어 면 가운데들로 맞춤(h264_gain.fit_gain). 기준 YCbCr는 ffmpeg가
아니라 같은 디코드의 420v에서 읽음(디코더가 준 값이 기준).

언제·몇 번: gain()이 프로세스에 한 번(잠금 아래) — prefs.json(mac_prefs)의 PREF_KEY에 이 Mac(macOS 판·아키텍처·기계 모델·CACHE_VERSION)의 값이
있으면 디코드 없이 그 값, 없거나 다른 판이면 재서 저장(저장은 값을 정한 뒤 잠금 밖에서 — 다른 창이 prefs 잠금을 쥐고 있어도 다른 스레드의 gain()이
기다리지 않게). 기계 모델(`/usr/sbin/sysctl -n hw.model`)은 마이그레이션으로 prefs.json이 다른 Mac에 옮겨 가도 옛 Mac의 배율을 쓰지 않게 —
얻지 못하면 지어내지 않고 기록 한 줄 뒤 그 실행은 캐시를 읽지도 쓰지도 않고 재기만. 깨우기 스레드(mac_decoder_warmup.run_in_background)가 깨운 뒤 구해 두고, 그 전에
첫 H.264 면이 필요로 하면(mac_native_source.ColorSlot.gain) 그 자리에서 한 번.

실패(조용히 1로 두지 않음 — 그러면 +1이 말없이 남음): 못 재면(열기·디코드 실패, 면 모자람, ACCEPT_RANGE 밖) GAIN_DEFAULT_LOG + 트레이스백
(stderr) 뒤 그 프로세스 동안 DEFAULT_GAIN(218/219), 저장하지 않음(다음에 켤 때 다시 잼). 깨진 캐시 값은 쓰지 않고 크게 알린 뒤 다시 재
그 키만 고침, 깨진 prefs.json(UserFileError)은 덮지 않음(잰 값은 이 프로세스에만), 저장 실패는 기록만. 오류 창은 없음(색은 계속 그림).

PyObjC는 함수 안에서 mac_native_source.frameworks()로, 쓰는 이름은 mac_pyobjc.prefetch("mac_h264_gain")가 같은 잠금 아래 미리 찾음 — 이 모듈은 어디서나 import됨.
"""
import platform
import subprocess
import sys
import threading
import time
import traceback

import numpy as np

from yesoncheck import h264_gain, mac_decoder_warmup, mac_prefs, mac_pyobjc
from yesoncheck.user_files import UserFileError

PREF_KEY = "h264_rgb_gain"
CACHE_VERSION = 2  # 재는 법(클립·맞춤)이나 열쇠를 바꾸면 올림 — 옛 값은 다시 잼 (2: 열쇠에 기계 모델)
GAIN_MEASURED_LOG = "[색] H.264 배율 잼: {gain:.5f} — 면 {used}개, 평균 오차 {before:+.2f} → {after:+.2f} · {ms:.0f}ms"
GAIN_CACHED_LOG = "[색] H.264 배율: {gain:.5f} (prefs.json — macOS {macos} {arch} {model})"
GAIN_REMEASURE_LOG = "[색] H.264 배율을 다시 잼: {reason}"
GAIN_BROKEN_CACHE_LOG = "[색] prefs.json의 H.264 배율 값이 잘못되어 쓰지 않음: {value!r}"
GAIN_DEFAULT_LOG = "[색] H.264 배율을 구하지 못해 기본값 {gain:.5f}(218/219 — Intel Mac 한 대에서 잰 값)을 씀: {reason}"
GAIN_SAVE_FAILED_LOG = "[색] H.264 배율을 prefs.json에 저장하지 못함 — 다음에 켤 때 다시 잼: {reason}"
GAIN_MODEL_UNKNOWN_LOG = "[색] 기계 모델을 알지 못해 H.264 배율을 캐시에서 읽지도 저장하지도 않고 잼: {reason}"
GAIN_PREFS_UNREADABLE_LOG = "[색] prefs.json을 읽지 못해 H.264 배율을 캐시에서 읽지도 저장하지도 않음 (파일은 그대로): {reason}"

_LOCK = threading.Lock()
_GAIN = None  # 이 프로세스의 배율 (gain()이 처음 정함)


def _stderr(text, error=None):
    sys.stderr.write(text + "\n" + ("".join(traceback.format_exception(error)) if error is not None else ""))
    sys.stderr.flush()


def _first_frame_planes(fw, path, name):
    """클립의 첫 프레임을 형식 name(420v·BGRA)으로 디코드해 평면마다 (줄 수 × 줄 바이트) uint8 복사본 목록. 받은 형식이 다르면 RuntimeError.
    읽기 잠금은 finally로 풂, 리더는 이 스레드에서 cancel(다른 스레드에서 하지 않음 — mac_native_source 모듈 설명 ⓑ).
    미리 찾기(mac_pyobjc.prefetch("mac_h264_gain")) 뒤에만 부를 것 — fw의 PyObjC 이름을 잠금 밖에서 처음 찾지 않게(decode_clip_patches가 함)."""
    AVF, CM, Q = fw.AVFoundation, fw.CoreMedia, fw.Quartz  # noqa: N806
    # 형식 이름은 속성으로 직접 (글자 이름의 getattr은 미리 찾기 묶음을 지키는 소스 스캔이 못 봄)
    wanted = {"420v": Q.kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange, "BGRA": Q.kCVPixelFormatType_32BGRA}[name]
    with fw.objc.autorelease_pool():
        asset = AVF.AVURLAsset.URLAssetWithURL_options_(fw.Foundation.NSURL.fileURLWithPath_(path), None)
        tracks = asset.tracksWithMediaType_(AVF.AVMediaTypeVideo)
        if tracks is None or len(tracks) == 0:
            raise RuntimeError(f"AVFoundation이 영상 트랙을 찾지 못했습니다: {path}")
        reader, error = AVF.AVAssetReader.assetReaderWithAsset_error_(asset, None)
        if reader is None:
            raise RuntimeError(f"AVAssetReader를 만들지 못했습니다 ({name}): {error}")
        settings = mac_pyobjc.cf_values(fw.Foundation, {Q.kCVPixelBufferPixelFormatTypeKey: wanted,
                                                        Q.kCVPixelBufferIOSurfacePropertiesKey: {}})  # 순수 CF 값 (mac_pyobjc.cf_values)
        output = AVF.AVAssetReaderTrackOutput.assetReaderTrackOutputWithTrack_outputSettings_(tracks[0], settings)
        output.setAlwaysCopiesSampleData_(False)
        reader.addOutput_(output)
        if not reader.startReading():
            raise RuntimeError(f"리더를 시작하지 못했습니다 ({name}): {reader.error()}")
        try:
            sample = output.copyNextSampleBuffer()
            if sample is None:
                raise RuntimeError(f"첫 프레임이 오지 않았습니다 ({name}): 상태 {reader.status()}, {reader.error()}")
            buffer = CM.CMSampleBufferGetImageBuffer(sample)
            if buffer is None:
                raise RuntimeError(f"첫 샘플에 그림이 없습니다 ({name})")
            got = Q.CVPixelBufferGetPixelFormatType(buffer)
            if got != wanted:
                raise RuntimeError(f"VideoToolbox가 {name}({wanted:#x}) 대신 {got:#x} 형식을 줬습니다")
            if Q.CVPixelBufferLockBaseAddress(buffer, Q.kCVPixelBufferLock_ReadOnly) != 0:
                raise RuntimeError(f"픽셀 버퍼를 잠그지 못했습니다 ({name})")
            try:
                planes = []
                if Q.CVPixelBufferIsPlanar(buffer):
                    for i in range(Q.CVPixelBufferGetPlaneCount(buffer)):
                        row, height = Q.CVPixelBufferGetBytesPerRowOfPlane(buffer, i), Q.CVPixelBufferGetHeightOfPlane(buffer, i)
                        raw = Q.CVPixelBufferGetBaseAddressOfPlane(buffer, i).as_buffer(row * height)
                        planes.append((np.frombuffer(raw, np.uint8).reshape(height, row).copy(),
                                       Q.CVPixelBufferGetWidthOfPlane(buffer, i)))
                else:
                    row, height = Q.CVPixelBufferGetBytesPerRow(buffer), Q.CVPixelBufferGetHeight(buffer)
                    raw = Q.CVPixelBufferGetBaseAddress(buffer).as_buffer(row * height)
                    planes.append((np.frombuffer(raw, np.uint8).reshape(height, row).copy(), Q.CVPixelBufferGetWidth(buffer)))
            finally:
                Q.CVPixelBufferUnlockBaseAddress(buffer, Q.kCVPixelBufferLock_ReadOnly)
            return planes
        finally:
            reader.cancelReading()


def decode_clip_patches():
    """넣어 둔 클립의 첫 프레임을 이 스레드에서 420v·32BGRA로 한 번씩 풀어 면 가운데 → (ycc (N, 3), rgb (N, 3), uniform (N,)) — 8비트 눈금,
    uniform은 두 디코드 모두 면 가운데가 한 값인 면. PyObjC는 mac_native_source.frameworks()(같은 import 잠금·샘플 버퍼 소유 규칙)."""
    from yesoncheck.mac_native_source import frameworks
    from yesoncheck.mac_pyobjc import prefetch

    fw = frameworks()
    prefetch("mac_h264_gain")  # 이 모듈이 쓰는 PyObjC 이름을 같은 잠금 아래 미리 찾음 (첫 이름 찾기는 스레드 안전하지 않음 — PYOBJC_NAMES)
    path = mac_decoder_warmup.clip_path()
    grid, size = mac_decoder_warmup.PATCH_GRID, mac_decoder_warmup.PATCH_SIZE
    (luma, luma_width), (chroma, chroma_width) = _first_frame_planes(fw, path, "420v")
    y, y_spread = h264_gain.patch_centers(luma[:, :luma_width], grid, size, 1)
    c, c_spread = h264_gain.patch_centers(chroma[:, :chroma_width * 2], grid, size // 2, 2)
    [(bgra, width)] = _first_frame_planes(fw, path, "BGRA")
    rgb, rgb_spread = h264_gain.patch_centers(bgra[:, :width * 4], grid, size, 4)
    uniform = (y_spread.max(1) == 0) & (c_spread.max(1) == 0) & (rgb_spread[:, :3].max(1) == 0)
    return np.hstack([y, c]), rgb[:, [2, 1, 0]], uniform


def measure():
    """클립으로 이 Mac의 배율을 맞춤 → GainFit. 한 값이 아닌 면은 뺌, 맞춘 값이 ACCEPT_RANGE 밖이면 GainFitError(지어낸 값을 걸지 않음)."""
    ycc, rgb, uniform = decode_clip_patches()
    fit = h264_gain.fit_gain(ycc[uniform], rgb[uniform])
    low, high = h264_gain.ACCEPT_RANGE
    if not low <= fit.gain <= high:
        raise h264_gain.GainFitError(f"맞춘 배율 {fit.gain:.5f}이 허용 범위 [{low}, {high}] 밖입니다 (면 {fit.used}개)")
    return fit


def machine_model():
    """이 Mac의 기계 모델(`sysctl -n hw.model` — 예: iMac19,1) — 실패·빈 값이면 RuntimeError(값을 지어내지 않음)."""
    command = ["/usr/sbin/sysctl", "-n", "hw.model"]
    result = subprocess.run(command, capture_output=True, text=True)
    model = result.stdout.strip()
    if result.returncode != 0 or not model:
        raise RuntimeError(f"{' '.join(command)}: 종료 코드 {result.returncode}, 출력 {result.stdout!r}, 오류 {result.stderr!r}")
    return model


def _resolve():
    """(배율, 저장할 캐시 값|None) — 저장은 부른 쪽(gain)이 잠금 밖에서."""
    macos, arch = platform.mac_ver()[0], platform.machine()
    try:
        model = machine_model()
    except Exception as error:  # 모델을 모르면 캐시를 쓰지 않고 재기만 (모듈 설명)
        _stderr(GAIN_MODEL_UNKNOWN_LOG.format(reason=f"{type(error).__name__}: {error}"), error)
        model = None
    writable = model is not None
    value = None
    if writable:
        try:
            value = mac_prefs.read_prefs().get(PREF_KEY)
        except UserFileError as error:
            _stderr(GAIN_PREFS_UNREADABLE_LOG.format(reason=error), error)
            writable = False
    cached, reason, broken = h264_gain.parse_cache(value, macos, arch, model, CACHE_VERSION)
    if cached is not None:
        print(GAIN_CACHED_LOG.format(gain=cached, macos=macos, arch=arch, model=model), flush=True)
        return cached, None
    if broken:
        _stderr(GAIN_BROKEN_CACHE_LOG.format(value=value) + f" — {reason}")
    elif reason is not None:
        print(GAIN_REMEASURE_LOG.format(reason=reason), flush=True)
    started = time.perf_counter()
    try:
        fit = measure()
    except Exception as error:  # 못 구함 — 기본값을 크게 (모듈 설명)
        _stderr(GAIN_DEFAULT_LOG.format(gain=h264_gain.DEFAULT_GAIN, reason=f"{type(error).__name__}: {error}"), error)
        return h264_gain.DEFAULT_GAIN, None
    ms = (time.perf_counter() - started) * 1000.0
    print(GAIN_MEASURED_LOG.format(gain=fit.gain, used=fit.used, before=fit.before, after=fit.after, ms=ms), flush=True)
    record = {"gain": fit.gain, "macos": macos, "arch": arch, "model": model, "version": CACHE_VERSION} if writable else None
    return fit.gain, record


def _save(record):
    try:
        mac_prefs.update_pref(PREF_KEY, record)
    except (UserFileError, OSError) as error:  # 잠금 시간 초과(TimeoutError)도 OSError
        _stderr(GAIN_SAVE_FAILED_LOG.format(reason=f"{type(error).__name__}: {error}"), error)


def gain():
    """이 프로세스의 H.264 RGB 배율 — 처음 부를 때 잠금 아래에서 한 번 정함(캐시 → 재기 → 못 구하면 DEFAULT_GAIN), 그 뒤로는 그 값.
    잰 값의 저장(prefs.json 파일 잠금 — 한도 10초)은 값을 _GAIN에 둔 뒤 잠금 밖에서, 정한 스레드만 한 번."""
    global _GAIN
    record = None
    with _LOCK:
        if _GAIN is None:
            _GAIN, record = _resolve()
        value = _GAIN
    if record is not None:
        _save(record)
    return value


def reset_for_tests():
    """프로세스 값을 비움 — 시험마다 처음부터 (conftest)."""
    global _GAIN
    with _LOCK:
        _GAIN = None
