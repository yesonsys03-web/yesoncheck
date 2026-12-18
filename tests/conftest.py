"""pytest 공통 설정: 프로젝트 루트를 import 경로에, Qt는 화면 없이, ffmpeg는 저장소의 정적 빌드."""

import os
import platform
import sys

# Windows cv2 휠은 OpenEXR 코덱이 기본으로 꺼져 있음: cv2를 어떤 시험 모듈이 먼저 불러오든 그 전에 정해 둔다
os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# 개발자 셸에 GL 토글이 남아 있으면 모든 플레이어 시험이 offscreen+GL로 돌아 버림 — 시험은 늘 기본 규칙에서 시작
os.environ.pop("YESONCHECK_VIEWPORT", None)
os.environ.pop("YESONCHECK_MOVIE_SOURCE", None)
# 프레임 캐시 토글은 pop이 아니라 ring으로 고정: 기존 탐색 시험이 8장 링의 재시작 지점을 단언하므로 전체 보관(auto 기본)이면 깨진다.
# 전체 보관을 시험하는 쪽이 YESONCHECK_FRAME_CACHE=auto를 명시해 켠다
os.environ["YESONCHECK_FRAME_CACHE"] = "ring"
os.environ.pop("YESONCHECK_VIDEO_ITEM", None)
os.environ.pop("YESONCHECK_SHOT_HOST", None)  # 스크린샷 틀 그릇 탈출구 — 시험은 늘 auto에서 시작
os.environ.pop("YESONCHECK_JOB_SCAN_THREADS", None)  # job 목록 스레드 수 — 시험은 기본(함께 읽기)에서 시작, 차례로 읽기는 시험이 명시
# 네이티브 재생 토글도 pop이 아니라 off로 고정: 게이트가 HDR이 아닌 모든 ProRes·모든 Mac으로 넓어져(auto = darwin이면 켬) 지우기만 하면
# Mac에서 기존 플레이어 시험의 작은(320×180) ProRes 클립이 VideoToolbox로 열려 파이프·cv2 단언이 깨진다. 네이티브를 겨누는 시험이
# YESONCHECK_MAC_NATIVE=on을 명시하거나 native_wanted를 바꿔치기해 켠다
os.environ["YESONCHECK_MAC_NATIVE"] = "off"
# 색 변환 토글도 off로 고정: 켜 두면(auto + prefs) 기존 시험의 그리기에 셰이더·LUT가 끼어든다. 색 변환을 보는 시험이 delenv하거나 on을 명시한다
os.environ["YESONCHECK_MAC_COLOR"] = "off"
# 빠른 탐색 토글도 off로 고정 (YESONCHECK_MAC_NATIVE와 같은 까닭): 기본이 켬이라 지우기만 하면 Mac에서 네이티브로 연 기존 시험의 캡처에 영상을
# 열 때마다 부품(AVPlayer)이 붙어 탐색 길·스레드가 바뀐다. 빠른 탐색 설정을 보는 시험(tests/test_mac_fast_seek_settings.py)이 지우거나 on·off를 명시한다
os.environ["YESONCHECK_MAC_FAST_SEEK"] = "off"
# 4K H.264 메모리 토글도 off로 고정 (빠른 탐색과 같은 까닭): 기본이 켬(20%)이라 지우기만 하면 Mac에서 네이티브로 연 기존 시험의 클립에 보관·채움
# 스레드가 붙는다. 설정을 보는 시험은 픽스처 h264_cache_auto로 auto를 풀고 mac_h264_cache.set_preferred로 비율을 정한다
os.environ["YESONCHECK_MAC_H264_CACHE"] = "off"
# 소리 재생기 토글도 qt로 고정: auto(= macOS면 AVPlayer 소리 재생기)면 기존 시험(QMediaPlayer의 상태·media()·findChildren을 봄)이 Mac에서
# 새 재생기를 만난다. 새 재생기를 보는 시험(tests/test_mac_sound_player.py)이 YESONCHECK_MAC_SOUND를 명시하거나 재생기를 직접 만든다
os.environ["YESONCHECK_MAC_SOUND"] = "qt"
# 화면 언어도 고정: 없으면 app.launch가 OS 언어를 따라(CI 러너는 영어) 글자 표의 언어가 프로세스 전체에서 바뀌고, 화면 글자를
# 단언하는 시험이 기계마다 달라진다. 다른 길(prefs.json·OS 언어)을 보는 시험이 이 변수를 지운다 (tests/test_ui_language.py)
os.environ["YESONCHECK_LANGUAGE"] = "ko"

# fetch_ffmpeg.sh / fetch_ffmpeg_windows.ps1로 받은 정적 ffmpeg를 PATH 맨 앞에 둠
_FFMPEG_DIR = os.path.join(
    ROOT, "vendor", "ffmpeg", "windows" if sys.platform == "win32" else platform.machine()
)
if os.path.isdir(_FFMPEG_DIR):
    os.environ["PATH"] = _FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")

import uuid
from types import SimpleNamespace

import pytest


@pytest.fixture(scope="session")
def qapp():
    from PyQt5.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def dialogs(monkeypatch):
    """QMessageBox·폴더 선택 창을 띄우지 않고 기록한다. folders에 넣어 둔 경로를 차례로 '고른다'.

    messages: 모든 창의 (종류, 제목, 글). questions·warnings·criticals: 그 종류의 글만 차례로.
    question 창의 대답은 기본 Yes — answer_question(QMessageBox.No)로 그 뒤의 대답을 바꿈.
    QMessageBox를 만들어 exec_()로 띄운 창(자세한 글 setDetailedText이 있는 창 등)도 같은 목록에 — 글은 "본문\n\n자세한 글",
    본문과 자세한 글을 따로 보려면 boxes (종류·제목·본문·자세한 글·단추 글자). 그런 창 중 question 아이콘의 창도 대답은
    answer_question으로 정한 값 (나머지는 Ok).
    """
    from PyQt5.QtWidgets import QFileDialog, QInputDialog, QMessageBox

    rec = SimpleNamespace(messages=[], folders=[], questions=[], warnings=[], criticals=[], boxes=[])
    answers = {"question": QMessageBox.Yes}
    texts = {"question": rec.questions, "warning": rec.warnings, "critical": rec.criticals}

    def recorder(kind, answer):
        def fake(parent, title, text, *args, **kwargs):
            rec.messages.append((kind, title, text))
            if kind in texts:
                texts[kind].append(text)
            return answers.get(kind, answer)

        return fake

    def answer_question(answer):
        answers["question"] = answer

    rec.answer_question = answer_question
    monkeypatch.setattr(QMessageBox, "critical", recorder("critical", QMessageBox.Ok))
    monkeypatch.setattr(QMessageBox, "warning", recorder("warning", QMessageBox.Ok))
    monkeypatch.setattr(QMessageBox, "information", recorder("information", QMessageBox.Ok))
    monkeypatch.setattr(QMessageBox, "question", recorder("question", QMessageBox.Yes))
    box_kinds = {QMessageBox.Critical: "critical", QMessageBox.Warning: "warning",
                 QMessageBox.Information: "information", QMessageBox.Question: "question"}

    def box_exec(box):
        kind = box_kinds.get(box.icon(), "other")
        title = box.windowTitle() or box.property("ycTitle") or ""  # macOS의 QMessageBox는 창 제목을 버림
        details = box.detailedText()
        text = f"{box.text()}\n\n{details}" if details else box.text()
        rec.messages.append((kind, title, text))
        rec.boxes.append(SimpleNamespace(kind=kind, title=title, text=box.text(), details=details,
                                         buttons=[button.text() for button in box.buttons()]))
        if kind in texts:
            texts[kind].append(text)
        return answers["question"] if kind == "question" else QMessageBox.Ok

    monkeypatch.setattr(QMessageBox, "exec_", box_exec)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: rec.folders.pop(0) if rec.folders else "")
    # '폴더 열기'의 Mac 창(한 창에서 폴더나 파일 — mac_open_panel.pick_folders_or_files)도 같은 답 목록으로: 진짜 창을 띄우면 시험이 멈춤
    from yesoncheck import mac_open_panel

    monkeypatch.setattr(mac_open_panel, "pick_folders_or_files", lambda title: [rec.folders.pop(0)] if rec.folders else [])

    def no_input(*args, **kwargs):
        raise AssertionError(f"시험 중 입력 창이 열렸습니다: {args[1:3]}")

    monkeypatch.setattr(QInputDialog, "getText", no_input)
    monkeypatch.setattr(QInputDialog, "getItem", no_input)  # 하모니 씬 고르기 창 (sidebar_harmony) — 고르는 시험이 대역을 넣음
    rec.errors = lambda: [m for m in rec.messages if m[0] in ("critical", "warning")]
    return rec


@pytest.fixture
def work_area(tmp_path):
    """작품 폴더를 만들 곳(local)과 그 폴더의 공유 설정용 경로(stored).

    Mac: tmp 폴더 그대로. Windows: CI 시험 공유(YC_TEST_SHARE_ROOT ↔ YC_TEST_UNC, Mac 경로 /Volumes/yc_test).
    """
    if sys.platform != "win32":
        return SimpleNamespace(local=str(tmp_path), stored=str(tmp_path), path_map=None)
    missing = [k for k in ("YC_TEST_SHARE_ROOT", "YC_TEST_UNC") if not os.environ.get(k)]
    if missing:
        pytest.fail(f"CI 시험 공유 환경 변수가 없습니다: {missing}")
    sub = "pytest_" + uuid.uuid4().hex[:8]
    local = os.path.join(os.environ["YC_TEST_SHARE_ROOT"], sub)
    os.makedirs(local)
    path_map = {"version": 1, "shares": [{"mac": "/Volumes/yc_test", "windows": [os.environ["YC_TEST_UNC"]]}]}
    return SimpleNamespace(local=local, stored=f"/Volumes/yc_test/{sub}", path_map=path_map)


def write_test_video(path, frames=24, size=(320, 240)):
    """OpenCV로 짧은 시험 영상 (ASCII 경로 전용: Windows의 cv2.VideoWriter는 한글 경로를 못 씀)."""
    import cv2
    import numpy as np

    os.makedirs(os.path.dirname(path), exist_ok=True)
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 24, size)
    assert writer.isOpened(), f"VideoWriter를 열 수 없습니다: {path}"
    for i in range(frames):
        writer.write(np.full((size[1], size[0], 3), (i * 10) % 255, np.uint8))
    writer.release()
    return path


import subprocess


@pytest.fixture
def make_video():
    """ffmpeg로 시험 영상(영상+소리, H.264) 생성. 한글 경로 가능. video_args: 영상 인코더 인자를 더함 (예: GOP를 짧게 —
    ["-g", "12", "-keyint_min", "12", "-sc_threshold", "0"]; 없으면 예전 명령 그대로)."""
    from yesoncheck import external_tools

    ffmpeg = external_tools.ffmpeg_path()

    def make(path, seconds=2, video_args=()):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        subprocess.run(
            [ffmpeg, "-y", "-v", "error",
             "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=320x240:rate=24",
             "-f", "lavfi", "-i", f"sine=duration={seconds}",
             "-c:v", "libx264", *video_args, "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", path],
            check=True, **external_tools.subprocess_kwargs(),
        )
        return path

    return make


@pytest.fixture(autouse=True)
def _no_mac_mount_map(monkeypatch):
    """(Mac) 이 Mac에서 공유가 붙은 곳(mac_mounts)은 시험마다 비움: launch·실행 시험이 이 Mac의 /etc를 읽지 않게(없는 폴더를
    기준으로) 하고, 시험에서 정한 맵이 다른 시험에 남지 않게."""
    from yesoncheck import mac_mounts, paths

    monkeypatch.setattr(mac_mounts, "DEFAULT_ROOT", os.path.join(ROOT, "tests", "no_such_mac_root"))
    yield
    paths.activate_mount_map(None)


@pytest.fixture(autouse=True)
def _no_real_harmony(monkeypatch):
    """이 기계에 깔린 하모니와 하모니 데이터베이스(/USA_DB)를 시험이 보지 않게 — 사이드바 '하모니로 씬 열기'(sidebar_harmony)는 메뉴를 만들 때마다
    하모니를 찾고, 하모니가 있으면 목록이 바뀐 뒤 데이터베이스를 훑으므로 이 기계에 따라 메뉴 글·찾기가 달라짐. 두 모듈 모두 부를 때 모듈 값을 읽음.
    없는 곳은 일부러 상대 경로: '하모니가 없습니다' 줄의 툴팁(찾아본 곳)이 화면 글자 기준 파일(tests/data/main_window_texts_ko.json)에 적히므로
    저장소를 어디에 두든 같은 글이 되게. Windows의 데이터베이스 뿌리는 MAC_DB_ROOT가 아니라 %SystemDrive%\\USA_DB라 db_root의 드라이브 뿌리도
    없는 곳으로 (path_map_setup.system_drive는 다른 기능도 써서 그대로 둠). 하모니를 겨누는 시험은 이 값을 다시 바꿈
    (tests/test_sidebar_harmony.py의 fake_harmony·fake_db)."""
    import functools

    from yesoncheck import harmony_apps, harmony_scene

    monkeypatch.setattr(harmony_apps, "MAC_INSTALL_ROOT", os.path.join("tests", "no_such_harmony_root"))
    monkeypatch.setattr(harmony_apps, "WINDOWS_ROOT_ENVS", ())
    monkeypatch.setattr(harmony_scene, "MAC_DB_ROOT", os.path.join("tests", "no_such_usa_db"))
    monkeypatch.setattr(harmony_scene, "db_root", functools.partial(harmony_scene.db_root,
                                                                    drive_root=os.path.join("tests", "no_such_system_drive")))


@pytest.fixture(autouse=True)
def _bookmarks_file_in_tmp(monkeypatch, tmp_path_factory):
    """창이 북마크를 사용자의 ~/.yeson_bookmarks.json이 아니라 시험마다 새 임시 파일에서 읽고 쓰게 (끌어다 놓은 폴더가
    진짜 북마크에 남지 않게). 한 시험 안의 여러 창은 같은 파일을 씀."""
    from yesoncheck import bookmarks

    path = str(tmp_path_factory.mktemp("bookmarks") / ".yeson_bookmarks.json")
    monkeypatch.setattr(bookmarks, "default_path", lambda: path)


@pytest.fixture(autouse=True)
def _instances_in_tmp(monkeypatch, tmp_path_factory):
    """창 기록(instances)은 시험마다 새 임시 폴더에 — 사용자의 기록 폴더(~/Library/Caches/YesonCheck/instances,
    %LOCALAPPDATA%\\YesonCheck\\instances)를 건드리지 않게. 환경 변수로 돌리므로 시험이 띄우는 자식 프로세스(app.launch
    등)도 같은 임시 폴더를 씀. 시험이 남긴 이 프로세스의 등록은 지움."""
    from yesoncheck import instances

    monkeypatch.setenv(instances.REGISTRY_DIR_ENV, str(tmp_path_factory.mktemp("instances") / "instances"))
    yield
    instances.unregister()


@pytest.fixture(autouse=True)
def _isolated_prefs_and_decoder_cache(monkeypatch, tmp_path_factory):
    """HOME·USERPROFILE을 시험마다 새 빈 폴더로 — app.launch가 Mac에서 읽는 ~/Library/Application Support/YesonCheck/prefs.json이 개발자의
    진짜 설정이 아니라 없는 파일이 되게 (깨진 파일이면 launch 시험이 대역 없는 창에서 멈추고, playback_decoder가 있으면 시험 결과가 사람마다 달라짐).
    Windows의 expanduser는 USERPROFILE을 봄 — 둘 다. 게이트의 선호 디코더 캐시(프로세스에 하나)도 시험 앞뒤로 기본 videotoolbox로: app.launch가
    prefs를 읽어 정한 값·시험이 set_preferred_decoder로 바꾼 값이 다른 시험(다른 파일)에 남지 않게. 파일마다의 home 픽스처는 이 뒤에 돌아 HOME을 다시 바꿀 뿐 —
    무해. (mac_prefs.prefs_path를 바꿔치지 않는 이유: default_app이 from-import로 묶고 test_default_app이 default_app.prefs_path()를 직접 부름)"""
    from yesoncheck import downscale_filter, mac_color, mac_h264_gain, mac_native_gate, windows_display

    mac_color.reset_for_tests()  # 색 변환 캐시·실패 상태도 시험 앞뒤로 처음(끔)으로
    mac_h264_gain.reset_for_tests()  # H.264 배율의 프로세스 값도 — 캐시(prefs.json)는 아래 새 HOME과 함께 비어 있음
    windows_display.set_preferred(windows_display.DEFAULT_RENDERER)
    downscale_filter.set_preferred(downscale_filter.DEFAULT_FILTER)  # 축소 필터 캐시도 시험 앞뒤로 기본(Linear — 예전 그리기)으로
    home = str(tmp_path_factory.mktemp("home"))
    monkeypatch.setenv("HOME", home)
    monkeypatch.setenv("USERPROFILE", home)
    monkeypatch.setenv("LOCALAPPDATA", home)  # Windows 설정 파일(windows_display)도 진짜 파일이 아니라 없는 파일이 되게 — 깨진 파일이면 launch 시험이 창에서 멈춤
    mac_native_gate.set_preferred_decoder("videotoolbox")
    yield
    mac_native_gate.set_preferred_decoder("videotoolbox")
    mac_color.reset_for_tests()
    windows_display.set_preferred(windows_display.DEFAULT_RENDERER)
    downscale_filter.set_preferred(downscale_filter.DEFAULT_FILTER)


@pytest.fixture(autouse=True)
def _fresh_fast_seek_state():
    """빠른 탐색의 프로세스 캐시(app.load_fast_seek·메뉴가 바꿈)와 실패한 파일 기록을 시험 앞뒤로 처음으로 — 다른 시험에 남지 않게."""
    from yesoncheck import mac_fast_seek

    mac_fast_seek.set_preferred(mac_fast_seek.DEFAULT_ENABLED, mac_fast_seek.SOURCE_DEFAULT)
    mac_fast_seek.clear_failed()
    mac_fast_seek.clear_costs()  # 섞기의 앞으로 고르기 기억(파일마다) — 앞 시험의 결정을 이어받지 않게 (Task 7 고침 2차)
    yield
    mac_fast_seek.set_preferred(mac_fast_seek.DEFAULT_ENABLED, mac_fast_seek.SOURCE_DEFAULT)
    mac_fast_seek.clear_failed()
    mac_fast_seek.clear_costs()


@pytest.fixture(autouse=True)
def _fresh_h264_cache_state():
    """4K H.264 메모리의 프로세스 캐시(app.load_h264_cache·메뉴가 바꿈)를 시험 앞뒤로 처음으로 — 다른 시험에 남지 않게."""
    from yesoncheck import mac_h264_cache, native_frame_store

    mac_h264_cache.set_preferred(mac_h264_cache.DEFAULT_PERCENT, mac_h264_cache.SOURCE_DEFAULT)
    native_frame_store.REGISTRY.reset_for_tests()  # 몫 장부(프로세스에 하나)에 앞 시험의 보관이 남지 않게
    yield
    mac_h264_cache.set_preferred(mac_h264_cache.DEFAULT_PERCENT, mac_h264_cache.SOURCE_DEFAULT)


@pytest.fixture(autouse=True)
def _intel_hardware_default(monkeypatch):
    """4K H.264 메모리의 기본값 판정(Apple Silicon이면 끔)을 시험마다 Intel로 고정 — Apple Silicon 러너·개발 Mac에서도 기존 시험의 '기본 20%'가 같게.
    Apple Silicon·Rosetta·판정 실패를 보는 시험(test_h264_cache_apple_silicon_default)이 _sysctl_int를 다시 바꿈."""
    from yesoncheck import mac_h264_cache

    monkeypatch.setattr(mac_h264_cache, "_sysctl_int", lambda name: None)
    mac_h264_cache.forget_hardware_default()
    yield
    mac_h264_cache.forget_hardware_default()


@pytest.fixture(autouse=True)
def _close_parked_handover_stores():
    """4K H.264 보관의 맡김 자리(native_store_handover.SLOT — 프로세스에 하나)를 시험 끝마다 비움(보험) — 한 시험이 남긴 맡김이 다음 시험의
    start_memory_cache에 '이어받음'을 주거나 그 시험의 '자리가 비었음' 단언을 깨지 않게. 모듈을 불러온 적이 없으면 맡김도 없으므로 불러오지
    않음(atexit 등록도 없음). 맡김 자리가 비었는지 단언하는 시험 쪽 autouse(tests/test_h264_memory_keep_same_file.py의
    _fresh_registry_and_slot)는 이 정리보다 먼저 걷힘(같은 범위의 autouse는 conftest 것이 먼저 서고 나중에 걷힘) — 그 시험이 남긴 진짜 빈틈은
    그대로 잡힘. 닫다 예외면 close_all이 나머지도 닫은 뒤 그 예외를 올림(시험 오류로 드러남)."""
    yield
    handover = sys.modules.get("yesoncheck.native_store_handover")
    if handover is not None:
        handover.SLOT.close_all("시험 끝 — conftest")


@pytest.fixture
def h264_cache_auto(monkeypatch):
    """4K H.264 메모리 토글 auto — conftest의 YESONCHECK_MAC_H264_CACHE=off 고정을 풂 (prefs·기본값·set_preferred를 따르게). autouse 아님."""
    monkeypatch.setenv("YESONCHECK_MAC_H264_CACHE", "auto")


@pytest.fixture(autouse=True)
def _fake_screen_access(monkeypatch):
    """Mac 화면 기록 권한(mac_screen_access)을 시험마다 대역으로 — preflight()는 True, request()는 부르면 실패. 진짜 CGRequestScreenCaptureAccess는
    사용자 화면에 시스템 물음을 띄울 수 있어 어떤 시험도 닿으면 안 됨(권한 길을 보는 시험만 _functions를 다시 바꿈)."""
    from yesoncheck import mac_screen_access

    def _forbidden():
        raise AssertionError("시험에서 진짜 화면 기록 권한 물음")

    monkeypatch.setattr(mac_screen_access, "_functions", lambda: (lambda: True, _forbidden))
    yield


@pytest.fixture(autouse=True)
def _korean_ui():
    """글자 표의 언어(프로세스에 하나)를 시험 앞뒤로 한국어로 — 언어를 바꾸는 시험의 값이 다른 시험에 남지 않게."""
    from yesoncheck import ui_language, ui_text

    ui_text.set_language("ko")
    ui_language.set_source(ui_language.SOURCE_ENV)
    yield
    ui_text.set_language("ko")
    ui_language.set_source(ui_language.SOURCE_ENV)


@pytest.fixture(autouse=True)
def _fresh_shortcut_cache():
    """바로 가기 대상 캐시는 프로세스 전체에 하나 → 시험마다 비움 (가짜 경로가 다른 시험의 결과를 쓰지 않게)."""
    from yesoncheck import path_map_setup

    if hasattr(path_map_setup, "clear_shortcut_cache"):
        path_map_setup.clear_shortcut_cache()
    yield


import http.server
import threading


class _TestHTTPServer:
    """GitHub 대신 127.0.0.1 임의 포트에서 응답을 흉내 내는 시험용 HTTP 서버 (http_server 픽스처)."""

    def __init__(self):
        self._routes = {}  # 경로 → (status, body)
        handler = self._make_handler()
        self._httpd = http.server.HTTPServer(("127.0.0.1", 0), handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    @property
    def url(self):
        """서버의 바탕 주소 (끝에 "/" 없음)."""
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def serve(self, path, body, status=200):
        """path로 들어오는 요청에 status·body(bytes)로 응답하게 등록."""
        self._routes[path] = (status, body)

    def serve_file(self, path, file_path):
        """file_path의 내용을 path 요청에 그대로 응답하게 등록. file_path를 그대로 돌려준다."""
        with open(file_path, "rb") as fh:
            data = fh.read()
        self.serve(path, data)
        return file_path

    def shutdown(self):
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join()

    def _make_handler(self):
        routes = self._routes

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 (BaseHTTPRequestHandler가 정한 이름)
                entry = routes.get(self.path)
                if entry is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                status, body = entry
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):  # noqa: A002 (부모 시그니처)
                pass  # 시험 중 요청마다 stderr에 찍지 않음

        return Handler


@pytest.fixture
def http_server():
    """등록 안 된 경로는 404. 등록은 .serve(path, body, status=200)·.serve_file(path, file_path). 시험이 끝나면 멈춤."""
    server = _TestHTTPServer()
    yield server
    server.shutdown()


@pytest.fixture
def tmp_state_dir(monkeypatch, tmp_path):
    """update_install.state_dir()/log_path()가 읽는 환경 변수(LOCALAPPDATA·HOME·USERPROFILE)를 모두
    tmp_path로 돌림 — 시험마다 깨끗한 업데이트 상태 폴더를 씀.

    실제 플랫폼과 상관없이 셋 다 돌려 둔다: Windows의 ntpath.expanduser는 HOME을 보지 않고
    USERPROFILE(또는 HOMEDRIVE+HOMEPATH)을 보므로, 이 fixture 아래서 paths.IS_WINDOWS를 Mac으로
    바꿔 끼우는 시험(Mac 쪽 state_dir()/log_path() 분기를 Windows CI에서 시험)도 실제 사용자 폴더를
    건드리지 않고 안전하게 돈다. 돌려주는 값은 그 결과인 state_dir() 경로.
    """
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    from yesoncheck import update_install

    return update_install.state_dir()


def pytest_addoption(parser):
    # 한국어 화면 글자의 기준 파일(tests/data/main_window_texts_ko.json)을 다시 적음 — tests/test_ui_texts_baseline.py
    parser.addoption("--write-ui-texts", action="store_true", default=False,
                     help="메인 창의 한국어 화면 글자 기준 파일을 지금 화면으로 다시 적는다 (화면 글자를 일부러 바꿨을 때만)")


@pytest.fixture(autouse=True)
def _standard_locations_in_tmp(monkeypatch, tmp_path_factory):
    """스크린샷 기본 저장 폴더(다운로드·사진)의 위치를 시험마다 새 임시 폴더로 — 시험이 사용자의 진짜 다운로드·사진 폴더를 만들거나 열지 않게."""
    from yesoncheck import screenshot_save

    std = str(tmp_path_factory.mktemp("std"))  # 시험마다 한 번 — 그 시험의 모든 standard_location 부름이 같은 폴더
    monkeypatch.setattr(screenshot_save, "standard_location", lambda kind: std)
