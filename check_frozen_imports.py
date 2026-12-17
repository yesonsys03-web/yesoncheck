"""빌드된 앱에 실행 중 필요한 파이썬 모듈이 모두 들어 있는지 검사합니다.

빌드 환경(소스)에서 앱이 쓰는 경로를 실제로 실행해 불러온 모듈을 모은 뒤,
빌드된 앱 안에 같은 모듈이 있는지 대조합니다. PyInstaller가 정적 분석으로 놓친 모듈
(예: setuptools 내부의 jaraco.collections)이 있으면 앱이 실행 중에 "No module named ..."로
실패하므로 빌드 단계에서 잡습니다.

실행하는 경로:
- yesoncheck 소스에 있는 모든 import (함수 안의 지연 import 포함 — `from yesoncheck import X`의 X 모듈도)
- PaddleOCR 생성 + 인식 (앱의 King 모드 설정, 모델이 없으면 ~/.paddleocr에 내려받음)
- paddle 3.0 입력 크기 변화 버그 회피(yesoncheck.workers.guard_paddle_buffer_growth)가 통하는지
- PySceneDetect 씬 감지 (임시 합성 영상)
- 애니매틱2: TensorFlow + TransNetV2 씬 감지 (합성 3샷 영상, 씬 시작 [0, 30, 60]이어야 함).
  TensorFlow나 가중치(vendor/transnetv2-weights)가 빌드 환경에 없으면 검사 실패
- 이미지 시퀀스: TGA(RLE)·EXR 프레임 한 장씩 디코딩 (yesoncheck.sequence_source.decode_frame, 메모리에서 만든 작은 프레임).
  이 환경의 cv2에 OpenEXR 코덱이 꺼져 있으면 EXR은 건너뛰고 TGA만 확인 (빌드는 실패시키지 않고, 건너뛴 사실을 결과 줄에 적음).
  PIL 이미지 플러그인(PIL.TgaImagePlugin 등)은 지연 import라 소스 import만으로는 쓰인 모듈에 안 잡히므로, 실제로 디코딩해서 앱에 있는지 대조함
- 스크린샷 파일: 작은 QImage 한 장을 앱의 JPG 작성기(yesoncheck.screenshot_encode.jpeg_bytes — Pillow JPEG, 품질 95·4:4:4)로 만들고 다시 열어
  크기를 대조함 — PIL.JpegImagePlugin도 지연 import라 실제로 만들어야 쓰인 모듈에 잡힘
- 네이티브 재생(macOS 빌드마다 — Apple Silicon·Intel 모두): 번들 ffmpeg(vendor/ffmpeg/<machine>)로 만든 4K ProRes 4444 6장 클립을
  yesoncheck.mac_native_source.NativeVTCapture (VideoToolbox → IOSurface 32BGRA)로 3장 읽음 — PyObjC(objc·AVFoundation·CoreMedia·Quartz …)를
  import만이 아니라 실제로 써서 그 모듈이 앱에 있는지 대조함. 이어서 같은 클립으로 빠른 탐색 부품(yesoncheck.mac_seek_fetcher — AVPlayer)을
  만들어 준비시키고 2번·1번 프레임을 꺼내 번호를 대조함(결과 줄의 fast_seek=ok). Windows는 건너뛰고 건너뛴 사실을 결과 줄에 적음 (Windows 빌드에는 PyObjC가
  없음 — PyObjC는 Mac 두 lock에만)

사용법: python check_frozen_imports.py <앱 번들(.app) 또는 Windows 앱 폴더(dist\\YesonCheck_Autocut)>
누락이 하나라도 있으면 목록을 출력하고 종료 코드 1로 끝납니다.
"""

import ast
import contextlib
import glob
import importlib
import os
import platform
import plistlib
import subprocess
import sys
import sysconfig
import tempfile
import zipfile

# Windows cv2 휠은 OpenEXR 코덱이 기본으로 꺼져 있고 이 값은 cv2를 불러오기 전에 정해 두는 것이 안전하다. exercise_app()은
# 소스의 import를 이름 순서로 불러서 cv2가 yesoncheck보다 먼저 불려 yesoncheck/__init__.py가 정하기에는 늦으므로, 여기서 맨 먼저 정함
os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))

SITE_DIRS = {os.path.realpath(sysconfig.get_paths()[k]) for k in ("purelib", "platlib")}
STDLIB_DIR = os.path.realpath(sysconfig.get_paths()["stdlib"])

# 앱에 없어도 되는 모듈: 불러오는 쪽이 ImportError를 처리함 (이유를 반드시 적을 것)
OPTIONAL_MODULES = {
    "Cython._shared": "setuptools/command/build_ext.py가 Cython을 try/except로 시도, 없으면 distutils판 사용",
    "_shared": "Cython._shared와 같은 파일 (위와 동일)",
}


def spec_excludes():
    """YesonCheck_Autocut.spec의 Analysis(excludes=[...]) 목록을 읽습니다."""
    with open(os.path.join(PROJECT_ROOT, "YesonCheck_Autocut.spec"), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Analysis":
            for kw in node.keywords:
                if kw.arg == "excludes":
                    return set(ast.literal_eval(kw.value))
    raise SystemExit("spec에서 Analysis(excludes=...)를 찾지 못했습니다")


class BlockExcluded:
    """spec에서 제외한 모듈은 빌드된 앱처럼 소스 실행에서도 import 실패로 만듭니다."""

    def __init__(self, names):
        self.names = names

    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in self.names:
            raise ModuleNotFoundError(f"No module named '{fullname}' (spec excludes)", name=fullname)
        return None


def source_imports():
    """yesoncheck 패키지 소스의 모든 절대 import 모듈 이름을 모읍니다.

    `from yesoncheck import X`에서 X가 이 패키지의 모듈 파일(yesoncheck/X.py)이면 yesoncheck.X도 넣음: 함수 안의 지연 import
    (player_playback의 `from yesoncheck import mac_native_source`)는 그 함수가 돌지 않으면 X를 불러오지 않아 '실행에 쓰인 모듈'에
    안 잡히고, 앱에 빠져도 모른다. 모듈이 아닌 이름(상수 등)은 넣지 않음."""
    package = os.path.join(PROJECT_ROOT, "yesoncheck")
    names = set()
    for path in glob.glob(os.path.join(package, "*.py")):
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names.add(node.module)
                if node.module == "yesoncheck":
                    names.update(f"yesoncheck.{alias.name}" for alias in node.names
                                 if os.path.isfile(os.path.join(package, f"{alias.name}.py")))
    return sorted(names)


def pyobjc_modules():
    """PyObjC 모듈 이름(AppKit·Quartz …) — 소스는 이것들을 import 문이 아니라 mac_pyobjc.prefetch의 importlib.import_module(글자 이름)로만
    부르므로 source_imports()에 잡히지 않는다(그러면 MAC_REQUIRED 가드가 볼 '건너뛴 줄'이 생기지 않음). 이름 묶음(PYOBJC_NAMES)의 모듈들 —
    VideoToolbox 래퍼는 빼고(선택 모듈: 빌드에 넣지 않음, 없으면 ctypes — mac_native_source._hardware_decode_supported)."""
    from yesoncheck.mac_pyobjc import PYOBJC_NAMES  # 표준 라이브러리만 쓰는 모듈 (PyObjC 없는 Windows에서도 불림)

    return sorted({module for groups in PYOBJC_NAMES.values() for module in groups} - {"VideoToolbox"})


EXR_SKIPPED = "exr 건너뜀 (이 cv2는 OpenEXR 코덱 비활성)"


def exercise_sequence_decode():
    """이미지 시퀀스 프레임을 TGA·EXR 한 장씩 앱의 디코더(sequence_source.decode_frame)로 읽어 봅니다. 읽은 확장자 목록을 돌려줌.

    PIL은 이미지 플러그인(TgaImagePlugin 등)을 처음 쓸 때 지연 import하므로, 실제로 디코딩하지 않으면 그 모듈이
    '실행에 쓰인 모듈'에 안 잡혀 빌드된 앱에 빠져도 모른다. 여기서 읽으면 쓰인 모듈에 올라 main()이 앱 안에 있는지 대조한다.
    EXR은 cv2의 EXR 인코더·디코더가 이 환경의 cv2에 있는지 확인 (cv2는 앱에 같은 휠로 들어감). 이 cv2에 OpenEXR 코덱이 꺼져
    있으면(sequence_source.exr_supported()가 False) EXR은 건너뛰고 TGA만 확인함 — EXR은 이 빌드의 필수가 아니므로 빌드를 실패시키지
    않지만, 건너뛴 사실을 돌려주는 목록에 적음 ("exr 건너뜀 …"; main()이 그대로 출력).
    디코더가 내는 오류는 잡지 않고 그대로 올림 (스택 트레이스째 검사 실패). 부르기 전에 PROJECT_ROOT가 sys.path에 있어야 함.
    """
    import io

    # sequence_source를 cv2보다 먼저 불러야 함: 환경 변수 OPENCV_IO_ENABLE_OPENEXR을 cv2를 불러오기 전에 정함
    from yesoncheck import sequence_source

    import cv2
    import numpy as np
    from PIL import Image

    decoded = []
    tga = io.BytesIO()
    Image.new("RGB", (8, 4), (10, 200, 30)).save(tga, format="TGA", compression="tga_rle")  # 앱의 시퀀스 TGA처럼 RLE
    frame = sequence_source.decode_frame(tga.getvalue(), "tga")
    if frame.shape != (4, 8, 3) or tuple(frame[0, 0]) != (30, 200, 10):  # BGR
        raise SystemExit(f"TGA 프레임 디코딩 결과가 다릅니다: 모양 {frame.shape}, 첫 픽셀 {tuple(frame[0, 0])} (기대 (4, 8, 3), (30, 200, 10))")
    decoded.append("tga")

    if not sequence_source.exr_supported():
        decoded.append(EXR_SKIPPED)
        return decoded
    ok, exr = cv2.imencode(".exr", np.full((4, 8, 3), (0.0, 1.0, 2.0), np.float32))
    if not ok:
        raise SystemExit("이 환경의 cv2가 EXR을 인코딩하지 못합니다 (OpenEXR 지원 확인 필요)")
    frame = sequence_source.decode_frame(exr.tobytes(), "exr")
    if frame.shape != (4, 8, 3) or tuple(frame[0, 0]) != (0, 255, 255):  # 0~1 밖의 값은 잘라내기만 함
        raise SystemExit(f"EXR 프레임 디코딩 결과가 다릅니다: 모양 {frame.shape}, 첫 픽셀 {tuple(frame[0, 0])} (기대 (4, 8, 3), (0, 255, 255))")
    decoded.append("exr")
    return decoded


SCREENSHOT_JPEG_LABEL = "스크린샷 JPG"
SCREENSHOT_JPEG_SIZE = (32, 16)  # (너비, 높이) — 작은 그림이면 충분(작성기·플러그인이 앱에 있는지)
SCREENSHOT_JPEG_COLOR = (200, 40, 30)  # 칠하는 색 (R, G, B) — 다시 읽은 첫 픽셀이 이 근처여야 함
SCREENSHOT_JPEG_TOLERANCE = 6  # 품질 95 단색의 JPEG 오차 여유


def exercise_screenshot_jpeg():
    """스크린샷 파일을 만드는 길(screenshot_encode.jpeg_bytes — Pillow JPEG 작성기)을 작은 QImage 한 장으로 실행합니다. 결과 글
    ("스크린샷 JPG 32×16 n바이트")을 돌려줌 — main()이 결과 줄에 그대로 넣음.

    PIL은 JPEG 플러그인(PIL.JpegImagePlugin)도 처음 쓸 때 지연 import하므로, 실제로 만들어야 '실행에 쓰인 모듈'에 올라 앱 안에 있는지
    대조된다. 만든 바이트를 다시 열어 JPEG·크기·첫 픽셀 색이 다르면 SystemExit. 작성기가 내는 오류는 잡지 않고 그대로 올림 (스택
    트레이스째 검사 실패). 부르기 전에 PROJECT_ROOT가 sys.path에 있어야 함.
    """
    import io

    from PIL import Image
    from PyQt5.QtGui import QColor, QImage

    from yesoncheck import screenshot_encode

    width, height = SCREENSHOT_JPEG_SIZE
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor(*SCREENSHOT_JPEG_COLOR))
    data = screenshot_encode.jpeg_bytes(image)
    if not data.startswith(b"\xff\xd8"):
        raise SystemExit(f"스크린샷 JPG가 JPEG 머리로 시작하지 않습니다: 앞 바이트 {data[:8]!r}")
    with Image.open(io.BytesIO(data)) as shot:
        shot_format, size, first = shot.format, shot.size, shot.convert("RGB").getpixel((0, 0))
    off = max(abs(a - b) for a, b in zip(first, SCREENSHOT_JPEG_COLOR))
    if shot_format != "JPEG" or size != (width, height) or off > SCREENSHOT_JPEG_TOLERANCE:
        raise SystemExit(f"스크린샷 JPG를 다시 읽은 결과가 다릅니다: 형식 {shot_format}, 크기 {size}, 첫 픽셀 {first} "
                         f"(기대 JPEG, {(width, height)}, {SCREENSHOT_JPEG_COLOR} ± {SCREENSHOT_JPEG_TOLERANCE})")
    return f"{SCREENSHOT_JPEG_LABEL} {width}×{height} {len(data)}바이트"


NATIVE_SKIPPED = "네이티브 디코드 건너뜀 (macOS 아님)"
NATIVE_CLIP_SIZE = (3840, 2160)  # (너비, 높이) — UHD: 게이트는 크기를 보지 않지만 가장 무거운 실사용 디코드(큰 IOSurface)로 확인
NATIVE_CLIP_FRAMES = 6  # 검사 클립의 장 수
NATIVE_READ_FRAMES = 3  # NativeVTCapture로 읽는 장 수
NATIVE_MIN_STD = 10  # testsrc2는 알록달록해 채널별 표준 편차가 큼 — 가장 큰 것도 이 값 이하면 빈(한 색) 프레임으로 봄


def vendored_ffmpeg_dir():
    """앱에 넣는 정적 ffmpeg·ffprobe 폴더 vendor/ffmpeg/<platform.machine()> (fetch_ffmpeg.sh가 받음 — CI는 빌드 전에 받음)."""
    return os.path.join(PROJECT_ROOT, "vendor", "ffmpeg", platform.machine())


@contextlib.contextmanager
def vendored_ffmpeg_on_path():
    """번들 ffmpeg 폴더를 PATH 맨 앞에 둔 동안 — 번들 ffmpeg 경로를 내줌. movie_pipe_source.probe_movie는 소스 환경에서 ffprobe를
    PATH에서 찾으므로(external_tools.tool_path → shutil.which) 이렇게 해야 번들 ffprobe로 probe함. ffmpeg·ffprobe 중 하나라도 없거나,
    PATH를 바꿨는데도 앱 코드(movie_pipe_source.ffprobe_path — probe_movie가 읽는 이름)가 다른 ffprobe를 고르면 SystemExit: PATH의
    다른 ffmpeg로 조용히 대신하지 않음. 끝나면(실패해도) PATH를 되돌림."""
    from yesoncheck import movie_pipe_source

    folder = vendored_ffmpeg_dir()
    tools = {name: os.path.join(folder, name) for name in ("ffmpeg", "ffprobe")}
    for name, path in tools.items():
        if not os.path.isfile(path):
            raise SystemExit(f"네이티브 디코드 검사에 쓸 번들 {name}이(가) 없습니다: {path} (./fetch_ffmpeg.sh로 받으세요 — PATH의 다른 {name}로 대신하지 않음)")
    saved = os.environ.get("PATH")
    os.environ["PATH"] = folder + (os.pathsep + saved if saved else "")
    try:
        found = movie_pipe_source.ffprobe_path()
        if os.path.realpath(found) != os.path.realpath(tools["ffprobe"]):
            raise SystemExit(f"PATH 맨 앞에 번들 폴더({folder})를 뒀는데도 앱 코드가 다른 ffprobe를 골랐습니다: {found}")
        yield tools["ffmpeg"]
    finally:
        if saved is None:
            os.environ.pop("PATH", None)
        else:
            os.environ["PATH"] = saved


def make_native_clip(ffmpeg, path):
    """네이티브 게이트를 통과하는 클립을 path에 만듦: 4K ProRes 4444(ap4h — 디코더는 yuv444p12le로 보고) bt709 태그, NATIVE_CLIP_FRAMES장,
    ffmpeg의 testsrc2(글꼴 없이 그리는 알록달록한 시험 화면). 시험용 클립 공장(tests/prores_clips.py)은 쓰지 않음 — 빌드 검사는 tests/를
    불러오지 않는다. ffmpeg가 실패하면 명령·stderr째 SystemExit."""
    width, height = NATIVE_CLIP_SIZE
    command = [ffmpeg, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate=24",
               "-frames:v", str(NATIVE_CLIP_FRAMES), "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuv444p10le",
               "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", path]
    proc = subprocess.run(command, capture_output=True, check=False)
    if proc.returncode != 0:
        raise SystemExit(f"번들 ffmpeg로 네이티브 디코드 검사 클립을 만들지 못했습니다 (종료 코드 {proc.returncode})\n"
                         f"명령: {command}\n{proc.stderr.decode('utf-8', 'replace')}")


def native_frame_problem(ok, frame, index):
    """NativeVTCapture의 index번째 read() 결과가 기대와 다르면 그 이유 한 줄, 맞으면 None. 기대: 4K (높이, 너비, 4) uint8 BGRX이고,
    표면 전체의 IOSurface 손잡이(frame_handles.whole_surface_handle — 32BGRA 표면을 복사 없이 씌운 뷰)가 있고 그 번호가 index이며,
    그림이 한 색이 아님(testsrc2 — 빈 표면을 거름)."""
    import numpy as np

    from yesoncheck.frame_handles import whole_surface_handle

    width, height = NATIVE_CLIP_SIZE
    if not ok or frame is None:
        return f"{index}번째 read()가 프레임을 주지 않았습니다 ({ok}, {frame!r})"
    if frame.shape != (height, width, 4) or frame.dtype != np.uint8:
        return f"{index}번째 프레임의 모양·형이 {frame.shape} {frame.dtype}입니다 (기대 ({height}, {width}, 4) uint8)"
    handle = whole_surface_handle(frame)
    if handle is None:
        return f"{index}번째 프레임에 IOSurface 표면 전체의 손잡이가 없습니다 (frame_handles.whole_surface_handle이 None — 복사본이거나 조각)"
    if handle.index != index:
        return f"{index}번째 프레임의 번호(PTS)가 {handle.index}입니다"
    # 채널마다의 표준 편차 중 가장 큰 값: 한 색(어느 색이든)이면 셋 다 0. 8칸마다 한 점이면 충분 (4K 전체를 실수로 바꾸면 수백 MB)
    sample = np.asarray(frame)[::8, ::8, :3].reshape(-1, 3).astype(np.float32)
    spread = float(sample.std(axis=0).max())
    if spread <= NATIVE_MIN_STD:
        return f"{index}번째 프레임이 거의 한 색입니다 (채널별 표준 편차 최대 {spread:.1f} ≤ {NATIVE_MIN_STD} — testsrc2는 알록달록해야 함)"
    return None


def exercise_native_decode():
    """macOS면(Apple Silicon·Intel 모두) 네이티브 재생 경로(VideoToolbox → IOSurface 32BGRA, yesoncheck.mac_native_source.NativeVTCapture)를 실제로 돌림.
    결과 줄(main()이 그대로 출력)을 돌려줌: "네이티브 디코드: VideoToolbox 3장 3840×2160 32BGRA (hw=yes|no|?), fast_seek=ok (<준비 ms>)" —
    3장을 읽은 뒤 같은 캡처로 빠른 탐색 부품도 돌려 봄(exercise_fast_seek).

    소스 import(source_imports)가 PyObjC 모듈(objc·AVFoundation·CoreMedia·Foundation·Quartz)을 불러오기는 하지만, 그것만으로는 네이티브
    재생이 실제로 거치는 길(_pyobjc의 메타데이터 등록·AVAssetReader·CVPixelBuffer 잠금·IOSurface 손잡이)이 이 빌드 환경에서 도는지,
    그 길이 지연으로 부르는 모듈까지 앱에 있는지 모른다(스펙 §5.9) — 그래서 번들 ffmpeg로 임시 폴더에 4K 4444 클립을 만들어
    (make_native_clip) probe → 네이티브 게이트 확인 → NativeVTCapture로 NATIVE_READ_FRAMES장을 읽고(native_frame_problem) release한다.
    실행 조건은 sys.platform == "darwin"뿐 — 칩은 가리지 않음(Intel Mac도 VideoToolbox로 ProRes를 디코드하고 그 빌드에 PyObjC가 있음;
    하드웨어 디코드는 보통 hw=no). macOS가 아니면(Windows — PyObjC가 없는 빌드) NATIVE_SKIPPED를 돌려줌. 틀린 결과·게이트 음성·번들
    ffmpeg 없음은 SystemExit, 캡처가 내는 오류(NativeCaptureError — PyObjC 없음 등)는 잡지 않고 그대로 올림 (스택 트레이스째 검사 실패).
    부르기 전에 PROJECT_ROOT가 sys.path에 있어야 함."""
    if sys.platform != "darwin":
        return NATIVE_SKIPPED
    from yesoncheck import mac_native_gate, mac_native_source, movie_pipe_source

    width, height = NATIVE_CLIP_SIZE
    with tempfile.TemporaryDirectory() as tmp, vendored_ffmpeg_on_path() as ffmpeg:
        path = os.path.join(tmp, "native_4k_4444.mov")
        make_native_clip(ffmpeg, path)
        probe = movie_pipe_source.probe_movie(path)
        reason = mac_native_gate.native_ineligible_reason(probe)
        if reason is not None:
            raise SystemExit(f"네이티브 디코드 검사 클립이 네이티브 게이트를 통과하지 못했습니다 — {reason}: {probe}")
        capture = mac_native_source.NativeVTCapture(path, probe)
        try:
            for index in range(NATIVE_READ_FRAMES):
                ok, frame = capture.read()
                problem = native_frame_problem(ok, frame, index)
                if problem:
                    raise SystemExit(f"네이티브 디코드(VideoToolbox) 결과가 다릅니다: {problem}")
            hw = mac_native_source.HW_LABELS[capture.hardware_decode_supported]  # 열기 기록 줄의 hw=와 같은 낱말
            ready_ms = exercise_fast_seek(capture)
        finally:
            capture.release()
    return f"네이티브 디코드: VideoToolbox {NATIVE_READ_FRAMES}장 {width}×{height} 32BGRA (hw={hw}), fast_seek=ok ({ready_ms:.0f}ms)"


FAST_SEEK_FRAMES = (2, 1)  # 빠른 탐색 부품으로 꺼내는 번호 — 뒤로 가는 이동(앱의 부품이 맡는 길)
RUN_LOOP_STEP_S = 0.01  # 부품이 준비되기를 기다리며 메인 런 루프를 한 번에 돌리는 시간


def run_main_loop(seconds):
    """메인 런 루프(NSRunLoop)를 seconds 동안 돌림 — 부품(AVPlayerItem)이 ReadyToPlay가 되려면 한 번은 돌아야 함(앱에서는 Qt 루프가 줌)."""
    import Foundation

    Foundation.NSRunLoop.currentRunLoop().runUntilDate_(Foundation.NSDate.dateWithTimeIntervalSinceNow_(seconds))


def exercise_fast_seek(capture):
    """빠른 탐색 부품(yesoncheck.mac_seek_fetcher — AVPlayer + AVPlayerItemVideoOutput)을 그 캡처로 만들어(new_seek_fetcher) 준비될 때까지
    메인 런 루프를 돌리고(부품이 스스로 mac_seek_fetcher.READY_TIMEOUT_S 뒤 failed), FAST_SEEK_FRAMES의 프레임을 꺼내 번호·모양·손잡이를
    대조(native_frame_problem)한 뒤 닫음. 준비 ms(부품의 ready_ms)를 돌려줌. 부품은 이 함수 안의 지연 import·PyObjC 이름(AVPlayer 등)을
    쓰므로 실제로 돌려야 그 모듈들이 '실행에 쓰인 모듈'에 잡힘. 준비 실패·틀린 프레임은 SystemExit, fetch의 오류(SeekFetchError)는 그대로 올림."""
    fetcher = capture.new_seek_fetcher()
    try:
        while fetcher.state() == "pending":
            run_main_loop(RUN_LOOP_STEP_S)
        state = fetcher.state()
        if state != "ready":
            raise SystemExit(f"빠른 탐색 부품이 준비되지 않았습니다 (상태 {state}): {fetcher.reason}")
        for index in FAST_SEEK_FRAMES:
            problem = native_frame_problem(True, fetcher.fetch(index), index)
            if problem:
                raise SystemExit(f"빠른 탐색 부품(AVPlayer)이 꺼낸 프레임이 다릅니다: {problem}")
        return fetcher.ready_ms
    finally:
        fetcher.close()


MAC_REQUIRED = ("AppKit",)  # Mac 앱이 꼭 쓰는 모듈 — '폴더 열기'의 기본 열기 창(yesoncheck.mac_open_panel → mac_pyobjc.prefetch의 지연 import)


def mac_required_missing(skipped, platform=None):
    """건너뛴 선택 모듈 줄(`이름 (사유)`) 가운데 Mac 앱이 꼭 쓰는 것 — macOS 빌드에서만 봄 (Windows 빌드에는 PyObjC가 없어 건너뛰는 것이 맞음).

    지연 import는 빌드 환경에 그 모듈이 없어도 '선택 모듈'로 조용히 넘어감 — 그러면 앱에도 들어가지 않아 단추를 눌러야 드러남.
    """
    if (platform or sys.platform) != "darwin":
        return []
    return [line for line in skipped if line.split(" ", 1)[0] in MAC_REQUIRED]


MAC_BUNDLE_DATA = (os.path.join("decoder_warmup", "h264_warmup.mov"),)  # Mac 앱이 꼭 가져야 하는 데이터 파일 — H.264 디코더 미리 깨우기 클립(spec)


def bundle_data_missing(files, platform=None):
    """frozen_contents의 파일 목록(normcase한 상대 경로)에 없는 꼭 필요한 데이터 파일 — macOS 앱만 봄 (Windows 빌드에는 넣지 않음).

    지금은 H.264 미리 깨우기 클립 하나: 빠지면 깨우기가 실패 기록만 남기고 넘어가(최적화일 뿐) 빌드 앱에서 조용히 느려지므로 여기서 잡음."""
    if (platform or sys.platform) != "darwin":
        return []
    return [name for name in map(os.path.normcase, MAC_BUNDLE_DATA) if name not in files]


def exercise_app():
    """앱이 실행 중에 거치는 경로를 소스 환경에서 실행합니다."""
    sys.path.insert(0, PROJECT_ROOT)
    sys.meta_path.insert(0, BlockExcluded(spec_excludes()))
    skipped = []
    for name in source_imports() + pyobjc_modules():
        try:
            importlib.import_module(name)
        except ImportError as exc:
            # 앱이 부르지 않는 함수 안의 선택 import(transnetv2_model.predict_video의 ffmpeg 등)는 건너뜀 (목록은 출력함).
            # TensorFlow는 여기서 건너뛰어도 아래 애니매틱2 실행에서 다시 불러 실패가 드러남
            skipped.append(f"{name} ({exc})")
    required = mac_required_missing(skipped)
    if required:
        raise SystemExit("Mac 앱이 꼭 쓰는 모듈이 빌드 환경에 없습니다 (앱에도 들어가지 않음): " + ", ".join(required))

    frame_formats = exercise_sequence_decode()  # 가볍고 PIL 플러그인 누락을 바로 잡으므로 느린 OCR 앞에서
    native = exercise_native_decode()  # 같은 이유로 OCR 앞에서 (macOS는 몇 초, Windows는 건너뜀 한 줄)
    shot = exercise_screenshot_jpeg()  # 가볍고 PIL 플러그인 누락을 바로 잡으므로 OCR 앞에서

    import cv2
    import numpy as np
    from paddleocr import PaddleOCR

    image = np.full((120, 700, 3), 255, np.uint8)
    cv2.putText(image, "Seq 02A_S09 - Panel 6", (15, 80), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 3)
    engine = PaddleOCR(
        use_angle_cls=True, lang="en", show_log=False, use_gpu=False, use_mp=True, total_process_num=2,
        det_db_thresh=0.3, det_db_box_thresh=0.5, rec_batch_num=16, use_space_char=True,
    )
    result = engine.ocr(image, cls=True)
    texts = [line[1][0] for line in (result[0] or [])]
    if not texts:
        raise SystemExit("OCR 실행 결과가 비어 있습니다 (빌드 환경의 PaddleOCR 확인 필요)")

    # 앱의 paddle 3.0 버그 회피(guard_paddle_buffer_growth)가 이 Mac의 paddle에서 통하는지 확인:
    # 새 엔진에 입력 크기(배치·폭)가 여러 번 커지는 순서를 넣음 (회피가 없으면 paddle 3.0.0은 4번째에서 실패)
    from yesoncheck.workers import guard_paddle_buffer_growth

    fresh = PaddleOCR(use_angle_cls=False, lang="en", show_log=False, use_gpu=False, rec_batch_num=16, use_space_char=True)
    guard_paddle_buffer_growth(fresh)
    rec = fresh.text_recognizer
    for batch, width in [(1, 320), (2, 320), (1, 320), (3, 320), (1, 640), (1, 320), (1, 960), (4, 960), (2, 1280)]:
        rec.input_tensor.copy_from_cpu(np.random.rand(batch, 3, 48, width).astype("float32"))
        try:
            rec.predictor.run()
        except RuntimeError as exc:
            raise SystemExit(f"paddle 입력 크기 변화 회피 실패 (배치 {batch}, 폭 {width}): {exc}") from exc
        for output in rec.output_tensors:  # 앱(paddleocr)처럼 실행 후 출력을 읽음
            output.copy_to_cpu()

    from yesoncheck.auto_trim import detect_scene_cuts

    with tempfile.TemporaryDirectory() as tmp:
        video = os.path.join(tmp, "cuts.mp4")
        writer = cv2.VideoWriter(video, cv2.VideoWriter_fourcc(*"mp4v"), 24, (320, 180))
        for i in range(72):
            writer.write(np.full((180, 320, 3), 0 if i < 36 else 255, np.uint8))
        writer.release()
        detect_scene_cuts(video, min_scene_len=5)

    # 애니매틱2(TransNetV2): 앱에 반드시 들어가야 하므로 빌드 환경에 없으면 검사를 실패로 끝냄
    from yesoncheck.smoke_test import THREE_SHOT_STARTS, write_three_shot_clip
    from yesoncheck.transnetv2_detector import detect_scene_cuts_transnetv2, transnetv2_missing

    missing = transnetv2_missing()
    if missing:
        raise SystemExit(f"애니매틱2(TransNetV2)에 필요한 것이 빌드 환경에 없습니다: {missing}")
    with tempfile.TemporaryDirectory() as tmp:
        clip = write_three_shot_clip(os.path.join(tmp, "three_shots.mp4"))
        # 앱(player_base의 애니매틱2 분석)과 같은 설정
        segments = detect_scene_cuts_transnetv2(clip, threshold=0.3, min_scene_len=10,
                                                detect_gradual_transitions=True, post_process_histogram=True)
    cuts = [segment["start_frame"] for segment in segments]
    if cuts != THREE_SHOT_STARTS:
        raise SystemExit(f"TransNetV2 씬 감지 결과가 다릅니다: 씬 시작 {cuts} (기대 {THREE_SHOT_STARTS})")
    return texts, cuts, skipped, frame_formats, native, shot


def frozen_contents(bundle):
    """빌드된 앱의 PYZ·base_library.zip 모듈 이름과 라이브러리 폴더 파일 경로를 모읍니다.

    Mac: <앱>.app (Contents/MacOS/<실행 파일>, Contents/Frameworks)
    Windows: dist\\YesonCheck_Autocut 폴더 (YesonCheck_Autocut.exe, _internal)
    """
    from PyInstaller.archive.readers import CArchiveReader

    if sys.platform == "win32":
        exe = os.path.join(bundle, "YesonCheck_Autocut.exe")
        lib_dir = os.path.join(bundle, "_internal")
    else:
        with open(os.path.join(bundle, "Contents", "Info.plist"), "rb") as fh:
            exe_name = plistlib.load(fh)["CFBundleExecutable"]
        exe = os.path.join(bundle, "Contents", "MacOS", exe_name)
        lib_dir = os.path.join(bundle, "Contents", "Frameworks")
    pkg = CArchiveReader(exe)
    pyz_name = next(n for n in pkg.toc if n.endswith(".pyz"))
    modules = set(pkg.open_embedded_archive(pyz_name).toc)

    with zipfile.ZipFile(os.path.join(lib_dir, "base_library.zip")) as zf:
        for entry in zf.namelist():
            if entry.endswith(".pyc"):
                name = entry[:-4].replace("/", ".")
                modules.add(name[: -len(".__init__")] if name.endswith(".__init__") else name)

    files = set()
    # Mac: 데이터 폴더는 Contents/Resources에 있고 Frameworks에서 심볼릭 링크로 연결됨 → 링크를 따라감
    for root, _dirs, names in os.walk(lib_dir, followlinks=True):
        for name in names:
            files.add(os.path.normcase(os.path.relpath(os.path.join(root, name), lib_dir)))
    return modules, files


_WIN_EXT_DIR_CACHE = []


def win_stdlib_ext_dir():
    """Windows 표준 확장 모듈(.pyd, 예: _ctypes·_socket)이 실제로 있는 폴더.

    `sys.base_prefix\\DLLs`라고 가정하지 않는다: uv 매니지드 파이썬의 venv는
    sys.base_prefix가 실제 설치 경로와 다르게(혹은 다른 표기로) 잡힐 수 있어
    (CI에서 _ctypes 등 13개 표준 확장 모듈이 모두 이 가정으로 위치 계산 실패) 빗나갈 수 있다.
    대신 항상 내장되는 표준 확장 모듈(_socket)의 __file__을 realpath해 그 폴더를 역산한다.
    다른 모듈 경로를 realpath하는 방식과 같은 방법이라 root 비교가 어긋나지 않는다.
    """
    if not _WIN_EXT_DIR_CACHE:
        import _socket
        _WIN_EXT_DIR_CACHE.append(os.path.dirname(os.path.realpath(_socket.__file__)))
    return _WIN_EXT_DIR_CACHE[0]


def module_name_from_path(path):
    """site-packages 아래 모듈 파일 경로 → 그 파일의 실제 모듈 이름 (계산할 수 없으면 None).

    예: …/site-packages/tensorflow/_api/v2/compat/v1/__init__.py → tensorflow._api.v2.compat.v1
    """
    path = os.path.realpath(path)
    for site in SITE_DIRS:
        if path.startswith(site + os.sep):
            stem, ext = os.path.splitext(os.path.relpath(path, site))
            if ext not in (".py", ".pyc"):
                return None
            parts = stem.split(os.sep)
            if parts[-1] == "__init__":
                parts = parts[:-1]
            return ".".join(parts)
    return None


def tensorflow_alias_of(name, file_attr, modules):
    """TensorFlow가 같은 파일을 다른 이름으로도 등록한 모듈이면 앱(PYZ)에 있는 실제 이름, 아니면 None.

    예: tensorflow.compat.v1 → 파일 tensorflow/_api/v2/compat/v1/__init__.py → tensorflow._api.v2.compat.v1.
    tensorflow. 이름공간에만 적용 (다른 패키지의 진짜 누락을 별칭으로 가리지 않게).
    """
    if not name.startswith("tensorflow."):
        return None
    real_name = module_name_from_path(file_attr)
    if real_name and real_name != name and real_name in modules:
        return real_name
    return None


def frozen_location(name, path, is_package_dir=False, debug=None):
    """소스 환경의 모듈 위치를 빌드된 앱 Contents/Frameworks 기준 상대 경로로 바꿉니다.

    경로는 모듈 이름에서 계산합니다 (ppocr.utils.network → <루트>/ppocr/utils/network.py).
    루트가 site-packages 아래면 앱에서도 같은 상대 위치(paddleocr 등)에 있어야 합니다.
    계산할 수 없으면 None.

    debug: None 또는 dict. 계산에 실패했을 때(None 반환) 진단 정보(root, base_prefix,
    win_stdlib_ext_dir 등)를 채워 넣습니다 (호출부가 오류 메시지에 포함시킴).
    """
    path = os.path.realpath(path)
    parts = name.split(".")
    base = os.path.basename(path)
    if is_package_dir:
        rel = os.path.join(*parts)
    elif base.startswith("__init__."):
        rel = os.path.join(*parts, base)
    else:
        rel = os.path.join(*parts[:-1], base)
    if not os.path.normcase(path).endswith(os.path.normcase(os.sep + rel)):
        return None
    root = path[: -len(os.sep + rel)]
    if debug is not None:
        debug["root"] = root
        debug["base_prefix"] = getattr(sys, "base_prefix", None)
    for site in SITE_DIRS:
        if root == site or root.startswith(site + os.sep):
            return os.path.normcase(os.path.normpath(os.path.join(os.path.relpath(root, site), rel)))
    if sys.platform == "win32":
        ext_dir = win_stdlib_ext_dir()
        if debug is not None:
            debug["win_stdlib_ext_dir"] = ext_dir
        if os.path.normcase(root) == os.path.normcase(ext_dir):
            return os.path.normcase(rel)
    if root == os.path.join(STDLIB_DIR, "lib-dynload"):
        return os.path.normcase(os.path.join("lib-dynload", rel))
    if root in (STDLIB_DIR, PROJECT_ROOT):
        return os.path.normcase(rel)
    return None


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    bundle = sys.argv[1]

    baseline = set(sys.modules)  # 인터프리터 시작 시 모듈(.pth 포함)은 앱과 무관
    texts, cuts, skipped, frame_formats, native, shot = exercise_app()
    used = {name: mod for name, mod in sys.modules.items() if name not in baseline and mod is not None}

    modules, files = frozen_contents(bundle)
    missing = []
    # 데이터 파일: 검사하는 묶음이 Mac 앱(.app — frozen_contents가 Mac에서 읽는 Contents/Info.plist)일 때만
    # (Mac에서 frozen_contents가 이미 Info.plist를 요구함 — 진짜 Mac 빌드에서는 늘 참)
    mac_bundle = os.path.isfile(os.path.join(bundle, "Contents", "Info.plist"))
    missing += [f"{name} (앱에 데이터 파일 없음 — tools/make_h264_warmup_clip.py·spec)"
                for name in bundle_data_missing(files, platform="darwin" if mac_bundle else "other")]
    aliases = []  # (이름, 앱에 있는 실제 이름) — 별칭으로 통과시킨 모듈은 모두 출력함
    for name, mod in sorted(used.items()):
        # 별칭 등록(requests.packages.urllib3 → urllib3 등)은 같은 객체가 실제 이름으로 검사되므로 건너뜀
        # (paddle._C_ops처럼 __name__만 바뀐 실제 모듈은 객체가 달라 계속 검사됨)
        real_name = getattr(mod, "__name__", name)
        if real_name != name and used.get(real_name) is mod:
            continue
        if name in sys.builtin_module_names or name in modules or name in OPTIONAL_MODULES or name == "__mp_main__":
            continue
        # distutils는 앱에서 setuptools의 내장판(setuptools._distutils)으로 연결됨
        if name.split(".")[0] == "distutils" and "setuptools._distutils" + name[len("distutils"):] in modules:
            continue
        file_attr = getattr(mod, "__file__", None)
        if file_attr is None:
            pkg_paths = list(getattr(mod, "__path__", None) or [])
            if not pkg_paths:
                # 파일 없이 실행 중 만들어지는 모듈(cv2.aruco, _cython_3_x, six.moves 등) → 부모가 제공
                continue
            # 네임스페이스 패키지: 하위 모듈이 PYZ에 있거나 같은 폴더가 앱에 있으면 충분
            if any(m.startswith(name + ".") for m in modules):
                continue
            rel_dirs = [frozen_location(name, p, is_package_dir=True) for p in pkg_paths]
            if any(r and any(f.startswith(r + os.sep) for f in files) for r in rel_dirs):
                continue
            missing.append(f"{name} (네임스페이스 패키지 {pkg_paths})")
            continue
        debug = {}
        rel = frozen_location(name, file_attr, debug=debug)
        if rel is None or rel not in files:
            # 같은 파일이 다른 이름으로도 등록된 TensorFlow 모듈 (tensorflow.compat.v1 ↔ 실제 파일
            # tensorflow/_api/v2/compat/v1/__init__.py): 파일 경로가 가리키는 실제 이름이 앱(PYZ)에 있으면 됨
            alias_of = tensorflow_alias_of(name, file_attr, modules)
            if alias_of:
                aliases.append((name, alias_of))
                continue
        if rel is None:
            detail = ", ".join(f"{k}={v}" for k, v in debug.items())
            missing.append(f"{name} (앱 안 위치를 계산할 수 없음: {file_attr} [{detail}])")
        elif rel not in files:
            missing.append(f"{name} (앱에 {rel} 없음)")

    print(f"앱 경로 실행: OCR 결과 {texts}, 애니매틱2(TransNetV2) 씬 시작 {cuts}, 시퀀스 프레임 디코딩 {frame_formats}, {native}, "
          f"{shot}, 사용 모듈 {len(used)}개")
    if aliases:
        print(f"TensorFlow 별칭 모듈 {len(aliases)}개 (같은 파일이 앱에는 실제 이름으로 들어 있어 통과):")
        for name, real_name in aliases:
            print(f"  {name} → {real_name}")
    if skipped:
        print(f"소스 환경에도 없어 건너뛴 선택 모듈 {len(skipped)}개:")
        for line in skipped:
            print(f"  {line}")
    if missing:
        print(f"빌드된 앱에 없는 모듈 {len(missing)}개 (실행 중 'No module named' 오류 가능):")
        for line in missing:
            print(f"  {line}")
        return 1
    print("통과: 실행에 쓰인 모듈이 모두 앱에 들어 있습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
