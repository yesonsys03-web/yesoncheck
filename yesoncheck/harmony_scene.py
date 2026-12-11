"""하모니 씬 규칙 (Qt 없음): 사이드바 항목 ↔ Toon Boom Harmony 데이터베이스 씬을 잇는 규칙 — 경로 규칙, 이름 열쇠, 씬 frames 폴더의 열쇠,
`dbu`로 읽는 job → 환경 표, `dbu`로 읽는 씬 버전 목록·현재 버전(`read_scene_versions`), 데이터베이스 뿌리, 열기 전 확인, 메뉴 상태
결정(`link_for`). 찾기 엔진·메뉴는 이 모듈의 이름을 씀."""

import errno
import ntpath
import os
import posixpath
import subprocess
import sys
import time
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Optional

from yesoncheck import open_with, path_map_setup, paths
from yesoncheck.file_names import is_listed_video
from yesoncheck.sequence_scan import FRAMES_DIR, group_sequences, is_frames_preview_name, is_preview_frame

MAC_DB_ROOT = "/USA_DB"
DB_FOLDER_NAME = "USA_DB"
SCENE_PREFIX = "scene-"
DBU_TIMEOUT_S = 30
DBU_FIELDS = "Name,Env"
DB_JOBS_DIR = "db_jobs"  # 씬 표·버전 표가 있는 곳 (`<뿌리>/db_jobs/<job>/scene.db`·`…/scene-<씬>/version.db`)
VERSIONS_FIELDS = "ID,Name"
CURRENT_VERSION_FIELDS = "Name,CurrentVersion"
OUTPUT_LINES_SHOWN = 20
# 성공해도 dbu가 내는 안내 줄의 표지 (실패 사유가 아님) — Mac은 stderr에 두 줄(12-08·12-10 본 그대로: `Expecting configuration file
# "…/shortcuts.conf"`와 `Look at Installation guide: Harmony Server > … > Configuring Shortcuts File`), Windows dbu.exe는 **stdout 첫 줄**에
# `Load configuration root folder shortcut files`(12-10 Windows 실기 — 자료 줄 앞). 파서는 쉼표 없는 줄만 안내로 건너뜀(`is_dbu_notice`)
DBU_NOTICE_MARKS = ("shortcuts.conf", "Look at Installation guide", "Load configuration root folder shortcut files")

LINKED, NOT_SCENE, SEARCHING, NOT_FOUND, FAILED = "linked", "not_scene", "searching", "not_found", "failed"
NOT_SEARCHED = "not_searched"  # 경로 규칙에 안 맞고 이름으로도 찾지 않는 항목 (창을 열 때 받은 파일·이 PC의 작품 목록 — 스펙 §5.2)


@dataclass(frozen=True, order=True)
class SceneRef:
    job: str
    scene: str  # `scene-` 뒤 그대로

    def __str__(self):
        return f"{self.job} / {self.scene}"


class HarmonySceneError(RuntimeError):
    def __init__(self, message, full_output=""):
        super().__init__(message)
        self.full_output = full_output  # 글에는 앞 줄만 넣은 dbu 출력의 전체 (기록용 — 없으면 "")


class HarmonyDbMissing(HarmonySceneError):
    pass


class DbuError(HarmonySceneError):
    def __init__(self, message, returncode=None, stderr="", stdout=""):
        super().__init__(message)
        self.stdout = stdout  # 전체 stdout (글에는 앞 줄만 — 열기 실패를 기록하는 쪽이 전부 남김)
        self.returncode = returncode  # dbu가 돌고 0이 아닌 코드로 끝났을 때만 (찾지 못함·시간 초과·해석 실패는 None)
        self.stderr = stderr  # 그때의 stderr (툴팁 사유 — failure_reason)


def failure_reason(exc: BaseException) -> str:
    """툴팁에 보일 실패 사유 한 줄 — `<예외 이름>: <글 첫 줄>`(트레이스백 마지막 줄은 stderr가 비면 `stderr:`, 시간 초과면 명령 줄, 씬 표에
    씬이 없으면 다른 씬의 줄이라 사유가 아님). 0 아닌 코드로 끝난 dbu면 ` — 종료 코드 N`과 stderr의 마지막 말(빈 줄·안내 두 줄 빼고 —
    DBU_NOTICE_MARKS). 예외를 밖으로 내지 않음: str(exc)가 실패하면 글 자리에 `<str() 실패: 종류>`(찾기 갈래·버전 틱이 사유를 만들다
    멈추지 않게). 전문은 기록(트레이스백)에."""
    try:
        text = str(exc)
    except Exception as failed:  # noqa: BLE001 — 사유 한 줄일 뿐: 부른 쪽을 멈추지 않고 그 사실을 글로 (트레이스백은 기록에)
        text = f"<str() 실패: {type(failed).__name__}>"
    lines = text.strip().splitlines()
    reason = f"{type(exc).__name__}: {lines[0]}" if lines else type(exc).__name__
    if isinstance(exc, DbuError) and exc.returncode is not None:
        reason += f" — 종료 코드 {exc.returncode}"
        said = [line.strip() for line in (exc.stderr or "").splitlines()
                if line.strip() and not any(mark in line for mark in DBU_NOTICE_MARKS)]
        if said:
            reason += f": {said[-1]}"
    return reason


@dataclass(frozen=True)
class JobTable:
    envs: dict
    command: tuple
    output: str


@dataclass(frozen=True)
class SceneVersion:
    id: int
    name: str  # 비어 있을 수 있음

    def label(self) -> str:
        """하모니 열기 창과 같은 꼴 `<번호> <이름>` (이름이 비면 번호만)."""
        return f"{self.id} {self.name}" if self.name else str(self.id)


@dataclass(frozen=True)
class SceneVersions:
    versions: tuple  # SceneVersion — 번호 큰 것부터
    current: int  # 씬 표의 현재 버전 번호 (목록에 없을 수도 있음 — 그대로 둠)
    commands: tuple  # (버전 목록 명령, 현재 버전 명령) — 각각 인자 튜플
    seconds: float


@dataclass(frozen=True)
class Link:
    state: str
    scenes: tuple = ()
    detail: str = ""


def scene_from_path(path: str) -> Optional[SceneRef]:
    """경로 규칙: `<job>/scene-<씬>/frames/<파일>` (구분자 `/`·`\\` 모두, frames·scene-은 대소문자 무시). 디스크를 읽지 않음."""
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if len(parts) < 4 or parts[-2].casefold() != FRAMES_DIR:
        return None
    scene_dir = parts[-3]
    if not scene_dir.casefold().startswith(SCENE_PREFIX) or len(scene_dir) == len(SCENE_PREFIX):
        return None
    return SceneRef(parts[-4], scene_dir[len(SCENE_PREFIX):])


def name_key(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def item_key(path: str) -> str:
    base = ntpath.basename(path)
    stem = base[:-len(".seq")] if base.lower().endswith(".seq") else ntpath.splitext(base)[0]
    return name_key(stem)


def frames_keys(names: Iterable[str]) -> set:
    """frames 폴더 바로 안의 이름들 → 목록 읽기와 같은 규칙의 열쇠(영상 이름 + 2장 이상 시퀀스 base). 이름만 봄."""
    names = list(names)
    keys = {name_key(os.path.splitext(n)[0]) for n in names if is_listed_video(n) and not is_frames_preview_name(n, True)}
    kept = [n for n in names if not is_preview_frame(n, in_frames_folder=True)]
    keys.update(name_key(seq.base) for seq in group_sequences("", kept))
    return keys


def is_dbu_notice(line: str) -> bool:
    """dbu의 안내 줄인가 — 표지(DBU_NOTICE_MARKS)가 들고 쉼표가 없는 줄만 (쉼표가 든 줄은 진짜 자료일 수 있어 버리지 않음)."""
    return "," not in line and any(mark in line for mark in DBU_NOTICE_MARKS)


def shown_output(text: str) -> str:
    """오류 글에 넣을 출력 — 앞 OUTPUT_LINES_SHOWN줄 + `… 외 n줄` (오류 창은 글의 끝만 보여 주므로 원인·종료 코드가 밀려나지 않게; 전체는 기록에)."""
    lines = text.splitlines()
    shown = "\n".join(lines[:OUTPUT_LINES_SHOWN])
    if len(lines) > OUTPUT_LINES_SHOWN:
        shown += f"\n… 외 {len(lines) - OUTPUT_LINES_SHOWN}줄"
    return shown


def parse_job_table(stdout: str) -> dict:
    envs = {}
    for line in stdout.splitlines():
        if not line.strip() or is_dbu_notice(line):
            continue
        if "," not in line:
            raise ValueError(f"job 표 줄을 해석하지 못했습니다: {line!r}")
        job, env = line.rsplit(",", 1)
        envs[job.strip()] = env.strip()
    return envs


def job_table_command(dbu: str, root: str) -> list:
    return [dbu, "-l", "-c", "-sh", DBU_FIELDS, os.path.join(root, "online_jobs", "jobs.db")]


def _dbu_detail(command, done) -> str:
    return (f"명령: {' '.join(command)}\n종료 코드 {done.returncode}\n"
            f"stdout(앞 {OUTPUT_LINES_SHOWN}줄):\n{shown_output(done.stdout)}\nstderr(앞 {OUTPUT_LINES_SHOWN}줄):\n{shown_output(done.stderr)}")


def _run_dbu(dbu: str, command: list, runner):
    """dbu 한 번 — 못 찾음·시간 초과·0 아닌 종료 코드(returncode)는 DbuError. 성공해도 stderr의 안내(shortcuts.conf 등)는 실패가 아님."""
    runner = runner or open_with.run_captured
    try:
        done = runner(command, DBU_TIMEOUT_S)
    except FileNotFoundError as e:
        raise DbuError(f"dbu를 찾지 못했습니다: {dbu}") from e
    except subprocess.TimeoutExpired as e:
        raise DbuError(f"dbu가 {DBU_TIMEOUT_S}초 안에 끝나지 않았습니다\n명령: {' '.join(command)}") from e
    if done.returncode != 0:
        raise DbuError(f"dbu가 실패했습니다\n{_dbu_detail(command, done)}", returncode=done.returncode, stderr=done.stderr,
                       stdout=done.stdout)
    return done


def read_job_table(dbu: str, root: str, runner=None) -> JobTable:
    command = job_table_command(dbu, root)
    done = _run_dbu(dbu, command, runner)
    try:
        envs = parse_job_table(done.stdout)
    except ValueError as e:
        raise DbuError(f"dbu 출력을 해석하지 못했습니다: {e}\n{_dbu_detail(command, done)}", stderr=done.stderr,
                       stdout=done.stdout) from e
    return JobTable(envs, tuple(command), done.stdout)


def versions_command(dbu: str, root: str, ref: SceneRef) -> list:
    return [dbu, "-l", "-c", "-sh", VERSIONS_FIELDS, os.path.join(root, DB_JOBS_DIR, ref.job, f"{SCENE_PREFIX}{ref.scene}", "version.db")]


def current_version_command(dbu: str, root: str, ref: SceneRef) -> list:
    return [dbu, "-l", "-c", "-sh", CURRENT_VERSION_FIELDS, os.path.join(root, DB_JOBS_DIR, ref.job, "scene.db")]


def parse_versions(stdout: str) -> list:
    """`<ID>,<Name>` 줄들 → [SceneVersion] (dbu 차례 그대로 — 정렬은 부르는 쪽). 이름에 쉼표가 있을 수 있어 첫 쉼표로 나눔."""
    versions = []
    for line in stdout.splitlines():
        if not line.strip() or is_dbu_notice(line):
            continue
        if "," not in line:
            raise ValueError(f"버전 줄을 해석하지 못했습니다: {line!r}")
        number, name = line.split(",", 1)
        try:
            versions.append(SceneVersion(int(number.strip()), name.strip()))
        except ValueError as e:
            raise ValueError(f"버전 번호를 해석하지 못했습니다: {line!r}") from e
    return versions


def parse_current_version(stdout: str, scene: str, command=()) -> int:
    """`<씬 이름>,<현재 버전 ID>` 줄들(job의 모든 씬)에서 scene 줄의 번호 — 씬 이름에 쉼표가 있을 수 있어 마지막 쉼표로 나눔.
    그 씬 줄이 없으면 HarmonySceneError(명령·출력 앞 OUTPUT_LINES_SHOWN줄), 줄 모양·번호가 틀리면 ValueError."""
    for line in stdout.splitlines():
        if not line.strip() or is_dbu_notice(line):
            continue
        if "," not in line:
            raise ValueError(f"씬 표 줄을 해석하지 못했습니다: {line!r}")
        name, current = line.rsplit(",", 1)
        if name.strip() == scene:
            try:
                return int(current.strip())
            except ValueError as e:
                raise ValueError(f"현재 버전 번호를 해석하지 못했습니다: {line!r}") from e
    raise HarmonySceneError(f"데이터베이스 씬 표에 {scene}이(가) 없습니다\n명령: {' '.join(command)}\n"
                            f"출력(앞 {OUTPUT_LINES_SHOWN}줄):\n{shown_output(stdout)}", full_output=stdout)


def read_scene_versions(dbu: str, root: str, ref: SceneRef, runner=None, clock=time.monotonic) -> SceneVersions:
    """씬의 버전 목록(번호 큰 것부터)과 현재 버전 번호 — dbu 두 번(버전 표·씬 표). 어느 쪽이든 실패하면 그 예외(DbuError —
    read_job_table과 같은 규칙, 씬 표에 그 씬이 없으면 HarmonySceneError). GUI 스레드에서 부르지 않음(메뉴는 뒤 스레드에서)."""
    started = clock()
    listing = versions_command(dbu, root, ref)
    done = _run_dbu(dbu, listing, runner)
    try:
        versions = parse_versions(done.stdout)
    except ValueError as e:
        raise DbuError(f"dbu 출력을 해석하지 못했습니다: {e}\n{_dbu_detail(listing, done)}", stderr=done.stderr,
                       stdout=done.stdout) from e
    current_command = current_version_command(dbu, root, ref)
    done = _run_dbu(dbu, current_command, runner)
    try:
        current = parse_current_version(done.stdout, ref.scene, current_command)
    except ValueError as e:
        raise DbuError(f"dbu 출력을 해석하지 못했습니다: {e}\n{_dbu_detail(current_command, done)}", stderr=done.stderr,
                       stdout=done.stdout) from e
    versions.sort(key=lambda version: version.id, reverse=True)
    return SceneVersions(tuple(versions), current, (tuple(listing), tuple(current_command)), clock() - started)


def db_root(platform: str = None, *, drive_root: str = None, shortcut_targets=None) -> str:
    platform = platform or sys.platform
    if platform == "darwin":
        try:
            root = paths.to_native(MAC_DB_ROOT)
        except paths.PathMapError as e:
            raise HarmonyDbMissing(f"하모니 데이터베이스({MAC_DB_ROOT})를 찾을 수 없습니다: {e}") from e
        if os.path.isdir(root):
            return root
        raise HarmonyDbMissing(f"하모니 데이터베이스({root})를 찾지 못했습니다")
    drive_root = drive_root or path_map_setup.system_drive() + "\\"
    folder = os.path.join(drive_root, DB_FOLDER_NAME)
    if os.path.isdir(folder):
        return folder
    lnk = folder + ".lnk"
    if os.path.isfile(lnk):
        targets = shortcut_targets or path_map_setup.shortcut_targets
        try:
            target = targets([lnk])[lnk]
        except path_map_setup.ShortcutError as e:
            raise HarmonyDbMissing(f"하모니 데이터베이스({folder})의 바로 가기를 읽지 못했습니다: {e}") from e
        if isinstance(target, path_map_setup.ShortcutError):
            raise HarmonyDbMissing(f"하모니 데이터베이스({folder})의 바로 가기를 읽지 못했습니다: {target}") from target
        if os.path.isdir(target):
            return target
        raise HarmonyDbMissing(f"하모니 데이터베이스({folder})의 바로 가기 대상이 폴더가 아니거나 닿지 않습니다: {target}")
    raise HarmonyDbMissing(f"하모니 데이터베이스({folder})를 찾지 못했습니다")


def stage_path(root: str, ref: SceneRef) -> str:
    return f"{root}/jobs/{ref.job}/{SCENE_PREFIX}{ref.scene}/stage"


def scene_dir_here(scene_dir: str, platform: str = None, *, readlink=os.readlink, to_native=None) -> str:
    """씬 폴더(`<뿌리>/jobs/<job>/scene-<씬>`)의 '이 Mac에서의 자리'. 하모니 데이터베이스의 씬 폴더는 모두 **절대 경로 링크**
    (`/usadata2/…`·`/usadata3/…`·`/CH_PROPS/…`)라, 공유가 맨 위가 아니라 `/System/Volumes/Data/mnt/<이름>`에 붙은 Mac에서는 링크가
    끊겨 보임 — 링크 대상을 `paths.to_native`(mac_mounts)로 이 Mac의 자리로 바꿈. **한 단계만**: 대상 아래의 링크는 OS가 따라감.
    - platform(기본 sys.platform)이 darwin이 아니면 scene_dir 그대로, readlink도 부르지 않음 (Windows 동작은 글자 그대로).
    - 링크가 아니면(EINVAL)·없으면(FileNotFoundError — 없음은 부른 쪽의 stat·listdir가 예전처럼 알림) 그대로, 그 밖의 OSError는 그대로 올림.
    - 대상이 상대 경로면 링크가 있는 폴더 기준으로 합치고, 절대 경로면 to_native(기본은 부를 때 `paths.to_native`)에 — PathMapError는 그대로 올림."""
    if (sys.platform if platform is None else platform) != "darwin":
        return scene_dir
    try:
        target = readlink(scene_dir)
    except FileNotFoundError:
        return scene_dir
    except OSError as e:
        if e.errno == errno.EINVAL:
            return scene_dir
        raise
    if not posixpath.isabs(target):  # Mac 경로 — os.path가 아니라 posixpath (Windows에서 도는 시험이 `\`로 잇지 않게)
        return posixpath.normpath(posixpath.join(posixpath.dirname(scene_dir), target))
    return (to_native or paths.to_native)(target)


def prepare_open(ref: SceneRef, table: JobTable, root: str, stat=os.stat, here=None) -> str:
    """열기 전 확인 — 환경을 돌려줌. 씬 폴더(링크면 이 Mac에서의 자리 — `scene_dir_here`)의 stage stat의 FileNotFoundError만 '없음',
    그 밖의 OSError는 그대로. 링크를 바꾸지 못하면 HarmonySceneError(원인은 `__cause__`)."""
    shown = shown_output(table.output)
    if ref.job not in table.envs:
        raise HarmonySceneError(f"데이터베이스 job 표에 {ref.job}이(가) 없습니다\n명령: {' '.join(table.command)}\n"
                                f"출력(앞 {OUTPUT_LINES_SHOWN}줄):\n{shown}", full_output=table.output)
    env = table.envs[ref.job]
    if not env:
        raise HarmonySceneError(f"데이터베이스 job 표에서 {ref.job}의 환경이 비어 있습니다\n명령: {' '.join(table.command)}\n"
                                f"출력(앞 {OUTPUT_LINES_SHOWN}줄):\n{shown}", full_output=table.output)
    stage = stage_path(root, ref)
    scene_dir = f"{root}/jobs/{ref.job}/{SCENE_PREFIX}{ref.scene}"
    try:
        place = (here or scene_dir_here)(scene_dir)
    except (paths.PathMapError, OSError) as e:
        raise HarmonySceneError(f"씬 폴더 링크를 이 Mac의 경로로 바꾸지 못했습니다: {scene_dir}\n{type(e).__name__}: {e}") from e
    here_stage = f"{place}/stage" if place != scene_dir else stage
    try:
        stat(here_stage)
    except FileNotFoundError as e:
        text = f"씬 폴더가 없습니다 (옮겨졌거나 지워짐): {stage}"
        if here_stage != stage:
            text += f"\n링크가 가리키는 곳(이 Mac): {here_stage}"
        raise HarmonySceneError(text) from e
    return env


def link_for(path: str, *, from_job_list: bool, table: Optional[dict], searching: bool, failure: Optional[str],
             root: Optional[str], name_search: bool = True) -> Link:
    """name_search=False: 이름 규칙을 쓰지 않는 항목 — 경로 규칙에 안 맞으면 기억한 표·찾기 상태와 상관없이 NOT_SEARCHED."""
    ref = scene_from_path(path)
    if ref is not None:
        return Link(LINKED, (ref,))
    if from_job_list:
        return Link(NOT_SCENE)
    if not name_search:
        return Link(NOT_SEARCHED)
    key = item_key(path)
    if table is not None and key in table:
        return Link(LINKED, tuple(table[key]))
    if searching:
        return Link(SEARCHING)
    if failure:
        return Link(FAILED, detail=failure)
    return Link(NOT_FOUND, detail=root or "")
