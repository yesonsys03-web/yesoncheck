"""harmony_scene: 하모니 씬 규칙 (Qt 없음 — 합성 이름·tmp_path·가짜 runner만)."""
import os
import subprocess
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
