"""하모니 씬 규칙 (Qt 없음): 사이드바 항목 ↔ Toon Boom Harmony 데이터베이스 씬을 잇는 규칙 — 경로 규칙, 이름 열쇠, 씬 frames 폴더의 열쇠,
`dbu`로 읽는 job → 환경 표, 데이터베이스 뿌리, 열기 전 확인, 메뉴 상태 결정(`link_for`). 찾기 엔진·메뉴는 이 모듈의 이름을 씀."""

import ntpath
import os
import subprocess
import sys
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
OUTPUT_LINES_SHOWN = 20

LINKED, NOT_SCENE, SEARCHING, NOT_FOUND, FAILED = "linked", "not_scene", "searching", "not_found", "failed"
NOT_SEARCHED = "not_searched"  # 경로 규칙에 안 맞고 이름으로도 찾지 않는 항목 (창을 열 때 받은 파일·이 PC의 작품 목록 — 스펙 §5.2)


@dataclass(frozen=True, order=True)
class SceneRef:
    job: str
    scene: str  # `scene-` 뒤 그대로

    def __str__(self):
        return f"{self.job} / {self.scene}"


class HarmonySceneError(RuntimeError):
    pass


class HarmonyDbMissing(HarmonySceneError):
    pass


class DbuError(HarmonySceneError):
    def __init__(self, message, returncode=None):
        super().__init__(message)
        self.returncode = returncode  # dbu가 돌고 0이 아닌 코드로 끝났을 때만 (찾지 못함·시간 초과·해석 실패는 None)


@dataclass(frozen=True)
class JobTable:
    envs: dict
    command: tuple
    output: str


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


def parse_job_table(stdout: str) -> dict:
    envs = {}
    for line in stdout.splitlines():
        if not line.strip():
            continue
        if "," not in line:
            raise ValueError(f"job 표 줄을 해석하지 못했습니다: {line!r}")
        job, env = line.rsplit(",", 1)
        envs[job.strip()] = env.strip()
    return envs


def job_table_command(dbu: str, root: str) -> list:
    return [dbu, "-l", "-c", "-sh", DBU_FIELDS, os.path.join(root, "online_jobs", "jobs.db")]


def read_job_table(dbu: str, root: str, runner=None) -> JobTable:
    runner = runner or open_with.run_captured
    command = job_table_command(dbu, root)
    try:
        done = runner(command, DBU_TIMEOUT_S)
    except FileNotFoundError as e:
        raise DbuError(f"dbu를 찾지 못했습니다: {dbu}") from e
    except subprocess.TimeoutExpired as e:
        raise DbuError(f"dbu가 {DBU_TIMEOUT_S}초 안에 끝나지 않았습니다\n명령: {' '.join(command)}") from e
    detail = f"명령: {' '.join(command)}\n종료 코드 {done.returncode}\nstdout:\n{done.stdout}\nstderr:\n{done.stderr}"
    if done.returncode != 0:
        raise DbuError(f"dbu가 실패했습니다\n{detail}", returncode=done.returncode)
    try:
        envs = parse_job_table(done.stdout)
    except ValueError as e:
        raise DbuError(f"dbu 출력을 해석하지 못했습니다: {e}\n{detail}") from e
    return JobTable(envs, tuple(command), done.stdout)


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


def prepare_open(ref: SceneRef, table: JobTable, root: str, stat=os.stat) -> str:
    """열기 전 확인 — 환경을 돌려줌. 씬 폴더 stat의 FileNotFoundError만 '없음', 그 밖의 OSError는 그대로."""
    shown = "\n".join(table.output.splitlines()[:OUTPUT_LINES_SHOWN])
    if ref.job not in table.envs:
        raise HarmonySceneError(f"데이터베이스 job 표에 {ref.job}이(가) 없습니다\n명령: {' '.join(table.command)}\n"
                                f"출력(앞 {OUTPUT_LINES_SHOWN}줄):\n{shown}")
    env = table.envs[ref.job]
    if not env:
        raise HarmonySceneError(f"데이터베이스 job 표에서 {ref.job}의 환경이 비어 있습니다\n명령: {' '.join(table.command)}\n"
                                f"출력(앞 {OUTPUT_LINES_SHOWN}줄):\n{shown}")
    stage = stage_path(root, ref)
    try:
        stat(stage)
    except FileNotFoundError as e:
        raise HarmonySceneError(f"씬 폴더가 없습니다 (옮겨졌거나 지워짐): {stage}") from e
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
