"""harmony_scene: 하모니 씬 규칙 (Qt 없음 — 합성 이름·tmp_path·가짜 runner만)."""
import os
import subprocess
import sys
import unicodedata
from types import SimpleNamespace

import pytest

from yesoncheck import harmony_scene as hs
from yesoncheck.harmony_scene import SceneRef


def test_scene_from_path_mac_forms():
    ref = SceneRef("JOB_A", "010")
    assert hs.scene_from_path("/db/jobs/JOB_A/scene-010/frames/shot_a_v01.mov") == ref
    assert hs.scene_from_path("/db/jobs/JOB_A/scene-010/frames/shot_b.seq") == ref
    for bad in ("/db/jobs/JOB_A/scene-010/shot.mov", "/db/jobs/JOB_A/frames/x.mov",
                "/db/jobs/JOB_A/scene-/frames/x.mov", "scene-010/frames/x.mov",
                "/db/jobs/JOB_A/scene-010/frames/sub/x.mov"):
        assert hs.scene_from_path(bad) is None
    assert str(ref) == "JOB_A / 010"


def test_scene_from_path_windows_forms():
    ref = SceneRef("JOB_A", "010")
    for path in (r"\\nas\share\work\JOB_A\scene-010\frames\x.mov", r"Z:\work\JOB_A\scene-010\frames\x.mov",
                 r"Z:/work/JOB_A\scene-010/frames/x.mov", r"C:\USA_DB\jobs\JOB_A\scene-010\frames\x.mov"):
        assert hs.scene_from_path(path) == ref
    assert hs.scene_from_path(r"\\nas\share\JOB_A\Scene-010\Frames\x.mov") == ref


def test_name_key_nfc_and_casefold():
    nfd = unicodedata.normalize("NFD", "샷_A")
    assert nfd != "샷_A"
    assert hs.name_key(nfd) == hs.name_key("샷_a")


def test_item_key_movie_and_sequence():
    assert hs.item_key("/x/Shot_A_V01.MOV") == "shot_a_v01"
    assert hs.item_key("/x/Shot_A_V01.mkv") == "shot_a_v01"
    assert hs.item_key("/x/shot_b.seq") == "shot_b"
    assert hs.item_key(r"Z:\x\Shot.mov") == "shot"


def test_frames_keys_follow_the_list_rules():
    names = ["a.mov", "B.MP4", "c-0001.tga", "c-0002.tga", "d-0001.tga", "preview-x.mov",
             "preview-0123456789abcdef-1.tga", "preview-0123456789abcdef-2.tga", "preview_e.mov", "._f.mov", "g.mkv"]
    assert hs.frames_keys(names) == {"a", "b", "c", "preview_e"}


def test_parse_job_table():
    assert hs.parse_job_table("JOB_A,ENV_X\nJOB,B,ENV_Y\n\nJOB_C,\n") == {"JOB_A": "ENV_X", "JOB,B": "ENV_Y", "JOB_C": ""}
    with pytest.raises(ValueError):
        hs.parse_job_table("no comma")


def _done(code=0, out="", err=""):
    return subprocess.CompletedProcess([], code, out, err)


def test_read_job_table_runs_dbu_and_ignores_stderr_notice():
    calls = []

    def runner(args, timeout_s):
        calls.append((args, timeout_s))
        return _done(0, "JOB_A,ENV_X\n", 'Expecting configuration file "/x/shortcuts.conf"\n')

    table = hs.read_job_table("/bin/dbu", "/root", runner)
    assert calls == [(["/bin/dbu", "-l", "-c", "-sh", "Name,Env", os.path.join("/root", "online_jobs", "jobs.db")], 30)]
    assert table.envs == {"JOB_A": "ENV_X"}
    assert table.command == tuple(calls[0][0])


def test_read_job_table_failures_are_dbu_errors():
    def fail(code):
        return lambda a, t: _done(code, "OUT_TEXT", "ERR_TEXT")

    with pytest.raises(hs.DbuError) as e:
        hs.read_job_table("/bin/dbu", "/root", fail(2))
    for part in ("종료 코드 2", "/bin/dbu", "OUT_TEXT", "ERR_TEXT"):
        assert part in str(e.value)

    def missing(a, t):
        raise FileNotFoundError("x")

    def slow(a, t):
        raise subprocess.TimeoutExpired(a, t)

    for runner, text in ((missing, "dbu를 찾지 못했습니다: /bin/dbu"), (slow, "30초"),
                         (lambda a, t: _done(0, "no comma"), "no comma")):
        with pytest.raises(hs.DbuError, match=text) as e:
            hs.read_job_table("/bin/dbu", "/root", runner)
        assert e.value.__cause__ is not None


def test_read_job_table_sets_returncode_only_on_nonzero_exit():
    with pytest.raises(hs.DbuError) as e:
        hs.read_job_table("/bin/dbu", "/root", lambda a, t: _done(2, "", "Could not connect"))
    assert e.value.returncode == 2

    def missing(a, t):
        raise FileNotFoundError("x")

    def slow(a, t):
        raise subprocess.TimeoutExpired(a, t)

    for runner in (missing, slow, lambda a, t: _done(0, "no comma")):
        with pytest.raises(hs.DbuError) as e:
            hs.read_job_table("/bin/dbu", "/root", runner)
        assert e.value.returncode is None
    assert hs.DbuError("x").returncode is None


def test_db_root_mac_uses_to_native(monkeypatch, tmp_path):
    """Mac 뿌리는 `paths.to_native(MAC_DB_ROOT)`를 거침 — 기록하는 대역으로 확인(OS·이 Mac의 마운트 맵에 기대지 않음)."""
    real = tmp_path / "mounted"
    real.mkdir()
    seen = []

    def fake_to_native(mac_path):
        seen.append(mac_path)
        return str(real)

    monkeypatch.setattr(hs.paths, "to_native", fake_to_native)
    assert hs.db_root("darwin") == str(real)
    assert seen == [hs.MAC_DB_ROOT]
    gone = str(tmp_path / "none")
    monkeypatch.setattr(hs.paths, "to_native", lambda mac_path: gone)
    with pytest.raises(hs.HarmonyDbMissing) as e:
        hs.db_root("darwin")
    assert gone in str(e.value)


def test_db_root_windows_folder_shortcut_and_missing(tmp_path):
    drive = str(tmp_path) + os.sep
    expected = os.path.join(drive, "USA_DB")
    with pytest.raises(hs.HarmonyDbMissing) as e:
        hs.db_root("win32", drive_root=drive)
    assert f"하모니 데이터베이스({expected})를 찾지 못했습니다" in str(e.value)
    real = tmp_path / "elsewhere"
    real.mkdir()
    lnk = expected + ".lnk"
    open(lnk, "w").close()
    assert hs.db_root("win32", drive_root=drive, shortcut_targets=lambda l: {l[0]: str(real)}) == str(real)

    from yesoncheck.path_map_setup import ShortcutError

    def boom(l):
        raise ShortcutError("x")

    with pytest.raises(hs.HarmonyDbMissing) as e:
        hs.db_root("win32", drive_root=drive, shortcut_targets=boom)
    assert isinstance(e.value.__cause__, ShortcutError)
    os.mkdir(expected)
    assert hs.db_root("win32", drive_root=drive) == expected


def test_db_root_windows_shortcut_target_that_is_not_a_folder_is_named(tmp_path):
    """바로 가기는 풀렸는데 대상이 폴더가 아니거나 닿지 않음(끊긴 공유) → 글에 바로 가기 자리와 대상 경로 (끝 검토 M2 — 예전에는
    '<드라이브>\\USA_DB를 찾지 못했습니다'뿐이라 어디를 가리켰는지 몰랐음)."""
    drive = str(tmp_path) + os.sep
    folder = os.path.join(drive, "USA_DB")
    open(folder + ".lnk", "w").close()
    a_file = tmp_path / "a_file"
    a_file.write_text("")
    for target in (str(tmp_path / "unreachable" / "share"), str(a_file)):
        with pytest.raises(hs.HarmonyDbMissing) as e:
            hs.db_root("win32", drive_root=drive, shortcut_targets=lambda l, target=target: {l[0]: target})
        assert folder in str(e.value) and target in str(e.value)


def test_db_root_windows_shortcut_failure_given_as_a_value(tmp_path):
    """shortcut_targets가 그 바로 가기의 실패를 값(ShortcutError)으로 돌려줌 → HarmonyDbMissing(원인 그대로·사유 글)."""
    from yesoncheck.path_map_setup import ShortcutError

    drive = str(tmp_path) + os.sep
    folder = os.path.join(drive, "USA_DB")
    open(folder + ".lnk", "w").close()
    failure = ShortcutError("PowerShell이 시간 안에 끝나지 않았습니다")
    with pytest.raises(hs.HarmonyDbMissing) as e:
        hs.db_root("win32", drive_root=drive, shortcut_targets=lambda l: {l[0]: failure})
    assert e.value.__cause__ is failure
    assert f"하모니 데이터베이스({folder})의 바로 가기를 읽지 못했습니다: PowerShell이 시간 안에 끝나지 않았습니다" in str(e.value)


def _table(envs=None):
    return hs.JobTable(envs if envs is not None else {"JOB_P": "ENV_P", "JOB_E": ""}, ("dbu", "-l"), "line1\nline2\n")


def test_prepare_open_job_missing_from_table(tmp_path):
    (tmp_path / "jobs" / "JOB_Q" / "scene-010" / "stage").mkdir(parents=True)
    with pytest.raises(hs.HarmonySceneError) as e:
        hs.prepare_open(SceneRef("JOB_Q", "010"), _table(), str(tmp_path))
    text = str(e.value)
    assert "JOB_Q" in text and "dbu -l" in text and "line1" in text


def test_prepare_open_empty_env_missing_stage_and_unreadable_stage(tmp_path):
    with pytest.raises(hs.HarmonySceneError, match="환경이 비어 있습니다"):
        hs.prepare_open(SceneRef("JOB_E", "010"), _table(), str(tmp_path))
    with pytest.raises(hs.HarmonySceneError, match="씬 폴더가 없습니다"):
        hs.prepare_open(SceneRef("JOB_P", "010"), _table(), str(tmp_path))

    def denied(p):
        raise PermissionError("no")

    with pytest.raises(PermissionError):
        hs.prepare_open(SceneRef("JOB_P", "010"), _table(), str(tmp_path), stat=denied)
    (tmp_path / "jobs" / "JOB_P" / "scene-010" / "stage").mkdir(parents=True)
    assert hs.prepare_open(SceneRef("JOB_P", "010"), _table(), str(tmp_path)) == "ENV_P"
    assert hs.stage_path("/r", SceneRef("J", "1")) == "/r/jobs/J/scene-1/stage"


def test_link_for_states():
    ref = SceneRef("JOB_A", "010")
    other = (SceneRef("JOB_B", "020"),)
    table = {"shot": other}
    scene_path = "/db/jobs/JOB_A/scene-010/frames/shot.mov"
    plain = "/work/shot.mov"
    kw = dict(from_job_list=False, table=table, searching=True, failure="F", root="/R")
    assert hs.link_for(scene_path, **dict(kw, from_job_list=True)) == hs.Link(hs.LINKED, (ref,))
    assert hs.link_for(plain, **dict(kw, from_job_list=True)) == hs.Link(hs.NOT_SCENE)
    assert hs.link_for(plain, **kw) == hs.Link(hs.LINKED, other)
    assert hs.link_for("/work/zzz.mov", **kw) == hs.Link(hs.SEARCHING)
    assert hs.link_for("/work/zzz.mov", **dict(kw, searching=False)) == hs.Link(hs.FAILED, detail="F")
    assert hs.link_for("/work/zzz.mov", **dict(kw, searching=False, failure=None)) == hs.Link(hs.NOT_FOUND, detail="/R")
    assert hs.link_for("/work/zzz.mov", **dict(kw, searching=False, failure=None, table=None, root=None)) == hs.Link(hs.NOT_FOUND, detail="")


def test_link_for_item_not_looked_up_by_name():
    """이름으로 찾지 않는 항목(창을 열 때 받은 파일·이 PC의 작품 목록 — 스펙 §5.2): 경로 규칙은 그대로, 아니면 기억한 표에 이름이 있어도·
    찾는 중이어도 NOT_SEARCHED (끝 검토 I2)."""
    kw = dict(from_job_list=False, table={"shot": (SceneRef("JOB_B", "020"),)}, searching=True, failure="F", root="/R",
              name_search=False)
    assert hs.link_for("/db/jobs/JOB_A/scene-010/frames/shot.mov", **kw) == hs.Link(hs.LINKED, (SceneRef("JOB_A", "010"),))
    assert hs.link_for("/work/shot.mov", **kw) == hs.Link(hs.NOT_SEARCHED)
    assert hs.link_for("/work/zzz.mov", **dict(kw, searching=False)) == hs.Link(hs.NOT_SEARCHED)


# ---------------------------------------------------------------- 씬 버전 (2026-12-10 — 하모니 버전 ▸ 현재 버전·씬 버전들)

REF = SceneRef("JOB_A", "010")
VERSIONS_OUT = "1,\n17,take_c\n16,take_b\n"  # dbu 차례 그대로 (머리글 없음, 이름이 빈 줄 `1,`)
CURRENT_OUT = "009,4\n010,17\n"  # job의 모든 씬 — `<씬 이름>,<현재 버전 ID>`
NOTICE = 'Expecting configuration file "/x/shortcuts.conf"\n'  # 성공해도 stderr에 나올 수 있는 안내 (실패 아님)


def test_version_commands():
    assert hs.versions_command("/bin/dbu", "/db", REF) == [
        "/bin/dbu", "-l", "-c", "-sh", "ID,Name", os.path.join("/db", "db_jobs", "JOB_A", "scene-010", "version.db")]
    assert hs.current_version_command("/bin/dbu", "/db", REF) == [
        "/bin/dbu", "-l", "-c", "-sh", "Name,CurrentVersion", os.path.join("/db", "db_jobs", "JOB_A", "scene.db")]


def test_parse_versions_keeps_dbu_order_empty_names_and_commas():
    versions = hs.parse_versions("1,\n3,take_c, alt\n\n2,take_b\n")
    assert versions == [hs.SceneVersion(1, ""), hs.SceneVersion(3, "take_c, alt"), hs.SceneVersion(2, "take_b")]
    assert [version.label() for version in versions] == ["1", "3 take_c, alt", "2 take_b"]
    for bad in ("no comma\n", "x,take_a\n"):
        with pytest.raises(ValueError):
            hs.parse_versions(bad)


def test_parse_current_version_picks_the_scene_line():
    assert hs.parse_current_version(CURRENT_OUT, "010") == 17
    assert hs.parse_current_version("a,b,2\n010,17\n", "a,b") == 2  # 씬 이름에 쉼표 — 마지막 쉼표로 나눔
    many = "".join(f"s{i:02d},1\n" for i in range(25))
    with pytest.raises(hs.HarmonySceneError) as e:
        hs.parse_current_version(many, "011", command=("/bin/dbu", "-l"))
    assert not isinstance(e.value, hs.DbuError)
    text = str(e.value)
    assert "011" in text and "명령: /bin/dbu -l" in text and "s19,1" in text and "s20,1" not in text  # 출력 앞 20줄
    for bad in ("010,x\n", "no comma\n"):
        with pytest.raises(ValueError):
            hs.parse_current_version(bad, "010")


def test_read_scene_versions_newest_first_with_current_commands_and_seconds():
    calls = []

    def runner(args, timeout_s):
        calls.append((list(args), timeout_s))
        return _done(0, VERSIONS_OUT if "ID,Name" in args else CURRENT_OUT, NOTICE)

    clock = iter([10.0, 10.25]).__next__
    result = hs.read_scene_versions("/bin/dbu", "/db", REF, runner, clock=clock)
    listing, current = hs.versions_command("/bin/dbu", "/db", REF), hs.current_version_command("/bin/dbu", "/db", REF)
    assert calls == [(listing, hs.DBU_TIMEOUT_S), (current, hs.DBU_TIMEOUT_S)]
    assert result == hs.SceneVersions((hs.SceneVersion(17, "take_c"), hs.SceneVersion(16, "take_b"), hs.SceneVersion(1, "")),
                                      17, (tuple(listing), tuple(current)), 0.25)


def test_read_scene_versions_keeps_a_current_number_missing_from_the_list():
    def runner(args, timeout_s):
        return _done(0, VERSIONS_OUT if "ID,Name" in args else "010,99\n")

    result = hs.read_scene_versions("/bin/dbu", "/db", REF, runner, clock=lambda: 0.0)
    assert result.current == 99 and [version.id for version in result.versions] == [17, 16, 1]


@pytest.mark.parametrize("which", ["ID,Name", "Name,CurrentVersion"])
@pytest.mark.parametrize("kind, text, code", [("missing", "dbu를 찾지 못했습니다: /bin/dbu", None), ("slow", "30초", None),
                                              ("exit", "dbu가 실패했습니다", 2), ("parse", "dbu 출력을 해석하지 못했습니다", None)])
def test_read_scene_versions_failures_are_dbu_errors(which, kind, text, code):
    """둘 중 어느 dbu든 실패하면 그 예외 — read_job_table과 같은 DbuError (returncode는 0 아닌 종료 코드에만)."""
    def runner(args, timeout_s):
        if which not in args:
            return _done(0, VERSIONS_OUT if "ID,Name" in args else CURRENT_OUT)
        if kind == "missing":
            raise FileNotFoundError("x")
        if kind == "slow":
            raise subprocess.TimeoutExpired(args, timeout_s)
        if kind == "exit":
            return _done(2, "OUT_TEXT", "Could not connect")
        return _done(0, "garbage without comma\n")

    with pytest.raises(hs.DbuError, match=text) as e:
        hs.read_scene_versions("/bin/dbu", "/db", REF, runner, clock=lambda: 0.0)
    assert e.value.returncode == code
    if kind == "exit":
        assert "Could not connect" in str(e.value) and "OUT_TEXT" in str(e.value) and which in str(e.value)


def test_read_scene_versions_scene_missing_from_scene_table():
    def runner(args, timeout_s):
        return _done(0, VERSIONS_OUT if "ID,Name" in args else "009,4\n")

    with pytest.raises(hs.HarmonySceneError) as e:
        hs.read_scene_versions("/bin/dbu", "/db", REF, runner, clock=lambda: 0.0)
    assert not isinstance(e.value, hs.DbuError)
    assert " ".join(hs.current_version_command("/bin/dbu", "/db", REF)) in str(e.value) and "009,4" in str(e.value)


def _versions_failure(kind):
    """read_scene_versions가 kind 갈래로 실패할 때의 예외 (가짜 runner)."""
    def runner(args, timeout_s):
        listing = "ID,Name" in args
        if kind == "timeout":
            raise subprocess.TimeoutExpired(args, timeout_s)
        if kind == "exit_empty":
            return _done(1, "", "")
        if kind == "exit_notice_only":
            return _done(2, "OUT", NOTICE)
        if kind == "exit":
            return _done(2, "OUT", NOTICE + "Could not connect to server\n\n")
        if kind == "parse":
            return _done(0, "garbage\n" if listing else CURRENT_OUT, NOTICE)
        return _done(0, VERSIONS_OUT if listing else "009,4\n011,2\n", NOTICE)  # scene_missing

    with pytest.raises(hs.HarmonySceneError) as e:
        hs.read_scene_versions("/bin/dbu", "/db", REF, runner, clock=lambda: 0.0)
    return e.value


@pytest.mark.parametrize("kind, expected", [
    ("exit_empty", "DbuError: dbu가 실패했습니다 — 종료 코드 1"),
    ("exit_notice_only", "DbuError: dbu가 실패했습니다 — 종료 코드 2"),
    ("exit", "DbuError: dbu가 실패했습니다 — 종료 코드 2: Could not connect to server"),
    ("timeout", "DbuError: dbu가 30초 안에 끝나지 않았습니다"),
    ("parse", "DbuError: dbu 출력을 해석하지 못했습니다: 버전 줄을 해석하지 못했습니다: 'garbage'"),
    ("scene_missing", "HarmonySceneError: 데이터베이스 씬 표에 010이(가) 없습니다"),
])
def test_failure_reason_is_the_first_message_line_with_the_dbu_exit(kind, expected):
    """툴팁 한 줄 사유: 트레이스백 마지막 줄(stderr가 비면 `stderr:`, 시간 초과면 명령 줄, 씬이 없으면 다른 씬의 줄, 해석 실패면
    shortcuts.conf 안내)이 아니라 `<예외 이름>: <글 첫 줄>` — 0 아닌 종료면 종료 코드와 stderr의 마지막 말(빈 줄·안내 빼고) (검토 고침)."""
    assert hs.failure_reason(_versions_failure(kind)) == expected


def test_failure_reason_of_other_errors_and_the_dbu_stderr_kept_on_the_error():
    assert hs.failure_reason(hs.HarmonyDbMissing("하모니 데이터베이스(/x)를 찾지 못했습니다")) == \
        "HarmonyDbMissing: 하모니 데이터베이스(/x)를 찾지 못했습니다"
    assert hs.failure_reason(FileNotFoundError(2, "No such file or directory", "/x")) == \
        "FileNotFoundError: [Errno 2] No such file or directory: '/x'"
    assert hs.failure_reason(RuntimeError()) == "RuntimeError"
    assert hs.failure_reason(hs.DbuError("dbu를 찾지 못했습니다: /bin/dbu\n더")) == "DbuError: dbu를 찾지 못했습니다: /bin/dbu"
    error = _versions_failure("exit")
    assert error.returncode == 2 and "Could not connect to server" in error.stderr
    assert hs.DbuError("x").stderr == ""


# dbu가 성공해도 stderr에 내는 안내 두 줄 (12-08·12-10 이 Mac에서 본 그대로 — Toon Boom 기본 경로·설치 안내 제목)
DBU_NOTICE_LINES = ('Expecting configuration file "/Users/Shared/Toon Boom Animation/shortcuts.conf"\n'
                    "Look at Installation guide: Harmony Server > Database Client > macOS > Changing Mount Point Location > "
                    "Configuring Shortcuts File\n")


@pytest.mark.parametrize("err, expected", [
    (DBU_NOTICE_LINES + "DB ERROR: Could not connect\n", "DbuError: dbu가 실패했습니다 — 종료 코드 1: DB ERROR: Could not connect"),
    (DBU_NOTICE_LINES, "DbuError: dbu가 실패했습니다 — 종료 코드 1"),
])
def test_failure_reason_skips_both_dbu_notice_lines(err, expected):
    """툴팁 사유는 dbu 안내 두 줄(shortcuts.conf·'Look at Installation guide')을 고르지 않음 — 안내 뒤에 오류 줄이 있으면 그 줄, 안내만이면
    종료 코드까지 (끝 검토 2 M2 — 전에는 첫 줄만 걸러 둘째 안내 줄이 사유로 보였음)."""
    def runner(args, timeout_s):
        return _done(1, "", err)

    with pytest.raises(hs.DbuError) as e:
        hs.read_job_table("/bin/dbu", "/root", runner)
    assert hs.failure_reason(e.value) == expected


class UnprintableError(RuntimeError):
    """str()이 예외를 내는 예외 (그런 예외 클래스가 섞여 와도 사유 글을 만들다 멈추지 않게)."""

    def __str__(self):
        raise ValueError("str 고장")


def test_failure_reason_does_not_raise_when_str_of_the_error_fails():
    """failure_reason은 예외를 밖으로 내지 않음 — str(exc)가 실패하면 그 사실을 글로 (끝 검토 2 M3: 찾기 갈래·버전 틱이 사유를 만들다
    멈추지 않게)."""
    assert hs.failure_reason(UnprintableError()) == "UnprintableError: <str() 실패: ValueError>"


# ---------------------------------------------------------------- Windows dbu의 stdout 안내 줄 (2026-12-10 Windows 실기)

WIN_NOTICE = "Load configuration root folder shortcut files"


def test_parsers_skip_the_windows_stdout_notice_with_crlf_line_ends():
    assert hs.parse_job_table(f"{WIN_NOTICE}\r\nJOB_A,ENV_X\r\nJOB_B,ENV_Y\r\n") == {"JOB_A": "ENV_X", "JOB_B": "ENV_Y"}
    versions = hs.parse_versions(f"{WIN_NOTICE}\r\n3,final\r\n2,\r\n")
    assert [(v.id, v.name) for v in versions] == [(3, "final"), (2, "")]
    assert hs.parse_current_version(f"{WIN_NOTICE}\r\nshot_a,3\r\nshot_b,1\r\n", "shot_b") == 1


@pytest.mark.parametrize("parse", [lambda text: hs.parse_job_table(text), lambda text: hs.parse_versions(text),
                                   lambda text: hs.parse_current_version(text, "shot_a")])
def test_unknown_lines_without_a_comma_still_fail_and_notice_marks_with_a_comma_are_data(parse):
    with pytest.raises(ValueError):
        parse("something else entirely\nshot_a,1\n")
    with pytest.raises(ValueError):
        parse("unknown notice\nshot_a,1\n")


def test_a_data_line_containing_a_notice_mark_and_a_comma_is_data():
    assert hs.parse_job_table(f"{WIN_NOTICE},ENV_X\n") == {WIN_NOTICE: "ENV_X"}


def test_failure_reason_skips_the_windows_notice_too():
    def runner(args, timeout_s):
        return _done(1, "", f"{WIN_NOTICE}\nDB ERROR: Could not connect\n")

    with pytest.raises(hs.DbuError) as e:
        hs.read_job_table("/bin/dbu", "/root", runner)
    assert hs.failure_reason(e.value).endswith("종료 코드 1: DB ERROR: Could not connect")


def test_parse_failure_text_shows_first_20_lines_cause_exit_code_and_stderr_and_keeps_full_output():
    out = "\n".join(["unknown first line"] + [f"JOB_{i},ENV_X" for i in range(151)]) + "\n"
    assert len(out.splitlines()) == 152

    def runner(args, timeout_s):
        return _done(0, out, "some stderr")

    with pytest.raises(hs.DbuError) as e:
        hs.read_job_table("/bin/dbu", "/root", runner)
    text = str(e.value)
    assert text.splitlines()[0].startswith("dbu 출력을 해석하지 못했습니다: ")
    assert "종료 코드 0" in text and "some stderr" in text
    assert "JOB_18,ENV_X" in text and "JOB_19,ENV_X" not in text
    assert "… 외 132줄" in text
    assert e.value.stdout == out and e.value.stderr == "some stderr"


def test_prepare_open_error_shows_only_the_first_lines_and_the_rest_count():
    table = hs.JobTable({"JOB_A": "ENV_X"}, ("dbu", "-l"), "\n".join(f"JOB_{i},E" for i in range(30)) + "\n")
    with pytest.raises(hs.HarmonySceneError) as e:
        hs.prepare_open(SceneRef("JOB_Z", "010"), table, "/root")
    assert "JOB_19,E" in str(e.value) and "JOB_20,E" not in str(e.value) and "… 외 10줄" in str(e.value)


# ---------------------------------------------------------------- 씬 폴더 링크 → 이 Mac의 자리 (scene_dir_here)

def _no_readlink(path):
    raise AssertionError(f"readlink를 부르면 안 됩니다: {path}")


def test_scene_dir_here_non_darwin_returns_as_is_without_readlink():
    # Windows 동작은 글자 그대로 — readlink를 아예 부르지 않음
    for platform in ("win32", "linux"):
        assert hs.scene_dir_here("/USA_DB/jobs/J/scene-1", platform, readlink=_no_readlink) == "/USA_DB/jobs/J/scene-1"


def test_scene_dir_here_not_a_link_and_missing_are_unchanged():
    import errno

    def not_a_link(path):
        raise OSError(errno.EINVAL, "Invalid argument", path)

    def missing(path):
        raise FileNotFoundError(path)

    assert hs.scene_dir_here("/r/jobs/J/scene-1", "darwin", readlink=not_a_link) == "/r/jobs/J/scene-1"
    assert hs.scene_dir_here("/r/jobs/J/scene-1", "darwin", readlink=missing) == "/r/jobs/J/scene-1"


def test_scene_dir_here_absolute_target_goes_through_to_native():
    seen = []

    def to_native(path):
        seen.append(path)
        return "/System/Volumes/Data/mnt" + path

    assert hs.scene_dir_here("/USA_DB/jobs/J/scene-1", "darwin", readlink=lambda p: "/usadata2/W/J/scene-1",
                             to_native=to_native) == "/System/Volumes/Data/mnt/usadata2/W/J/scene-1"
    assert seen == ["/usadata2/W/J/scene-1"]


def test_scene_dir_here_default_to_native_is_read_at_call_time(monkeypatch):
    # 기본 to_native는 부를 때 paths.to_native를 읽음 (monkeypatch가 닿게)
    monkeypatch.setattr(hs.paths, "to_native", lambda p: "/mapped" + p)
    assert hs.scene_dir_here("/r/jobs/J/scene-1", "darwin", readlink=lambda p: "/usadata3/X") == "/mapped/usadata3/X"


def test_scene_dir_here_relative_target_is_joined_to_the_link_folder():
    got = hs.scene_dir_here("/r/jobs/J/scene-1", "darwin", readlink=lambda p: "../K/scene-9",
                            to_native=lambda p: pytest.fail("상대 대상은 to_native를 거치지 않음"))
    assert got == "/r/jobs/K/scene-9"


def test_scene_dir_here_other_errors_propagate():
    def denied(path):
        raise PermissionError("no")

    with pytest.raises(PermissionError):
        hs.scene_dir_here("/r/jobs/J/scene-1", "darwin", readlink=denied)

    def boom(path):
        raise hs.paths.PathMapError("맞는 공유가 여럿")

    with pytest.raises(hs.paths.PathMapError):
        hs.scene_dir_here("/r/jobs/J/scene-1", "darwin", readlink=lambda p: "/usadata2/x", to_native=boom)


def test_prepare_open_stats_the_place_the_link_points_to():
    stats = []
    table = _table()
    env = hs.prepare_open(SceneRef("JOB_P", "010"), table, "/db", stat=stats.append, here=lambda d: "/mnt/usadata2/W/JOB_P/scene-010")
    assert env == "ENV_P"
    assert stats == ["/mnt/usadata2/W/JOB_P/scene-010/stage"]


def test_prepare_open_missing_after_link_shows_both_paths():
    def missing(path):
        raise FileNotFoundError(path)

    with pytest.raises(hs.HarmonySceneError) as e:
        hs.prepare_open(SceneRef("JOB_P", "010"), _table(), "/db", stat=missing, here=lambda d: "/mnt/x/JOB_P/scene-010")
    assert str(e.value) == ("씬 폴더가 없습니다 (옮겨졌거나 지워짐): /db/jobs/JOB_P/scene-010/stage\n"
                            "링크가 가리키는 곳(이 Mac): /mnt/x/JOB_P/scene-010/stage")


def test_prepare_open_missing_without_a_link_keeps_the_old_text():
    def missing(path):
        raise FileNotFoundError(path)

    with pytest.raises(hs.HarmonySceneError) as e:
        hs.prepare_open(SceneRef("JOB_P", "010"), _table(), "/db", stat=missing, here=lambda d: d)
    assert str(e.value) == "씬 폴더가 없습니다 (옮겨졌거나 지워짐): /db/jobs/JOB_P/scene-010/stage"


def test_prepare_open_wraps_link_conversion_failures_with_the_cause():
    failure = hs.paths.PathMapError("맞는 공유가 여럿")

    def here(d):
        raise failure

    with pytest.raises(hs.HarmonySceneError) as e:
        hs.prepare_open(SceneRef("JOB_P", "010"), _table(), "/db", here=here)
    assert str(e.value).startswith("씬 폴더 링크를 이 Mac의 경로로 바꾸지 못했습니다: /db/jobs/JOB_P/scene-010\n")
    assert "맞는 공유가 여럿" in str(e.value)
    assert e.value.__cause__ is failure

    denied = PermissionError("no")

    def here_denied(d):
        raise denied

    with pytest.raises(hs.HarmonySceneError) as e:
        hs.prepare_open(SceneRef("JOB_P", "010"), _table(), "/db", here=here_denied)
    assert e.value.__cause__ is denied


@pytest.mark.skipif(os.name == "nt", reason="Windows에서는 심볼릭 링크 만들기에 권한이 필요하고, 이 동작은 Mac 전용")
def test_real_broken_absolute_link_is_followed_through_to_native(tmp_path, monkeypatch):
    top = "no_such_top_xyz"  # 이 Mac에 없는 맨 위 이름 (스튜디오 Mac의 /usadataN 처럼)
    real = tmp_path / "mnt" / top / "J" / "scene-1"
    (real / "frames").mkdir(parents=True)
    (real / "stage").write_bytes(b"")
    (real / "frames" / "shot_a.mov").write_bytes(b"")
    scene_link = tmp_path / "db" / "jobs" / "J" / "scene-1"
    scene_link.parent.mkdir(parents=True)
    os.symlink(f"/{top}/J/scene-1", scene_link)
    root = str(tmp_path / "db")
    ref = SceneRef("J", "1")

    # 바꾸지 않으면 예전처럼 없음 (끊긴 링크)
    monkeypatch.setattr(hs.paths, "to_native", lambda p: p)
    with pytest.raises(hs.HarmonySceneError, match="씬 폴더가 없습니다"):
        hs.prepare_open(ref, _table({"J": "ENV"}), root, here=lambda d: hs.scene_dir_here(d, "darwin"))

    # 공유가 다른 곳에 붙어 있으면 따라감
    monkeypatch.setattr(hs.paths, "to_native", lambda p: str(tmp_path / "mnt") + p if p.startswith(f"/{top}/") else p)
    assert hs.prepare_open(ref, _table({"J": "ENV"}), root, here=lambda d: hs.scene_dir_here(d, "darwin")) == "ENV"


@pytest.mark.skipif(sys.platform != "darwin", reason="기본 here(scene_dir_here)는 이 플랫폼(sys.platform)이 darwin일 때만 링크를 따라감")
def test_prepare_open_default_here_follows_a_real_dangling_link_through_to_native(tmp_path, monkeypatch):
    top = "no_such_top_xyz"
    real = tmp_path / "mnt" / top / "J" / "scene-1"
    real.mkdir(parents=True)
    (real / "stage").write_bytes(b"")
    scene_link = tmp_path / "db" / "jobs" / "J" / "scene-1"
    scene_link.parent.mkdir(parents=True)
    os.symlink(f"/{top}/J/scene-1", scene_link)
    root, ref = str(tmp_path / "db"), SceneRef("J", "1")

    monkeypatch.setattr(hs.paths, "to_native", lambda p: p)  # 바꾸지 않으면 — 두 경로가 든 글
    with pytest.raises(hs.HarmonySceneError) as e:
        hs.prepare_open(ref, _table({"J": "ENV"}), root)  # here 없이: 기본 scene_dir_here
    assert f"{root}/jobs/J/scene-1/stage" in str(e.value) and f"/{top}/J/scene-1/stage" in str(e.value)

    stats = []
    monkeypatch.setattr(hs.paths, "to_native", lambda p: str(tmp_path / "mnt") + p)
    assert hs.prepare_open(ref, _table({"J": "ENV"}), root, stat=lambda p: stats.append(p) or os.stat(p)) == "ENV"
    assert stats == [str(tmp_path / "mnt" / top / "J" / "scene-1" / "stage")]
