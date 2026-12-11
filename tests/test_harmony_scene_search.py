"""harmony_scene_search: 뒤에서 씬 찾기 엔진 (Qt 없음 — tmp_path의 가짜 데이터베이스·가짜 listdir/busy/clock만).

스레드 시험은 시간으로 단언하지 않음: 문(threading.Event)으로 읽기를 세워 두고 '지금 읽는 수'를 세며, 기다림은 모두 조건 + 안전 한도(SAFETY_S)."""
import os
import threading
import time
from collections import Counter, defaultdict

import pytest

from yesoncheck import harmony_scene, harmony_scene_search as hss
from yesoncheck.harmony_scene import HarmonyDbMissing, SceneRef
from yesoncheck.harmony_scene_search import SceneSearch, SearchResult

SAFETY_S = 5  # 기다림의 안전 한도 — 이 안에 안 되면 시험 실패(멈추지 않음)


def wait_until(condition, timeout, what="조건이 맞지 않았습니다"):
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{timeout}초 안에 — {what}")
        time.sleep(0.005)


def make_db(tmp_path, files):
    """files: `jobs/` 아래 상대 경로(빈 파일) 또는 '/'로 끝나는 빈 폴더."""
    db = tmp_path / "db"
    (db / "jobs").mkdir(parents=True)
    for rel in files:
        target = db / "jobs" / rel
        if rel.endswith("/"):
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"")
    return db


def frames_dir(db, job, scene):
    return os.path.join(str(db), "jobs", job, f"scene-{scene}", "frames")


class FakeBusy:
    """busy 자리 — 값은 시험이 바꾸고, 부른 스레드 이름을 차례로 적음."""

    def __init__(self, value=False):
        self.value = value
        self.lock = threading.Lock()
        self.callers = []

    def __call__(self):
        with self.lock:
            self.callers.append(threading.current_thread().name)
            return self.value

    def calls_since(self, mark):
        with self.lock:
            return Counter(self.callers[mark:])

    def mark(self):
        with self.lock:
            return len(self.callers)


class GatedListdir:
    """listdir 자리 — frames 읽기마다 그때 단계(phase)의 문에서 기다리고, 단계별로 지금 읽는 수·최대 동시 수·읽은 경로를 셈.
    job·jobs 읽기는 문 없이 그대로. 문이 SAFETY_S 안에 안 열리면 RuntimeError(→ 찾기의 error — 시험이 멈추지 않음)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.phase = 1
        self.gates = defaultdict(threading.Event)
        self.active = Counter()
        self.max_active = Counter()
        self.entries = []  # (phase, 스레드 이름, 경로)
        self.all_open = False

    def __call__(self, path):
        names = os.listdir(path)
        if os.path.basename(path) != "frames":
            return names
        with self.lock:
            phase = self.phase
            gate = self.gates[phase]
            self.active[phase] += 1
            self.max_active[phase] = max(self.max_active[phase], self.active[phase])
            self.entries.append((phase, threading.current_thread().name, path))
            if self.all_open:
                gate.set()
        try:
            if not gate.wait(SAFETY_S):
                raise RuntimeError(f"시험의 문이 {SAFETY_S}초 안에 열리지 않았습니다: {path}")
            return names
        finally:
            with self.lock:
                self.active[phase] -= 1

    def reading(self, phase=None):
        with self.lock:
            return sum(self.active.values()) if phase is None else self.active[phase]

    def paths(self, phase):
        with self.lock:
            return [p for ph, _, p in self.entries if ph == phase]

    def open(self, phase):
        with self.lock:
            self.gates[phase].set()

    def open_all(self):
        with self.lock:
            self.all_open = True
            for gate in self.gates.values():
                gate.set()


@pytest.fixture
def searches():
    """만든 찾기를 시험 끝에 멈추고 문을 열어 스레드가 남지 않게 함."""
    made = []
    yield made
    for search, listdir in made:
        search.stop()
        if listdir is not None:
            listdir.open_all()
    for search, _ in made:
        wait_until(lambda: not search.running, SAFETY_S, "시험 뒤 찾기 스레드가 끝나지 않았습니다")


def twelve_scene_db(tmp_path):
    files = [f"JOB_A/scene-{i:03d}/frames/shot_{i:03d}.mov" for i in range(1, 7)]
    files += [f"JOB_B/scene-{i:03d}/frames/shot_{i:03d}.mov" for i in range(7, 13)]
    return make_db(tmp_path, files)


def test_whole_table_and_counts(tmp_path, searches):
    db = make_db(tmp_path, [
        "JOB_A/scene-010/frames/shot_a_v01.mov",
        "JOB_A/scene-010/frames/shot_b.mp4",
        "JOB_A/scene-010/frames/seq_c-0001.tga",
        "JOB_A/scene-010/frames/seq_c-0002.tga",
        "JOB_A/scene-010/frames/preview-x.mov",
        "JOB_A/scene-010/frames/single_d-0001.tga",
        "JOB_A/scene-020/frames/",  # 렌더 없는 씬
        "JOB_A/not_a_scene/frames/shot_z.mov",  # scene-이 아닌 폴더는 읽지 않음
        "JOB_B/scene-030/frames/shot_e.mov",
        "JOB_B/scene-040/",  # frames 없는 씬
        "notes.txt",  # jobs 안의 파일
    ])
    times = iter([100.0])
    search = SceneSearch({"shot_a_v01", "nope"}, lambda: False, root_of=lambda: str(db),
                         clock=lambda: next(times, 102.5))
    searches.append((search, None))
    search.start()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다")
    result = search.result()
    a10, b30 = SceneRef("JOB_A", "010"), SceneRef("JOB_B", "030")
    assert result.error is None
    assert result.table == {"shot_a_v01": (a10,), "shot_b": (a10,), "seq_c": (a10,), "shot_e": (b30,)}
    assert result.scenes == 4
    assert result.unreadable == ()
    assert result.root == str(db)
    assert result.keys == frozenset({"shot_a_v01", "nope"})
    assert result.counts() == (1, 0, 1)
    assert result.seconds == pytest.approx(2.5)
    wait_until(lambda: not search.running, SAFETY_S, "찾기 스레드가 끝나지 않았습니다")
    assert search.result() is result
    search.stop()
    assert search.result() is None  # 멈춘 뒤 None — 이미 끝난 찾기도


def test_same_name_in_two_scenes_keeps_both(tmp_path, searches):
    db = make_db(tmp_path, ["JOB_B/scene-020/frames/shot_x.mov", "JOB_A/scene-010/frames/shot_x.mov"])
    search = SceneSearch({"shot_x"}, lambda: False, root_of=lambda: str(db))
    searches.append((search, None))
    search.start()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다")
    result = search.result()
    assert result.table["shot_x"] == (SceneRef("JOB_A", "010"), SceneRef("JOB_B", "020"))
    assert result.counts() == (1, 1, 0)


def test_frames_subfolders_are_not_read(tmp_path, searches):
    db = make_db(tmp_path, ["JOB_A/scene-010/frames/shot_a.mov", "JOB_A/scene-010/frames/sub/hidden.mov"])
    search = SceneSearch({"hidden"}, lambda: False, root_of=lambda: str(db))
    searches.append((search, None))
    search.start()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다")
    result = search.result()
    assert result.table == {"shot_a": (SceneRef("JOB_A", "010"),)}
    assert result.counts() == (0, 0, 1)


def test_unreadable_folder_is_listed_not_fatal(tmp_path, searches):
    db = make_db(tmp_path, ["JOB_A/scene-010/frames/shot_a.mov", "JOB_A/scene-020/frames/shot_b.mov"])
    blocked = frames_dir(db, "JOB_A", "020")

    def listdir(path):
        if path == blocked:
            raise PermissionError("막힘")
        return os.listdir(path)

    search = SceneSearch({"shot_a", "shot_b"}, lambda: False, root_of=lambda: str(db), listdir=listdir)
    searches.append((search, None))
    search.start()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다")
    result = search.result()
    assert result.error is None
    assert result.unreadable == ((blocked, "PermissionError: 막힘"),)
    assert result.table == {"shot_a": (SceneRef("JOB_A", "010"),)}
    assert result.scenes == 2
    assert result.counts() == (1, 0, 1)


def test_root_or_jobs_folder_failure_is_a_search_error(tmp_path, searches, monkeypatch):
    # 뿌리를 못 찾음 — root_of를 주지 않으면 부를 때 harmony_scene.db_root(모듈 속성)를 씀
    def missing():
        raise HarmonyDbMissing("하모니 데이터베이스(/nowhere)를 찾지 못했습니다")

    monkeypatch.setattr(harmony_scene, "db_root", missing)
    search = SceneSearch({"shot_a"}, lambda: False)
    searches.append((search, None))
    search.start()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다")
    result = search.result()
    assert "Traceback" in result.error
    assert "HarmonyDbMissing" in result.error and "하모니 데이터베이스" in result.error
    assert result.table == {}
    assert result.counts() == (0, 0, 1)

    # jobs 폴더 없음
    db = tmp_path / "db_without_jobs"
    db.mkdir()
    search = SceneSearch({"shot_a"}, lambda: False, root_of=lambda: str(db))
    searches.append((search, None))
    search.start()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다")
    result = search.result()
    assert "Traceback" in result.error and "FileNotFoundError" in result.error
    assert result.table == {}
    wait_until(lambda: not search.running, SAFETY_S, "실패한 찾기의 스레드가 끝나지 않았습니다")


@pytest.mark.parametrize("where", ["listdir", "busy"])
def test_unexpected_error_in_a_worker_ends_the_search_with_error(tmp_path, searches, where):
    """예상 못 한 예외(읽기 갈래 안의 ValueError, busy 콜백의 예외)는 삼키지 않고 결과의 error(트레이스백)로 끝 — 기다림이 멈추지 않음."""
    db = twelve_scene_db(tmp_path)
    broken = frames_dir(db, "JOB_A", "003")

    def listdir(path):
        if where == "listdir" and path == broken:
            raise ValueError("이상한 이름")
        return os.listdir(path)

    def busy():
        if where == "busy":
            raise RuntimeError("바쁨 콜백 고장")
        return False

    search = SceneSearch({"shot_001"}, busy, root_of=lambda: str(db), listdir=listdir)
    searches.append((search, None))
    search.start()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다")
    result = search.result()
    assert "Traceback" in result.error
    assert ("ValueError: 이상한 이름" if where == "listdir" else "RuntimeError: 바쁨 콜백 고장") in result.error
    assert result.table == {}
    wait_until(lambda: not search.running, SAFETY_S, "실패한 찾기의 스레드가 끝나지 않았습니다")


class UnprintableError(RuntimeError):
    """str()이 예외를 내는 예외."""

    def __str__(self):
        raise ValueError("str 고장")


def test_error_whose_message_cannot_be_read_still_ends_the_search(tmp_path, searches):
    """갈래의 예상 못 한 예외가 str()마저 실패해도 사유를 만들다 갈래가 죽지 않음 — 찾기가 끝나고(결과의 error·reason) '찾는 중'에
    갇히지 않음 (끝 검토 2 M3)."""
    db = twelve_scene_db(tmp_path)
    broken = frames_dir(db, "JOB_A", "003")

    def listdir(path):
        if path == broken:
            raise UnprintableError()
        return os.listdir(path)

    search = SceneSearch({"shot_001"}, lambda: False, root_of=lambda: str(db), listdir=listdir)
    searches.append((search, None))
    search.start()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다 ('찾는 중'에 갇힘)")
    result = search.result()
    assert result.reason == "UnprintableError: <str() 실패: ValueError>"
    assert "Traceback" in result.error and "UnprintableError" in result.error
    assert result.table == {}
    wait_until(lambda: not search.running, SAFETY_S, "실패한 찾기의 스레드가 끝나지 않았습니다")


def test_four_threads_when_idle_one_when_busy(tmp_path, searches):
    db = twelve_scene_db(tmp_path)
    listdir, busy = GatedListdir(), FakeBusy(False)
    search = SceneSearch({"shot_001"}, busy, root_of=lambda: str(db), listdir=listdir)
    searches.append((search, listdir))
    search.start()

    # 쉼: 네 갈래가 frames를 함께 읽음
    wait_until(lambda: listdir.reading(1) == 4, SAFETY_S, "쉴 때 네 갈래가 함께 읽지 않았습니다")
    assert listdir.max_active[1] == 4

    # 바쁨으로 바꾸고 문을 엶 → 그 뒤 시작한 읽기는 한 갈래(0번)만
    busy.value = True
    with listdir.lock:
        listdir.phase = 2
    listdir.open(1)
    wait_until(lambda: listdir.reading(2) == 1, SAFETY_S, "바쁠 때 한 갈래도 읽지 않았습니다")
    mark = busy.mark()
    others = [f"harmony-scene-search-{i}" for i in (1, 2, 3)]
    # 나머지 갈래가 바쁨을 두 번씩 더 보고(=쉬는 중) 읽기를 시작하지 않았음 — 갈래 밖 스레드가 읽기를 시작했다면 문에 막혀 다시 부르지 않음
    wait_until(lambda: all(busy.calls_since(mark)[name] >= 2 for name in others), SAFETY_S,
               "바쁠 때 갈래 밖 스레드가 쉬지 않고 읽기를 시작했습니다")
    assert listdir.reading(2) == 1
    assert listdir.max_active[2] == 1
    assert {name for ph, name, _ in listdir.entries if ph == 2} == {"harmony-scene-search-0"}

    # 다시 쉼 → 네 갈래 (0번은 아직 2단계 문에서 읽는 중)
    with listdir.lock:
        listdir.phase = 3
    busy.value = False
    wait_until(lambda: listdir.reading() == 4, SAFETY_S, "다시 쉴 때 네 갈래로 돌아오지 않았습니다")
    assert listdir.max_active[3] == 3

    listdir.open_all()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다")
    result = search.result()
    assert result.error is None
    assert len(result.table) == 12 and result.scenes == 12


def test_switch_waits_for_the_folder_being_read(tmp_path, searches):
    db = twelve_scene_db(tmp_path)
    listdir, busy = GatedListdir(), FakeBusy(False)
    search = SceneSearch({"shot_001"}, busy, root_of=lambda: str(db), listdir=listdir)
    searches.append((search, listdir))
    search.start()
    wait_until(lambda: listdir.reading(1) == 4, SAFETY_S, "쉴 때 네 갈래가 함께 읽지 않았습니다")
    in_flight = listdir.paths(1)
    assert len(in_flight) == 4

    busy.value = True  # 바쁨으로 바뀐 순간 넷이 읽는 중
    with listdir.lock:
        listdir.phase = 2
    listdir.open_all()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다")
    result = search.result()
    assert result.error is None
    for path in in_flight:  # 읽던 넷은 끊기지 않고 표에 들어감
        scene = os.path.basename(os.path.dirname(path))[len("scene-"):]
        key = f"shot_{scene}"
        assert key in result.table, f"바쁨으로 바뀔 때 읽던 폴더가 표에 없습니다: {path}"
        assert result.table[key][0].scene == scene
    assert len(result.table) == 12
    assert set(Counter(p for _, _, p in listdir.entries).values()) == {1}  # 끊고 다시 읽은 폴더 없음


def test_set_keys_mid_scan_reports_against_new_keys(tmp_path, searches):
    """[Review Focus 1] 찾는 도중 목록이 바뀜 — 훑기는 이어 가고 결과의 keys·counts는 끝날 때의 열쇠."""
    db = twelve_scene_db(tmp_path)
    listdir = GatedListdir()
    search = SceneSearch({"shot_001", "nope"}, lambda: False, root_of=lambda: str(db), listdir=listdir)
    searches.append((search, listdir))
    search.start()
    wait_until(lambda: listdir.reading(1) == 4, SAFETY_S, "읽기가 문에 서지 않았습니다")
    search.set_keys({"shot_012"})
    listdir.open_all()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다")
    result = search.result()
    assert result.keys == frozenset({"shot_012"})
    assert result.counts() == (1, 0, 0)
    assert len(result.table) == 12  # 표는 열쇠와 상관없이 데이터베이스 전체


def test_stop_ends_threads_and_gives_no_result(tmp_path, searches):
    db = twelve_scene_db(tmp_path)
    listdir = GatedListdir()
    search = SceneSearch({"shot_001"}, lambda: False, root_of=lambda: str(db), listdir=listdir)
    searches.append((search, listdir))
    search.start()
    wait_until(lambda: listdir.reading(1) == 4, SAFETY_S, "읽기가 문에 서지 않았습니다")
    search.stop()  # 표지만 — 읽던 넷이 문에 서 있어도 곧바로 돌아옴
    assert search.running is True
    listdir.open_all()
    wait_until(lambda: not search.running, SAFETY_S, "stop 뒤 찾기 스레드가 끝나지 않았습니다")
    assert search.result() is None
    assert len(listdir.entries) == 4  # 읽던 폴더만 끝내고 새 폴더는 읽지 않음


def test_unexpected_error_after_stop_is_logged_not_swallowed(tmp_path, searches, capsys):
    """stop 뒤라 결과에 넣을 수 없는 예상 못 한 오류도 조용히 사라지지 않고 stderr에 트레이스백째."""
    db = twelve_scene_db(tmp_path)
    gate = GatedListdir()

    def listdir(path):
        names = gate(path)
        if os.path.basename(path) == "frames":
            raise ValueError("멈춘 뒤의 고장")
        return names

    search = SceneSearch({"shot_001"}, lambda: False, root_of=lambda: str(db), listdir=listdir)
    searches.append((search, gate))
    search.start()
    wait_until(lambda: gate.reading(1) == 4, SAFETY_S, "읽기가 문에 서지 않았습니다")
    search.stop()
    gate.open_all()
    wait_until(lambda: not search.running, SAFETY_S, "stop 뒤 찾기 스레드가 끝나지 않았습니다")
    assert search.result() is None
    err = capsys.readouterr().err
    assert err.count("ValueError: 멈춘 뒤의 고장") == 4
    assert "[하모니]" in err and "Traceback" in err


def test_start_twice_is_an_error(tmp_path, searches):
    db = make_db(tmp_path, ["JOB_A/scene-010/frames/shot_a.mov"])
    search = SceneSearch({"shot_a"}, lambda: False, root_of=lambda: str(db))
    searches.append((search, None))
    assert search.running is False and search.result() is None
    search.start()
    with pytest.raises(RuntimeError):
        search.start()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다")


def test_log_lines_exact():
    ref = SceneRef("JOB_A", "010")
    result = SearchResult(root="/db", table={"a": (ref,), "b": (ref, SceneRef("JOB_B", "020"))},
                          keys=frozenset({"a", "b", "c"}), scenes=5, unreadable=(), seconds=0.42)
    assert hss.describe_where(["/a/b"]) == "/a/b"
    assert hss.describe_where(["/a/b", "/c", "/d"]) == "/a/b 외 2곳"
    assert hss.start_line(3, "/a/b") == "[하모니] 씬 찾기 시작: 이름 3개 — /a/b"
    assert hss.end_line(result, "/a/b") == "[하모니] 씬 찾기 끝: 찾음 2개(여러 씬 1개)·못 찾음 1개, 씬 5개 0.4초 (쉰 시간 포함) — /a/b"
    assert hss.unreadable_lines(result) == []

    unreadable = tuple((f"/db/jobs/J{i}", f"PermissionError: 막힘 {i}") for i in range(7))
    several = SearchResult(root="/db", table=result.table, keys=result.keys, scenes=5, unreadable=unreadable, seconds=0.42)
    assert hss.end_line(several, "/a/b") == ("[하모니] 씬 찾기 끝: 찾음 2개(여러 씬 1개)·못 찾음 1개, 씬 5개 0.4초 (쉰 시간 포함) — /a/b"
                                             " · 읽지 못한 폴더 7개")
    assert hss.unreadable_lines(several) == [f"[하모니]   읽지 못함: /db/jobs/J{i} — PermissionError: 막힘 {i}" for i in range(5)] + [
        "[하모니]   … 외 2개"]

    failed = SearchResult(root="", table={}, keys=frozenset({"a"}), scenes=0, unreadable=(), seconds=0.1,
                          error="Traceback (most recent call last):\n  File \"x\", line 1\nHarmonyDbMissing: 하모니 데이터베이스(/x)를 찾지 못했습니다\n")
    assert hss.failure_line(failed, "/a/b") == "[하모니] 씬 찾기 실패: HarmonyDbMissing: 하모니 데이터베이스(/x)를 찾지 못했습니다 — /a/b"
    assert hss.memory_line(2, 0, 1, "/a/b") == "[하모니] 씬 찾기 없이 기억한 표로: 찾음 2개(여러 씬 0개)·못 찾음 1개 — /a/b"


def test_merge_unreadable_keeps_old_links_only_under_folders_it_could_not_read():
    """읽지 못한 폴더가 있는 다시 훑기 (끝 검토 M1 — NAS가 잠깐 끊김): 새로 읽은 곳의 씬은 새 결과대로(옛 연결은 버림), 읽지 못한 job·
    frames 폴더 아래 씬의 옛 연결은 남김. 읽지 못한 폴더가 없으면 새 표 그대로."""
    root = os.path.join(os.sep, "db")
    a, b, c, d = SceneRef("JOB_A", "010"), SceneRef("JOB_B", "020"), SceneRef("JOB_C", "030"), SceneRef("JOB_B", "021")
    old = {"kept": (a,), "moved": (b,), "both": (a, b), "gone": (b,), "frame": (d,)}
    new = {"moved": (c,), "both": (b,)}

    def result(*unread):
        return SearchResult(root=root, table=new, keys=frozenset(), scenes=3, unreadable=tuple((path, "PermissionError: 막힘")
                                                                                            for path in unread), seconds=0.1)

    assert hss.merge_unreadable(old, result()) == new
    job_a = os.path.join(root, "jobs", "JOB_A")
    assert hss.merge_unreadable(old, result(job_a)) == {"kept": (a,), "moved": (c,), "both": (a, b)}  # JOB_A 폴더를 못 읽음
    frames_d = os.path.join(root, "jobs", "JOB_B", "scene-021", "frames")
    assert hss.merge_unreadable(old, result(frames_d)) == {"moved": (c,), "both": (b,), "frame": (d,)}  # 그 씬의 frames만 못 읽음
    assert hss.merge_unreadable({}, result(job_a)) == new


def test_constants():
    assert (hss.SEARCH_THREADS_IDLE, hss.SEARCH_THREADS_BUSY) == (4, 1)
    assert hss.BUSY_POLL_S == 0.05 and hss.UNREADABLE_LOG_LIMIT == 5 and hss.LOG_PREFIX == "[하모니]"


# ---------------------------------------------------------------- 씬 폴더 링크 (Mac 공유 위치가 다른 Mac)

def _run(search, searches):
    searches.append((search, None))
    search.start()
    wait_until(lambda: search.result() is not None, SAFETY_S, "찾기가 끝나지 않았습니다")
    return search.result()


def test_frames_are_listed_at_the_place_the_link_points_to_but_keyed_by_the_db_path(tmp_path, searches):
    db = make_db(tmp_path, ["JOB_A/scene-010/frames/shot_a.mov"])
    real = tmp_path / "elsewhere" / "scene-010"
    listed = []

    def here(scene_dir):
        return str(real) if scene_dir.endswith("scene-010") else scene_dir

    (real / "frames").mkdir(parents=True)
    (real / "frames" / "shot_b.mov").write_bytes(b"")

    def listdir(path):
        listed.append(path)
        return os.listdir(path)

    result = _run(SceneSearch({"shot_a", "shot_b"}, lambda: False, root_of=lambda: str(db), listdir=listdir, scene_dir_here=here),
                  searches)
    assert os.path.join(str(real), "frames") in listed
    assert frames_dir(db, "JOB_A", "010") not in listed
    assert result.table == {"shot_b": (SceneRef("JOB_A", "010"),)}


def test_resolve_failures_are_unreadable_with_the_db_path_not_silently_dropped(tmp_path, searches):
    db = make_db(tmp_path, ["JOB_A/scene-010/frames/shot_a.mov", "JOB_A/scene-020/frames/shot_b.mov"])

    def here(scene_dir):
        if scene_dir.endswith("scene-010"):
            raise PermissionError("막힘")
        if scene_dir.endswith("scene-020"):
            raise harmony_scene.paths.PathMapError("맞는 공유가 여럿")
        return scene_dir

    result = _run(SceneSearch({"shot_a", "shot_b"}, lambda: False, root_of=lambda: str(db), scene_dir_here=here), searches)
    assert result.error is None
    assert result.unreadable == ((frames_dir(db, "JOB_A", "010"), "PermissionError: 막힘"),
                                 (frames_dir(db, "JOB_A", "020"), "PathMapError: 맞는 공유가 여럿"))
    assert result.table == {}


def test_missing_or_not_a_folder_after_resolving_is_nothing_to_read(tmp_path, searches):
    db = make_db(tmp_path, ["JOB_A/scene-010/frames/shot_a.mov"])
    result = _run(SceneSearch({"shot_a"}, lambda: False, root_of=lambda: str(db),
                              scene_dir_here=lambda d: str(tmp_path / "no_such_place")), searches)
    assert result.unreadable == () and result.table == {} and result.error is None


def test_default_scene_dir_here_is_read_from_harmony_scene_at_call_time(tmp_path, searches, monkeypatch):
    db = make_db(tmp_path, ["JOB_A/scene-010/frames/shot_a.mov"])
    calls = []
    monkeypatch.setattr(harmony_scene, "scene_dir_here", lambda d: calls.append(d) or d)
    result = _run(SceneSearch({"shot_a"}, lambda: False, root_of=lambda: str(db)), searches)
    assert calls == [os.path.join(str(db), "jobs", "JOB_A", "scene-010")]
    assert result.table == {"shot_a": (SceneRef("JOB_A", "010"),)}


@pytest.mark.skipif(os.name == "nt", reason="Windows에서는 심볼릭 링크 만들기에 권한이 필요하고, 이 동작은 Mac 전용")
def test_real_broken_absolute_links_are_found_only_when_to_native_maps_them(tmp_path, searches, monkeypatch):
    top = "no_such_top_xyz"
    real = tmp_path / "mnt" / top / "J" / "scene-1"
    (real / "frames").mkdir(parents=True)
    (real / "frames" / "shot_a.mov").write_bytes(b"")
    db = tmp_path / "db"
    (db / "jobs" / "J").mkdir(parents=True)
    os.symlink(f"/{top}/J/scene-1", db / "jobs" / "J" / "scene-1")
    monkeypatch.setattr(harmony_scene.sys, "platform", "darwin")

    monkeypatch.setattr(harmony_scene.paths, "to_native", lambda p: p)  # 바꾸지 않으면 예전처럼 못 찾음 (끊긴 링크 = 없음)
    result = _run(SceneSearch({"shot_a"}, lambda: False, root_of=lambda: str(db)), searches)
    assert result.table == {} and result.unreadable == ()

    monkeypatch.setattr(harmony_scene.paths, "to_native", lambda p: str(tmp_path / "mnt") + p)
    result = _run(SceneSearch({"shot_a"}, lambda: False, root_of=lambda: str(db)), searches)
    assert result.table == {"shot_a": (SceneRef("J", "1"),)}


# ---------------------------------------------------------------- 바꿔도 대상이 없는 링크는 세어 알림 (최종 검토 — 조용한 '렌더 없음' 방지)

def dangling_db(tmp_path, targets):
    """db/jobs/J/scene-<i> 를 targets[i]로 가는 끊긴 절대 링크로 (진짜 심볼릭 링크) + 링크 아닌 없는 씬 폴더는 만들 수 없으니 일반 폴더 하나(frames 없음)."""
    db = tmp_path / "db"
    (db / "jobs" / "J").mkdir(parents=True)
    for i, target in enumerate(targets):
        os.symlink(target, db / "jobs" / "J" / f"scene-{i}")
    (db / "jobs" / "J" / "scene-plain").mkdir()  # 링크 아님 — 세지 않음(예전 동작)
    return db


@pytest.mark.skipif(os.name == "nt", reason="Windows에서는 심볼릭 링크 만들기에 권한이 필요하고, 이 동작은 Mac 전용")
def test_links_still_dangling_after_mapping_are_counted_by_target_root_without_changing_the_table(tmp_path, searches):
    db = dangling_db(tmp_path, ["/CH_PROPS/a/scene", "/CH_PROPS/b/scene", "/usadata3/c/scene", "/usadata3/d/scene", "/usadata3/e/scene"])
    here = lambda d: harmony_scene.scene_dir_here(d, "darwin", to_native=lambda p: "/System/Volumes/Data/mnt" + p)  # noqa: E731
    result = _run(SceneSearch({"shot_a"}, lambda: False, root_of=lambda: str(db), scene_dir_here=here), searches)
    assert result.dangling == (("/usadata3", 3), ("/CH_PROPS", 2))  # 많은 순
    assert result.unreadable == () and result.table == {} and result.error is None
    assert hss.dangling_line(result) == "[하모니] 링크를 이 Mac의 경로로 바꿔도 대상이 없는 씬 폴더 5개 — /usadata3 3 · /CH_PROPS 2"


def test_no_dangling_line_without_links(tmp_path, searches):
    db = make_db(tmp_path, ["JOB_A/scene-010/frames/shot_a.mov"])
    result = _run(SceneSearch({"shot_a"}, lambda: False, root_of=lambda: str(db)), searches)
    assert result.dangling == () and hss.dangling_line(result) is None


@pytest.mark.skipif(os.name == "nt", reason="Windows에서는 심볼릭 링크 만들기에 권한이 필요하고, 이 동작은 Mac 전용")
def test_a_working_link_whose_scene_has_no_frames_is_not_counted_as_dangling(tmp_path, searches):
    """링크가 바뀐 자리에 씬 폴더가 있으면(frames만 없음 = 렌더 없는 씬) 끊긴 링크가 아님 — 거짓 진단 줄을 내지 않음."""
    (tmp_path / "mnt" / "usadata2" / "J" / "scene-0").mkdir(parents=True)  # 씬 폴더는 있고 frames는 없음
    db = tmp_path / "db"
    (db / "jobs" / "J").mkdir(parents=True)
    os.symlink("/usadata2/J/scene-0", db / "jobs" / "J" / "scene-0")
    here = lambda d: harmony_scene.scene_dir_here(d, "darwin", to_native=lambda p: str(tmp_path / "mnt") + p)  # noqa: E731
    result = _run(SceneSearch({"shot_a"}, lambda: False, root_of=lambda: str(db), scene_dir_here=here), searches)
    assert result.dangling == () and hss.dangling_line(result) is None
    assert result.unreadable == () and result.table == {} and result.error is None
