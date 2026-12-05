"""Application entry helpers."""

import datetime
import fnmatch
import os
import sys
import time
import traceback

from PyQt5 import sip
from PyQt5.QtCore import QLocale, QObject, Qt, QThread, QTimer, pyqtSignal, pyqtSlot
from PyQt5.QtGui import QFont, QGuiApplication, QPixmap
from PyQt5.QtWidgets import QApplication, QLabel, QMessageBox, QSplashScreen

if __package__ in (None, ""):
    # Allow running the file directly (python yesoncheck/app.py)
    sys.path.append(os.path.dirname(os.path.dirname(__file__)))
    from yesoncheck.main_window import VideoPlayer  # type: ignore  # pylint: disable=import-error
    from yesoncheck import (  # type: ignore  # pylint: disable=import-error
        build_info, default_app, downscale_filter, error_window, file_associations, gl_video_item, hover_strip, launch_args, mac_app_events,
        mac_color, mac_fast_seek, mac_h264_cache, mac_mounts, mac_native_gate, mac_prefs, mac_sound_player, movie_pipe_source, new_window, paths, qt_messages, timing_log, ui_language, ui_text,
        update_install, user_files, video_list, windows_display,
    )
    from yesoncheck.player_base import EXIT_WAIT_S, wait_for_released_workers  # type: ignore  # pylint: disable=import-error
    from yesoncheck.player_update import BOX_TITLE_PROPERTY  # type: ignore  # pylint: disable=import-error
else:
    from .main_window import VideoPlayer
    from . import (
        build_info, default_app, downscale_filter, error_window, file_associations, gl_video_item, hover_strip, launch_args, mac_app_events,
        mac_color, mac_fast_seek, mac_h264_cache, mac_mounts, mac_native_gate, mac_prefs, mac_sound_player, movie_pipe_source, new_window, paths, qt_messages, timing_log, ui_language, ui_text,
        update_install, user_files, video_list, windows_display,
    )
    from .player_base import EXIT_WAIT_S, wait_for_released_workers
    from .player_update import BOX_TITLE_PROPERTY

APP_TITLE = "YesonCheck"
UPDATE_IN_PROGRESS_TEXT = "업데이트 중입니다 — 끝난 뒤 다시 열어 주세요"
# "업데이트 중" 창이 저절로 닫히는 시간 (ms) — 닫히면 이 프로세스가 끝남. 도우미는 모든 YesonCheck 프로세스가 끝나기를
# 기다렸다 바꾸므로(시간이 지나면 업데이트를 그만둠), 창을 띄운 채 자리를 비워도 업데이트를 막지 않게
UPDATE_IN_PROGRESS_CLOSE_MS = 8000
LOG_KEEP_DAYS = 30  # 이보다 오래 안 쓴 앱 기록(yesoncheck_*.log)은 시작할 때 지움
LOG_FILE_PATTERN = "yesoncheck_*.log"


def app_log_dir(platform):
    """앱 기록 폴더: Windows %LOCALAPPDATA%\\YesonCheck\\logs, Mac ~/Library/Logs/YesonCheck (업데이트 기록 update.log와 같은 폴더).
    그 밖의 플랫폼은 None."""
    if platform == "win32":
        return os.path.join(os.environ["LOCALAPPDATA"], "YesonCheck", "logs")
    if platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Logs", "YesonCheck")
    return None


def remove_old_logs(log_dir, now=None):
    """log_dir의 LOG_KEEP_DAYS일(마지막 수정 기준) 지난 yesoncheck_*.log를 지움 — update.log 등 다른 파일은 건드리지 않음.

    사용자 자료가 아니라 정리일 뿐이므로 지우지 못해도(Windows에서 다른 창이 연 파일 등) 시작을 막지 않고,
    파일마다 스택 트레이스째 기록(print)하고 다음으로 넘어감. 다른 창이 먼저 지운 파일(FileNotFoundError)은 정상.
    """
    cutoff = (time.time() if now is None else now) - LOG_KEEP_DAYS * 24 * 60 * 60
    try:
        names = sorted(os.listdir(log_dir))
    except OSError:
        print(f"[기록] 오래된 기록을 정리하지 못함 (폴더를 읽지 못함, 건너뜀): {log_dir}", file=sys.stderr)
        traceback.print_exc()
        return
    for name in names:
        if not fnmatch.fnmatchcase(name, LOG_FILE_PATTERN):
            continue
        path = os.path.join(log_dir, name)
        try:
            if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                os.remove(path)
        except FileNotFoundError:
            continue  # 다른 창이 먼저 지움
        except OSError:
            print(f"[기록] 오래된 기록을 지우지 못함 (건너뜀): {path}", file=sys.stderr)
            traceback.print_exc()


def setup_app_logging(platform=sys.platform):
    """빌드 앱(frozen, Windows·Mac): 콘솔이 없으므로 stdout·stderr를 기록 파일로 보내고, 잡히지 않은 예외를 기록+오류 창으로.

    기록: app_log_dir(platform)/yesoncheck_<날짜>_<pid>.log — 창(프로세스)마다 따로라 여러 창의 기록이 섞이지 않음.
    LOG_KEEP_DAYS일 지난 yesoncheck_*.log는 지움. Mac은 예외 창이 없으면 슬롯의 예외가 앱을 끝냄(PyQt 5.15 기본).
    소스 실행(frozen 아님)과 그 밖의 플랫폼은 아무것도 안 하고 None.
    """
    if not getattr(sys, "frozen", False):
        return None
    log_dir = app_log_dir(platform)
    if log_dir is None:
        return None
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, f"yesoncheck_{datetime.date.today():%Y%m%d}_{os.getpid()}.log")
    stream = open(log_path, "a", encoding="utf-8", buffering=1)
    sys.stdout = stream
    sys.stderr = stream
    print(f"===== YesonCheck 시작 {datetime.datetime.now():%Y-%m-%d %H:%M:%S} (pid {os.getpid()}) =====")

    sys.excepthook = make_excepthook(log_path)
    qt_messages.install()  # Qt(C++) 경고도 기록 파일로 — 예전에는 콘솔 없는 Windows 앱에서 사라졌음 (소리 백엔드 오류 등)
    remove_old_logs(log_dir)  # 기록 파일로 보낸 뒤에 — 정리 중의 문제도 기록에 남게
    return log_path


class _ErrorDialog(QObject):
    """잡히지 않은 예외의 오류 창. GUI 스레드에서만, 한 번에 하나만 띄운다.

    GUI 스레드에서 만들어야 함 (다른 스레드에서 보낸 requested가 GUI 스레드에서 처리되도록).
    """

    requested = pyqtSignal(str)

    def __init__(self, log_path):
        super().__init__()
        self.log_path = log_path
        self.is_open = False
        self.requested.connect(self.show_error)

    @pyqtSlot(str)
    def show_error(self, text):
        """잡히지 않은 예외(excepthook — text는 트레이스백만): 끝 error_window.DETAILS_LIMIT 글자(예외 글이 끝에 있음)."""
        self.show_text(text[-error_window.DETAILS_LIMIT:])

    def show_text(self, text):
        """text를 자르지 않고 + 기록 파일 경로 (error_window.show_window — 무엇이 실패했는지가 앞에 있는 글). 한 번에 하나만."""
        if self.is_open:
            # 창 안의 이벤트 루프에서 같은 오류가 또 나면(타이머 등) 창이 겹겹이 쌓이다 스택이 넘침 → 로그에만
            first_line = text.strip().splitlines()[0] if text.strip() else ""
            print(f"(오류 창이 이미 열려 있어 이 오류는 로그에만 남깁니다: {first_line})", file=sys.stderr, flush=True)
            return
        self.is_open = True
        try:
            QMessageBox.critical(None, error_window.TITLE, f"{text}\n\n로그: {self.log_path}")
        finally:
            self.is_open = False

    def show_notice(self, text, details):
        """알림 창(error_window.show_notice — 본문 text + 기록 파일 경로, 기술 정보 details는 자세히 칸). show_text처럼 한 번에 하나만."""
        if self.is_open:
            first_line = text.strip().splitlines()[0] if text.strip() else ""
            print(f"(오류 창이 이미 열려 있어 이 오류는 로그에만 남깁니다: {first_line})", file=sys.stderr, flush=True)
            return
        self.is_open = True
        try:
            error_window.notice_box(f"{text}\n\n로그: {self.log_path}", details)
        finally:
            self.is_open = False


def make_excepthook(log_path):
    """sys.excepthook: 예외는 항상 스택 트레이스째 로그(stderr)에 남기고, 오류 창은 GUI 스레드에서 하나씩.

    GUI 스레드가 아닌 곳(QThread 등)의 예외는 거기서 창을 만들지 않고(위젯은 GUI 스레드 전용) GUI 스레드로 넘겨 띄운다.
    """
    dialog = _ErrorDialog(log_path)

    def excepthook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        print(text, file=sys.stderr)
        app = QApplication.instance()
        if app is None:
            return
        if QThread.currentThread() is app.thread():
            dialog.show_error(text)
        else:
            dialog.requested.emit(text)  # GUI 스레드의 이벤트 루프에서 show_error 실행

    # 시험·GC 방지용 참조 — 다른 모듈의 오류 창도 이 창으로 (error_window.show_window — default_app·file_associations·
    # mac_app_events)
    excepthook.dialog = dialog
    return excepthook


def apply_high_dpi_rounding_policy():
    """Windows: 화면 배율을 반올림하지 않고 그대로(PassThrough) — QApplication을 만들기 전에 불러야 함.

    Qt 5.15 기본값(Round)은 125%를 1배, 150%를 2배로 그려서 앱이 다른 앱보다 20% 작거나 33% 컸다
    (150%에서는 최소 창이 실제 픽셀로 화면보다 커서 줄일 수 없었음). Mac은 배율이 정수라 바꾸지 않는다.
    """
    if sys.platform != "win32":
        return
    if not hasattr(QApplication, "setHighDpiScaleFactorRoundingPolicy"):
        raise RuntimeError(
            "이 PyQt5에는 QApplication.setHighDpiScaleFactorRoundingPolicy가 없습니다 (Qt 5.14 이상 필요) — "
            "Windows 125%·150% 배율이 1배·2배로 반올림됩니다"
        )
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)


def create_application(argv):
    """QApplication을 만들기 전에 정해야 하는 설정(고해상도)을 하고 만든다 — app.launch와 실행 시험(smoke_test)이 같은 설정."""
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    apply_high_dpi_rounding_policy()
    return QApplication(argv)


def load_mount_map():
    """(Mac) 이 Mac에서 공유가 붙은 곳(자동 연결 설정·/etc/fstab)을 읽어 경로 변환에 씀 — 공유 설정을 읽기 전에 한 번.

    launch와 실행 시험(smoke_test)이 같이 씀. 바꾸는 경로마다 한 줄([공유] /usadata2 → … (auto_nfs))과 설정 파일 문제를
    로그에. 공유(NAS) 자체는 열어 보지 않음 (mac_mounts). Windows는 아무것도 안 하고 None.
    """
    if paths.IS_WINDOWS:
        return None
    started = time.perf_counter()
    mount_map = mac_mounts.read_mount_map()
    for line in mount_map.report_lines():
        print(f"[공유] {line}", flush=True)
    paths.activate_mount_map(mount_map)
    timing_log.startup(f"이 Mac에서 공유가 붙은 곳 읽음 ({timing_log.since(started)})")
    return mount_map


PLAYBACK_DECODER_TITLE = "재생 디코더 설정"


def playback_decoder_fallback_note():
    """재생 디코더 설정을 읽지 못했을 때의 창 끝 글 — 메뉴 이름은 지금 화면의 글(글자 표)."""
    return f"이 세션은 예전 방식(ffmpeg)으로 재생합니다 — Settings → {ui_text.text('settings.decoder')}에서 바꿀 수 있습니다"


def load_playback_decoder():
    """(Mac) 재생 디코더 설정(prefs.json의 "playback_decoder")을 시작 때 한 번 읽어 mac_native_gate의 캐시에 둠 — native_wanted가 열 때마다 파일을
    읽지 않게. 키가 없으면(파일이 없는 것 포함) 기본 videotoolbox(출처 "기본값"), 있으면 그 값(출처 "prefs.json"). 끝에 한 줄:
    `[재생] 디코더: videotoolbox|ffmpeg (<출처>)` — 출처는 넷: 환경 변수(YESONCHECK_MAC_NATIVE=on|off — 설정을 덮음)·prefs.json·기본값·
    SOURCE_FALLBACK("prefs.json 읽기 실패 — 이 세션만 ffmpeg", 아래). (실행 중 네이티브 그리기 실패 폴백의 SOURCE_GL_FALLBACK은 여기서 찍지 않음.)

    깨진 prefs.json(UserFileError)이나 나쁜 값(ValueError — 손으로 고친 파일만)은 빈 값·기본값으로 치지 않음: 트레이스백을 기록하고 창을 한 번 띄운 뒤
    이 세션은 ffmpeg(예전 방식)로 — 설정을 읽지 못한 채 새 경로를 켜지 않음 (출처는 SOURCE_FALLBACK이라 기록 줄이 "기본값"이라고 거짓말하지 않음).
    파일은 건드리지 않는다 (고치면 다음에 켤 때 따라옴).
    macOS가 아니면 아무것도 읽지 않는다 (이 설정은 Mac 전용 — Windows는 native_wanted가 늘 False). 나쁜 환경 변수 값은 ValueError 그대로."""
    if sys.platform != "darwin":
        return
    try:
        prefs = mac_prefs.read_prefs()
        mac_native_gate.set_preferred_decoder(
            prefs.get(mac_native_gate.PREF_KEY, mac_native_gate.DEFAULT_DECODER),
            source=mac_native_gate.SOURCE_PREFS if mac_native_gate.PREF_KEY in prefs else mac_native_gate.SOURCE_DEFAULT,
        )
    except (user_files.UserFileError, ValueError) as exc:
        traceback.print_exc()
        QMessageBox.warning(None, PLAYBACK_DECODER_TITLE, f"{exc}\n\n{playback_decoder_fallback_note()}")
        mac_native_gate.set_preferred_decoder("ffmpeg", source=mac_native_gate.SOURCE_FALLBACK)
    decoder, source = mac_native_gate.effective_decoder()
    print(f"[재생] 디코더: {decoder} ({source})", flush=True)


DISPLAY_RENDERER_TITLE = "화면 그리기 설정"


def load_display_renderer():
    """(Windows) 화면 그리기 설정을 시작 때 한 번 읽어 windows_display의 캐시에 둠 — 뷰포트는 창을 만들 때 그 캐시를 봄. 깨진 파일·나쁜 값은 기본으로 치지 않고 트레이스백·창을
    보인 뒤 이 세션은 CPU(예전 방식) — 읽지 못한 채 GPU를 켜지 않음. 파일은 건드리지 않는다. Windows가 아니면 아무것도 읽지 않는다."""
    if sys.platform != "win32":
        return
    try:
        windows_display.set_preferred(windows_display.read())
    except (user_files.UserFileError, ValueError) as exc:
        traceback.print_exc()
        windows_display.set_preferred(windows_display.DEFAULT_RENDERER)
        QMessageBox.warning(None, DISPLAY_RENDERER_TITLE, f"{exc}\n\n이 세션은 CPU로 그립니다 — Settings → {ui_text.text(windows_display.MENU_KEY)}에서 바꿀 수 있습니다")
    print(f"[뷰포트] 화면 그리기 설정: {windows_display.preferred()}", flush=True)  # '[표시]'는 GL 그리기 줄 전용 (CLAUDE.md)


def load_slider_thumbnails():
    """슬라이더 호버 썸네일의 켬/끔 설정을 시작 때 한 번 읽어 hover_strip의 캐시에 둠 — 창(Settings 메뉴 체크)·영상을 열 때 그 캐시를 봄. 깨진 파일·나쁜 값은 기본(켬)으로
    치지 않고 트레이스백·창을 보인 뒤 이 세션은 끔 — 읽지 못한 채 ffmpeg를 돌리지 않음. 파일은 건드리지 않는다. 모든 플랫폼.
    창의 끝 글은 둘로 갈림: 나쁜 값(ValueError)은 메뉴로 켜면 고른 값으로 고쳐 쓰므로 'Settings에서 다시 켤 수 있습니다', 깨진 JSON(UserFileError)은
    메뉴도 그 파일을 덮지 않아(저장 실패 창) 그 말이 거짓이라 '설정 파일을 고치거나 지운 뒤 다시 켜면 켜집니다'."""
    try:
        hover_strip.set_enabled(hover_strip.read_enabled())
    except (user_files.UserFileError, ValueError) as exc:
        traceback.print_exc()
        hover_strip.set_enabled(False)
        if isinstance(exc, user_files.UserFileError):
            note = (f"이 세션은 슬라이더 썸네일을 끕니다.\n설정 파일을 고치거나 지운 뒤 다시 켜면 켜집니다 — Settings → {ui_text.with_particle(ui_text.text(hover_strip.MENU_KEY), '은')} "
                    "파일을 덮지 않습니다")
        else:
            note = f"이 세션은 슬라이더 썸네일을 끕니다 — Settings → {ui_text.text(hover_strip.MENU_KEY)}에서 다시 켤 수 있습니다"
        QMessageBox.warning(None, hover_strip.SETTINGS_TITLE, f"{exc}\n\n{note}")
    print(f"{hover_strip.LOG_PREFIX} 설정: {'켬' if hover_strip.enabled() else '끔'}", flush=True)


def load_quicktime_color():
    """(Mac) 'QuickTime과 같은 색' 설정(prefs.json의 "quicktime_color")을 시작 때 한 번 읽어 mac_color의 캐시에 둠 — 창(Settings 메뉴 체크)·그리기가 그 캐시를 봄.
    키가 없으면(파일이 없는 것 포함) 기본 켬(mac_color.DEFAULT_ENABLED — 출처 "기본값"), 있으면 그 값(출처 "prefs.json"). 환경 변수 YESONCHECK_MAC_COLOR가 on·off면 파일을 읽지 않고
    기록만(환경 변수가 덮음). 끝에 한 줄: `[색] 설정: 켬|끔 (<출처>)`.
    나쁜 환경 변수 값은 ValueError 그대로 — 파일 읽기의 try 밖에서 먼저 봐서 '설정 파일이 깨졌다'는 창으로 둔갑하지 않게 (시작이 스플래시 전에 멈춤).
    깨진 prefs.json(UserFileError)·불리언 아닌 값(ValueError)은 트레이스백·창 한 번 뒤 이 세션은 끔 — 읽지 못한 채 켜지 않음. 파일은 건드리지 않는다.
    창의 끝 글은 둘: 나쁜 값은 메뉴로 켜면 고쳐 쓰므로 '다시 켤 수 있습니다', 깨진 JSON은 메뉴도 덮지 않아 '설정 파일을 고치거나 지운 뒤'. macOS가 아니면 아무것도 안 함."""
    if sys.platform != "darwin":
        return
    if mac_color.color_mode(os.environ) == "auto":
        try:
            prefs = mac_prefs.read_prefs()
            mac_color.set_preferred(mac_color.read_enabled(), mac_color.SOURCE_PREFS if mac_color.PREF_KEY in prefs else mac_color.SOURCE_DEFAULT)
        except (user_files.UserFileError, ValueError) as exc:
            traceback.print_exc()
            menu = ui_text.text(mac_color.MENU_KEY)
            if isinstance(exc, user_files.UserFileError):
                note = (f"이 세션은 QuickTime과 같은 색을 끕니다.\n설정 파일을 고치거나 지운 뒤 다시 켜면 켜집니다 — Settings → {ui_text.with_particle(menu, '은')} "
                        "파일을 덮지 않습니다")
            else:
                note = f"이 세션은 QuickTime과 같은 색을 끕니다 — Settings → {menu}에서 다시 켤 수 있습니다"
            QMessageBox.warning(None, mac_color.SETTINGS_TITLE, f"{exc}\n\n{note}")
            mac_color.set_preferred(False, mac_color.SOURCE_READ_FAILED)
    enabled, source = mac_color.effective()
    print(f"{mac_color.LOG_PREFIX} 설정: {'켬' if enabled else '끔'} ({source})", flush=True)


def load_fast_seek():
    """(Mac) 빠른 탐색 설정(prefs.json의 "fast_seek")을 시작 때 한 번 읽어 mac_fast_seek의 캐시에 둠 — 창(Settings 메뉴 체크)·영상을 열 때 그 캐시를 봄.
    load_quicktime_color와 같은 규칙: 키가 없으면(파일이 없는 것 포함) 기본 켬(출처 "기본값"), 있으면 그 값(출처 "prefs.json"). 환경 변수
    YESONCHECK_MAC_FAST_SEEK가 on·off면 파일을 읽지 않음(덮음). 끝에 한 줄: `[탐색] 빠른 탐색 설정: 켬|끔 (<출처>)`.
    나쁜 환경 변수 값은 ValueError 그대로 — 파일 읽기의 try 밖에서 먼저. 깨진 prefs.json(UserFileError)·불리언 아닌 값(ValueError)은 기본(켬)으로
    치지 않고 트레이스백·창 한 번 뒤 이 세션은 끔(SOURCE_READ_FAILED — 읽지 못한 채 켜지 않음). 파일은 건드리지 않는다. 창의 끝 글은 둘: 나쁜 값은 메뉴로
    고르면 고쳐 쓰므로 '다시 켤 수 있습니다', 깨진 JSON은 메뉴도 덮지 않아 '설정 파일을 고치거나 지운 뒤'. macOS가 아니면 아무것도 안 함."""
    if sys.platform != "darwin":
        return
    if mac_fast_seek.fast_seek_mode(os.environ) == "auto":
        try:
            prefs = mac_prefs.read_prefs()
            mac_fast_seek.set_preferred(mac_fast_seek.read_enabled(),
                                        mac_fast_seek.SOURCE_PREFS if mac_fast_seek.PREF_KEY in prefs else mac_fast_seek.SOURCE_DEFAULT)
        except (user_files.UserFileError, ValueError) as exc:
            traceback.print_exc()
            menu = f"{ui_text.text('settings.decoder')} → {ui_text.text(mac_fast_seek.MENU_KEY)}"
            if isinstance(exc, user_files.UserFileError):
                note = (f"이 세션은 빠른 탐색을 끕니다.\n설정 파일을 고치거나 지운 뒤 다시 켜면 켜집니다 — Settings → {ui_text.with_particle(menu, '은')} "
                        "파일을 덮지 않습니다")
            else:
                note = f"이 세션은 빠른 탐색을 끕니다 — Settings → {menu}에서 다시 켤 수 있습니다"
            QMessageBox.warning(None, mac_fast_seek.SETTINGS_TITLE, f"{exc}\n\n{note}")
            mac_fast_seek.set_preferred(False, mac_fast_seek.SOURCE_READ_FAILED)
    enabled, source = mac_fast_seek.effective()
    print(f"{mac_fast_seek.LOG_PREFIX} 빠른 탐색 설정: {'켬' if enabled else '끔'} ({source})", flush=True)


def load_h264_cache():
    """(Mac) 4K H.264 메모리 설정(prefs.json의 "h264_memory_cache" — 물리 RAM 대비 %)을 시작 때 한 번 읽어 mac_h264_cache의 캐시에 둠.
    load_fast_seek와 같은 규칙: 키가 없으면(파일이 없는 것 포함) 기본 20%(출처 "기본값"), 있으면 그 값(출처 "prefs.json"). 환경 변수
    YESONCHECK_MAC_H264_CACHE가 auto가 아니면(off·숫자) 파일을 읽지 않음(덮음). 끝에 한 줄: `[H.264 메모리] 설정: 끔|n% (<출처>)`.
    나쁜 환경 변수 값은 ValueError 그대로 — 파일 읽기의 try 밖에서 먼저. 깨진 prefs.json(UserFileError)·허용 밖의 값(ValueError)은 기본값으로
    치지 않고 트레이스백·창 한 번 뒤 이 세션은 끔(SOURCE_READ_FAILED). 파일은 건드리지 않는다. 창의 끝 글은 둘: 나쁜 값은 메뉴로 고르면
    고쳐 쓰므로 '다시 고를 수 있습니다', 깨진 JSON은 메뉴도 덮지 않아 '설정 파일을 고치거나 지운 뒤'. macOS가 아니면 아무것도 안 함."""
    if sys.platform != "darwin":
        return
    if mac_h264_cache.cache_mode(os.environ) == "auto":
        try:
            prefs = mac_prefs.read_prefs()
            mac_h264_cache.set_preferred(mac_h264_cache.read_percent(),
                                         mac_h264_cache.SOURCE_PREFS if mac_h264_cache.PREF_KEY in prefs else mac_h264_cache.SOURCE_DEFAULT)
        except (user_files.UserFileError, ValueError) as exc:
            traceback.print_exc()
            menu = f"{ui_text.text('settings.decoder')} → {ui_text.text(mac_h264_cache.MENU_KEY)}"
            if isinstance(exc, user_files.UserFileError):
                note = (f"이 세션은 4K H.264 메모리를 쓰지 않습니다.\n설정 파일을 고치거나 지운 뒤 다시 켜면 적용됩니다 — Settings → "
                        f"{ui_text.with_particle(menu, '은')} 파일을 덮지 않습니다")
            else:
                note = f"이 세션은 4K H.264 메모리를 쓰지 않습니다 — Settings → {menu}에서 다시 고를 수 있습니다"
            QMessageBox.warning(None, mac_h264_cache.SETTINGS_TITLE, f"{exc}\n\n{note}")
            mac_h264_cache.set_preferred(0, mac_h264_cache.SOURCE_READ_FAILED)
    percent, source = mac_h264_cache.effective()
    shown = "끔" if percent == 0 else f"{percent:g}%"
    print(f"{mac_h264_cache.LOG_PREFIX} 설정: {shown} ({source})", flush=True)


def start_color_prebuild():
    """(Mac) 색 변환이 켜져 있으면 기본 기준의 LUT를 뒤 스레드에서 미리 만들기 시작 — launch가 창을 보인 뒤 Qt 루프에 줄 세워(run_color_prebuild_queued)
    시작 일 다음, 받은 첫 파일 열기 바로 앞에서 부름(첫 그리기는 끝나기를 기다림). 시작한 스레드를 돌려주고,
    꺼져 있거나 macOS가 아니면 None (그때는 스레드도 없고 PyObjC 프레임워크도 불러지지 않음 — mac_colorsync 모듈 자체는 gl_video_item이 import하지만 PyObjC는 함수 안에서 늦게). 나쁜 토글 값은 launch가 이미 걸러 둠.

    왜 그 자리인가(2026-12-03 실측 — 이 Intel Mac, 진짜 launch, 합성 4K 4444): 처음에는 스플래시 앞에서 불렀는데 스레드(PyObjC import + LUT 둘)가 창을 만드는
    메인 스레드와 GIL을 다퉈 새로 띄운 창의 첫 그림이 켬에서 +28.3ms(n=30씩)·+46.7ms(n=12씩) 늦었고(기준 +10ms), 미리 만들기 자체도 0.8~1.4초 걸렸음.
    첫 파일 열기 바로 앞으로 옮긴 실험은 +2.8ms(n=30씩)·미리 만들기 215ms."""
    if sys.platform != "darwin" or not mac_color.active():
        return None
    from yesoncheck import mac_colorsync  # 켜져 있을 때만 부름 — 끄면(Windows 포함) 스레드도 PyObjC 로드도 없음
    # H.264를 네이티브로 열 수 있는 창이면 LUT를 다 만든 뒤 같은 스레드에서 디코더 미리 깨우기(mac_decoder_warmup — 모듈도 그때만 부름).
    # after는 넘길 때만 키워드로 — 넘길 것이 없으면 예전 호출 그대로
    if movie_pipe_source.movie_source_mode() != "cv2" and mac_native_gate.native_wanted():
        from yesoncheck import mac_decoder_warmup
        thread = mac_color.LUTS.start_prebuild(mac_colorsync.prebuild_default, after=mac_decoder_warmup.run_in_background)
    else:
        thread = mac_color.LUTS.start_prebuild(mac_colorsync.prebuild_default)
    print(f"{mac_color.LOG_PREFIX} LUT 미리 만들기 시작", flush=True)
    return thread


def run_color_prebuild_queued():
    """(Qt 루프 — launch가 줄 세움) start_color_prebuild를 부르되 예외를 Qt 루프로 내보내지 않음(PyQt5가 프로세스를 끝냄): 트레이스백을 기록하고
    오류 창(error_window.report_from_handler). 삼키지 않음 — 그 뒤 첫 그리기는 미리 만들기 없이 LUT를 그때 만들거나 색 실패로 크게 알림."""
    try:
        start_color_prebuild()
    except BaseException:
        error_window.report_from_handler(mac_color.LOG_PREFIX, "LUT 미리 만들기를 시작하지 못했습니다")


def system_ui_languages():
    """OS의 화면 언어 목록 (앞이 먼저 — 예 ['ko-KR', 'en-US']). 지역(날짜·숫자 형식)이 아니라 화면 언어를 봄:
    영문 macOS를 한국 지역으로 쓰면 QLocale.system().name()은 en_KR이고 이 목록의 첫 항목은 en-KR."""
    return list(QLocale.system().uiLanguages())


def load_language():
    """화면 언어(한국어·English)를 시작 때 한 번 정해 글자 표(ui_text)에 둠 — 창을 만들기 전에. 모든 플랫폼.
    우선순위: 환경 변수 YESONCHECK_LANGUAGE(나쁜 값은 ValueError — 다른 토글처럼 시작 때 크게) > prefs.json의 ui_language >
    OS의 화면 언어(첫 언어가 한국어면 한국어, 아니면 English). 깨진 파일·모르는 값은 OS 언어로 넘기지 않고 트레이스백·창을 보인 뒤
    이 세션만 한국어(SOURCE_FALLBACK) — 파일은 건드리지 않는다. 창의 끝 글은 둘: 모르는 값은 메뉴에서 고르면 고쳐 쓰고, 깨진 JSON은 메뉴도 덮지 않음."""
    code = ui_language.env_language()
    source = ui_language.SOURCE_ENV
    if code is None:
        try:
            code = ui_language.read()
            source = ui_language.SOURCE_PREFS
        except (user_files.UserFileError, ValueError) as exc:
            traceback.print_exc()
            code, source = "ko", ui_language.SOURCE_FALLBACK
            if isinstance(exc, user_files.UserFileError):
                note = (f"이 세션은 한국어로 보입니다.\n설정 파일을 고치거나 지운 뒤 다시 켜면 설정을 읽습니다 — Settings → {ui_language.MENU_TEXT}는 "
                        "파일을 덮지 않습니다")
            else:
                note = f"이 세션은 한국어로 보입니다 — Settings → {ui_language.MENU_TEXT}에서 다시 고를 수 있습니다"
            QMessageBox.warning(None, ui_language.SETTINGS_TITLE, f"{exc}\n\n{note}")
        if code is None:
            code, source = ui_language.from_locale(system_ui_languages()), ui_language.SOURCE_OS
    ui_text.set_language(code)
    ui_language.set_source(source)
    print(f"{ui_language.LOG_PREFIX} 설정: {ui_language.NAMES[code]} ({source})", flush=True)


def load_downscale_filter():
    """(Windows) 축소 필터 설정(Linear·고품질)을 시작 때 한 번 읽어 downscale_filter의 캐시에 둠 — 영상 아이템이 그릴 때마다 그 캐시를 봄. 다른 플랫폼은 읽지 않음
    (늘 Linear — 예전 그리기 그대로). 깨진 파일·모르는 값은 기본으로 치지 않고 트레이스백·창을 보인 뒤 이 세션은 Linear, 파일은 건드리지 않는다.
    창의 끝 글은 둘로 갈림(슬라이더 썸네일 설정과 같은 까닭): 모르는 값(ValueError)은 메뉴에서 고르면 그 값으로 고쳐 쓰고, 깨진 JSON(UserFileError)은 메뉴도 덮지 않음."""
    if sys.platform != "win32":
        return
    try:
        downscale_filter.set_preferred(downscale_filter.read())
    except (user_files.UserFileError, ValueError) as exc:
        traceback.print_exc()
        downscale_filter.set_preferred(downscale_filter.DEFAULT_FILTER)
        if isinstance(exc, user_files.UserFileError):
            note = (f"이 세션은 Linear로 그립니다.\n설정 파일을 고치거나 지운 뒤 다시 켜면 설정을 읽습니다 — Settings → {ui_text.with_particle(ui_text.text(downscale_filter.MENU_KEY), '는')} "
                    "파일을 덮지 않습니다")
        else:
            note = f"이 세션은 Linear로 그립니다 — Settings → {ui_text.text(downscale_filter.MENU_KEY)}에서 다시 고를 수 있습니다"
        QMessageBox.warning(None, downscale_filter.SETTINGS_TITLE, f"{exc}\n\n{note}")
    print(f"{downscale_filter.LOG_PREFIX} 설정: {downscale_filter.preferred()}", flush=True)


def screen_report(screen):
    """시작 로그용 한 줄: 화면의 논리 크기·작업 영역·devicePixelRatio·논리 DPI·Qt 배율 반올림 정책
    (Windows 150%가 2배로 반올림되는지 등을 사용자 로그로 알 수 있게)."""
    geometry = screen.geometry()
    available = screen.availableGeometry()
    policy = QGuiApplication.highDpiScaleFactorRoundingPolicy()
    return (
        f"화면: 논리 {geometry.width()}×{geometry.height()} (위치 {geometry.x()},{geometry.y()}), "
        f"작업 영역 {available.width()}×{available.height()} (위치 {available.x()},{available.y()}), "
        f"devicePixelRatio {screen.devicePixelRatio():g}, 논리 DPI {screen.logicalDotsPerInch():g}, "
        f"배율 반올림 {getattr(policy, 'name', policy)}"
    )


def bring_window_forward(window):
    """(Mac) Dock 아이콘 클릭: 새 창을 띄우지 않고 이 창을 맨 앞으로 — 내려 둔(최소화한) 창이면 내리기 전의 모양(보통·최대화·전체
    화면)으로 올림 (사용자 2026-12-02: "독 아이콘 선택하면 떠 있는 앱만 제일 앞으로 나오면 돼").

    앱을 앞으로 가져오는 일은 macOS가 이미 함. reopen 처리기를 바꿔 두어(mac_app_events) AppKit이 내려 둔 창을 올려 주지 않으므로
    여기서 올림 — 실험은 mac_app_events의 모듈 설명."""
    if window.isMinimized():
        window.setWindowState(window.windowState() & ~Qt.WindowMinimized)
    window.raise_()
    # 모달 대화 상자(알림 창 등)가 떠 있으면 그쪽을 활성으로 — 메인 창만 활성으로 만들면 대화 상자는 맨 위에 보이는데 키보드(Enter·Esc)가
    # 메인 창으로 감 (진짜 화면에서 확인: 대화 상자는 가려지지 않지만 활성 창이 메인 창이 됐음)
    front = QApplication.activeModalWidget() or window
    if front is not window:
        front.raise_()
    front.activateWindow()


def open_startup_file(player, file_path):
    """켤 때 받은 파일(명령줄·시작 중의 파일 열기 — mac_app_events가 고른 첫 파일, 새 창이 받은 파일)을 영상 A로 열고 Mov 목록에도 넣음.

    Mac 더블클릭·다음으로 열기, Windows 연결 프로그램, 새 창이 모두 이 길로 옴. 열지 못하면 open_file이 무엇을 왜 못 열었는지
    오류 창(디스크에 없음·확인하지 못함(NAS 연결 끊김·권한)·OpenCV가 읽지 못함 — 설계 3-2), 창은 그대로. 받은 경로가 그대로는
    없고 이름의 정규화(NFC·NFD)만 다른 실제 경로가 있으면(NFS 공유 — paths.find_unicode_variant) 그 경로로 엶.
    목록에 넣기는 player.list_opened_video — 영상 파일이고 디스크에 있을 때만, 이미 있으면 다시 넣지 않음 (2026-11-25: 전에는
    열기만 해서 더블클릭으로 연 영상이 사이드바 목록에 보이지 않았음)."""
    print(f"Opening file: {file_path}")
    found = paths.find_unicode_variant(file_path)
    if found is not None:
        print(f"[파일 열기] 받은 경로가 그대로는 없어 이름의 정규화(NFC·NFD)만 다른 실제 경로로 엶: {found}", flush=True)
        file_path = found
    player.open_file("A", file_path)
    player.list_opened_video(file_path)


def update_in_progress_at_start():
    """(빌드된 앱이 켜질 때, 창을 만들기 전) 다른 창이 넘긴 업데이트가 진행 중인지 — update_install.update_in_progress
    (기록의 도우미가 아직 돎). 소스 실행은 업데이트하지 않으므로 보지 않음(False).

    기록이 깨졌으면(UpdateError) False — 창을 보인 뒤 handle_update_startup이 그 기록을 보이고 지움. 확인하다 난 예상 못 한
    오류는 트레이스백째 오류 창(과 stderr)에 보인 뒤 False: 확인을 못 해 앱을 영영 켜지 못하게 되지 않게 (그사이 업데이트가
    돌고 있었어도 결과 판정은 토큰으로 지켜짐 — update_install.startup_result)."""
    if build_info.current() is None:
        return False
    try:
        return update_install.update_in_progress()
    except update_install.UpdateError as exc:
        print(f"[업데이트] 업데이트 기록이 깨져 업데이트 중인지 알 수 없음 — 켜고 창을 보인 뒤 알림\n{exc}", flush=True)
        return False
    except Exception:
        text = traceback.format_exc()
        print(f"[업데이트] 업데이트 중인지 확인하지 못함 — 그대로 켬\n{text}", file=sys.stderr, flush=True)
        QMessageBox.critical(None, "YesonCheck 오류",
                             f"업데이트 중인지 확인하지 못했습니다 — 그대로 켭니다.\n\n{text[-3000:]}")
        return False


def show_update_in_progress():
    """"업데이트 중" 정보 창 — [OK]를 누르거나 UPDATE_IN_PROGRESS_CLOSE_MS가 지나면 닫힘 (그 뒤 launch가 끝남)."""
    box = QMessageBox(QMessageBox.Information, APP_TITLE, UPDATE_IN_PROGRESS_TEXT, QMessageBox.Ok)
    box.setProperty(BOX_TITLE_PROPERTY, APP_TITLE)  # macOS는 QMessageBox의 제목을 버림 (player_update.show_details_box와 같음)
    timer = QTimer(box)  # 창과 함께 지워짐
    timer.setSingleShot(True)
    timer.timeout.connect(box.accept)
    timer.start(UPDATE_IN_PROGRESS_CLOSE_MS)
    box.exec_()


def handle_update_startup_then_ask(player, update_token):
    """창을 보인 뒤 첫 일: 지난 업데이트의 결과 판정(player.handle_update_startup — 실패 창이면 닫힐 때까지) → (Mac 빌드 앱,
    도우미가 켠 앱이 아니면) 동영상 기본 앱 묻기를 Qt 루프에 — 그사이 줄 서 있던 시작 일(창 기록·공유 설정·받은 파일) 뒤에."""
    player.handle_update_startup(update_token)
    if default_app.asks_on_start(update_token):
        QTimer.singleShot(0, lambda: default_app.ask_at_start(player))


# 창을 닫은 뒤 끝나지 않은 작업을 기다리는 최대 시간 EXIT_WAIT_S(초, 넘으면 로그를 남기고 강제 종료)는 worker_lifecycle에 둠
# (player_base가 다시 내보내므로 이 모듈은 거기서 불러 씀) — 다른 창의 업데이트가 닫히는 창을 기다리는 한도
# (player_update.CLOSE_OTHERS_TIMEOUT_S)도 그 값으로 셈 (player_update는 이 모듈을 불러올 수 없음: 이 모듈이 player_update를 부름)
def finish_released_workers(timeout_s):
    """창을 닫을 때 붙잡아 둔 작업을 timeout_s초까지 기다리고, 그래도 안 끝나면 로그를 남긴 뒤 os._exit(0).

    실행 중인 QThread가 남은 채 파이썬이 끝나면 모듈 정리 중에 파괴돼 오류로 죽음(Windows 0xC0000409)
    → 창 없이 오래 남지도, 오류로 죽지도 않게 정해진 시간 뒤에는 드러나게(로그) 강제 종료."""
    still_running = wait_for_released_workers(timeout_s)
    if not still_running:
        return
    print(f"[닫기] 작업 {len(still_running)}개가 {timeout_s:g}초 안에 끝나지 않아 강제로 종료합니다: "
          f"{', '.join(still_running)}", flush=True)
    sys.stdout.flush()
    sys.stderr.flush()  # 빌드 앱은 stdout·stderr가 로그 파일 (setup_app_logging)
    os._exit(0)


NATIVE_EXIT_WAIT_S = 10.0  # (Mac) 끝날 때 PyObjC 일을 하는 뒤 스레드를 기다리는 한도(초) — 넘으면 기록 뒤 강제 종료 (finish_native_threads)
NATIVE_WAIT_LOG_S = 0.2  # 기다린 시간이 이보다 길면 기록 한 줄 — 조용히 늦어지지 않게


def finish_native_threads(timeout_s):
    """(Mac) launch가 돌아가기 전에(= 인터프리터 정리 전에) PyObjC 일을 하는 뒤 스레드가 끝나기를 모두 합쳐 timeout_s초까지 기다림:
    LUT 미리 만들기 스레드(→ 디코더 미리 깨우기 → H.264 배율 — mac_color.LUTS.join_prebuild) 다음 네이티브 캡처의 읽기·미리 띄우기 스레드
    (mac_native_source.join_background_threads — 그 모듈이 이미 불려 있을 때만; 여기서 import하지 않음). 그래도 남으면 기록 + flush 뒤 os._exit(0).

    왜(2026-12-04 — 배포 전 CI의 종료 코드 −4): 정리(Py_FinalizeEx)가 시작된 뒤 데몬 스레드가 PyObjC 호출 안에서 파이썬으로 되돌아오면
    (예: startReading → VTDecompressionSessionCreate가 dispatch_sync 블록 안에서 PyObjC가 감싼 파이썬 값을 읽음) CPython이 그 스레드를
    pthread_exit로 끝내고 libdispatch가 'Premature thread exit while a dispatch queue is running'으로 프로세스를 죽임. 한도를 넘겨 그대로
    정리에 들어가면 같은 충돌이라 finish_released_workers처럼 드러나게(기록) 강제 종료. macOS가 아니면 아무것도 안 함."""
    if sys.platform != "darwin":
        return
    started = time.monotonic()
    still_running = mac_color.LUTS.join_prebuild(timeout_s)
    native = sys.modules.get("yesoncheck.mac_native_source")  # 네이티브를 안 쓴 창은 그 모듈이 불리지 않음 — 불러오지 않음
    if native is not None:
        still_running += native.join_background_threads(max(0.0, timeout_s - (time.monotonic() - started)))
    if not still_running:
        waited = time.monotonic() - started
        if waited > NATIVE_WAIT_LOG_S:
            print(f"[닫기] 네이티브 작업 스레드를 기다림: {waited:.2f}초", flush=True)
        return
    print(f"[닫기] 네이티브 작업 스레드 {len(still_running)}개가 {timeout_s:g}초 안에 끝나지 않아 강제로 종료합니다: "
          f"{', '.join(still_running)}", flush=True)
    sys.stdout.flush()
    sys.stderr.flush()  # 빌드 앱은 stdout·stderr가 로그 파일 (setup_app_logging)
    os._exit(0)


def release_windows_before_app(app, router, windows):
    """exec_()가 끝난 뒤, launch가 돌아가기 전에: 앱 전체 이벤트 필터(router — Mac만 걸려 있음)를 떼고 창들을 바로 지움.

    launch가 돌아가면 지역 변수 app(QApplication의 파이썬 래퍼)이 풀리고, PyQt는 그때 살아 있는 래퍼를 모두 돌며
    (sipVisitWrappers) 파이썬이 가진 부모 없는 QObject를 지운다(dealloc_QApplication). 창이 그 안에서 지워지면 자식 수백 개의
    소멸 이벤트가 파이썬 이벤트 필터를 부르는데(Mac의 앱 전체 필터는 약 300번), 그렇게 불린 판에서만 간헐 세그폴트가 났음
    (스택 dealloc_QApplication → sip_api_visit_wrappers → cleanup_qobject → sip_api_get_address — 2026-11-16 실측; 파이썬
    호출이 만드는 새 래퍼가 돌고 있는 표를 건드리는 것으로 추정). 그래서 그 일을 여기서 — 아무도 래퍼 표를 돌고 있지 않을 때 —
    먼저 한다: 필터를 떼면 그 뒤의 소멸 이벤트가 파이썬에 오지 않고, 창을 지우면 정리 때 지울 큰 것이 남지 않음.
    지운 뒤에는 이 창들의 Qt 메서드를 부를 수 없음(RuntimeError) — launch의 맨 끝에서만 부를 것."""
    app.removeEventFilter(router)  # 걸려 있지 않으면 Qt가 무시함 (Windows)
    for window in windows:
        if not sip.isdeleted(window):
            sip.delete(window)


def launch(argv=None):
    """Create and run the QApplication event loop.

    argv: sys.argv 그대로 (launch_args.parse — 첫 파일은 영상 A, 나머지 파일은 파일마다 새 창(new_window.spawn),
    `--update-result TOKEN`은 지난 업데이트의 결과 판정에). Mac에서 켜진 뒤의 파일 열기·앱 다시 열기(앱 아이콘 더블클릭 등)는 새 창,
    Dock 아이콘 클릭은 이 창을 앞으로
    (mac_app_events — QApplication 바로 다음에 install, 창을 보인 뒤 ready).
    다른 창이 넘긴 업데이트가 진행 중이면(update_in_progress_at_start — 도우미가 켠 앱은 빼고) 스플래시·창을 만들지 않고
    "업데이트 중" 창만 보인 뒤(저절로도 닫힘 — show_update_in_progress) 0으로 끝냄: 이 앱이 업데이트(앱 바꾸기·결과 판정)를
    헷갈리게 하지 않게."""
    argv = list(sys.argv if argv is None else argv)
    args = launch_args.parse(argv)

    # 시작 시간 기록: 느릴 수 있는 단계마다 앞뒤로 찍음 → 멈추면 로그의 마지막 줄이 그 단계 (timing_log)
    app = QApplication.instance()
    owns_app = app is None
    if owns_app:
        # 고해상도 디스플레이 지원 (QApplication 생성 전에 설정해야 함, Windows는 배율 반올림 없이)
        timing_log.startup("QApplication 만드는 중…")
        app = create_application(argv)
    # 받은 파일·앱 다시 열기(mac_app_events): QApplication 바로 다음 — (Mac) 업데이트 확인 창·스플래시의 processEvents
    # 사이에 온 파일 열기도 받게 (늦게 달면 그 파일이 말없이 사라짐). 켜진 뒤의 파일 열기·앱 다시 실행(앱 아이콘 더블클릭 등)은
    # 새 창(앱), Dock 아이콘 클릭만 이 창을 앞으로 (2026-12-02 — 2.2.0까지는 Dock 클릭도 빈 새 창)
    router = mac_app_events.install(
        app,
        on_reopen=lambda: new_window.spawn([]),
        on_dock_click=lambda: bring_window_forward(player),  # player는 아래에서 만듦 — 처리기는 창을 보인 뒤(ready)에야 등록됨
        on_open_files=lambda files: new_window.spawn(files),
        argv_files=args.files,
    )
    timing_log.startup("QApplication 준비")
    if args.update_token is None and update_in_progress_at_start():
        print(f"[업데이트] {UPDATE_IN_PROGRESS_TEXT} — 창을 만들지 않고 끝냄 (받은 인자 {argv[1:]!r})", flush=True)
        show_update_in_progress()
        if router.waiting_files() != args.files:
            print(f"[업데이트] 업데이트 중이라 열지 않은 파일: {router.waiting_files()!r}", flush=True)
        return 0
    timing_log.startup(screen_report(app.primaryScreen()))
    # (Mac) 공유를 다른 곳에 붙인 Mac: 공유 설정 폴더·작품 경로를 열기 전에 이 Mac에서 공유가 붙은 곳을 읽음
    # (스플래시 전에 — 예상 못 한 오류 창이 항상 위인 스플래시에 가려지지 않게)
    load_mount_map()
    # 영상 소스 토글(YESONCHECK_MOVIE_SOURCE)의 나쁜 값은 시작 때 ValueError로 크게 — 첫 영상을 열 때 뒤늦게 알게 되지 않게 (스플래시 전에)
    movie_pipe_source.movie_source_mode()
    movie_pipe_source.frame_cache_mode()  # 프레임 캐시 토글(YESONCHECK_FRAME_CACHE)도 같은 이유로 시작 때 검증
    gl_video_item.video_item_mode(os.environ)  # 영상 아이템 토글(YESONCHECK_VIDEO_ITEM)의 나쁜 값도 같은 이유로 여기서
    video_list.job_scan_threads()  # job 목록 스레드 수(YESONCHECK_JOB_SCAN_THREADS)의 나쁜 값도 — job을 고를 때 뒤늦게 알게 되지 않게
    # 화면 언어(한국어·English) — 창(모든 화면 글자)을 만들기 전에, 그리고 아래 설정들보다 먼저: 그 설정을 읽지 못했을 때의
    # 경고 창이 메뉴 이름을 화면의 언어로 인용함
    load_language()
    # (Mac) 재생 디코더 설정(prefs.json)도 시작 때 한 번 읽어 게이트의 캐시에 — native_wanted는 그 캐시만 봄 (깨졌으면 알리고 이 세션은 ffmpeg)
    load_playback_decoder()
    load_display_renderer()  # (Windows) 화면 그리기 설정 — 창(뷰포트)을 만들기 전에
    load_slider_thumbnails()  # 슬라이더 썸네일 켬/끔 — 창(Settings 메뉴 체크)을 만들기 전에
    load_quicktime_color()  # (Mac) QuickTime과 같은 색 — 메뉴 이름을 인용하므로 load_language 뒤, 창을 만들기 전에
    load_fast_seek()  # (Mac) 빠른 탐색 — 같은 까닭으로 같은 자리
    load_h264_cache()  # (Mac) 4K H.264 메모리 — 같은 까닭으로 같은 자리
    load_downscale_filter()  # (Windows) 축소 필터 — 창(Settings 메뉴 체크·영상 아이템)을 만들기 전에
    # 네이티브 재생 토글(YESONCHECK_MAC_NATIVE)도 같은 이유로 여기서 — 값(native_mode)과 함께 on이 macOS 밖이면 ValueError (native_wanted가
    # 열 때마다 늦게 실패하지 않게)
    mac_native_gate.native_wanted()
    # 소리 재생기 토글(YESONCHECK_MAC_SOUND)도 — 나쁜 값·macOS 밖의 avplayer는 첫 영상을 열 때가 아니라 여기서 ValueError
    mac_sound_player.use_avplayer()
    # QuickTime 색 토글(YESONCHECK_MAC_COLOR)도 — 나쁜 값·macOS 밖의 on은 여기서 ValueError
    # (LUT 미리 만들기는 여기가 아니라 창을 보인 뒤 — 아래 router.ready 바로 앞)
    mac_color.color_mode(os.environ)
    mac_fast_seek.fast_seek_mode(os.environ)  # 빠른 탐색 토글(YESONCHECK_MAC_FAST_SEEK)도 — 나쁜 값·macOS 밖의 on은 여기서 ValueError
    mac_h264_cache.cache_mode(os.environ)  # 4K H.264 메모리 토글(YESONCHECK_MAC_H264_CACHE)도 — 나쁜 값·macOS 밖의 숫자는 여기서 ValueError

    # 스플래시 스크린 생성 (즉시 표시)
    pixmap = QPixmap(500, 300)
    pixmap.fill(Qt.black)
    splash = QSplashScreen(pixmap, Qt.WindowStaysOnTopHint | Qt.SplashScreen)
    splash.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.SplashScreen)
    
    # 스플래시 메시지 표시
    splash.showMessage("Yeson Checker\n로딩 중...", Qt.AlignCenter | Qt.AlignBottom, Qt.white)
    splash.show()
    app.processEvents()  # 즉시 화면 표시
    timing_log.startup("스플래시 표시")
    
    # 메인 윈도우 생성: 공유 설정(NAS)은 읽지 않고 바로 — 창을 보인 뒤 백그라운드에서 읽음
    timing_log.startup("창 만드는 중…")
    started = time.perf_counter()
    try:
        player = VideoPlayer(load_shared_config=False)
    except BaseException:
        # 오류 창(excepthook)이 스플래시(항상 위)에 가려져 '로딩 중'에서 멈춘 것처럼 보이지 않게 먼저 닫음
        splash.close()
        raise
    timing_log.startup(f"창 만듦 ({timing_log.since(started)})")
    
    # 메인 윈도우 표시 후 스플래시 닫기
    player.show()
    splash.finish(player)
    timing_log.startup("창 표시")
    # 지난 업데이트의 결과(이 컴퓨터의 기록 파일만 — NAS·인터넷 없음): 창을 보인 뒤 맨 먼저 — 새 버전이면 "잘 켜짐" 표시를
    # 바로 남겨 업데이트 도우미가 기다림을 끝냄. 그 판정(실패 창을 닫기까지)이 끝난 뒤 (Mac 빌드 앱) 처음 한 번 동영상 기본 앱을
    # 물음 — 아래의 시작 일들보다 뒤 (default_app.asks_on_start — 도우미가 켠 앱은 다음에 켤 때)
    QTimer.singleShot(0, lambda: handle_update_startup_then_ask(player, args.update_token))
    # 창 기록·창 사이 연결 서버: 다른 창의 업데이트가 이 창을 세고 상태를 묻고 닫기를 요청할 수 있게
    # (기록은 창을 닫을 때·프로세스가 끝날 때 지움 — instances)
    QTimer.singleShot(0, player.start_instance_link)
    # 시작할 때 읽은 사용자 파일(북마크·오버레이·내보내기 폴더 설정)에 문제가 있었으면 알림 (스플래시가 닫힌 뒤라 가려지지 않음)
    QTimer.singleShot(0, player.show_user_file_problems)
    # GL 뷰포트 폴백(Mac에서 OpenGL 컨텍스트 생성 실패 — video_widget이 만들 때 사유를 남김) 알림 — 같은 이유로
    # 스플래시가 닫힌 뒤 (위젯 생성 중에 띄우면 splash.finish 안에서 모달이 열려 '로딩 중'처럼 멈춰 보임)
    QTimer.singleShot(0, player.show_viewport_fallback)
    # 공유 설정(설정 폴더·작품 경로·변환표)은 창을 보인 뒤 백그라운드에서 읽고, 끝나면 문제를 알림
    # (스플래시가 닫힌 뒤라 대화상자가 가려지지 않음)
    QTimer.singleShot(0, player.start_shared_config_load)
    # (Windows 빌드 앱) 동영상(.mov·.mp4)의 '연결 프로그램'·기본 앱 설정에 이 계정을 등록 — 설치한 계정은 설치 파일이 이미
    # 했으므로 읽기만, 같은 PC의 다른 계정은 여기서 처음 등록 (file_associations — 창을 보인 뒤라 시작을 늦추지 않음, 실패는 오류 창)
    if file_associations.registers_on_start():
        QTimer.singleShot(0, file_associations.register_at_start)
    # (Mac, QuickTime 색이 켜져 있으면) 기본 기준 LUT를 뒤 스레드에서 미리 — 위의 시작 일 다음, 받은 첫 파일 열기(아래 ready가 줄 세움) 바로 앞.
    # 파일 없이 켠 창도 같은 자리에서 한 번(사용자가 첫 파일을 열기 전에 끝남). 스플래시 앞에서 띄우면 창을 만드는 메인 스레드와 GIL을 다퉈
    # 새로 띄운 창의 첫 그림이 늦었음 (start_color_prebuild의 실측)
    QTimer.singleShot(0, run_color_prebuild_queued)
    # 받은 파일(명령줄 + 시작 중에 온 파일 열기)의 첫 파일은 이 창의 A, 나머지는 파일마다 새 창 — 창을 보인 뒤 위의 일 다음에
    # (여는 중 소리 재생기를 만들고(처음에는 수 초), 오류 창이 스플래시에 가려지지 않게. 공유 설정 불러오기를 먼저 시작해
    # 두어 그동안 백그라운드에서 읽음). (Mac) 여기서 Dock 클릭·앱 다시 열기(reopen) 처리기를 등록 — 스플래시의
    # processEvents(AppKit finishLaunching) 뒤여야 AppKit 기본 처리기에 덮이지 않음
    router.ready(lambda path: open_startup_file(player, path))

    if owns_app:
        code = app.exec_()
        # 창을 닫을 때 끝나지 않아 붙잡아 둔 작업(예: TensorFlow 추론 중인 애니매틱2)을 EXIT_WAIT_S초까지 기다림
        # (넘으면 로그를 남기고 강제 종료 — 실행 중인 QThread가 파이썬 종료 중에 파괴되면 앱이 오류로 죽음)
        finish_released_workers(EXIT_WAIT_S)
        # (Mac) PyObjC 일을 하는 뒤 스레드(LUT 미리 만들기 → 디코더 미리 깨우기, 네이티브 캡처의 읽기·미리 띄우기)도 NATIVE_EXIT_WAIT_S초까지 —
        # 창의 캡처는 닫을 때 이미 release됨. 살아 있는 채 인터프리터 정리에 들어가면 libdispatch가 프로세스를 죽임 (finish_native_threads)
        finish_native_threads(NATIVE_EXIT_WAIT_S)
        # QApplication(파이썬 래퍼)이 풀리기 전에 앱 전체 이벤트 필터를 떼고 창을 먼저 지움 — 종료 때의 간헐 세그폴트
        release_windows_before_app(app, router, (player, splash))
        return code
    return 0


def main():
    """CLI entrypoint. --smoke-test <작업 폴더>: 실행 시험 (yesoncheck/smoke_test.py). 인자는 launch_args."""
    setup_app_logging()
    args = launch_args.parse(sys.argv)
    if args.smoke_test is not None:
        from yesoncheck.smoke_test import run

        return run(args.smoke_test)
    return launch(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
