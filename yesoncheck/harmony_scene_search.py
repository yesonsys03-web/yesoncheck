"""뒤에서 씬 찾기 엔진 (Qt 없음): Toon Boom Harmony 데이터베이스의 모든 `<뿌리>/jobs/<job>/scene-<씬>/frames` 폴더를 읽어
이름 열쇠 → 씬 표(데이터베이스 전체)를 만듦. GUI 연결(언제 시작·바쁨 표지·결과 받기)은 믹스인이, 기록 줄의 글은 이 모듈의 함수가(부르는 쪽이 print).

- **차례**: 스레드 하나가 `root_of()`(기본 `harmony_scene.db_root` — 부를 때 모듈 속성을 읽음)와 `listdir(<뿌리>/jobs)` — 둘 중 하나라도
  실패하면 찾기 자체의 실패(`error` = 트레이스백, `table == {}`). 그다음 job 폴더 읽기(`scene-`로 시작하는 이름 → frames 일감)와 frames 읽기가
  같은 일감 줄에서. 일감이 비고 읽는 중인 것도 없으면 끝(마지막 폴더를 끝낸 스레드가 결과를 만듦).
- **갈래 수**: 스레드는 `threads_idle`개(이름 `harmony-scene-search-<i>`, 데몬). 스레드 i는 폴더 하나를 읽기 전마다
  `i < (threads_busy if busy() else threads_idle)`인지 보고 아니면 `BUSY_POLL_S` 쉼 — 그래서 갈래 수는 읽던 폴더를 다 읽은 뒤에 바뀜(끊지 않음).
- **씬 폴더 링크**(Mac): 데이터베이스의 `scene-<씬>`은 절대 경로 링크라 공유가 `/System/Volumes/Data/mnt/<이름>`에 붙은 Mac에서는 끊겨 보임 —
  frames **읽기만** `harmony_scene.scene_dir_here(씬 폴더)` 아래에서(기본은 부를 때 모듈 속성을 읽음), 일감의 경로·읽지 못함 목록·`merge_unreadable`의
  견주기는 데이터베이스 경로 그대로. 링크를 바꾸다 난 OSError·PathMapError는 조용히 버리지 않고 unreadable에(`<종류>: <글>`).
- **읽기 오류**: frames·job의 `FileNotFoundError`·`NotADirectoryError`는 읽을 것 없음(렌더 없는 씬·jobs 안의 파일), 그 밖의 `OSError`는
  `unreadable`(경로, `Type: 글`), 예상 못 한 예외(`busy` 콜백의 예외 포함)는 `error`(트레이스백)로 끝 — 다른 갈래는 읽던 폴더를 끝내고 나감.
  `unreadable`이 있는 결과는 믹스인이 옛 표와 합침(`merge_unreadable` — 읽지 못한 곳의 옛 연결은 남김).
  결과에 넣을 수 없는 예상 못 한 예외(이미 끝났거나 멈춘 뒤)는 stderr에 트레이스백째(조용히 사라지지 않게).
- **열쇠**: `set_keys`는 잠금 안에서 바꿈 — 결과의 `keys`·`counts()`는 끝날 때의 열쇠(표는 열쇠와 상관없이 전체).
- **멈춤**: `stop()`은 표지만(기다리지 않음) — 스레드는 읽던 폴더를 끝내고 나가고, 멈춘 뒤 `result()`는 None.
"""

import errno
import os
import sys
import threading
import time
import traceback
from collections import Counter, deque
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

from yesoncheck import harmony_scene
from yesoncheck.harmony_scene import SCENE_PREFIX, SceneRef

SEARCH_THREADS_IDLE = 4
SEARCH_THREADS_BUSY = 1
BUSY_POLL_S = 0.05  # 갈래 밖으로 쉰 스레드가 바쁨을 다시 보는 간격 (일감을 기다리는 스레드가 다시 보는 간격도)
UNREADABLE_LOG_LIMIT = 5
LOG_PREFIX = "[하모니]"

_ROOT, _JOB, _FRAMES = "root", "job", "frames"


@dataclass(frozen=True)
class SearchResult:
    root: str
    table: dict  # 열쇠 → tuple[SceneRef, ...] (정렬, 데이터베이스 전체)
    keys: frozenset
    scenes: int  # 본 scene-* 수
    unreadable: tuple  # ((경로, "Type: 글"), …) 경로 순
    seconds: float  # 시작~끝 (쉰 시간 포함)
    error: str = None  # 찾기 자체의 실패 (트레이스백 글 — 이때 table == {})
    reason: str = None  # 그 실패의 사유 한 줄 (harmony_scene.failure_reason — 메뉴 툴팁)
    dangling: tuple = ()  # ((링크 대상의 맨 위 이름, 수), …) 많은 순 — 링크를 이 Mac의 자리로 바꿔도 frames 폴더가 없는 씬 폴더 (기록용)

    def counts(self) -> tuple:
        """(찾음, 그중 여러 씬, 못 찾음) — keys 기준."""
        found = [key for key in self.keys if key in self.table]
        several = sum(1 for key in found if len(self.table[key]) > 1)
        return len(found), several, len(self.keys) - len(found)


class SceneSearch:
    """찾기 하나 — `start()`는 한 번만 (모듈 설명)."""

    def __init__(self, keys: Iterable[str], busy: Callable[[], bool], *, root_of=None, listdir=os.listdir,
                 clock=time.monotonic, threads_idle=SEARCH_THREADS_IDLE, threads_busy=SEARCH_THREADS_BUSY, scene_dir_here=None):
        self._keys = frozenset(keys)
        self._busy = busy
        self._root_of = root_of
        self._listdir = listdir
        self._scene_dir_here = scene_dir_here
        self._clock = clock
        self._threads_idle = threads_idle
        self._threads_busy = threads_busy
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._wake = threading.Event()  # 갈래 밖에서 쉬는 스레드를 깨움 (멈춤·끝)
        self._threads = []
        self._queue = deque()
        self._in_progress = 0
        self._stopped = False
        self._started_at = None
        self._root = ""
        self._found = {}  # 열쇠 → set[SceneRef]
        self._scenes = 0
        self._unreadable = []
        self._dangling = Counter()  # 링크 대상의 맨 위 이름 → 바꿔도 대상이 없는 씬 폴더 수
        self._result = None

    def start(self) -> None:
        with self._lock:
            if self._threads:
                raise RuntimeError("이 씬 찾기는 이미 시작했습니다 — 찾기마다 SceneSearch 하나")
            self._started_at = self._clock()
            self._queue.append((_ROOT, None, None))
            self._threads = [threading.Thread(target=self._work, args=(index,), name=f"harmony-scene-search-{index}", daemon=True)
                             for index in range(self._threads_idle)]
        for thread in self._threads:
            thread.start()

    def set_keys(self, keys: Iterable[str]) -> None:
        keys = frozenset(keys)
        with self._lock:
            self._keys = keys

    def stop(self) -> None:
        with self._cond:
            self._stopped = True
            self._cond.notify_all()
        self._wake.set()

    def result(self) -> Optional[SearchResult]:
        with self._lock:
            return None if self._stopped else self._result

    @property
    def running(self) -> bool:
        return any(thread.is_alive() for thread in self._threads)

    def _work(self, index: int) -> None:
        try:
            while True:
                item = self._next_item(index)
                if item is None:
                    return
                self._read(item)
                self._item_done()
        except BaseException as exc:
            text = traceback.format_exc()
            if not self._finish(error=text, reason=harmony_scene.failure_reason(exc)):
                print(f"{LOG_PREFIX} 씬 찾기 갈래에서 예상 못 한 오류가 났습니다 (이미 끝났거나 멈춘 뒤라 결과에 넣지 못함)\n{text}",
                      file=sys.stderr, flush=True)

    def _next_item(self, index: int):
        """다음 폴더 일감 — 끝났거나 멈췄으면 None. 이 스레드가 지금 갈래 밖이면 BUSY_POLL_S 쉬고 다시 봄."""
        while True:
            with self._cond:
                if self._stopped or self._result is not None:
                    return None
                if not self._queue:  # 다른 갈래가 읽는 중 — 그 폴더의 일감이나 끝을 기다림
                    self._cond.wait(BUSY_POLL_S)
                    continue
            limit = self._threads_busy if self._busy() else self._threads_idle
            if index >= limit:
                self._wake.wait(BUSY_POLL_S)
                continue
            with self._cond:
                if self._stopped or self._result is not None:
                    return None
                if self._queue:
                    self._in_progress += 1
                    return self._queue.popleft()

    def _read(self, item) -> None:
        kind, path, owner = item
        if kind == _ROOT:  # 실패하면 그대로 올려 찾기 자체의 실패로
            root = (self._root_of or harmony_scene.db_root)()
            jobs = os.path.join(root, "jobs")
            names = self._listdir(jobs)
            with self._cond:
                self._root = root
                self._queue.extend((_JOB, os.path.join(jobs, name), name) for name in names)
                self._cond.notify_all()
            return
        names = self._read_folder(path, resolve=kind == _FRAMES)
        if names is None:
            return
        if kind == _JOB:
            scenes = [name for name in names if name.startswith(SCENE_PREFIX)]
            with self._cond:
                self._scenes += len(scenes)
                self._queue.extend((_FRAMES, os.path.join(path, name, "frames"), SceneRef(owner, name[len(SCENE_PREFIX):]))
                                   for name in scenes)
                self._cond.notify_all()
            return
        keys = harmony_scene.frames_keys(names)
        with self._lock:
            for key in keys:
                self._found.setdefault(key, set()).add(owner)

    def _read_folder(self, path: str, resolve: bool = False):
        """폴더의 이름들 — 읽을 것 없음(없음·폴더 아님)이면 None, 그 밖의 OSError(frames는 링크를 바꾸다 난 PathMapError도)는 unreadable에
        (데이터베이스 경로로) 적고 None. resolve: frames 폴더 — 씬 폴더 링크를 이 Mac의 자리로 바꾼 아래를 읽음."""
        try:
            if resolve:
                scene_dir = os.path.dirname(path)
                here = (self._scene_dir_here or harmony_scene.scene_dir_here)(scene_dir)
                try:
                    return self._listdir(os.path.join(here, os.path.basename(path)))
                except (FileNotFoundError, NotADirectoryError):
                    if here != scene_dir and not os.path.isdir(here):  # 링크였는데 바꾼 자리의 씬 폴더가 없음 (씬 폴더는 있고 frames만 없으면 렌더 없는 씬) — 조용히 '렌더 없음'으로 두지 않고 세어 끝에 알림
                        self._count_dangling(scene_dir)
                    raise
            return self._listdir(path)
        except (FileNotFoundError, NotADirectoryError):
            return None
        except (OSError, harmony_scene.paths.PathMapError) as e:
            with self._lock:
                self._unreadable.append((path, f"{type(e).__name__}: {e}"))
            return None

    def _count_dangling(self, scene_dir: str) -> None:
        """링크 대상의 맨 위 이름(`/CH_PROPS`·`/usadata3` …, 상대 경로면 `(상대 경로)`)별로 셈 — 읽지 못함 목록·표에는 넣지 않음."""
        try:
            target = os.readlink(scene_dir)
        except FileNotFoundError:
            return
        except OSError as e:
            if e.errno == errno.EINVAL:  # 링크가 아님 (주입한 대역이 자리를 바꾼 경우) — 세지 않음
                return
            raise
        top = "/" + target.split("/")[1] if target.startswith("/") and len(target.split("/")) > 1 else "(상대 경로)"
        with self._lock:
            self._dangling[top] += 1

    def _item_done(self) -> None:
        with self._cond:
            self._in_progress -= 1
            last = not self._queue and self._in_progress == 0
            self._cond.notify_all()
        if last:
            self._finish()

    def _finish(self, error: str = None, reason: str = None) -> bool:
        """결과를 한 번만 만듦 — 이미 결과가 있거나 멈췄으면 False."""
        ended = self._clock()
        with self._cond:
            if self._stopped or self._result is not None:
                return False
            table = {} if error else {key: tuple(sorted(refs)) for key, refs in self._found.items()}
            self._result = SearchResult(root=self._root, table=table, keys=self._keys, scenes=self._scenes,
                                        unreadable=tuple(sorted(self._unreadable)), seconds=ended - self._started_at, error=error,
                                        reason=reason,
                                        dangling=tuple(sorted(self._dangling.items(), key=lambda item: (-item[1], item[0]))))
            self._cond.notify_all()
        self._wake.set()  # 갈래 밖에서 쉬던 스레드가 곧바로 나가게
        return True


def merge_unreadable(old: dict, result: SearchResult) -> dict:
    """읽지 못한 폴더가 있는 다시 훑기의 표 — NAS가 잠깐 끊겨도 좋은 옛 연결을 잃지 않게: 새로 읽은 곳의 씬은 새 결과대로(옛 연결은
    버림), 읽지 못한 job 폴더·frames 폴더 아래 씬의 옛 연결은 남김(경로는 엔진이 만든 그대로 `<뿌리>/jobs/<job>[/scene-<씬>/frames]`로 견줌).
    읽지 못한 폴더가 없으면 새 표 그대로."""
    unread = {path for path, _why in result.unreadable}
    jobs = os.path.join(result.root, "jobs")

    def not_read(ref):
        job = os.path.join(jobs, ref.job)
        return job in unread or os.path.join(job, SCENE_PREFIX + ref.scene, "frames") in unread

    merged = {key: set(refs) for key, refs in result.table.items()}
    for key, refs in old.items():
        kept = {ref for ref in refs if not_read(ref)}
        if kept:
            merged.setdefault(key, set()).update(kept)
    return {key: tuple(sorted(refs)) for key, refs in merged.items()}


def describe_where(folders: list) -> str:
    """첫 폴더 + (둘 이상이면 ` 외 <n-1>곳`)."""
    return folders[0] + (f" 외 {len(folders) - 1}곳" if len(folders) > 1 else "")


def start_line(count: int, where: str) -> str:
    return f"{LOG_PREFIX} 씬 찾기 시작: 이름 {count}개 — {where}"


def end_line(result: SearchResult, where: str) -> str:
    found, several, missing = result.counts()
    line = (f"{LOG_PREFIX} 씬 찾기 끝: 찾음 {found}개(여러 씬 {several}개)·못 찾음 {missing}개, 씬 {result.scenes}개 "
            f"{result.seconds:.1f}초 (쉰 시간 포함) — {where}")
    if result.unreadable:
        line += f" · 읽지 못한 폴더 {len(result.unreadable)}개"
    return line


def unreadable_lines(result: SearchResult) -> list:
    """stderr용 — 처음 UNREADABLE_LOG_LIMIT개 + 넘으면 `… 외 <k>개`."""
    limit = UNREADABLE_LOG_LIMIT
    lines = [f"{LOG_PREFIX}   읽지 못함: {path} — {why}" for path, why in result.unreadable[:limit]]
    if len(result.unreadable) > limit:
        lines.append(f"{LOG_PREFIX}   … 외 {len(result.unreadable) - limit}개")
    return lines


def dangling_line(result: SearchResult) -> Optional[str]:
    """링크를 이 Mac의 경로로 바꿔도 대상이 없는 씬 폴더가 있을 때만 한 줄 (stderr용 — 없으면 None)."""
    if not result.dangling:
        return None
    total = sum(count for _top, count in result.dangling)
    return f"{LOG_PREFIX} 링크를 이 Mac의 경로로 바꿔도 대상이 없는 씬 폴더 {total}개 — " + " · ".join(f"{top} {count}" for top, count in result.dangling)


def failure_line(result: SearchResult, where: str) -> str:
    """error의 마지막 줄만 — 트레이스백 전부는 부르는 쪽이 stderr로."""
    return f"{LOG_PREFIX} 씬 찾기 실패: {result.error.rstrip().splitlines()[-1]} — {where}"


def memory_line(found: int, several: int, missing: int, where: str) -> str:
    return f"{LOG_PREFIX} 씬 찾기 없이 기억한 표로: 찾음 {found}개(여러 씬 {several}개)·못 찾음 {missing}개 — {where}"
