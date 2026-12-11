"""yesoncheck/mac_app_events.py 시험: 파일 열기 라우터(모든 플랫폼)와 Mac 'reopen' Apple Event 처리기(Mac에서만).

- 라우터: 창을 보이기 전(ready 전)에 받은 파일(시작 인자 + 파일 열기 이벤트)은 모았다가 ready 때 첫 파일은 이 창,
  나머지는 새 창. ready 뒤의 파일 열기는 파일마다 새 창. 시작 인자와 같은 파일의 이벤트는 시작 중에만, 하나만 흡수.
- PyQt5는 QFileOpenEvent를 만들 수 없으므로("cannot be instantiated") 같은 모양(type·file·url)의 대역을 필터에 건넨다.
  설치(installEventFilter)는 대역 앱으로 확인 — 진짜 이벤트 전달은 빌드 앱에서 확인(모듈 설명).
- reopen 처리기: Mac에서 자기 자신에게 'aevt'/'rapp' Apple Event를 보내면 등록된 처리기(Objective-C 객체 → IMP)로
  동기 전달된다 — 등록·IMP·콜백을 끝까지 탄다(화면 없는 offscreen에서도).
- 누가 보낸 rapp인가 (2026-12-02 — 사용자: "독에 있는 아이콘 클릭하면 다시 앱이 실행되잖아. 이건 불편하니까 이 기능만 빼줘. 독 아이콘
  선택하면 떠 있는 앱만 제일 앞으로 나오면 돼" + "앱 아이콘 더블클릭 시에는 멀티 실행되는 건 기존대로"): rapp를 **Dock이 보냈으면**(Dock
  아이콘 클릭 — 이벤트의 보낸 프로세스가 Dock) 새 창을 띄우지 않고 `on_dock_click`(떠 있는 창을 앞으로), 그 밖(Finder에서 앱 아이콘
  더블클릭·`open`·Spotlight 등)은 예전처럼 `on_reopen`(빈 새 창). 시험이 자기에게 보낸 rapp는 보낸 쪽이 이 프로세스라 '그 밖' —
  Dock이 보낸 경우는 판정 함수(`sent_by_dock`)를 바꿔 끼워 봄(진짜 Dock 클릭은 화면이 있어야 함 — 진짜 앱으로 확인).
"""

import ctypes
import os
import sys
import time
import unicodedata
from ctypes import CFUNCTYPE, c_double, c_int16, c_int32, c_uint32, c_ulong, c_void_p
from types import SimpleNamespace

import pytest
from PyQt5.QtCore import QEvent, QUrl
from PyQt5.QtWidgets import QApplication, QSplashScreen, QWidget

from tests.test_work_paths_ui import make_config, new_player  # noqa: F401 (new_player: fixture)
from yesoncheck import mac_app_events, new_window

MAC_ONLY = pytest.mark.skipif(
    sys.platform != "darwin",
    reason="Mac 전용: Apple Event 'reopen' 처리기는 Objective-C 런타임(NSAppleEventManager)을 씀 — 다른 플랫폼에는 없음",
)


class FileOpenEvent:
    """QFileOpenEvent 대역 (PyQt5에서는 만들 수 없음) — 필터가 쓰는 type()·file()·url()만."""

    def __init__(self, path, url=None):
        self._path = path
        self._url = QUrl.fromLocalFile(path) if url is None else QUrl(url)

    def type(self):
        return QEvent.FileOpen

    def file(self):
        return self._path

    def url(self):
        return self._url


class FakeApp:
    """install이 거는 이벤트 필터를 기록하는 QApplication 대역. deliver: Qt처럼 필터에 차례로 건넴 (하나라도 True면 처리됨)."""

    def __init__(self):
        self.filters = []

    def installEventFilter(self, obj):  # noqa: N802 (Qt 이름)
        self.filters.append(obj)

    def deliver(self, event):
        return any(f.eventFilter(self, event) for f in list(self.filters))


def process_events(rounds=5):
    """미뤄 둔 일(QTimer.singleShot(0) — 그 안에서 또 미룬 것까지)을 돌림."""
    for _ in range(rounds):
        QApplication.processEvents()
        time.sleep(0.002)


def wait_until(condition, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{timeout}초 안에 조건이 이루어지지 않았습니다")
        QApplication.processEvents()
        time.sleep(0.005)


@pytest.fixture
def calls():
    """라우터 콜백 기록: here(이 창에 연 파일), spawned(on_open_files에 넘긴 목록), reopens(Dock이 아닌 다시 실행),
    dock_clicks(Dock 아이콘 클릭), registered(reopen 처리기 등록 — 넘긴 콜백 둘)."""
    return SimpleNamespace(here=[], spawned=[], reopens=[], dock_clicks=[], registered=[])


@pytest.fixture
def fake_register(monkeypatch, calls):
    """reopen 처리기 등록(Objective-C)을 기록으로 바꿈 — 라우터 시험이 모든 플랫폼에서 같게."""
    monkeypatch.setattr(mac_app_events, "register_reopen_handler", lambda *callbacks: calls.registered.append(callbacks))


def make_router(calls, argv_files, platform="darwin"):
    app = FakeApp()
    router = mac_app_events.install(app, lambda: calls.reopens.append("reopen"), lambda: calls.dock_clicks.append("dock"),
                                    calls.spawned.append, argv_files, platform=platform)
    return app, router


def test_router_before_ready_first_file_here_rest_spawned(qapp, calls, fake_register, tmp_path):
    a, b, c = (str(tmp_path / name) for name in ("a.mov", "b 2.mov", "c.mp4"))
    app, router = make_router(calls, [a])
    assert app.filters == [router]  # 파일 열기 필터는 install에서 바로 (스플래시의 processEvents 전에 와도 받게)
    assert app.deliver(FileOpenEvent(b)) and app.deliver(FileOpenEvent(c))  # 처리함 (Qt에 더 넘기지 않음)
    process_events()
    assert calls.here == [] and calls.spawned == [] and calls.registered == []  # 창을 보이기 전에는 모아만 둠

    router.ready(calls.here.append)
    assert len(calls.registered) == 1 and len(calls.registered[0]) == 2  # reopen 처리기는 ready 안에서 동기로 — 콜백 둘(다시 실행·Dock 클릭)
    assert calls.here == [] and calls.spawned == []  # 여는 일은 Qt 루프에서 (launch가 먼저 예약한 일 뒤)
    process_events()
    assert calls.here == [a] and calls.spawned == [[b, c]] and calls.reopens == []  # 받은 차례 그대로

    # 시작 인자 없이 이벤트만 온 경우도 첫 파일은 이 창
    calls.here.clear()
    calls.spawned.clear()
    app, router = make_router(calls, [])
    app.deliver(FileOpenEvent(b))
    app.deliver(FileOpenEvent(c))
    router.ready(calls.here.append)
    process_events()
    assert calls.here == [b] and calls.spawned == [[c]]

    # 파일이 없으면 아무것도 열지 않음
    calls.here.clear()
    calls.spawned.clear()
    _, router = make_router(calls, [])
    router.ready(calls.here.append)
    process_events()
    assert calls.here == [] and calls.spawned == []


def test_router_after_ready_spawns_each(qapp, calls, fake_register, tmp_path):
    a, b, c = (str(tmp_path / name) for name in ("a.mov", "b.mov", "c.mp4"))
    app, router = make_router(calls, [a])
    router.ready(calls.here.append)
    process_events()
    assert calls.here == [a]

    # 켜진 뒤 연 파일은 파일마다 새 창 — 이 창에 열린 영상을 다시 열어도 새 창 (설계 3-2 "무조건 새 창")
    for path in (b, c, a):
        assert app.deliver(FileOpenEvent(path))
    assert calls.spawned == []  # 이벤트 처리 안에서 띄우지 않음 (Qt 루프로 미룸)
    process_events()
    assert calls.spawned == [[b], [c], [a]] and calls.here == [a] and calls.reopens == []

    # 다른 이벤트는 건드리지 않고 그대로 넘김
    assert router.eventFilter(app, QEvent(QEvent.User)) is False
    assert len(calls.registered) == 1


def test_router_dedups_argv_file(qapp, calls, fake_register, tmp_path):
    """argv(argv_emulation)와 같은 파일의 이벤트는 시작 중에만, 시작 인자 하나가 이벤트 하나만 흡수.
    비교는 링크를 푼 경로의 NFC — Finder는 NFD·링크 푼 경로(/tmp → /private/tmp)를 보냄."""
    name = "장면 #1 'q'.mov"
    first = os.path.join(str(tmp_path), unicodedata.normalize("NFC", name))
    first_as_event = os.path.join(str(tmp_path), "sub", "..", unicodedata.normalize("NFD", name))
    second = str(tmp_path / "b.mov")
    assert first != first_as_event
    if sys.platform != "win32":  # (Windows는 링크를 만들 권한이 없을 수 있음)
        (tmp_path / "real").mkdir()
        (tmp_path / "link").symlink_to(tmp_path / "real", target_is_directory=True)
        linked = str(tmp_path / "link" / "c.mov")
        real = str(tmp_path / "real" / "c.mov")
    else:
        linked = real = str(tmp_path / "c.mov")

    app, router = make_router(calls, [first, second, linked])
    for path in (first_as_event, real, second):  # 셋 다 시작 인자와 같은 파일 → 하나씩 흡수
        assert app.deliver(FileOpenEvent(path))
    assert app.deliver(FileOpenEvent(first_as_event))  # 같은 파일의 두 번째 이벤트는 흡수하지 않음 → 새 창
    router.ready(calls.here.append)
    process_events()
    assert calls.here == [first] and calls.spawned == [[second, linked, first_as_event]]

    # ready 뒤에는 시작 인자와 같은 파일이라도 흡수하지 않음
    app.deliver(FileOpenEvent(first))
    process_events()
    assert calls.spawned == [[second, linked, first_as_event], [first]]


def send_reopen_to_self():
    """자기 프로세스에 'aevt'/'rapp'를 보냄 (kAENoReply) — NSAppleEventManager가 등록된 처리기로 동기 전달.

    objc_msgSend는 호출 모양마다 인자·반환 형을 정한 함수 포인터로 (arm64: 가변 인자로 부르면 인자가 깨짐)."""
    rt = mac_app_events._objc_runtime()
    send_id = CFUNCTYPE(c_void_p, c_void_p, c_void_p)(rt.msg_send)
    # +appleEventWithEventClass:(AEEventClass)eventID:(AEEventID)targetDescriptor:(id)
    #  returnID:(AEReturnID)transactionID:(AETransactionID)
    make = CFUNCTYPE(c_void_p, c_void_p, c_void_p, c_uint32, c_uint32, c_void_p, c_int16, c_int32)(rt.msg_send)
    # -sendEventWithOptions:(NSAppleEventSendOptions)timeout:(NSTimeInterval)error:(NSError **)  (macOS 10.11+)
    send = CFUNCTYPE(c_void_p, c_void_p, c_void_p, c_ulong, c_double, c_void_p)(rt.msg_send)
    descriptor = rt.cls(b"NSAppleEventDescriptor")
    target = send_id(descriptor, rt.sel(b"currentProcessDescriptor"))
    event = make(descriptor, rt.sel(b"appleEventWithEventClass:eventID:targetDescriptor:returnID:transactionID:"),
                 mac_app_events.K_CORE_EVENT_CLASS, mac_app_events.K_AE_REOPEN_APPLICATION, target,
                 -1, 0)  # kAutoGenerateReturnID, kAnyTransactionID
    assert event, "rapp Apple Event를 만들지 못했습니다"
    error = c_void_p()
    reply = send(event, rt.sel(b"sendEventWithOptions:timeout:error:"), 0x1, -1.0, ctypes.byref(error))  # kAENoReply
    assert reply and not error.value, f"rapp를 보내지 못했습니다 (reply {reply}, error {error.value})"


@MAC_ONLY
def test_reopen_handler_dispatch_calls_callback(qapp, calls):
    """진짜 처리기: ready가 등록 → rapp → Objective-C 처리기 객체의 IMP → (Qt 루프에서) on_reopen 한 번. 자기에게 보낸 rapp는
    보낸 쪽이 Dock이 아니므로(앱 아이콘 더블클릭·open과 같은 갈래) 예전처럼 on_reopen — on_dock_click은 불리지 않음."""
    app, router = make_router(calls, [])
    router.ready(calls.here.append)
    send_reopen_to_self()
    assert calls.reopens == []  # IMP는 일을 Qt 루프로 미루고 바로 돌아옴 (AppKit의 Apple Event 처리를 막지 않게)
    process_events()
    assert calls.reopens == ["reopen"] and calls.spawned == [] and calls.here == [] and calls.dock_clicks == []

    send_reopen_to_self()
    send_reopen_to_self()
    process_events()
    assert calls.reopens == ["reopen"] * 3 and calls.dock_clicks == []  # Apple Event 하나에 정확히 한 번

    # 다시 등록하면 콜백만 바뀜 (Objective-C 처리기 객체·클래스는 프로세스에 하나)
    other = []
    mac_app_events.register_reopen_handler(lambda: other.append("other"), lambda: other.append("dock"))
    send_reopen_to_self()
    process_events()
    assert other == ["other"] and calls.reopens == ["reopen"] * 3


@MAC_ONLY
def test_reopen_sent_by_the_dock_brings_the_window_forward_instead(qapp, calls, monkeypatch):
    """Dock 아이콘 클릭(rapp를 보낸 프로세스가 Dock): 새 창을 띄우지 않고 on_dock_click 한 번. 판정 함수에는 이벤트에서 읽은
    보낸 쪽 pid가 감 — 자기에게 보낸 이벤트라 이 프로세스의 pid (ctypes로 'spid' 속성을 읽는 길을 끝까지 탐)."""
    asked = []
    monkeypatch.setattr(mac_app_events, "sent_by_dock", lambda pid: asked.append(pid) or True)
    app, router = make_router(calls, [])
    router.ready(calls.here.append)
    send_reopen_to_self()
    assert calls.dock_clicks == []  # 이것도 Qt 루프로 미룸
    process_events()
    assert calls.dock_clicks == ["dock"] and calls.reopens == [] and calls.spawned == []
    assert asked == [os.getpid()]

    send_reopen_to_self()
    process_events()
    assert calls.dock_clicks == ["dock"] * 2 and calls.reopens == []


DOCK = "/System/Library/CoreServices/Dock.app/Contents/MacOS/Dock"


def test_sent_by_dock_is_decided_by_the_senders_executable():
    """보낸 프로세스의 실행 파일이 macOS의 Dock일 때만 Dock 클릭. 보낸 쪽을 모르거나(pid 없음) 이미 끝났거나(`open` 명령 — 보내고 곧
    끝남) 들여다볼 수 없으면 Dock이 아님(→ 예전처럼 새 창; Dock은 늘 떠 있는 이 사용자의 프로세스라 그런 일이 없음)."""
    import psutil

    def gone(pid):
        raise psutil.NoSuchProcess(pid)

    def denied(pid):
        raise psutil.AccessDenied(pid)

    assert mac_app_events.sent_by_dock(842, process_exe=lambda pid: DOCK) is True
    assert mac_app_events.sent_by_dock(1933, process_exe=lambda pid: "/usr/bin/open") is False
    assert mac_app_events.sent_by_dock(77, process_exe=lambda pid: "/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder") is False
    assert mac_app_events.sent_by_dock(55, process_exe=lambda pid: "/Users/me/Dock") is False  # 이름만 같은 다른 프로그램
    assert mac_app_events.sent_by_dock(1933, process_exe=gone) is False
    assert mac_app_events.sent_by_dock(1, process_exe=denied) is False
    assert mac_app_events.sent_by_dock(None, process_exe=lambda pid: DOCK) is False
    assert mac_app_events.sent_by_dock(0, process_exe=lambda pid: DOCK) is False  # 속성을 수로 읽지 못하면 0 — 모르는 것 (찾아보지 않음)
    assert mac_app_events.sent_by_dock(-1, process_exe=lambda pid: DOCK) is False

    def broken(pid):
        raise RuntimeError("예상 못 한 오류")

    with pytest.raises(RuntimeError):  # 그 밖의 오류는 삼키지 않음 (처리기가 오류 창으로 알림)
        mac_app_events.sent_by_dock(3, process_exe=broken)


@MAC_ONLY
def test_the_real_dock_process_is_recognized():
    """이 Mac에서 돌고 있는 진짜 Dock을 psutil로 찾아 그 pid가 Dock으로 판정되는지 (실행 파일 경로가 macOS마다 같은지의 확인)."""
    import psutil

    docks = [p.pid for p in psutil.process_iter(["name"]) if p.info["name"] == "Dock"]
    if not docks:
        pytest.skip("이 로그인 세션에 Dock 프로세스가 없음 (화면 없는 세션)")
    assert all(mac_app_events.sent_by_dock(pid) for pid in docks)
    assert mac_app_events.sent_by_dock(os.getpid()) is False


@MAC_ONLY
def test_reopen_callback_failure_shows_error_window(qapp, dialogs, capsys):
    """reopen 콜백(새 창 띄우기)이 실패하면 기록과 오류 창에 트레이스백 — 앱은 그대로, 다음 reopen도 처리."""
    attempts = []

    def failing_spawn():
        attempts.append(1)
        raise RuntimeError("새 YesonCheck 창을 띄우지 못했습니다 — open이 종료 코드 1로 끝났습니다.\n"
                           "명령: /usr/bin/open -n /Applications/YesonCheck_Autocut.app\n출력: (시험)")

    mac_app_events.register_reopen_handler(failing_spawn, lambda: None)
    send_reopen_to_self()
    wait_until(lambda: dialogs.criticals)
    [text] = dialogs.criticals
    assert text.startswith(mac_app_events.REOPEN_FAILED_TEXT)
    assert "Traceback" in text and "명령: /usr/bin/open -n" in text and "출력: (시험)" in text
    assert "명령: /usr/bin/open -n" in capsys.readouterr().err  # 기록(빌드 앱은 stderr가 기록 파일)에도
    send_reopen_to_self()
    wait_until(lambda: len(dialogs.criticals) == 2)
    assert len(attempts) == 2


@MAC_ONLY
def test_dock_click_failures_show_an_error_window(qapp, dialogs, monkeypatch, capsys):
    """Dock 클릭 처리가 실패하면(창을 앞으로 가져오다 오류, 또는 누가 보냈는지 알아내다 예상 못 한 오류) 기록과 오류 창 — 앱은 그대로."""
    def failing_raise():
        raise RuntimeError("창을 올리지 못함 (시험)")

    monkeypatch.setattr(mac_app_events, "sent_by_dock", lambda pid: True)
    mac_app_events.register_reopen_handler(lambda: None, failing_raise)
    send_reopen_to_self()
    wait_until(lambda: dialogs.criticals)
    assert dialogs.criticals[0].startswith(mac_app_events.DOCK_CLICK_FAILED_TEXT) and "창을 올리지 못함 (시험)" in dialogs.criticals[0]

    def broken_lookup(pid):
        raise RuntimeError("보낸 쪽을 알 수 없음 (시험)")

    spawned = []
    monkeypatch.setattr(mac_app_events, "sent_by_dock", broken_lookup)
    mac_app_events.register_reopen_handler(lambda: spawned.append("new"), lambda: spawned.append("dock"))
    send_reopen_to_self()
    wait_until(lambda: len(dialogs.criticals) == 2)
    process_events()
    assert "보낸 쪽을 알 수 없음 (시험)" in dialogs.criticals[1] and spawned == []  # 모르는 채 어느 쪽도 하지 않음
    assert "보낸 쪽을 알 수 없음 (시험)" in capsys.readouterr().err


def test_install_off_mac_routes_files_only(qapp, calls, fake_register, tmp_path):
    """Mac이 아니면 이벤트 필터·Apple Event 없이 받은 파일만 나눔 (Windows에서 여러 파일을 한 명령으로 받은 경우)."""
    a, b, c = (str(tmp_path / name) for name in ("a.mov", "b.mov", "c.mp4"))
    app, router = make_router(calls, [a, b, c], platform="win32")
    assert app.filters == []
    router.ready(calls.here.append)
    process_events()
    assert calls.here == [a] and calls.spawned == [[b, c]] and calls.registered == []


def test_router_open_failure_shows_error_window_and_keeps_routing(qapp, calls, fake_register, dialogs, tmp_path,
                                                                  capsys):
    """새 창 띄우기 실패 → 기록과 오류 창(명령·출력·트레이스백), 이 창은 그대로 — 다음 파일 열기도 처리."""
    a, b = str(tmp_path / "a.mov"), str(tmp_path / "b.mov")
    attempts = []

    def failing_spawn(files):
        attempts.append(files)
        raise RuntimeError("새 YesonCheck 창을 띄우지 못했습니다 — open이 종료 코드 1로 끝났습니다.\n"
                           f"명령: /usr/bin/open -n /Applications/YesonCheck_Autocut.app --args {files[0]}\n출력: (시험)")

    app = FakeApp()
    router = mac_app_events.install(app, calls.reopens.append, calls.dock_clicks.append, failing_spawn, [], platform="darwin")
    router.ready(calls.here.append)
    app.deliver(FileOpenEvent(a))
    wait_until(lambda: dialogs.criticals)
    [text] = dialogs.criticals
    assert a in text and "Traceback" in text and f"--args {a}" in text and "출력: (시험)" in text
    assert f"--args {a}" in capsys.readouterr().err
    app.deliver(FileOpenEvent(b))
    wait_until(lambda: len(dialogs.criticals) == 2)
    assert attempts == [[a], [b]]


def test_router_file_open_without_path_shows_error_window(qapp, calls, fake_register, dialogs):
    app, router = make_router(calls, [])
    router.ready(calls.here.append)
    assert app.deliver(FileOpenEvent("", url="yesoncheck://x"))
    wait_until(lambda: dialogs.criticals)
    assert "yesoncheck://x" in dialogs.criticals[0] and "Traceback" in dialogs.criticals[0]
    assert calls.spawned == [] and calls.here == []


def test_ready_reports_reopen_registration_failure_and_still_opens_files(qapp, calls, dialogs, monkeypatch,
                                                                       tmp_path):
    """reopen 처리기를 등록하지 못해도(예상 못 한 오류) 창은 쓰게: 오류 창 + 받은 파일은 그대로 엶."""
    a = str(tmp_path / "a.mov")

    def broken(*callbacks):
        raise RuntimeError("objc 시험 실패")

    monkeypatch.setattr(mac_app_events, "register_reopen_handler", broken)
    _, router = make_router(calls, [a])
    router.ready(calls.here.append)
    wait_until(lambda: dialogs.criticals and calls.here)
    assert calls.here == [a]
    [text] = dialogs.criticals
    assert text.startswith(mac_app_events.REGISTER_FAILED_TEXT) and "RuntimeError: objc 시험 실패" in text


def test_ready_twice_is_an_error(qapp, calls, fake_register):
    _, router = make_router(calls, [])
    router.ready(calls.here.append)
    with pytest.raises(RuntimeError):
        router.ready(calls.here.append)


# ---- app.launch: install → (업데이트 확인·스플래시) → 창 → ready ----


class LaunchPlayer(QWidget):
    """진짜 창 대신 — launch가 부르는 것만 기록."""

    events = []

    def __init__(self, **kwargs):
        super().__init__()

    def show(self):
        LaunchPlayer.events.append("show")
        super().show()

    def handle_update_startup(self, update_token):
        LaunchPlayer.events.append("update")

    def start_instance_link(self):
        LaunchPlayer.events.append("instances")

    def show_user_file_problems(self):
        LaunchPlayer.events.append("user_files")

    def show_viewport_fallback(self):
        LaunchPlayer.events.append("viewport")  # GL 뷰포트 폴백 알림 (스플래시가 닫힌 뒤)

    def start_shared_config_load(self):
        LaunchPlayer.events.append("load")

    def open_file(self, video_type, file_path):
        LaunchPlayer.events.append(("open", video_type, file_path))

    def list_opened_video(self, file_path):
        LaunchPlayer.events.append(("list", file_path))


@pytest.fixture
def launch_env(monkeypatch):
    """launch를 가짜 창으로: 차례(events)·새 창 띄우기(spawned)·install에 넘긴 콜백(installed)을 기록."""
    from yesoncheck import app as app_module

    events = LaunchPlayer.events = []
    created = []
    spawned = []
    installed = []
    real_install = mac_app_events.install

    def recording_install(app, on_reopen, on_dock_click, on_open_files, argv_files, **kwargs):
        events.append("install")
        installed.append(SimpleNamespace(on_reopen=on_reopen, on_dock_click=on_dock_click, on_open_files=on_open_files,
                                         argv_files=argv_files))
        router = real_install(app, on_reopen, on_dock_click, on_open_files, argv_files, **kwargs)
        real_ready = router.ready

        def recording_ready(open_here):
            events.append("ready")
            real_ready(open_here)

        router.ready = recording_ready
        return router

    class RecordingSplash(QSplashScreen):
        def __init__(self, *args, **kwargs):
            events.append("splash")
            super().__init__(*args, **kwargs)

    def update_check():
        events.append("update_check")
        return False

    monkeypatch.setattr(mac_app_events, "install", recording_install)
    monkeypatch.setattr(mac_app_events, "register_reopen_handler", lambda *callbacks: events.append("register"))
    monkeypatch.setattr(app_module, "QSplashScreen", RecordingSplash)
    monkeypatch.setattr(app_module, "update_in_progress_at_start", update_check)
    monkeypatch.setattr(app_module, "VideoPlayer",
                        lambda **kwargs: created.append(LaunchPlayer(**kwargs)) or created[-1])
    monkeypatch.setattr(new_window, "spawn", spawned.append)
    yield SimpleNamespace(app=app_module, events=events, spawned=spawned, installed=installed, created=created)
    for player in created:
        player.close()


def test_launch_installs_router_first_and_readies_after_window_is_shown(qapp, launch_env, tmp_path):
    """파일 열기 필터는 QApplication 바로 다음(업데이트 확인·스플래시의 processEvents보다 먼저), ready는 창을 보인 뒤 —
    Mac이면 그 안에서 reopen 처리기 등록. 첫 파일은 창을 보인 뒤의 다른 일 다음에 이 창 A에."""
    video = tmp_path / "a.mov"
    video.write_bytes(b"x")
    assert launch_env.app.launch(["yesoncheck", str(video)]) == 0
    events = launch_env.events
    registered = ["register"] if sys.platform == "darwin" else []
    assert events == ["install", "update_check", "splash", "show", "ready", *registered]
    wait_until(lambda: ("list", str(video)) in events)
    assert events[-7:] == ["update", "instances", "user_files", "viewport", "load", ("open", "A", str(video)),
                           ("list", str(video))]  # 받은 파일을 연 뒤 Mov 목록에도 (2026-11-25)
    assert launch_env.installed[0].argv_files == [str(video)] and launch_env.spawned == []


def test_launch_opens_first_file_here_and_spawns_the_rest(qapp, launch_env, tmp_path):
    """여러 파일을 한 명령으로 받으면(Windows 연결 프로그램·Finder 여러 개) 첫 파일은 이 창 A, 나머지는 새 창들."""
    paths = []
    for name in ("a.mov", "b 2.mov", "장면 #3.mp4"):
        (tmp_path / name).write_bytes(b"x")
        paths.append(str(tmp_path / name))
    assert launch_env.app.launch(["yesoncheck", *paths]) == 0
    wait_until(lambda: launch_env.spawned)
    process_events()
    assert ("open", "A", paths[0]) in launch_env.events
    assert [e for e in launch_env.events if isinstance(e, tuple)] == [("open", "A", paths[0]), ("list", paths[0])]
    assert launch_env.spawned == [paths[1:]]


def test_launch_reopen_and_later_files_spawn_new_windows(qapp, launch_env):
    """install에 넘기는 콜백: 앱 다시 실행(앱 아이콘 더블클릭 등 — Dock이 아닌 reopen) → 파일 없는 새 창, 켜진 뒤 연 파일 → 그 파일의 새 창."""
    assert launch_env.app.launch(["yesoncheck"]) == 0
    [installed] = launch_env.installed
    installed.on_reopen()
    installed.on_open_files(["/projects/MyShow 901 cut/scene #3.mov"])
    assert launch_env.spawned == [[], ["/projects/MyShow 901 cut/scene #3.mov"]]


def test_launch_dock_click_brings_the_window_forward_without_a_new_window(qapp, launch_env):
    """install에 넘기는 Dock 클릭 콜백: 새 창을 띄우지 않고 이 창을 앞으로 — 내려 둔(최소화한) 창이면 올림 (사용자 2026-12-02
    "독 아이콘 선택하면 떠 있는 앱만 제일 앞으로 나오면 돼"). 처리기를 바꾸면 AppKit이 내려 둔 창을 올려 주지 않아 앱이 직접 함."""
    assert launch_env.app.launch(["yesoncheck"]) == 0
    [installed] = launch_env.installed
    [player] = launch_env.created
    player.showMinimized()
    process_events()
    assert player.isMinimized()

    installed.on_dock_click()
    process_events()
    assert not player.isMinimized() and player.isVisible()
    assert launch_env.spawned == []

    installed.on_dock_click()  # 떠 있는 창에서 한 번 더 — 그대로 (새 창 없음)
    process_events()
    assert not player.isMinimized() and launch_env.spawned == []


def test_bring_window_forward_leaves_an_open_modal_dialog_active(qapp):
    """모달 대화 상자(알림 창 등)가 떠 있으면 메인 창을 앞으로 가져온 뒤에도 그 대화 상자가 활성 창 — 메인 창만 활성으로 만들면 대화
    상자가 맨 위에 보이는데 키보드(Enter·Esc)는 메인 창으로 감(진짜 화면에서 확인 2026-12-02)."""
    from PyQt5.QtWidgets import QDialog

    from yesoncheck import app as app_module

    window = QWidget()
    dialog = QDialog(window)
    try:
        window.show()
        dialog.setModal(True)
        dialog.show()
        wait_until(lambda: QApplication.activeWindow() is dialog)  # 띄운 직후에는 대화 상자가 활성
        assert QApplication.activeModalWidget() is dialog
        app_module.bring_window_forward(window)
        process_events()
        wait_until(lambda: QApplication.activeWindow() is dialog)  # (고치기 전에는 메인 창이 활성으로 넘어갔음)
        assert QApplication.activeWindow() is not window
    finally:
        dialog.close()
        window.close()


def test_bring_window_forward_keeps_a_maximized_window_maximized(qapp):
    """내려 둔 창을 올릴 때 내리기 전의 모양(최대화·전체 화면)으로 — showNormal로 보통 크기가 되지 않게."""
    from yesoncheck import app as app_module

    window = QWidget()
    try:
        window.showMaximized()
        process_events()
        window.showMinimized()
        process_events()
        assert window.isMinimized()
        app_module.bring_window_forward(window)
        process_events()
        assert not window.isMinimized() and window.isMaximized()
    finally:
        window.close()


def test_launch_spawn_failure_shows_error_and_keeps_window(qapp, launch_env, dialogs, monkeypatch, tmp_path):
    """나머지 파일의 새 창을 띄우지 못하면 오류 창(명령·출력·트레이스백), 이 창과 첫 파일은 그대로."""
    paths = []
    for name in ("a.mov", "b.mov"):
        (tmp_path / name).write_bytes(b"x")
        paths.append(str(tmp_path / name))

    def failing_spawn(files):
        raise RuntimeError("새 YesonCheck 창을 띄우지 못했습니다 — open이 종료 코드 1로 끝났습니다.\n"
                           f"명령: /usr/bin/open -n /Applications/YesonCheck_Autocut.app --args {files[0]}\n출력: (시험)")

    monkeypatch.setattr(new_window, "spawn", failing_spawn)
    assert launch_env.app.launch(["yesoncheck", *paths]) == 0
    wait_until(lambda: dialogs.criticals)
    [text] = dialogs.criticals
    assert paths[1] in text and "Traceback" in text and "명령: /usr/bin/open -n" in text
    [player] = launch_env.created
    assert player.isVisible() and ("open", "A", paths[0]) in launch_env.events


# ---- 받은 첫 파일 열기 (app.open_startup_file) ----


MISSING_LOG = "[파일 열기] 켤 때 받은 파일을 찾지 못해 열지 않음"


def test_launch_with_a_missing_startup_file_opens_nothing_and_only_logs(qapp, launch_env, tmp_path, capsys):
    """받은 파일이 디스크에 없으면 열지 않고 창(팝업)도 없이 기록에만 — 앱 창은 그대로 뜸 (사용자 지시 2026-12-11 "앱 실행할 때 저런
    팝업창 띄울 필요없어. 오히려 헷갈려"; 그 전에는 open_file로 넘겨 '영상을 확인하지 못했습니다' 창이 떴음)."""
    missing = str(tmp_path / "없는 폴더" / "장면 #3.mov")
    assert launch_env.app.launch(["yesoncheck", missing]) == 0
    logged = []

    def log_line_written():
        logged.append(capsys.readouterr().err)
        return MISSING_LOG in "".join(logged)

    wait_until(log_line_written)
    process_events()
    assert f"{MISSING_LOG}: {missing} (FileNotFoundError" in "".join(logged)
    assert [e for e in launch_env.events if isinstance(e, tuple)] == []  # 열지도 목록에 넣지도 않음
    [player] = launch_env.created
    assert player.isVisible()


def test_open_startup_file_uses_path_with_other_unicode_form(qapp, monkeypatch, tmp_path, capsys):
    """받은 경로가 그대로는 없고 이름의 정규화(NFC·NFD)만 다른 실제 경로가 있으면(NFS 공유) 그 경로로 엶 (paths.find_unicode_variant)."""
    from yesoncheck import app as app_module, paths

    handed = str(tmp_path / "받은 폴더" / unicodedata.normalize("NFD", "장면.mov"))  # 디스크에 없음
    real = tmp_path / "실제 폴더" / "장면.mov"
    real.parent.mkdir()
    real.write_bytes(b"x")
    real = str(real)
    asked = []

    def fake_find(path):
        asked.append(path)
        return real

    monkeypatch.setattr(paths, "find_unicode_variant", fake_find)
    opened, listed = [], []
    player = SimpleNamespace(open_file=lambda video_type, path: opened.append((video_type, path)), list_opened_video=listed.append)
    app_module.open_startup_file(player, handed)
    assert asked == [handed] and opened == [("A", real)] and listed == [real]  # 목록에도 실제 경로로

    # 찾지 못하면 열지 않음 — 창 없이 기록에만 (2026-12-11)
    monkeypatch.setattr(paths, "find_unicode_variant", lambda path: None)
    opened.clear()
    listed.clear()
    capsys.readouterr()
    app_module.open_startup_file(player, handed)
    assert opened == [] and listed == []
    assert f"{MISSING_LOG}: {handed} (FileNotFoundError" in capsys.readouterr().err


@pytest.mark.parametrize("folder_exists", [False, True], ids=["folder_missing", "file_missing"])
def test_open_startup_file_missing_video_shows_no_window_and_logs_why(new_player, dialogs, tmp_path, capsys, folder_exists):
    """진짜 창: 없는 영상을 받으면(폴더째 없음 = 예전 '영상을 확인하지 못했습니다' 창, 파일만 없음 = 예전 '영상 없음' 창) 창 없이
    기록(stderr)에 그 경로와 사유만 — 열지도 목록에 넣지도 않고 앱 창은 그대로 (사용자 지시 2026-12-11)."""
    from yesoncheck import app as app_module

    player = new_player(make_config(str(tmp_path), {}))
    folder = tmp_path / "없는 폴더"
    if folder_exists:
        folder.mkdir()
    missing = str(folder / "장면 #3.mov")
    capsys.readouterr()
    app_module.open_startup_file(player, missing)
    assert dialogs.messages == []
    assert player.filename_a in (None, "")
    assert player.sidebar.count() == 0  # 없는 파일은 목록에 넣지 않음
    assert f"{MISSING_LOG}: {missing} (FileNotFoundError" in capsys.readouterr().err


def test_open_startup_file_passes_a_sequence_path_on_without_looking_for_a_file(qapp):
    """시퀀스의 가상 경로(`<폴더>/<base>.seq` — 진짜 파일이 아님)는 디스크에서 찾지 않고 open_file로 그대로 (시퀀스가 없으면 그 길이 알림)."""
    from yesoncheck import app as app_module

    opened, listed = [], []
    player = SimpleNamespace(open_file=lambda video_type, path: opened.append((video_type, path)), list_opened_video=listed.append)
    sequence = os.path.join(os.sep, "no_such_folder", "shots", "tk1.seq")
    app_module.open_startup_file(player, sequence)
    assert opened == [("A", sequence)] and listed == [sequence]


# ---- 오류 알림 (error_window — 빌드 앱은 앱의 예외 창) ----


def test_open_failure_reaches_apps_error_window_with_log_path(qapp, calls, fake_register, dialogs, monkeypatch,
                                                              tmp_path, capsys):
    """미룬 콜백(첫 파일 열기 등)의 예상 못 한 예외: 빌드 앱이면 앱의 예외 창(app._ErrorDialog — 제목, 기록 파일 경로, 한 번에
    하나만)으로. 트레이스백이 길어도 무엇이 실패했는지(앞의 글)는 그대로, 기록에는 트레이스백 전부."""
    from yesoncheck import app as app_module, error_window

    log_path = str(tmp_path / "yesoncheck_20261022_123.log")
    monkeypatch.setattr(sys, "excepthook", app_module.make_excepthook(log_path))
    a = str(tmp_path / "a.mov")
    long_message = "열다 실패 " * 1000

    def failing_open(path):
        raise RuntimeError(f"{long_message}끝")

    _, router = make_router(calls, [a])
    router.ready(failing_open)
    wait_until(lambda: dialogs.messages)
    process_events()
    [(kind, title, text)] = dialogs.messages
    assert (kind, title) == ("critical", error_window.TITLE)
    assert text.startswith(f"영상을 열지 못했습니다: {a}\n\n")
    assert text.endswith(f"끝\n\n\n로그: {log_path}")
    err = capsys.readouterr().err
    assert f"[앱 이벤트] 영상을 열지 못했습니다: {a}" in err and long_message in err
    assert not hasattr(mac_app_events, "ERROR_TITLE")  # 제목은 error_window.TITLE 하나


def test_repeated_failures_do_not_stack_error_windows(qapp, calls, fake_register, monkeypatch, tmp_path, capsys):
    """같은 실패가 되풀이돼도(파일 열기 이벤트가 연달아 실패) 앱의 예외 창은 한 번에 하나 — 열려 있는 동안 온 것은 기록에만."""
    from yesoncheck import app as app_module
    from PyQt5.QtWidgets import QMessageBox

    shown = []

    def modal_critical(parent, title, text, *args, **kwargs):
        shown.append(text)
        if len(shown) == 1:  # 첫 창이 떠 있는 동안(모달의 중첩 루프) 두 번째 실패가 옴
            app.deliver(FileOpenEvent("", url="yesoncheck://second"))
            process_events()
        return QMessageBox.Ok

    monkeypatch.setattr(QMessageBox, "critical", modal_critical)
    monkeypatch.setattr(sys, "excepthook", app_module.make_excepthook(str(tmp_path / "x.log")))
    app, router = make_router(calls, [])
    router.ready(calls.here.append)
    app.deliver(FileOpenEvent("", url="yesoncheck://first"))
    wait_until(lambda: shown)
    process_events()
    assert len(shown) == 1 and "yesoncheck://first" in shown[0]
    err = capsys.readouterr().err
    assert "yesoncheck://second" in err and "오류 창이 이미 열려 있어" in err


def test_failure_while_reporting_is_written_to_original_stderr(qapp, calls, fake_register, dialogs, monkeypatch):
    """알리다 또 실패해도(기록 파일 쓰기 실패·오류 창 실패) eventFilter·Qt 루프 밖으로 내보내지 않고(PyQt5는 프로세스를 끝냄)
    원래 stderr(sys.__stderr__)에 남김."""
    import io

    from yesoncheck import error_window

    class BrokenStream:
        def write(self, text):
            raise OSError(28, "No space left on device")

        def flush(self):
            raise OSError(28, "No space left on device")

    original = io.StringIO()
    escaped = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc_info: escaped.append(exc_info))  # PyQt5가 abort 대신 부름
    monkeypatch.setattr(sys, "__stderr__", original)
    app, router = make_router(calls, [])
    router.ready(calls.here.append)

    # 1) 기록(stderr)부터 실패 — eventFilter 안
    monkeypatch.setattr(sys, "stderr", BrokenStream())
    assert app.deliver(FileOpenEvent("", url="yesoncheck://broken-log")) is True  # 밖으로 예외가 나가지 않음
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    process_events()
    text = original.getvalue()
    assert mac_app_events.FILE_OPEN_FAILED_TEXT in text and "yesoncheck://broken-log" in text and "No space left" in text

    # 2) 오류 창이 실패 — Qt 루프의 미룬 일 안
    original.seek(0)
    original.truncate()

    def broken_window(text):
        raise RuntimeError("창을 띄우지 못함 (시험)")

    monkeypatch.setattr(error_window, "show_window", broken_window)
    app.deliver(FileOpenEvent("", url="yesoncheck://broken-window"))
    process_events()
    text = original.getvalue()
    assert "yesoncheck://broken-window" in text and "창을 띄우지 못함 (시험)" in text
    assert escaped == []
