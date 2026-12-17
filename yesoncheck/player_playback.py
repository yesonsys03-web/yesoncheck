"""Playback and transport controls for VideoPlayer."""

import errno
import math
import os
import stat
import subprocess
import sys
import time
import traceback

import cv2
import numpy as np
from PyQt5.QtCore import QDateTime, QPointF, Qt, QTimer, QUrl
from PyQt5.QtGui import QColor, QImage, QPainter, QPixmap, QTransform
from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer
from PyQt5.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QMessageBox,
    QProgressDialog,
    QVBoxLayout,
    QWidget,
)

from yesoncheck.frame_handles import native_surface_of
from yesoncheck.frame_utils import FrameCalculator
from yesoncheck.mac_native_gate import COLOR_CODECS, native_ineligible_reason, native_wanted
from yesoncheck.movie_pipe_source import (
    PipeCaptureError, maybe_pipe_capture, movie_source_mode, pipe_eligible, probe_for_open, probe_movie,
)
from yesoncheck.playback_clock import PlaybackClock
from yesoncheck.overlay_text_layout import (  # noqa: F401 (overlay_metrics: 옛 import 경로 — tests/test_overlay_text_size.py가 여기서 부름)
    burn_overlay_label,
    overlay_metrics,
)
from yesoncheck.sequence_scan import is_sequence_path
from yesoncheck.sequence_source import ImageSequenceCapture, open_any_capture, resolve_frame_path
from yesoncheck.workers import FFmpegWorker
from yesoncheck import external_tools, file_names, media_info, native_drag_cache, paths, thumbnails, video_list
from yesoncheck.player_sidebar import ThumbnailContext

NATIVE_THEN_PIPE = "ffmpeg 파이프로"  # 네이티브로 못 열었을 때 이어 가는 길 — 파이프 게이트 양성 (_native_or_pipe_capture의 기록·창 글)
NATIVE_THEN_CV2 = "예전 방식(OpenCV)으로"  # 파이프 게이트도 음성 (색이 걸린 창의 H.264)
DRAG_B_MAX_PIXELS = 1920 * 1080  # 와이프 중 슬라이더 드래그: B의 화소 수가 이 이하면 끄는 동안에도 B를 A와 같은 장으로 읽음(_drag_wipe_b — 사용자 결정 2026-11-20)
# 드래그 미리보기(_quick_preview_seek)의 예외 기록 머리 — 기록용(ui_text 아님). 드래그 한 번에 첫 예외만 `<머리>: <종류>: <글>` + 트레이스백,
# 뒤의 것은 세었다가 놓을 때(또는 다음 드래그를 누를 때) `<머리> … 같은 드래그에서 n번 더` (_note_drag_preview_failure·_flush_drag_preview_failures)
DRAG_PREVIEW_FAILED_LOG = "[탐색] 드래그 미리보기 실패 — 그림이 갱신되지 않음"


def measurement_line(frames, elapsed, native, wipe, display, name, max_gap=0.0, stalls=0):
    """재생 한 바퀴의 [측정] 줄 — `[측정] <장>장 <초>초 (<fps>fps) 최대간격 <ms>ms 끊김 <n>번 네이티브=yes|no 와이프=on|off 표시=gl|pixmap|raster — <파일 이름>`.
    frames: Play 뒤 진행한 장 수, elapsed: Play 직후부터 마지막 틱의 그리기가 끝난 때까지(초). 평균만으로는 일정한지 알 수 없어 가장 긴 프레임 간격과 끊긴 횟수(_MeasureRun)를 함께.
    M1 측정 기록이 이 줄을 읽음(Ruling 3)."""
    fps = frames / elapsed if elapsed > 0 else 0.0
    return (f"[측정] {frames}장 {elapsed:.2f}초 ({fps:.1f}fps) 최대간격 {max_gap * 1000:.0f}ms 끊김 {stalls}번 네이티브={'yes' if native else 'no'} "
            f"와이프={'on' if wipe else 'off'} 표시={display} — {name}")


def open_timing_line(total, steps, name):
    """영상 열기의 단계별 시간 줄 — `[측정] 열기 <총>초 — <단계> <초> · … · 그 밖 <초> — <파일 이름>`. steps: [(이름, 초)] (차례대로),
    '그 밖'은 총합에서 단계 합을 뺀 나머지(반올림 탓에 음수면 0). 선택 재생 전환 약 1초 중 '열기'가 무엇에 드는지 재려고 (2026-11-07)."""
    rest = max(0.0, total - sum(seconds for _label, seconds in steps))
    parts = " · ".join(f"{label} {seconds:.2f}" for label, seconds in [*steps, ("그 밖", rest)])
    return f"[측정] 열기 {total:.2f}초 — {parts} — {name}"


def _capture_open_steps(cap, seconds):
    """open_file의 캡처 단계: 파이프 캡처면 적어 둔 단계(ffprobe·ffmpeg 시작·첫 프레임 — movie_pipe_source)와 나머지(확인·네이티브 게이트의 probe
    등 — 0.01초 넘을 때만 '캡처 그 밖'), 그 밖의 캡처(cv2·시퀀스·네이티브)는 '캡처 열기' 하나."""
    steps = list(getattr(cap, "open_steps", None) or [])
    if not steps:
        return [("캡처 열기", seconds)]
    rest = seconds - sum(value for _label, value in steps)
    return steps + ([("캡처 그 밖", rest)] if rest >= 0.01 else [])


class _MeasureRun:
    """[측정] Play 한 번의 기록 — t0: Play 직후 시각, frames: 그 뒤 진행한 장 수, last: 마지막 틱의 update_frame이 끝난 시각 (time.perf_counter), max_gap: 가장 긴 틱 간격(초), stalls: 틱 간격이 프레임 시간의 STALL_FACTOR배를 넘은 횟수 — 첫 틱(한 프레임을 기다리고 재생 시작 일까지 더해져 늘 김)과 번호가 건너뛴 틱(재생 중 탐색 — 사용자가 한 일)은 세지 않음. 처리가 늘 프레임 시간의 1.5배를 넘으면 거의 모든 틱이 세짐(끊김이 아니라 느린 것)."""

    __slots__ = ("t0", "frames", "last", "frame_s", "max_gap", "stalls", "position")
    STALL_FACTOR = 1.5

    def __init__(self, t0, frame_s):
        self.t0, self.frames, self.last = t0, 0, t0
        self.frame_s, self.max_gap, self.stalls = frame_s, 0.0, 0
        self.position = None

    def note_tick(self, now, position):
        """틱 하나가 프레임을 진행해 그린 시각과 캡처 위치."""
        if self.position is not None and position == self.position + 1:
            gap = now - self.last
            self.max_gap = max(self.max_gap, gap)
            if gap > self.frame_s * self.STALL_FACTOR:
                self.stalls += 1
        self.position = position
        self.frames += 1
        self.last = now


class PlayerPlaybackMixin:
    _measure_run = None  # [측정] 지금 Play의 _MeasureRun — Play 전이거나 줄을 찍었으면 None
    _last_measure_end = None  # 마지막으로 찍은 [측정] 줄의 (마지막 틱 시각, 파일 이름) — 선택 재생의 전환 줄이 가져가고 비움 (sidebar_playlist)

    def get_video_codec(self, file_path):
        """
        ffprobe를 사용하여 비디오 코덱 정보를 추출합니다.
        """
        try:
            result = subprocess.run(
                [external_tools.ffprobe_path(), '-v', 'error', '-select_streams', 'v:0',
                 '-show_entries', 'stream=codec_name', '-of',
                 'default=noprint_wrappers=1:nokey=1', file_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True,
                **external_tools.subprocess_kwargs(),
            )
            codec_name = external_tools.decode_output(result.stdout).strip()
            if not codec_name:
                return "코덱 정보를 찾을 수 없습니다."
            return codec_name
        except external_tools.ToolNotFoundError as e:
            return f"오류: {e}"
        except subprocess.CalledProcessError as e:
            print(f"ffprobe 실행 중 오류 발생:\n{external_tools.decode_output(e.stderr)}")
            return f"ffprobe 실행 오류: {e.returncode}"
        except Exception as e:
            print(f"예상치 못한 오류 발생:\n{e}")
            return f"오류 발생: {str(e)}"

    def merge_videos(self):
        selected_items = self.sidebar.selectedItems()
        if not selected_items:
            return
        self._merge_files([item.toolTip() for item in selected_items])

    def _merge_files(self, file_paths):
        """file_paths를 하나로 합침 — 저장할 곳을 묻고(고르지 않으면 아무것도 안 함) ffmpeg 워커로. 합치는 차례는 경로 이름순.
        우클릭 '애니매틱 하나로 합치기'와 J 키(sidebar_keys)가 함께 씀."""
        file_paths = sorted(file_paths)

        output_file_path, _ = QFileDialog.getSaveFileName(self, "병합된 비디오 저장", "", "비디오 파일 (*.mov *.mp4)")

        if not output_file_path:
            return

        output_file_path = paths.normalize_native(file_names.with_extension(output_file_path, '.mov'))
        ffmpeg = self.require_ffmpeg()
        if ffmpeg is None:
            return

        self.progress_dialog = QProgressDialog("비디오 병합 중...", "취소", 0, 100, self)
        self.progress_dialog.setWindowModality(Qt.WindowModal)
        self.progress_dialog.setAutoReset(False)
        self.progress_dialog.setAutoClose(False)
        self.progress_dialog.show()

        self.merge_worker = FFmpegWorker(
            lambda worker: external_tools.merge_videos_ffmpeg(
                ffmpeg, file_paths, output_file_path, worker.progress.emit, worker.register_process
            ),
            partial_output=output_file_path,
        )
        self.merge_worker.progress.connect(self.update_progress)
        self.merge_worker.finished.connect(self.on_merge_finished)
        self.merge_worker.error.connect(self.on_merge_error)
        self.merge_worker.start()

    def update_progress(self, value):
        self.progress_dialog.setValue(value)

    def on_merge_finished(self):
        self.progress_dialog.close()
        msg_box = QMessageBox()
        msg_box.setIcon(QMessageBox.Information)
        msg_box.setText("애니매틱 하나로 합치기가 완료되었습니다.")
        msg_box.setWindowTitle("완료")
        msg_box.setStandardButtons(QMessageBox.Ok)
        msg_box.exec_()

    def on_merge_error(self, error_message):
        self.progress_dialog.close()
        msg_box = QMessageBox()
        msg_box.setIcon(QMessageBox.Critical)
        summary = error_message.partition("\n")[0]  # 무엇이 틀렸는지 (첫 줄)
        msg_box.setText(f"오류가 발생했습니다: {summary}")
        msg_box.setDetailedText(error_message)  # 입력별 길이·ffmpeg 로그 등 전체
        msg_box.setWindowTitle("오류")
        msg_box.setStandardButtons(QMessageBox.Ok)
        msg_box.exec_()

    def open_video_a(self, index):
        file_path = self.sidebar.item(index.row()).toolTip()
        self.open_file('A', file_path)

    def open_video_b(self, index):
        file_path = self.sidebar.item(index.row()).toolTip()
        self.open_b_and_wipe(file_path)

    def update_playlist(self):
        """job을 고름(currentIndexChanged): 그 job의 영상 목록을 만듦 (처음 불러오기 — job 폴더를 이 스레드에서 바로 읽음).
        job을 고르지 않았으면(job 목록을 비우는 중·'job선택') 목록만 비우고 읽지 않음.
        목록을 만드는 동안(창이 뜰 수 있음) 목록 다시 읽기는 끝난 뒤로 미룸."""
        try:
            with self._hold_sidebar_refresh():
                self._load_job_list()
            self._sidebar_refreshed_at = time.monotonic()  # 방금 읽음 (앱이 다시 활성돼도 곧바로 또 읽지 않게)
        finally:
            # 읽은 job 표시(_job_list_loaded_for): 사용자가 고른 것이면 Qt가 곧바로(이벤트를 처리하기 전) 보내는 activated가
            # 씀. 코드로 바꾼 것이면 activated가 오지 않으므로 다음 이벤트 처리 때 지움 — 목록을 만드는 동안 뜬 창이 이벤트를
            # 처리해도 이 예약은 그 뒤라 상관없음
            QTimer.singleShot(0, self._clear_job_list_loaded_for)

    def _load_job_list(self):
        if not self._job_picked():
            # 작품 → 시즌 → job 순서로 job까지 고르지 않음: 작품·시즌을 바꿔 job 목록을 비우는 중(clear가 빈 글자로 보냄)이거나
            # 'job선택'. 보이던 목록과 그 job·폴더의 썸네일 자리만 비우고 어떤 폴더도 읽지 않음 (예전에는 빈 글자를 job으로
            # 여겨 작품·시즌 폴더를 job 폴더처럼 읽었음). 썸네일 자리를 비워 두면 이제 넣는 파일은 처음 끌어다 놓을 때처럼
            # 그 파일 옆에 (예전 job·폴더의 썸네일 폴더가 아니라)
            if self._refilling_work_combo and not any(source.kind == "job" for source in self._sidebar_sources):
                # 사용자가 바꾼 것이 아니라 코드가 작품 고르기를 다시 채우는 중이고(공유 설정이 도착함 — reload_work_combo) 목록에
                # job에서 온 것이 없음: 그새 가져온 파일·폴더의 목록과 썸네일 자리를 그대로 둠. job에서 온 것이 있으면(읽지 못해
                # 기억만 해 둔 job 포함) 아래에서 전처럼 비움. 출처로 가름 — current_job_path는 job을 본 뒤 폴더를 열어도 남아 있음
                self.current_job_path = None  # 고른 job은 풀림 (썸네일 자리는 폴더의 것 — selected_folder_path가 먼저)
                return
            self.sidebar.clear()
            self.current_job_path = None
            self.selected_folder_path = None
            self.current_thumbnail_folder = None
            self._thumbnail_folder_problem = None
            return
        local = self._local_work(self.workComboBox.currentText())
        if local is not None:  # 이 PC의 작품(회사 밖 PC): 고른 끝 폴더를 폴더 열기와 같은 규칙으로 — SidebarLocalWorksMixin
            self._load_local_work_list(local)
            return
        selected_job = self.jobComboBox.currentText()
        self.sidebar.clear()
        # 다른 job을 고르면 Qt가 바로 다음 activated를 보냄 → _on_job_activated가 이 job을 또 읽지 않게
        # (목록을 비울 때 지워지므로 그 뒤에)
        self._job_list_loaded_for = self._job_selection()
        selected_work = self.workComboBox.currentText()
        selected_season = self.seasonComboBox.currentText()

        try:
            # JSON에서 작품 기본 경로 가져오기
            work_base_path = self.get_work_path(selected_work)
            
            if not work_base_path:
                base_path = None
            elif selected_work == "The_Johnsons":
                # The_Johnsons는 시즌이 없으므로 시즌 경로 제외
                base_path = os.path.join(work_base_path, selected_job)
            elif selected_work == "TJS_Animatic":
                # TJS_Animatic는 시즌이 없으므로 시즌 경로 제외
                base_path = os.path.join(work_base_path, selected_job)
            else:
                # 시즌이 있는 경우 (_job_picked: 시즌을 골랐음)
                base_path = os.path.join(work_base_path, selected_season, selected_job)

            if not base_path:
                print(f"Directory not found or invalid: {base_path}")  # 작품 경로가 없음 (경로 문제는 get_work_path가 알림)
                return
            # job 폴더 확인: os.path.isdir은 오류를 숨기고 False를 돌려줌 (예전에는 NAS가 끊기면 목록만 빈 채 로그에만 남음)
            try:
                if not stat.S_ISDIR(os.stat(base_path).st_mode):
                    raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), base_path)
            except OSError as e:
                # 이 job을 기억 → 연결이 돌아오면(폴더가 생기면) 새로고침(F5)·창이 다시 활성될 때 목록이 생김. 썸네일 폴더는
                # 그때 처음 쓸 때 만듦
                self._register_sidebar_source(video_list.ListSource("job", base_path, selected_work),
                                              ThumbnailContext(pending_base=base_path))
                self._report_list_source_problem(base_path, e)
                return
            # 선택된 job 경로를 current_job_path로 설정 (UI job 선택용)
            self.current_job_path = base_path

            # UI job 선택 시 직접 썸네일 폴더 설정 (지연 최소화).
            # 전에 연 폴더(폴더 선택·끌어다 놓기·북마크)는 이제 상관없음 → 그곳에 썸네일을 저장하지 않게 지움
            self.selected_folder_path = None
            try:
                self.current_thumbnail_folder = thumbnails.ensure_folder(base_path)
                self._thumbnail_folder_problem = None
            except OSError as e:
                # 썸네일 폴더 생성 실패해도 파일 표시는 계속 진행: 이 작업의 썸네일은 화면에만.
                # 지금은 로그만 남기고 창은 썸네일을 쓸 때 (작업을 열 때마다 창이 뜨지 않게)
                self.current_thumbnail_folder = None
                self._remember_thumbnail_folder_problem(os.path.join(base_path, thumbnails.FOLDER_NAME), e)

            # 메인 스레드에서 직접 처리 (스레드 제거로 지연 해결). 작품별 규칙·정렬(HD가 아닌 영상 먼저, locale
            # 순서)은 video_list.scan_job — 목록 다시 읽기도 같은 규칙. 읽기 전에 이 job을 기억: 지금 읽지 못해도
            # (NAS 연결 끊김 등) 새로고침(F5)·창이 다시 활성될 때 다시 읽음
            source = self._register_sidebar_source(video_list.ListSource("job", base_path, selected_work))
            started = time.perf_counter()
            try:
                result = video_list.scan_job(selected_work, base_path)
            except OSError as e:
                self._report_list_source_problem(base_path, e)  # 다시 읽기와 같은 문구·기록
                return
            self._sidebar_scan_seconds = time.perf_counter() - started
            all_mov_files = result.videos
            print(f"job 목록: 영상 {len(all_mov_files)}개 ({base_path})")
            # 폴더를 읽는 데 걸린 시간 — 느린 job·PC를 기록으로 가름. '스레드 설정'은 video_list.job_scan_threads의 값이지
            # 실제로 쓴 수가 아님 (읽을 하위 폴더가 그보다 적으면 그만큼만, 하나 이하면 스레드 없이)
            print(f"[측정] job 목록 읽기 {self._sidebar_scan_seconds:.2f}초 (영상 {len(all_mov_files)}개, "
                  f"스레드 설정 {video_list.job_scan_threads()}) — {selected_job}")

            # 사이드바 업데이트 최적화
            self.sidebar.setUpdatesEnabled(False)  # UI 업데이트 일시 중지
            # 파일 이름만 표시, 경로는 UserRole·툴팁. 항목마다 이 job의 썸네일 자리(폴더·폴더 문제)를 기억
            self._add_sidebar_videos([(name, full_path, source) for name, full_path in all_mov_files])
            self.sidebar.setUpdatesEnabled(True)  # UI 업데이트 재개
            self._set_seq_items(result.sequences)  # 같은 읽기에서 함께 찾은 이미지 시퀀스 (Seq 탭)
            # 읽지 못한 하위 폴더는 목록을 다 넣은 뒤에 알림 (창이 떠 있는 동안 목록이 반쯤 만들어진 채이지 않게)
            self._report_list_read(base_path, result)

            self._pencil_flush()  # 밀린 펜슬 획 — 아래에서 filename_a를 비우기 전에
            # Close previous video files
            if self.cap_a:
                self.cap_a.release()
                self.cap_a = None
                self._hover_thumbs_close()
                self.clear_cache()  # 놓은 A의 프레임(색 켬 H.264면 표면 손잡이)을 쥐고 있지 않게
            if self.cap_b:
                self.cap_b.release()
                self.cap_b = None

            # Initialize video file info
            self.filename_a = ""
            self.filename_b = ""
            self.frame_a = None
            self.frame_b = None

            # Automatically open the first video file
            if all_mov_files:
                self.playlist = [full_path for _, full_path in all_mov_files]
                self.open_file('A', self.playlist[0])
                # 썸네일 로딩은 썸네일 버튼을 누를 때만 실행하도록 변경
        except Exception as e:
            # 예상 못 한 오류도 삼키지 않음: 스택 트레이스째 로그와 창으로
            print(f"An error occurred: {e}")
            traceback.print_exc()
            QMessageBox.critical(self, "영상 목록 오류",
                                 f"job 영상 목록을 만들다 예상치 못한 오류가 났습니다.\n\n{traceback.format_exc()}")

    def open_file(self, video_type, file_path=None):
        """영상을 A 또는 B로 엶 → 열었으면 True. 열지 못하면 창으로 알리고 False — 보던 영상은 멈추지 않음.

        디스크에 없는 영상(목록에 남아 있던 것)이면 알리고 사이드바 목록을 다시 읽음. 영상이 있지만 확인하지 못하거나
        (권한·NAS 연결 끊김) OpenCV가 열지 못하면 오류 창 (예전에는 보던 영상을 멈춘 뒤 로그에만 남김).

        이미지 시퀀스(.seq 가상 경로)도 같은 흐름으로 엶 — 캡처만 ImageSequenceCapture (cv2.VideoCapture와 같은 의미)라 탐색·
        스텝·와이프 코드는 그대로이고, 소리는 없음 (self.mediaPlayer 속성은 만드는 속성이라 시퀀스 경로에서 쓰지 않음).
        A/B는 같은 종류(mov/시퀀스)끼리만: 종류가 다른 쪽은 새로 연 뒤에 놓고 와이프를 끔.

        시퀀스 프레임 한 장(`<base>-NNNN.<확장자>`)의 경로를 받으면 그 프레임이 속한 시퀀스를 엶 (`_frame_to_sequence_path` — Open Video A/B
        대화상자·끌어다 놓기·Finder 열기가 모두 여기를 거침). 시퀀스가 아닌 한 장뿐인 프레임은 예전처럼 영상 경로로.
        """
        if file_path is None:
            file_path, _ = QFileDialog.getOpenFileName(self, f"Open Video {video_type}")

        if file_path:
            file_path = paths.normalize_native(file_path)
            file_path = self._frame_to_sequence_path(file_path)
            if file_path is None:
                return False
            self._hover_thumbs_pause()  # 새 캡처를 여는 동안 옛 슬라이더 썸네일 띠 ffmpeg를 정지 (연 뒤 _hover_thumbs_open이 kill)
            self._h264_cache_pause()  # (Mac) 열린 4K H.264 보관이 있으면 그 채움기를 0.3초 쉬게 — 새 캡처 열기와 채움 디코드가 겹치지 않게 (PlayerH264CacheMixin)
            self._harmony_search_pause()  # 하모니 씬 찾기를 바쁠 때 갈래로 — 여는 동안 GUI가 막혀 틱이 못 돎 (SidebarHarmonyMixin)
            print(f"Attempting to open video file: {file_path}")
            opened_at = time.perf_counter()  # '[측정] 열기' 줄 — 단계마다 시각을 찍음 (open_timing_line)
            opening_sequence = is_sequence_path(file_path)
            # 보던 영상을 멈추기 전에 확인하고 열어 봄 (열 수 없는 영상 때문에 빈 화면만 남지 않게)
            if opening_sequence:
                cap = self._open_sequence_capture(file_path)
            else:
                cap = self._open_movie_capture(file_path)
            if cap is None:
                return False
            steps = _capture_open_steps(cap, time.perf_counter() - opened_at)

            mark = time.perf_counter()
            self._stop_playback_for_open()

            # 새로운 영상을 열 때 프레임 캐시 초기화 (이전 영상 프레임 방지)
            self.clear_cache()
            steps.append(("멈추기", time.perf_counter() - mark))  # 타이머·소리 멈춤과 단추 표시 — 보던 캡처는 되감지 않음 (2026-11-12 전에는 여기서 옛 캡처를 처음으로: 파이프면 ffmpeg 재시작)

            # 혼합 차단: 반대쪽이 다른 종류(mov/시퀀스)면 놓고 와이프를 끔 (열기에 성공한 뒤에만 — 실패하면 보던 것은 그대로)
            other_cap = self.cap_b if video_type == 'A' else self.cap_a
            if other_cap is not None and isinstance(other_cap, ImageSequenceCapture) != opening_sequence:
                self.wipeCheckBox.setChecked(False)  # 와이프 끄기: 기존 토글 (버튼·위젯 상태·화면까지)
                self._release_side('B' if video_type == 'A' else 'A')
                if video_type == 'B':
                    self.update_frame()  # 놓은 A의 마지막 그림이 화면에 남지 않게

            if video_type == 'A':
                self._pencil_flush()  # 밀린 펜슬 획은 filename_a가 바뀌기 전에 옛 영상의 주석 파일에
                mark = time.perf_counter()
                if self.cap_a: self._h264_cache_release_replaced(self.cap_a, cap)  # 놓기 — (Mac) 같은 파일이면 4K H.264 보관은 맡겨 새 캡처가 넘겨받음 (PlayerH264CacheMixin)
                steps.append(("옛 캡처 놓기", time.perf_counter() - mark))
                self.filename_a = file_path
                self.cap_a = cap
                mark = time.perf_counter()
                if opening_sequence:
                    # 시퀀스는 소리가 없음: 이전 영상의 소리만 놓음 (재생기를 만들지 않음)
                    self._drop_audio_media()
                else:
                    # 소리 재생기를 처음 만드는 곳 (mediaPlayer 속성: 처음 쓸 때 만듦)
                    self.mediaPlayer.setMedia(QMediaContent(QUrl.fromLocalFile(file_path)))
                steps.append(("소리", time.perf_counter() - mark))
                
                total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
                # 신호를 막고 바꿈: 선택 재생 중에는 슬라이더가 앞 파일의 끝에 남아 있어(_stop_playback_for_open이 stop_video를 부르지 않음)
                # 더 짧은 파일이면 Qt가 값을 새 끝으로 끌어내리며 valueChanged → 새 파일의 끝으로 갔다가 처음으로 되돌아왔음
                # (파이프 4K에서 ffmpeg 재시작 두 번 — 사용자 보고 2026-11-06). 값도 0(새 파일의 처음 — 아래 display_first_frame이
                # 보이는 자리)으로: 끌어내린 끝 값이 남으면 update_position_info가 '오른쪽 끝'으로 보고 Current를 전체 장수로 적음
                self.positionScroll.blockSignals(True)
                self.positionScroll.setMaximum(max(1, total_frames - 1))
                self.positionScroll.setValue(0)
                self.positionScroll.blockSignals(False)
                self._hover_thumbs_open(file_path, total_frames, int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
                # 스크롤바 핸들 크기를 고정 (페이지 스텝 설정)
                # self.positionScroll.setPageStep(100)  # 고정된 페이지 스텝 값

            elif video_type == 'B':
                mark = time.perf_counter()
                if self.cap_b: self._h264_cache_release_replaced(self.cap_b, cap)  # 놓기 — (Mac) 같은 파일이면 4K H.264 보관은 맡겨 새 캡처가 넘겨받음 (PlayerH264CacheMixin)
                steps.append(("옛 캡처 놓기", time.perf_counter() - mark))
                self.filename_b = file_path
                self.cap_b = cap

            self._color_note_opened(video_type, file_path, cap)  # (Mac) QuickTime 색이 켜져 있으면 이 쪽의 색 기준·변환 없음을 기록 (PlayerColorMixin)
            self.show_file_names()

            self.videoWidget.initial_fit = True
            self.labelPlaybackFPS.setText('재생: 대기')
            # 스레드 안전성을 위해 QTimer.singleShot 대신 직접 호출
            mark = time.perf_counter()
            self.display_first_frame()
            steps.append(("첫 화면", time.perf_counter() - mark))  # 첫 read(파이프면 프레임 캐시 판정 포함)·변환·그리기
            if video_type == 'A':
                mark = time.perf_counter()
                self.reset_ocr_state()
                if hasattr(self, 'on_video_annotations_reset'):
                    self.on_video_annotations_reset(file_path)
                steps.append(("주석", time.perf_counter() - mark))  # 주석 파일 읽기(NAS)·OCR 상태 비우기
            print(open_timing_line(time.perf_counter() - opened_at, steps, os.path.basename(file_path)), flush=True)
            return True
        return False

    def _frame_to_sequence_path(self, file_path):
        """시퀀스 프레임 한 장의 경로면 그 프레임의 시퀀스(`<폴더>/<base>.seq` 가상 경로)로 바꿔 돌려줌 — 아니면 받은 경로 그대로.

        영상·`.seq`·프레임이 아닌 파일은 폴더를 읽지 않음. 프레임이면 폴더를 한 번 읽어 같은 (base, 확장자, 자릿수)의 프레임이 2장 이상 있고 이
        프레임이 그 안에 있을 때만 바꿈: 한 장뿐인 프레임·없는 폴더·없는 파일은 그대로라 예전 흐름(영상 열기·'영상 없음' 창)이 처리함.
        폴더를 읽지 못하면(권한·NAS 연결 끊김) 스택 트레이스째 로그와 창으로 알리고 None (열지 않음 — 보던 영상은 그대로).
        """
        if is_sequence_path(file_path):
            return file_path
        try:
            identity = resolve_frame_path(file_path)
        except OSError as e:
            reason = f"{type(e).__name__}: {e}"
            print(f"프레임이 든 폴더를 읽지 못함: {file_path} ({reason})")
            traceback.print_exc()
            QMessageBox.critical(self, "영상을 열 수 없음",
                                 f"이미지 프레임이 든 폴더를 읽지 못했습니다 (NAS 연결 끊김·권한 등): {file_path}\n"
                                 f"이유: {reason}\n\n{traceback.format_exc()}")
            return None
        if identity is None:
            return file_path
        print(f"[시퀀스] 프레임 한 장 {file_path} -> 그 시퀀스 {identity}")
        return identity

    def is_sequence_active(self):
        """A가 이미지 시퀀스로 열려 있음 (A/B는 같은 종류끼리라 A가 기준 — 시퀀스 전용 기능이 쓰는 값)."""
        return isinstance(self.cap_a, ImageSequenceCapture)

    def _open_movie_capture(self, file_path):
        """mov 등 영상 파일의 캡처(네이티브·ffmpeg 파이프·cv2 — 앞 둘은 _native_or_pipe_capture가 고름) → 못 열면 창으로 알리고 None (보던 영상은 그대로)."""
        try:
            os.stat(file_path)
        except OSError as e:
            reason = f"{type(e).__name__}: {e}"
            # 없어짐인지는 위로 올라가며 확인 (끊긴 공유는 Windows에서도 FileNotFoundError — 그때는 '없음'이라 하지 않음)
            gone, note = video_list.check_gone(file_path, e)
            if note:
                reason += f"\n{note}"
            if gone:
                print(f"디스크에 없는 영상: {file_path} ({reason})")
                QMessageBox.warning(self, "영상 없음",
                                    f"디스크에 없는 영상입니다: {file_path}\n({reason})\n목록을 다시 읽습니다.")
                self.refresh_sidebar()
                return None
            print(f"영상을 확인하지 못함: {file_path} ({reason})")
            QMessageBox.critical(self, "영상을 열 수 없음",
                                 f"영상을 확인하지 못했습니다 (NAS 연결 끊김·권한 등): {file_path}\n이유: {reason}")
            return None
        # 네이티브(VideoToolbox) → ffmpeg 파이프 게이트(ProRes류만 양성) — _native_or_pipe_capture: 양성이면 그 캡처로 반환, 음성이면 None이라
        # 아래 기존 줄이 그대로 돎 (네이티브 분기의 pipe 모드 ffprobe 실패도 PipeCaptureError로 여기 파이프 오류 창에 옴)
        try:
            cap = self._native_or_pipe_capture(file_path)
        except PipeCaptureError as e:
            details = traceback.format_exc()
            print(f"ffmpeg 파이프로 영상을 열지 못함: {file_path}")
            traceback.print_exc()
            QMessageBox.critical(self, "영상을 열 수 없음",
                                 f"영상을 ffmpeg 파이프로 열지 못했습니다: {file_path}\n이유: {type(e).__name__}: {e}\n\n{details}\n"
                                 "예전 방식(OpenCV)으로 열려면 환경 변수 YESONCHECK_MOVIE_SOURCE=cv2 를 설정하고 앱을 다시 켜세요.")
            return None
        if cap is not None:
            return cap
        cap = cv2.VideoCapture(file_path)
        if not cap.isOpened():
            print(f"Failed to open video file: {file_path}")
            QMessageBox.critical(self, "영상을 열 수 없음",
                                 f"영상을 열지 못했습니다 (OpenCV가 읽지 못함 — 파일이 손상되었거나 지원하지 않는 "
                                 f"형식일 수 있음): {file_path}")
            return None
        return cap

    def _native_or_pipe_capture(self, file_path):
        """_open_movie_capture의 게이트 둘 — 네이티브(VideoToolbox: Mac(Intel·Apple Silicon)의 HDR이 아닌 ProRes — mac_native_gate) 먼저, 그다음 ffmpeg 파이프
        (ProRes류 — maybe_pipe_capture): 고른 캡처, 둘 다 음성이면 None (부른 쪽이 기존 cv2 줄로). 순서(스펙 §5.8):
        - YESONCHECK_MOVIE_SOURCE=cv2가 맨 먼저 — 완전 킬: 네이티브 토글도 보지 않고(토글 값이 잘못돼도 탈출구가 막히지 않음) probe도 없이 None.
        - native_wanted()가 아니면(Windows·네이티브 그리기 실패로 이 창만 ffmpeg·YESONCHECK_MAC_NATIVE=off) 예전 파이프 게이트 줄 그대로 —
          mac_native_source를 불러오지도 않음 (지연 import: Windows 앱은 이 모듈을 import하지 않음 — 스펙 §5.9).
        - 원하면 ffprobe 한 번(probe_for_open — 못 읽으면 파이프와 같은 규칙: auto는 기록 뒤 None이라 cv2, pipe는 PipeCaptureError)으로 네이티브
          게이트를 보고(색이 걸린 GL 창이면 허용 코덱 h264도 — _color_native_codecs, mac_native_gate ⑦′) 그 probe를 파이프 판정에 그대로 넘김(ffprobe를 두 번 돌리지 않음). 양성이면 네이티브 캡처(기록 줄은 open_native_capture가
          남김). 못 열면(NativeCaptureError — PyObjC 없음도 생성자가 이것으로 감쌈) 스택 트레이스·기록 한 줄·오류 창(끝 줄은 탈출구 안내
          native_escape_hint(probe.codec) — H.264면 색 설정·환경 변수로 예전 방식(OpenCV))으로 알린 뒤 파이프로 계속(스펙 §5.3 — 조용한 폴백이 아니라 알린 뒤 이어감 — 파이프 게이트도 음성인 파일(색이 걸린 창의
          H.264)은 글이 '예전 방식(OpenCV)으로', NATIVE_THEN_CV2). 음성이면 사유 한 줄
          `[재생] 네이티브(VideoToolbox): 아님 — <사유>: <이름>` 뒤 파이프.
        PipeCaptureError(pipe 모드의 ffprobe 실패·게이트 불통과, 파이프를 열지 못함)는 그대로 올라가 _open_movie_capture의 파이프 오류 창으로.
        그 밖의 예외(ToolNotFoundError·코드 버그)도 잡지 않음."""
        mode = movie_source_mode()
        if mode == "cv2" or not native_wanted():
            return maybe_pipe_capture(file_path, full_cache=True)
        from yesoncheck import mac_native_source  # 지연 import — 위 설명

        probe = probe_for_open(file_path, mode)
        if probe is None:  # auto에서 ffprobe가 못 읽음 — 기록을 남겼고, 기존 cv2 줄로 (maybe_pipe_capture와 같은 규칙)
            return None
        name = os.path.basename(file_path)
        reason = native_ineligible_reason(probe, self._color_native_codecs())
        if reason is not None:
            print(f"{mac_native_source.NATIVE_LOG_PREFIX} 아님 — {reason}: {name}")
        else:
            # 실패 뒤 이어 갈 길의 글은 try 앞에서 — 이 계산이 예외를 내도 열기 실패 알림을 가리지 않게
            then = NATIVE_THEN_PIPE if pipe_eligible(probe, check_codec=mode != "pipe") else NATIVE_THEN_CV2
            try:
                cap = mac_native_source.open_native_capture(file_path, probe)
            except mac_native_source.NativeCaptureError as e:
                details = traceback.format_exc()
                traceback.print_exc()
                print(f"{mac_native_source.NATIVE_LOG_PREFIX} 열지 못해 {then} 계속: {name}")
                QMessageBox.critical(self, "영상을 열 수 없음(네이티브)",
                                     f"VideoToolbox(네이티브)로 영상을 열지 못해 {then} 계속합니다: {file_path}\n"
                                     f"이유: {type(e).__name__}: {e}\n\n{details}\n{mac_native_source.native_escape_hint(probe.codec)}")
            else:
                self._fast_seek_attach(cap)  # (Mac) 빠른 탐색 부품은 열기 길 밖, 첫 그림 뒤 Qt 차례에서 (PlayerFastSeekMixin)
                self._h264_cache_attach(cap)  # (Mac) 4K H.264 보관도 같은 때 — 첫 그림 뒤 Qt 차례에서 (PlayerH264CacheMixin)
                return cap
        return maybe_pipe_capture(file_path, full_cache=True, probe=probe)

    def _open_sequence_capture(self, file_path):
        """시퀀스(.seq 가상 경로)의 캡처 → 못 열면 창으로 알리고 None (보던 영상은 그대로).

        가상 경로는 os.stat이 안 되므로 확인은 캡처가 함 (폴더를 읽어 프레임을 찾음 — 폴더를 못 읽으면 OSError, 첫 프레임이
        깨졌으면 ValueError가 생성자에서 올라오고, 프레임이 2장 미만이면 열리지 않은 캡처). 오류는 스택 트레이스째 로그와 창으로.

        바꿔 끼울 쪽의 옛 캡처(mov든 시퀀스든)는 여기서 놓지 않음: mov와 같은 순서로 새 캡처가 열린 뒤 open_file이 놓는다 — 열지
        못해도 보던 영상은 멈추지 않는다. 겹치는 동안에도 선읽기 예산은 넘지 않음 (새 캡처가 열릴 때 살아 있는 캡처들을 줄임).
        """
        details = None
        try:
            cap = open_any_capture(file_path)
        except (OSError, ValueError, cv2.error) as e:
            reason = f"{type(e).__name__}: {e}"
            details = traceback.format_exc()
            print(f"시퀀스를 열지 못함: {file_path} ({reason})")
            traceback.print_exc()
            problem = f"시퀀스를 열지 못했습니다 (폴더를 읽지 못했거나 프레임이 깨졌음): {file_path}\n이유: {reason}"
        else:
            if cap.isOpened():
                return cap
            cap.release()
            print(f"시퀀스를 열지 못함: {file_path} (프레임이 2장 이상인 시퀀스를 폴더에서 찾지 못함)")
            problem = (f"시퀀스를 열지 못했습니다 (폴더에서 '{os.path.splitext(os.path.basename(file_path))[0]}-<번호>' "
                       f"프레임이 2장 이상 든 시퀀스를 찾지 못함): {file_path}")
        QMessageBox.critical(self, "영상을 열 수 없음", problem if details is None else f"{problem}\n\n{details}")
        return None

    def _stop_playback_for_open(self):
        """새 영상을 열기 전에 재생을 멈춤 (소리는 재생기가 있을 때만). **보던 캡처는 되감지 않음**(2026-11-12 — Stop 단추와 다른 점):
        되감기의 결과(1번 프레임·소리 위치·와이프의 B)는 바로 뒤 display_first_frame이 새 캡처로 전부 다시 정하므로 남는 것이 없고,
        비용만 있었음 — 떠나는 파일이 그사이 바뀌었으면 그 읽기가 실패해 오류 창이 뜨고(같은 이름으로 다시 렌더된 영상 — 사용자 보고),
        ffmpeg 파이프는 ffmpeg를 한 번 더 띄움. 선택 재생은 전부터 되감지 않았음(아래 갈래)."""
        if not self.is_playlist_playing:
            self.timer.stop(); self.stop_media_player()
            self._show_stopped()
        else:
            # 플레이리스트 재생 중에는 타이머만 정지
            self.timer.stop()
            self.stop_media_player()

    def _release_side(self, side):
        """A 또는 B 한쪽을 비움: 캡처를 놓고 파일 이름·프레임을 지움 (이름 줄은 남은 쪽만). A는 그 영상의 소리도 놓음."""
        if side == 'A':
            self._pencil_flush()  # 밀린 펜슬 획을 놓기 전에 이 영상의 주석 파일에
            cap, self.cap_a = self.cap_a, None
            self.filename_a = ""
            self.frame_a = None
            self._drop_audio_media()
            self._hover_thumbs_close()
            self.clear_cache()  # 드래그 미리보기 캐시가 놓은 캡처의 프레임(색 켬 H.264면 표면 손잡이)을 쥐고 있지 않게
        else:
            cap, self.cap_b = self.cap_b, None
            self.filename_b = ""
            self.frame_b = None
        if cap is not None:
            cap.release()
        self.show_file_names()

    def show_file_names(self):
        """재생 줄의 파일 이름: 'A: a.mov' — B는 화면에 보일 때(와이프가 켜진 동안)만 ', B: b.mov'를 붙임 (사용자 결정 2026-11-17 —
        예전에는 B를 열면 와이프를 꺼도 B 이름이 남았음). 연 A가 없으면 빈 글. 영상을 열고 닫을 때·와이프를 켜고 끌 때 부름."""
        if not self.filename_a:
            self.filenameLabel.setText("")
            return
        text = f"A: {os.path.basename(self.filename_a)}"
        if self.filename_b and self.videoWidget.wipeEnabled:
            text += f", B: {os.path.basename(self.filename_b)}"
        self.filenameLabel.setText(text)

    def _drop_audio_media(self):
        """소리 재생기가 연 영상을 멈추고 놓음 (멈추기만 하면 재생 버튼이 옛 영상의 소리를 다시 냄).
        재생기가 없으면 할 일이 없음 — self.mediaPlayer 속성은 접근만으로 재생기를 만들므로 쓰지 않음."""
        media_player = self._media_player
        if media_player is not None:
            media_player.stop()
            media_player.setMedia(QMediaContent())

    def swap_movie_captures_for_decoder(self):
        """재생 디코더 캐시가 바뀐 뒤(네이티브 그리기 실패 폴백) 열린 A·B 중 **디코더가 실제로 바뀌는 영상 파일**의 캡처만 지금 유효한
        디코더로 다시 열어 바꿔 끼움(_swap_movie_captures) → 다 바꿨거나 바꿀 것이 없으면 True, 한 쪽이라도 못 바꿨으면 False (스펙 2026-11-04 §5.4 ③·§7-4).

        후보(쪽마다 — 캡처와 파일 이름이 있는 영상; 시퀀스는 건너뜀, ffprobe 한 번 _probe_for_swap — 못 읽으면 창 1회·그 쪽 그대로·False):
        - 네이티브 게이트를 이 창의 색 허용 코덱으로 통과(native_ineligible_reason(probe, _color_native_codecs()) — _native_or_pipe_capture와 같은 판단):
          그런 파일만 설정에 따라 네이티브 ↔ 파이프·cv2가 갈림. 게이트 밖(색이 꺼진 창의 H.264·HDR·VFR ProRes 등)은 어느 설정에서나 같은 길이라
          다시 열지 않음(파이프 → 파이프로 다시 열면 채운 전체 프레임 캐시만 버림).
        - 또는 지금 캡처가 네이티브 H.264(codec이 COLOR_CODECS — 색이 걸린 창에서 연 것): 색 실패 뒤에는 게이트가 h264를 받지 않지만 디코더가 ffmpeg가 되면
          (네이티브 그리기 실패의 자동 전환 — SOURCE_GL_FALLBACK) cv2로 옮겨야 함(장부 Ruling — 아니면 H.264가 VideoToolbox에 남음).
        YESONCHECK_MOVIE_SOURCE=cv2(킬 스위치 — ffprobe도 하지 않기로 한 모드)면 아무것도 하지 않고 True."""
        if movie_source_mode() == "cv2":
            return True
        sides = []
        ok = True
        color_codecs = self._color_native_codecs()
        for side in ("A", "B"):
            cap, path = (self.cap_a, self.filename_a) if side == "A" else (self.cap_b, self.filename_b)
            if cap is None or not path or isinstance(cap, ImageSequenceCapture):
                continue
            probe = self._probe_for_swap(side, path, "디코더 전환", "재생 디코더를 바꾸지 못함", "재생 디코더를 바꾸려고")
            if probe is None:
                ok = False
                continue
            if native_ineligible_reason(probe, color_codecs) is None or getattr(cap, "codec", None) in COLOR_CODECS:
                sides.append(side)
        swap_ok, _ = self._swap_movie_captures(sides, "디코더 전환")
        return ok and swap_ok

    def swap_movie_captures_for_color(self):
        """(Mac) 'QuickTime과 같은 색 (Mac)'을 켜고 끈 뒤(set_quicktime_color ④) 열린 H.264를 그 자리에서 바꿔 끼움 — 켜면 cv2 → VideoToolbox 네이티브,
        끄면 네이티브 → cv2(_swap_movie_captures) → (다 바꿨거나 바꿀 것이 없으면 True, 바꿔 끼운 쪽 튜플).
        색과 무관하게 길이 정해지는 것(ProRes — 색이 꺼져도 네이티브, 시퀀스, 게이트 밖 H.264)은 건드리지 않음 — 네이티브·파이프로 연 영상과 시퀀스는
        ffprobe도 없음. cv2로 연 영상은 코덱을 모르므로 켤 때 ffprobe를 한 번 함(H.264가 아니면 손대지 않음).
        H.264를 네이티브로 열 수 없는 창이면 아무것도 하지 않고 (True, ()): YESONCHECK_MOVIE_SOURCE=cv2·재생 디코더 ffmpeg(native_wanted 거짓)·
        GL 스트림 아이템이 아닌 창 — 열기 길(_native_or_pipe_capture)이 어느 쪽이든 cv2로 엶.
        후보(want = 지금 이 창이 H.264를 네이티브로 여는가 — _color_native_codecs):
        - 지금 캡처가 네이티브 H.264이고 not want(끔) → 후보(ffprobe 없음 — 캡처가 코덱을 앎)
        - 지금 캡처가 cv2이고 want(켬) → ffprobe 한 번(_probe_for_swap — 못 읽으면 창 1회·그 쪽 그대로·False), 코덱이 h264이고 색 허용 코덱으로 게이트를
          통과하면 후보(통과 못 하는 H.264 — VFR 등 — 는 켜도 cv2라 다시 열지 않음)
        색 실패(걸쇠) 길에서는 부르지 않음(장부 Ruling — 네이티브인 채 변환 없이 그림)."""
        if movie_source_mode() == "cv2" or not native_wanted() or not self.videoWidget.video_item_stream:
            return True, ()
        want = bool(self._color_native_codecs())
        sides = []
        ok = True
        for side in ("A", "B"):
            cap, path = (self.cap_a, self.filename_a) if side == "A" else (self.cap_b, self.filename_b)
            if cap is None or not path:
                continue
            if getattr(cap, "codec", None) in COLOR_CODECS:
                if not want:
                    sides.append(side)
            elif isinstance(cap, cv2.VideoCapture) and want:
                probe = self._probe_for_swap(side, path, "색 전환", "QuickTime 색으로 바꾸지 못함", "QuickTime 색으로 바꾸려고")
                if probe is None:
                    ok = False
                elif probe.codec in COLOR_CODECS and native_ineligible_reason(probe, COLOR_CODECS) is None:
                    sides.append(side)
        swap_ok, swapped = self._swap_movie_captures(sides, "색 전환")
        return ok and swap_ok, tuple(swapped)

    def _probe_for_swap(self, side, path, label, title, lead):
        """바꿔 끼울지 가르는 ffprobe 한 번(probe_movie — 전환은 드문 일이라 열 때의 probe를 쥐고 있지 않고 다시 읽음) → MovieProbe, 또는 None:
        ffprobe가 파일을 못 읽으면(RuntimeError — NAS 끊김·깨진 파일) 열기 실패와 같게 기록(`[재생] <label>: …` + 트레이스백)·오류 창(제목 title, 본문 첫머리 lead) 1회 —
        그 쪽은 옛 캡처 그대로. 그 밖의 예외(ToolNotFoundError·probe 해석 오류 — 코드·빌드 쪽)는 잡지 않음."""
        try:
            return probe_movie(path)
        except RuntimeError as e:  # ffprobe 종료 코드 ≠ 0 — 파일 쪽 문제 (probe_for_open과 같은 경계)
            details = traceback.format_exc()
            print(f"[재생] {label}: ffprobe가 {side}를 읽지 못해 지금 캡처 그대로 둠: {path}")
            traceback.print_exc()
            QMessageBox.critical(self, title,
                                 f"{lead} 영상 {side}를 ffprobe로 확인하다 실패해 지금 캡처 그대로 둡니다 "
                                 f"(새 설정은 다음에 열 때부터): {path}\n이유: {type(e).__name__}: {e}\n\n{details}")
            return None

    def _swap_movie_captures(self, sides, label):
        """고른 쪽(sides — "A"·"B")의 캡처를 지금 설정으로 다시 열어 바꿔 끼움 → (못 연 쪽이 없으면 True, 바꿔 끼운 쪽 목록).
        디코더 전환(swap_movie_captures_for_decoder)과 색 전환(swap_movie_captures_for_color)이 함께 씀 — label은 기록 줄의 머리.

        왜 open_file을 쓰지 않나(builder check): open_file은 새 미디어를 여는 길이라 OCR 상태를 지우고(reset_ocr_state — 돌아가는 분석을 멈추고
        검토 창을 닫고 저장 안 한 결과를 버림), 주석을 다시 읽고, 소리를 다시 setMedia하고, 줌을 처음 맞춤으로(initial_fit) 되돌리고, 재생을
        멈춘다(새 영상은 1번 프레임에서 시작). 같은 파일·같은 프레임에서 디코더만 바뀌는 일에는 그중 어느 것도 일어나면 안 되므로
        캡처만 바꾸고 filename_*·mediaPlayer·annotation_store·OCR 상태·videoWidget.initial_fit·와이프 체크/축/위치·is_playlist_playing은 건드리지 않는다.

        차례:
        1. 고른 쪽이 없으면 끝 — 재생·캐시·프레임 무엇도 건드리지 않음.
        2. 지금 번호(get_current_frame_index — A의 자리가 플레이어의 자리)와 B의 자리(다음에 읽을 번호, 그리고 B가 읽어 둔 프레임이 있는지)를 한 번
           기억: B는 A와 몇 장 어긋나 있을 수 있음(2026-11-20 전에는 ←→가 A만 움직였음 — 지금은 B도 함께; 그래도 큰 B를 끄는 동안·B를 따로
           옮긴 때·B가 A보다 짧을 때는 어긋남).
           재생 중이었으면 pause_video로 멈춤: 새 캡처를 여는 동안 뜰 수 있는 창(네이티브 실패 → 파이프·cv2로 계속, 열기 실패)의 이벤트 루프에서 재생
           틱이 진행하지 않게, 그리고 끝의 play_video가 다시 켤 수 있게(play_video는 타이머가 돌고 있으면 아무것도 안 함). 소리도 함께 멈췄다가
           play_video가 그 번호에 맞춰 이어 줌.
        3. 쪽마다 _open_movie_capture(path) — 지금 설정으로(_native_or_pipe_capture가 바뀐 디코더 캐시·색 설정을 봄; 열기 규칙은 그대로).
           None이면(창은 _open_movie_capture가 띄웠음) 그 쪽은 옛 캡처·프레임 그대로, False. 열렸으면 캡처를 바꾸고(새 B는 옛 B의 자리로 옮겨 둠 —
           새 캡처는 0번에서 시작) 옛 캡처는 release, 프레임은 None — 옛 프레임은 다시 쓰지 않음(실패한 GL 길을 가리키는 네이티브 프레임일 수 있음).
           바꾼 쪽마다 기록 `[재생] <label>: <쪽> 캡처 바꿔 끼움 — <이름> (<번호>번)`과 _color_note_opened.
        4. 한 쪽이라도 바꿨으면: 드래그 미리보기 캐시를 비움(clear_cache — 옛 디코더가 준 RGB 사본; 디코더마다 픽셀이 조금 다르므로 섞지 않음),
           [측정] 기록을 줄 없이 닫음(_measure_run = None — 도중에 멈춘 Play처럼; 한 줄이 두 디코더에 걸치지 않게), seek_to_frame(번호 + 1) 한 번
           (seek_to_frame은 1부터 셈 — 같은 A 프레임을 새 캡처에서 다시 읽음; 와이프면 B도 그 번호로 맞춤). 그 뒤 B를 원래 자리로: B가 읽어 둔 프레임이
           있었고 (와이프인데 그 번호가 A와 달랐거나 — 탐색이 B를 A에 맞춰 버림 — 와이프가 아닌데 B를 바꿔 끼웠으면 — 새 B에는 프레임이 없음)
           B의 그 번호를 한 번 읽어(set + read → process_frame — 플레이어가 B를 읽는 길) frame_b로 두고, 와이프면 update_frame으로 그 쌍을 다시 그림.
           그래서 A·B의 어긋남·다음 재생 틱의 B 번호가 바꾸기 전과 같음(B를 바꾸지 않았어도).
        5. 재생 중이었으면 play_video로 이어 재생(새 [측정] 기록은 여기서) — 바꾸지 못한 쪽이 있어도 보던 영상은 이어 감.
        스크롤 범위(positionScroll)는 다시 정하지 않음: 네이티브 게이트가 파이프 게이트 ②~⑥을 포함하므로 같은 파일의 네이티브·파이프·cv2 캡처는 같은
        probe의 nb_frames를 알림."""
        if not sides:
            return True, []
        ok = True
        index = self.get_current_frame_index()
        b_next = int(self.cap_b.get(cv2.CAP_PROP_POS_FRAMES)) if self.cap_b is not None else 0
        b_shown = self.frame_b is not None and b_next >= 1  # B가 읽어 둔 프레임 — 그 번호는 b_next - 1
        was_playing = self.timer.isActive()
        if was_playing:
            self.pause_video()
        swapped = []
        for side in sides:
            path = self.filename_a if side == "A" else self.filename_b
            new_cap = self._open_movie_capture(path)
            if new_cap is None:
                ok = False
                continue
            if side == "A":
                old_cap, self.cap_a, self.frame_a = self.cap_a, new_cap, None
            else:
                new_cap.set(cv2.CAP_PROP_POS_FRAMES, b_next)
                old_cap, self.cap_b, self.frame_b = self.cap_b, new_cap, None
            old_cap.release()
            swapped.append(side)
            print(f"[재생] {label}: {side} 캡처 바꿔 끼움 — {os.path.basename(path)} ({index}번)")
            self._color_note_opened(side, path, new_cap)  # (Mac) QuickTime 색 — 새 캡처에서 변환이 걸리는지·기준을 기록
        if swapped:
            self.clear_cache()
            self._measure_run = None
            self.seek_to_frame(index + 1)
            wipe = self.videoWidget.wipeEnabled
            if self.cap_b is not None and b_shown and ((wipe and b_next - 1 != index) or (not wipe and "B" in swapped)):
                self.cap_b.set(cv2.CAP_PROP_POS_FRAMES, b_next - 1)
                ret_b, frame_b = self.cap_b.read()
                self.frame_b = self.process_frame(frame_b) if ret_b else None
                if wipe:
                    self.update_frame()
        if was_playing:
            self.play_video()
        return ok, swapped

    def process_frame(self, frame, gpu=True):
        """캡처 프레임을 화면용으로: BGR → RGB(use_gpu면 고른 GPU 백엔드로). 네이티브 프레임(IOSurface 위 BGRX — frame_handles)은 그대로
        돌려줌 — 변환·복사 없이 GL이 표면을 그림(cv2.cvtColor는 4채널 strided 배열도 받아 3채널 복사본을 만들어 손잡이를 조용히 잃으므로 여기서 막음).
        gpu=False: CPU 변환만(드래그 미리보기 — GPU 백엔드를 건너뜀)."""
        if native_surface_of(frame) is not None:
            return frame
        if gpu and self.use_gpu:
            if self.gpu_backend == 'cuda':
                gpu_frame = cv2.cuda_GpuMat()
                gpu_frame.upload(frame)
                gpu_frame = cv2.cuda.cvtColor(gpu_frame, cv2.COLOR_BGR2RGB)
                return gpu_frame.download()
            elif self.gpu_backend == 'opencl':
                gpu_frame = cv2.UMat(frame)
                return cv2.cvtColor(gpu_frame, cv2.COLOR_BGR2RGB).get()
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    def display_first_frame(self):
        if self.cap_a:
            self.seek_to_frame(1)
            if not self.is_playlist_playing:
                self.videoWidget.reset_view()

    def update_frame(self):
        # 슬라이더 드래그 중이고 OCR 검토 창이 열려있으면 업데이트 스킵 (성능 최적화)
        is_dragging = self.positionScroll.isSliderDown() or getattr(self, 'is_dragging', False)
        has_ocr_dialog = hasattr(self, 'ocr_review_dialog') and self.ocr_review_dialog is not None and self.ocr_review_dialog.isVisible()
        
        if is_dragging and has_ocr_dialog:
            # 드래그 중일 때는 최소한의 업데이트만 수행 (오버레이도 스킵)
            frame_a_to_show = self.frame_a
            if hasattr(self, "prepare_frame_for_display"):
                frame_a_to_show = self.prepare_frame_for_display(self.frame_a)
            
            frame_b_to_show = None  # OCR 검토 창이 열려있을 때는 B 프레임도 스킵
            self.videoWidget.updateFrame(frame_a_to_show, frame_b_to_show)
            if hasattr(self, 'refresh_frame_annotations_display'):
                # 위에서 같은 입력으로 이미 그림. 단 와이프가 켜져 있으면 위 그림은 B를 뺐고 다시 그리는 그림은 B를 실으므로 그때만 다시 그림
                self.refresh_frame_annotations_display(
                    redraw=bool(self.videoWidget.wipe_enabled_x or self.videoWidget.wipe_enabled_y))
            return  # OCR 검토 창 업데이트 스킵
        
        # OCR 검토 창이 열려있고 재생 중일 때도 업데이트 빈도를 줄임
        if has_ocr_dialog and self.timer.isActive():
            # 재생 중일 때는 매 프레임마다 업데이트하지 않고 2프레임마다 업데이트
            if not hasattr(self, '_ocr_dialog_frame_skip_counter'):
                self._ocr_dialog_frame_skip_counter = 0
            self._ocr_dialog_frame_skip_counter += 1
            if self._ocr_dialog_frame_skip_counter % 2 != 0:
                return  # 홀수 프레임은 스킵
        
        
        # 오버레이 컨트롤 상태 동기화
        self.update_overlay_controls()
        
        # print(f"update_frame 호출됨 - frame_a 크기: {self.frame_a.shape if self.frame_a is not None else 'None'}")
        
        # 오른쪽 끝 드래그 감지 및 특별 처리
        if self.cap_a and self.positionScroll.isSliderDown():
            total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
            current_scroll_value = self.positionScroll.value()
            
            # 오른쪽 끝에 정확히 있을 때만 Total frame과 일치하도록 표시
            if current_scroll_value == self.positionScroll.maximum():
                print(f"오른쪽 끝 드래그 감지: Total={total_frames}, Current={total_frames}로 강제 설정")
                self.labelFrameCount.setText(f'Current: {total_frames}')
                feet_display = self.get_feet_display(total_frames)
                self.labelTotalFrames.setText(f'Total: {total_frames} {feet_display}')
                
                # 시간 정보도 업데이트
                original_fps = self.cap_a.get(cv2.CAP_PROP_FPS)
                if original_fps > 0:
                    current_time = (total_frames - 1) / original_fps if total_frames > 1 else 0
                    total_time = (total_frames - 1) / original_fps if total_frames > 1 else 0
                    self.timeLabel.setText(f"{self.format_time(current_time)} / {self.format_time(total_time)}")
        
        frame_a_to_show = self.frame_a
        if hasattr(self, "prepare_frame_for_display"):
            frame_a_to_show = self.prepare_frame_for_display(self.frame_a)
        elif frame_a_to_show is not None and self.show_overlay:
            frame_a_to_show = self.frame_a.copy()
            self.overlay_text(frame_a_to_show)
        
        frame_b_to_show = self.frame_b if (self.videoWidget.wipe_enabled_x or self.videoWidget.wipe_enabled_y) else None
        
        self.videoWidget.updateFrame(frame_a_to_show, frame_b_to_show)
        if hasattr(self, 'refresh_frame_annotations_display'):
            # 바로 위에서 같은 입력(frame_a·frame_b)으로 이미 그렸으므로 다시 그리지 않음 (목록·상태·편집 대상 갱신은 그대로)
            self.refresh_frame_annotations_display(redraw=False)
        self.update_position_info()

    def overlay_label(self):
        """B 키 오버레이 글자 "File: <A 파일 이름>, Frame: <캡처 위치>/<전체 장 수>" — 굽는 길(overlay_text)과 네이티브 아이템 길
        (_overlay_text_for_native)이 함께 씀(두 길의 글자가 어긋나지 않게). 캡처 위치는 CAP_PROP_POS_FRAMES(다음에 읽을 번호 = 지금 보이는 1부터 번호)."""
        return f"File: {os.path.basename(self.filename_a)}, Frame: {int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES))}/{int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))}"

    def overlay_label_b(self):
        """와이프 중 B 키 글자 "File: <B 파일 이름>, Frame: <B 캡처 위치>/<B 전체 장 수>" — A와 같은 모양, 번호는 B 자신의 번호(큰 B를
        끄는 동안·B가 A보다 짧을 때는 A·B 번호가 다를 수 있음). 화면 위젯이 오른쪽 아래에 그림(A 글자와 겹치면 한 줄 위) — _overlay_b_text."""
        return f"File: {os.path.basename(self.filename_b)}, Frame: {int(self.cap_b.get(cv2.CAP_PROP_POS_FRAMES))}/{int(self.cap_b.get(cv2.CAP_PROP_FRAME_COUNT))}"

    def _overlay_b_text(self):
        """와이프 중 B 키 글자 공급자 — videoWidget이 그릴 때마다 부름(set_overlay_b_provider, 창을 만들 때 등록). B 키 글자가 꺼졌거나
        와이프 축이 둘 다 꺼졌거나(B가 보이지 않음) B가 없으면 None, 아니면 overlay_label_b (사용자 요청 2026-11-20)."""
        widget = self.videoWidget
        if not self.show_overlay or not (widget.wipe_enabled_x or widget.wipe_enabled_y) or not self.cap_b or not self.filename_b:
            return None
        return self.overlay_label_b()

    def _overlay_text_for_native(self):
        """네이티브 프레임의 B 키 오버레이 글자 — videoWidget이 updateFrame의 네이티브 분기마다 부르는 공급자(set_overlay_provider, 창을 만들 때 등록).
        B가 꺼졌거나 A가 없으면 None(아이템을 숨김), 아니면 overlay_label."""
        if not self.show_overlay or not self.cap_a or not self.filename_a:
            return None
        return self.overlay_label()

    def overlay_text(self, frame):
        """B 키 오버레이 — 프레임 왼쪽 아래에 "File: <이름>, Frame: n/N"을 흰 상자 위에 구움(프레임 픽셀에 — 와이프·주석 굽기와 같은 길).

        글자·굵기·여백은 `overlay_metrics(높이)` — 프레임 높이에 비례(1080p는 예전 scale 0.7·굵기 2·여백 10/20/5의 1.5배, 4K는 그 2배 픽셀이라 창에 맞춰 줄여 보면
        1080p와 같은 크기, 굵기는 줄여 볼 때 가늘어 보이는 만큼 더) — 예전에는 픽셀 고정이라 4K에서 반 크기로 보였음(사용자 보고). 프레임 너비를 넘치면 들어갈 만큼 줄임
        (`overlay_layout` — 네이티브 프레임의 아이템 길 video_widget.set_overlay_text와 같은 규칙)."""
        burn_overlay_label(frame, self.overlay_label())  # 그리기는 A·B 공용 (와이프 중 B 글자는 video_widget이 오른쪽 아래로)

    def on_overlay_slider_pressed(self):
        """오버레이 슬라이더를 누를 때 현재 프레임 라벨 표시"""
        if hasattr(self, 'overlayCurrentFrameLabel'):
            self.overlayCurrentFrameLabel.setVisible(True)

    def on_overlay_slider_moved(self, value):
        """오버레이 슬라이더 드래그 중 실시간 업데이트"""
        if not self.cap_a:
            return

        # 드래그 중 업데이트 빈도 제어
        current_time = QDateTime.currentMSecsSinceEpoch()
        if current_time - self.last_drag_update < self.drag_update_interval:
            return
        
        self.last_drag_update = current_time
        self.is_dragging = True

        total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
        if total_frames <= 1:
            return

        # 오버레이 슬라이더는 직접 프레임 인덱스를 사용
        target_frame_idx = max(0, min(value, total_frames - 1))

        # 현재 프레임 라벨 실시간 업데이트
        if hasattr(self, 'overlayCurrentFrameLabel'):
            self.overlayCurrentFrameLabel.setText(f'{target_frame_idx + 1}')
            self.overlayCurrentFrameLabel.setVisible(True)
        
        # 시작 프레임 라벨도 실시간 업데이트 (드래그 중일 때)
        if hasattr(self, 'overlayStartFrameLabel'):
            self.overlayStartFrameLabel.setText(f'{target_frame_idx + 1}')

        # 오버레이 슬라이더 전용 미리보기 (와이프의 B는 _drag_wipe_b)
        self._overlay_slider_preview_seek(target_frame_idx, total_frames)

    def _overlay_slider_preview_seek(self, target_frame_idx, total_frames):
        """오버레이 슬라이더 전용 프리뷰 — 캐시를 쓰지 않음. 와이프의 B는 _drag_wipe_b(작은 B는 같은 장, 큰 B는 끄기 전 그림)"""
        try:
            # 오버레이 슬라이더 드래그 중에는 캐시를 사용하지 않음 (이전 영상 프레임 방지)
            # 1. 가까운 프레임은 건너뜀 (문턱 frame_skip_threshold — 고정 5)
            current_pos = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
            if current_pos < 0:
                current_pos = 0
            
            # 스킵 임계값 (고정 — Settings의 4K 성능 모드는 2026-11-12에 뺌)
            skip_threshold = self.frame_skip_threshold
            if abs(target_frame_idx - current_pos) < skip_threshold:
                return
            
            # 2. 초고속 프레임 이동 (A 프레임만 처리, 캐시 무시)
            self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
            ret_a, frame_a = self.cap_a.read()
            
            if ret_a and frame_a is not None:
                # 드래그 중일 때는 최소한의 처리만 수행
                if self.is_dragging:
                    # 컬러 변환만 수행 (GPU 처리 스킵)
                    self.frame_a = self.process_frame(frame_a, gpu=False)
                else:
                    # 일반 모드: 4K 최적화 적용
                    self.frame_a = self.optimize_for_4k(frame_a)
                
                # 오버레이 슬라이더 드래그 중에는 캐시에 저장하지 않음
                # (이전 영상의 프레임이 섞이는 것을 방지)
                
                # 와이프가 아니면(B가 없거나 와이프 꺼짐) B 프레임을 None으로 — 와이프의 B는 _overlay_slider_ui_update의 _drag_wipe_b가 맡음
                if not (self.cap_b and self.videoWidget.wipeEnabled):
                    self.frame_b = None
                
                # 오버레이 슬라이더 전용 UI 업데이트
                self._overlay_slider_ui_update(target_frame_idx, total_frames)
                
        except Exception as e:
            # 오류 발생 시 무시하고 계속 진행
            pass

    def _overlay_slider_ui_update(self, frame_idx, total_frames):
        """오버레이 슬라이더 전용 UI 업데이트 (드래그 미리보기) — 와이프의 B는 _drag_wipe_b"""
        # B 키 오버레이 적용
        frame_a_to_show = self.frame_a
        if hasattr(self, "prepare_frame_for_display"):
            frame_a_to_show = self.prepare_frame_for_display(self.frame_a)
        elif frame_a_to_show is not None and self.show_overlay:
            frame_a_to_show = self.frame_a.copy()
            self.overlay_text(frame_a_to_show)
        
        # 와이프의 B: 작은 B는 A와 같은 장을 읽고, 큰 B는 끄기 전 그림 그대로 (예전에는 끄는 동안 B 자리가 검게 깜빡였음 — 사용자 보고 2026-11-20)
        frame_b_to_show = self._drag_wipe_b(frame_idx)
        
        # 비디오 프레임 업데이트
        self.videoWidget.updateFrame(frame_a_to_show, frame_b_to_show)
        if hasattr(self, "refresh_frame_annotations_display"):
            self.refresh_frame_annotations_display()
        
        # 현재 프레임 번호만 업데이트 (간소화)
        self.labelFrameCount.setText(f'Current: {frame_idx + 1}')
        
        # 오버레이 현재 프레임 라벨 업데이트
        if hasattr(self, 'overlayCurrentFrameLabel'):
            self.overlayCurrentFrameLabel.setText(f'{frame_idx + 1}')
        
        # 시작 프레임 라벨도 업데이트 (드래그 중일 때)
        if hasattr(self, 'overlayStartFrameLabel'):
            self.overlayStartFrameLabel.setText(f'{frame_idx + 1}')
        
        # 스크롤바 업데이트 (신호 차단으로 무한 루프 방지)
        if total_frames > 1:
            scroll_val = round((frame_idx / (total_frames - 1)) * self.positionScroll.maximum())
            scroll_val = max(0, min(scroll_val, self.positionScroll.maximum()))
            self.positionScroll.blockSignals(True)
            self.positionScroll.setValue(scroll_val)
            self.positionScroll.blockSignals(False)

    def on_overlay_slider_released(self):
        """오버레이 슬라이더 드래그 완료 후"""
        if not self.cap_a:
            return

        # 드래그 상태 초기화
        self.is_dragging = False

        # 현재 프레임 라벨 숨김
        if hasattr(self, 'overlayCurrentFrameLabel'):
            self.overlayCurrentFrameLabel.setVisible(False)

        total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
        if total_frames <= 1:
            return

        # 오버레이 슬라이더의 현재 값 사용
        value = self.overlaySlider.value()
        target_frame_idx = max(0, min(value, total_frames - 1))

        # 오버레이 슬라이더 드래그 완료 후: B 프레임을 안전하게 복원
        self._overlay_slider_final_seek(target_frame_idx, total_frames)
        
        # 오디오 동기화
        self.sync_audio_on_release()

    def _overlay_slider_final_seek(self, target_frame_idx, total_frames):
        """오버레이 슬라이더 드래그 완료 후 최종 처리 - B 프레임 안전 복원"""
        try:
            # 1. A 프레임 정확한 위치로 이동
            self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
            ret_a, frame_a = self.cap_a.read()
            
            if ret_a and frame_a is not None:
                self.frame_a = self.optimize_for_4k(frame_a)
                
                # 2. B 프레임 안전하게 복원 (wipe가 활성화된 경우에만)
                if self.cap_b and self.videoWidget.wipeEnabled:
                    self.cap_b.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
                    ret_b, frame_b = self.cap_b.read()
                    if ret_b and frame_b is not None:
                        self.frame_b = self.optimize_for_4k(frame_b)
                    else:
                        self.frame_b = None
                else:
                    self.frame_b = None
                
                # 3. UI 업데이트
                self._update_ui_after_seek(target_frame_idx, total_frames)
                
        except Exception as e:
            print(f"오버레이 슬라이더 최종 처리 실패: {e}")
            # 실패 시 일반적인 seek로 폴백
            self._precise_seek(target_frame_idx, total_frames)

    def on_slider_moved(self, value):
        """메인 슬라이더 드래그 중 실시간 업데이트"""
        if not self.cap_a:
            return

        # OCR 검토 창이 열려있을 때는 업데이트 빈도를 더 낮춤
        has_ocr_dialog = hasattr(self, 'ocr_review_dialog') and self.ocr_review_dialog is not None and self.ocr_review_dialog.isVisible()
        if has_ocr_dialog:
            # OCR 검토 창이 열려있을 때는 업데이트 간격을 3배로 늘림
            drag_update_interval = self.drag_update_interval * 3
        else:
            drag_update_interval = self._drag_limits()[0]  # 빠른 탐색이 켜진 네이티브 캡처는 0ms, 그 밖은 drag_update_interval (player_fast_seek)

        # 드래그 중 업데이트 빈도 제어
        current_time = QDateTime.currentMSecsSinceEpoch()
        if current_time - self.last_drag_update < drag_update_interval:
            return
        
        self.last_drag_update = current_time
        self.is_dragging = True

        total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
        if total_frames <= 1:
            return

        # 스크롤바 값이 최대값에 가까우면 마지막 프레임으로 설정
        if value >= self.positionScroll.maximum() - 1:
            target_frame_idx = total_frames - 1
        else:
            target_frame_idx = round((value / self.positionScroll.maximum()) * (total_frames - 1))
            target_frame_idx = max(0, min(target_frame_idx, total_frames - 1))

        # OCR 검토 창이 열려있을 때는 최소한의 업데이트만 수행
        if has_ocr_dialog:
            self._minimal_preview_seek(target_frame_idx, total_frames)
        else:
            # 드래그 중일 때는 빠른 프리뷰를 위해 간소화된 처리
            self._quick_preview_seek(target_frame_idx, total_frames)

    def on_slider_value_changed(self, value):
        """슬라이더 값 변경 시 (드래그 완료 후)"""
        if not self.cap_a:
            return

        # 드래그 상태 초기화
        self.is_dragging = False

        total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
        if total_frames <= 1:
            return

        # 스크롤바 값이 최대값에 가까우면 마지막 프레임으로 설정
        if value >= self.positionScroll.maximum() - 1:
            target_frame_idx = total_frames - 1
        else:
            target_frame_idx = round((value / self.positionScroll.maximum()) * (total_frames - 1))
            target_frame_idx = max(0, min(target_frame_idx, total_frames - 1))

        # 드래그가 끝났을 때는 정확한 프레임으로 이동
        self._precise_seek(target_frame_idx, total_frames)

    def _minimal_preview_seek(self, target_frame_idx, total_frames):
        """OCR 검토 창이 열려있을 때 최소한의 프리뷰만 수행"""
        try:
            # OCR 검토 창이 열려있을 때는 프레임 스킵 임계값을 더 크게 설정
            current_pos = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
            if current_pos < 0:
                current_pos = 0
            
            # OCR 검토 창이 열려있을 때는 더 큰 스킵 임계값 사용 (5배)
            skip_threshold = self.frame_skip_threshold * 5
            if abs(target_frame_idx - current_pos) < skip_threshold:
                return
            
            # 최소한의 프레임 이동만 수행
            self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
            ret_a, frame_a = self.cap_a.read()
            
            if ret_a and frame_a is not None:
                # 컬러 변환만 수행 (모든 추가 처리 스킵)
                self.frame_a = self.process_frame(frame_a, gpu=False)
                
                # UI 업데이트는 최소한만 (오버레이 스킵)
                self.videoWidget.updateFrame(self.frame_a, None)
                
                # 프레임 카운터만 업데이트 (시간 라벨 스킵)
                self.labelFrameCount.setText(f'Current: {target_frame_idx + 1}')
                return
            
        except Exception as e:
            print(f"최소 프리뷰 오류: {e}")
    
    def _quick_preview_seek(self, target_frame_idx, total_frames):
        """드래그 중 초고속 프리뷰 - 4K 최적화"""
        try:
            # 1. 캐시에서 먼저 확인 (가장 빠른 경로)
            cached_frame = self.get_cached_frame(target_frame_idx)
            if cached_frame is not None:
                self.frame_a = cached_frame
                if native_surface_of(cached_frame) is not None:
                    # 네이티브: 캡처 위치를 그려진 프레임 다음으로(set은 목표만 적음 — 디코드 없음) — B 키 글자·주석(캡처 위치를 봄)·놓을 때의
                    # 판단·이어지는 재생이 그림과 같은 번호(과제 9 검토 I-1). cv2·파이프·시퀀스는 그대로(cv2의 set은 실제로 탐색 — 2.2.1 동작)
                    self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx + 1)
                # 캐시 히트 시 B 키 오버레이 적용하여 UI 업데이트
                self._ultra_fast_ui_update(target_frame_idx, total_frames)
                return
            
            # 2. 가까운 프레임은 건너뜀 (문턱 _drag_limits()[1] — 빠른 탐색이 켜진 네이티브 캡처는 1, 그 밖은 frame_skip_threshold 5)
            current_pos = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
            if current_pos < 0:
                current_pos = 0

            # 스킵 임계값 (Settings의 4K 성능 모드는 2026-11-12에 뺌)
            skip_threshold = self._drag_limits()[1]
            if abs(target_frame_idx - current_pos) < skip_threshold:
                return
            
            # 3. 초고속 프레임 이동 (최소한의 처리만)
            self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
            ret_a, frame_a = self.cap_a.read()
            
            if ret_a and frame_a is not None:
                # 드래그 중일 때는 최소한의 처리만 수행
                if self.is_dragging:
                    # 컬러 변환만 수행 (GPU 처리 스킵)
                    self.frame_a = self.process_frame(frame_a, gpu=False)
                else:
                    # 일반 모드: 4K 최적화 적용
                    self.frame_a = self.optimize_for_4k(frame_a)
                
                # 캐시에 저장 (즉시 처리)
                self.cache_frame(target_frame_idx, self.frame_a)
                
                # B 동기화 — 드래그 중의 와이프 B는 _ultra_fast_ui_update의 _drag_wipe_b가 맡음(작은 B는 같은 장을 읽고, 큰 B는 끄기 전 그림 그대로)
                if not self.is_dragging and self.cap_b and self.videoWidget.wipeEnabled:
                    self.cap_b.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
                    ret_b, frame_b = self.cap_b.read()
                    if ret_b and frame_b is not None:
                        self.frame_b = self.optimize_for_4k(frame_b)
                    else:
                        self.frame_b = None
                elif not (self.cap_b and self.videoWidget.wipeEnabled):
                    # B 비디오가 없거나 와이프가 꺼져 있으면 B 프레임을 None으로 설정
                    self.frame_b = None
                
                # 초고속 UI 업데이트 (시간 정보만 업데이트)
                self._ultra_fast_ui_update(target_frame_idx, total_frames)
                
        except Exception as e:
            # 이 이벤트는 건너뜀(화면 동작은 예전 그대로 — 슬롯 밖으로 내보내면 소스 실행이 abort) — 단 삼키지 않고 기록에 (창은 띄우지 않음)
            self._note_drag_preview_failure(e)

    def _note_drag_preview_failure(self, exc):
        """(_quick_preview_seek의 except 안에서) 드래그 한 번에 첫 예외는 기록(stderr)에 머리 한 줄 + 트레이스백 전문, 그 뒤의 것은 세기만 —
        드래그 이벤트마다 쏟아지지 않게. 센 것은 _flush_drag_preview_failures가 놓을 때·다음 드래그를 누를 때 한 줄로."""
        if self._drag_preview_failures == 0:
            print(f"{DRAG_PREVIEW_FAILED_LOG}: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            traceback.print_exc()
        self._drag_preview_failures += 1

    def _flush_drag_preview_failures(self):
        """(메인 슬라이더를 놓을 때·누를 때) 이 드래그에서 첫 예외 뒤에 더 난 예외가 있으면 `… 같은 드래그에서 n번 더` 한 줄, 세기를 0으로."""
        more = self._drag_preview_failures - 1
        if more > 0:
            print(f"{DRAG_PREVIEW_FAILED_LOG} … 같은 드래그에서 {more}번 더", file=sys.stderr, flush=True)
        self._drag_preview_failures = 0

    def _ultra_fast_ui_update(self, frame_idx, total_frames):
        """초고속 UI 업데이트 - 드래그 중 전용"""
        # B 키 오버레이 적용
        frame_a_to_show = self.frame_a
        if hasattr(self, "prepare_frame_for_display"):
            frame_a_to_show = self.prepare_frame_for_display(self.frame_a)
        elif frame_a_to_show is not None and self.show_overlay:
            frame_a_to_show = self.frame_a.copy()
            self.overlay_text(frame_a_to_show)
        
        # 와이프의 B: 드래그 중에는 _drag_wipe_b(작은 B는 A와 같은 장을 읽고, 큰 B는 마지막으로 읽은 그림 그대로 — 검게 깜빡이지 않게), 아니면 읽어 둔 B
        frame_b_to_show = None
        if self.is_dragging:
            frame_b_to_show = self._drag_wipe_b(frame_idx)
        elif self.frame_b is not None and (self.videoWidget.wipe_enabled_x or self.videoWidget.wipe_enabled_y):
            frame_b_to_show = self.frame_b
        
        # 비디오 프레임 업데이트
        self.videoWidget.updateFrame(frame_a_to_show, frame_b_to_show)
        if hasattr(self, "refresh_frame_annotations_display"):
            self.refresh_frame_annotations_display()
        
        # 드래그 중일 때는 최소한의 UI 업데이트만
        if self.is_dragging:
            # 현재 프레임 번호만 업데이트 (간소화)
            self.labelFrameCount.setText(f'Current: {frame_idx + 1}')
            
            # 오버레이 현재 프레임 라벨 업데이트
            if hasattr(self, 'overlayCurrentFrameLabel'):
                self.overlayCurrentFrameLabel.setText(f'{frame_idx + 1}')
            
            # 시작 프레임 라벨도 업데이트 (드래그 중일 때)
            if hasattr(self, 'overlayStartFrameLabel'):
                self.overlayStartFrameLabel.setText(f'{frame_idx + 1}')
            
            # 스크롤바 업데이트 (신호 차단으로 무한 루프 방지)
            if total_frames > 1:
                scroll_val = round((frame_idx / (total_frames - 1)) * self.positionScroll.maximum())
                scroll_val = max(0, min(scroll_val, self.positionScroll.maximum()))
                self.positionScroll.blockSignals(True)
                self.positionScroll.setValue(scroll_val)
                self.positionScroll.blockSignals(False)
                
                # 오버레이 슬라이더도 함께 업데이트
                if hasattr(self, 'overlaySlider'):
                    self.overlaySlider.blockSignals(True)
                    self.overlaySlider.setValue(frame_idx)
                    self.overlaySlider.blockSignals(False)
            
            # 드래그 중에는 시간 정보 업데이트 스킵 (성능 향상)
        else:
            # 일반 모드: 전체 UI 업데이트
            self._quick_ui_update(frame_idx, total_frames)

    def _precise_seek(self, target_frame_idx, total_frames):
        """정확한 프레임 이동 (드래그 완료 후)"""
        print(f"정확한 이동: 목표프레임={target_frame_idx}, 전체프레임={total_frames}")

        # 마지막 프레임인 경우 특별 처리
        if target_frame_idx == total_frames - 1:
            self._seek_to_last_frame(total_frames)
        # 마지막 프레임 근처에서는 더 보수적으로 접근
        elif target_frame_idx >= total_frames - 3:
            self._seek_conservative(target_frame_idx, total_frames)
        else:
            # 일반적인 경우 직접 프레임 이동 시도
            if self._seek_direct(target_frame_idx, total_frames):
                pass
            else:
                self._seek_sequential(target_frame_idx, total_frames)

    def _quick_ui_update(self, frame_idx, total_frames):
        """드래그 중 빠른 UI 업데이트"""
        # B 키 오버레이 적용
        frame_a_to_show = self.frame_a
        if hasattr(self, "prepare_frame_for_display"):
            frame_a_to_show = self.prepare_frame_for_display(self.frame_a)
        elif frame_a_to_show is not None and self.show_overlay:
            frame_a_to_show = self.frame_a.copy()
            self.overlay_text(frame_a_to_show)
        
        # 드래그 중이거나 B 프레임이 없으면 B 프레임을 표시하지 않음
        frame_b_to_show = None
        if not self.is_dragging and self.frame_b is not None and (self.videoWidget.wipe_enabled_x or self.videoWidget.wipe_enabled_y):
            frame_b_to_show = self.frame_b
        
        # 비디오 프레임 업데이트
        self.videoWidget.updateFrame(frame_a_to_show, frame_b_to_show)
        if hasattr(self, "refresh_frame_annotations_display"):
            self.refresh_frame_annotations_display()
        
        # 드래그 중일 때는 최소한의 UI 업데이트만
        if self.is_dragging:
            # 현재 프레임 번호만 업데이트 (간소화)
            self.labelFrameCount.setText(f'Current: {frame_idx + 1}')
        else:
            # 현재 프레임 번호 업데이트
            self.labelFrameCount.setText(f'Current: {frame_idx + 1}')
            
            # 시간 정보 업데이트 (간소화)
            original_fps = self.cap_a.get(cv2.CAP_PROP_FPS)
            if original_fps > 0:
                current_time = frame_idx / original_fps
                total_time = (total_frames - 1) / original_fps if total_frames > 1 else 0
                self.timeLabel.setText(f"{self.format_time(current_time)} / {self.format_time(total_time)}")

    def _seek_to_last_frame(self, total_frames):
        """마지막 프레임으로 정확하게 이동하는 전용 메서드"""
        try:
            print(f"마지막 프레임 이동: {total_frames - 1}")
            
            # 방법 1: 실제 마지막 프레임 찾기 (보고된 프레임 수보다 작을 수 있음)
            actual_last_frame = self._find_actual_last_frame(total_frames)
            print(f"실제 마지막 프레임: {actual_last_frame}")
            
            if actual_last_frame >= 0:
                # 실제 마지막 프레임으로 이동
                self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, actual_last_frame)
                ret_a, frame_a = self.cap_a.read()
                
                if ret_a and frame_a is not None:
                    self.frame_a = self.process_frame(frame_a)
                    
                    # B 동기화
                    if self.cap_b and self.videoWidget.wipeEnabled:
                        self.cap_b.set(cv2.CAP_PROP_POS_FRAMES, actual_last_frame)
                        ret_b, frame_b = self.cap_b.read()
                        if ret_b and frame_b is not None:
                            self.frame_b = self.process_frame(frame_b)
                    
                    # UI 업데이트 - OpenCV가 보고하는 총 프레임 수를 사용하여 일치시킴
                    self._update_ui_for_last_frame(total_frames)
                    return True
                else:
                    print("마지막 프레임 읽기 실패")
                    return False
            else:
                print("실제 마지막 프레임을 찾을 수 없음")
                return False
                
        except Exception as e:
            print(f"마지막 프레임 이동 실패: {e}")
            return False

    def _find_actual_last_frame(self, reported_total):
        """실제 마지막 프레임을 찾습니다"""
        try:
            # 빠른 검색: 끝에서부터 역순으로 확인
            test_frames = [reported_total - 1, reported_total - 2, reported_total - 3, 
                          reported_total - 5, reported_total - 10, reported_total - 20]
            
            for test_frame in test_frames:
                if test_frame < 0:
                    continue
                    
                self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, test_frame)
                ret, frame = self.cap_a.read()
                if ret and frame is not None:
                    print(f"실제 마지막 프레임 발견: {test_frame}")
                    return test_frame
            
            # 빠른 검색 실패 시 순차적 검색 (더 느리지만 확실함)
            print("빠른 검색 실패, 순차적 검색 시작")
            self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, 0)
            
            last_valid_frame = -1
            for i in range(min(reported_total, 10000)):  # 최대 10000프레임까지만 검색
                ret, frame = self.cap_a.read()
                if ret and frame is not None:
                    last_valid_frame = i
                else:
                    break
            
            print(f"순차적 검색 결과: {last_valid_frame}")
            return last_valid_frame
            
        except Exception as e:
            print(f"실제 마지막 프레임 검색 실패: {e}")
            return -1

    def _update_ui_for_last_frame(self, actual_total_frames):
        """마지막 프레임에 대한 UI 업데이트"""
        self.videoWidget.updateFrame(self.frame_a, self.frame_b)
        
        # 오른쪽 끝 드래그 시 Current frame을 Total frame과 정확히 일치시킴
        # OpenCV가 보고하는 총 프레임 수를 사용
        reported_total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
        self.labelFrameCount.setText(f'Current: {reported_total_frames}')
        
        # 스크롤바를 최대값으로 설정
        self.positionScroll.blockSignals(True)
        self.positionScroll.setValue(self.positionScroll.maximum())
        self.positionScroll.blockSignals(False)
        
        # 오버레이 슬라이더도 최대값으로 설정
        if hasattr(self, 'overlaySlider'):
            self.overlaySlider.blockSignals(True)
            self.overlaySlider.setValue(reported_total_frames - 1)
            self.overlaySlider.blockSignals(False)
        
        # 오버레이 현재 프레임 라벨 업데이트
        if hasattr(self, 'overlayCurrentFrameLabel'):
            self.overlayCurrentFrameLabel.setText(f'{reported_total_frames}')
        
        # 시작 프레임 라벨도 업데이트
        if hasattr(self, 'overlayStartFrameLabel'):
            self.overlayStartFrameLabel.setText(f'{reported_total_frames}')
        
        # 전체 프레임 정보 업데이트 - OpenCV가 보고하는 총 프레임 수 사용
        feet_display = self.get_feet_display(reported_total_frames)
        total_frames_text = f'Total: {reported_total_frames} {feet_display}'
        if self.videoWidget.wipeEnabled and self.cap_b:
            total_frames_b = int(self.cap_b.get(cv2.CAP_PROP_FRAME_COUNT))
            feet_display_b = self.get_feet_display(total_frames_b)
            total_frames_text = f'Total A: {reported_total_frames} {feet_display}, B: {total_frames_b} {feet_display_b}'
        self.labelTotalFrames.setText(total_frames_text)
        
        # 시간 정보 업데이트
        original_fps = self.cap_a.get(cv2.CAP_PROP_FPS)
        if original_fps > 0:
            current_time = (reported_total_frames - 1) / original_fps if reported_total_frames > 1 else 0
            total_time = (reported_total_frames - 1) / original_fps if reported_total_frames > 1 else 0
            self.timeLabel.setText(f"{self.format_time(current_time)} / {self.format_time(total_time)}")
        
        self.update_frame()

    def _read_near_end(self, cap, target_frame_idx):
        """목표 10장 앞부터 읽어 목표 프레임을 돌려줌 (못 읽으면 None) — 앞으로 멀 때 현재 위치부터 다 읽으면 25분 영상에서 92초 GUI가 멈췄음 (tests/test_drag_release_seek.py)"""
        current_pos = int(cap.get(cv2.CAP_PROP_POS_FRAMES))
        start_frame = max(0, target_frame_idx - 10)
        if start_frame <= current_pos < target_frame_idx:
            start_frame = current_pos  # 이미 가까우면 옮기지 않고 앞으로 읽음 (옮기면 키프레임부터 다시 디코드)
        else:
            cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
        frame = None
        for _ in range(start_frame, target_frame_idx + 1):
            ret, frame = cap.read()
            if not ret or frame is None:
                return None
        return frame

    def _seek_conservative(self, target_frame_idx, total_frames):
        """보수적인 프레임 이동 방법 - 마지막 프레임 근처에서 사용"""
        if target_frame_idx == int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)):
            return False
        frame_a = self._read_near_end(self.cap_a, target_frame_idx)
        if frame_a is None:
            return False
        self.frame_a = self.process_frame(frame_a)

        # B 동기화
        if self.cap_b and self.videoWidget.wipeEnabled:
            frame_b = self._read_near_end(self.cap_b, target_frame_idx)
            if frame_b is not None:
                self.frame_b = self.process_frame(frame_b)

        self._update_ui_after_seek(target_frame_idx, total_frames)
        return True

    def _seek_direct(self, target_frame_idx, total_frames):
        """직접 프레임 이동을 시도합니다. 빠른 반응을 위해 사용됩니다."""
        max_retries = 3
        for attempt in range(max_retries):
            try:
                # 마지막 프레임 근처에서는 보수적으로 접근
                if target_frame_idx >= total_frames - 5:
                    # 마지막 5프레임 근처에서는 이전 프레임부터 시작
                    start_frame = max(0, target_frame_idx - 5)
                    self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
                    
                    # 목표 프레임까지 순차적으로 읽기
                    for i in range(start_frame, target_frame_idx + 1):
                        ret_a, frame_a = self.cap_a.read()
                        if ret_a and frame_a is not None:
                            if i == target_frame_idx:
                                self.frame_a = self.process_frame(frame_a)
                                
                                # B 동기화
                                if self.cap_b and self.videoWidget.wipeEnabled:
                                    self.cap_b.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
                                    for j in range(start_frame, target_frame_idx + 1):
                                        ret_b, frame_b = self.cap_b.read()
                                        if ret_b and frame_b is not None:
                                            if j == target_frame_idx:
                                                self.frame_b = self.process_frame(frame_b)
                                                break
                                        else:
                                            break
                                
                                # UI 업데이트
                                self._update_ui_after_seek(target_frame_idx, total_frames)
                                return True
                        else:
                            break
                    return False
                else:
                    # 일반적인 경우 직접 프레임 이동
                    self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
                    
                    # 프레임 읽기
                    ret_a, frame_a = self.cap_a.read()
                    if ret_a and frame_a is not None:
                        self.frame_a = self.process_frame(frame_a)
                        
                        # B 동기화
                        if self.cap_b and self.videoWidget.wipeEnabled:
                            self.cap_b.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
                            ret_b, frame_b = self.cap_b.read()
                            if ret_b and frame_b is not None:
                                self.frame_b = self.process_frame(frame_b)
                        
                        # UI 업데이트
                        self._update_ui_after_seek(target_frame_idx, total_frames)
                        return True
                    else:
                        # 프레임 읽기 실패 시 다음 프레임 시도
                        if attempt < max_retries - 1:
                            target_frame_idx += 1
                            continue
                        else:
                            print("직접 프레임 읽기 실패")
                            return False
                        
            except Exception as e:
                if attempt == max_retries - 1:
                    print(f"직접 프레임 이동 실패: {e}")
                    return False
                continue
        
        return False

    def _seek_sequential(self, target_frame_idx, total_frames):
        """순차적 프레임 읽기를 사용하여 목표 프레임으로 이동합니다."""
        print("순차적 프레임 읽기 사용")
        self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, 0)
        
        found = False
        for i in range(target_frame_idx + 1):
            ret_a, frame_a = self.cap_a.read()
            if ret_a and frame_a is not None:
                if i == target_frame_idx:
                    print(f"순차적 읽기로 프레임 {i} 찾음")
                    self.frame_a = self.process_frame(frame_a)
                    found = True
                    break
            else:
                print(f"순차적 읽기 실패 at {i}")
                break

        if found:
            # B 동기화
            if self.cap_b and self.videoWidget.wipeEnabled:
                self.cap_b.set(cv2.CAP_PROP_POS_FRAMES, 0)
                for i in range(target_frame_idx + 1):
                    ret_b, frame_b = self.cap_b.read()
                    if ret_b and frame_b is not None:
                        if i == target_frame_idx:
                            self.frame_b = self.process_frame(frame_b)
                            break
                    else:
                        break
            
            self._update_ui_after_seek(target_frame_idx, total_frames)
        else:
            print(f"프레임을 찾지 못했습니다: {target_frame_idx}")

    def _update_ui_after_seek(self, frame_idx, total_frames):
        """프레임 이동 후 UI를 업데이트합니다."""
        # B 키 오버레이 적용
        frame_a_to_show = self.frame_a
        if hasattr(self, "prepare_frame_for_display"):
            frame_a_to_show = self.prepare_frame_for_display(self.frame_a)
        elif frame_a_to_show is not None and self.show_overlay:
            frame_a_to_show = self.frame_a.copy()
            self.overlay_text(frame_a_to_show)
        
        # 드래그 중이거나 B 프레임이 없으면 B 프레임을 표시하지 않음
        frame_b_to_show = None
        if not self.is_dragging and self.frame_b is not None and (self.videoWidget.wipe_enabled_x or self.videoWidget.wipe_enabled_y):
            frame_b_to_show = self.frame_b
        
        # 비디오 프레임 업데이트
        self.videoWidget.updateFrame(frame_a_to_show, frame_b_to_show)
        if hasattr(self, "refresh_frame_annotations_display"):
            self.refresh_frame_annotations_display()
        
        # 실제 프레임 위치 확인
        actual_frame_pos = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES))
        
        # 프레임 정보 업데이트 - 실제 프레임 위치 사용
        current_frame_num = actual_frame_pos + 1
        self.labelFrameCount.setText(f'Current: {current_frame_num}')
        
        # 드래그 중이 아닐 때만 전체 프레임 정보 업데이트
        if not self.positionScroll.isSliderDown():
            feet_display = self.get_feet_display(total_frames)
            total_frames_text = f'Total: {total_frames} {feet_display}'
            if self.videoWidget.wipeEnabled and self.cap_b:
                total_frames_b = int(self.cap_b.get(cv2.CAP_PROP_FRAME_COUNT))
                feet_display_b = self.get_feet_display(total_frames_b)
                total_frames_text = f'Total A: {total_frames} {feet_display}, B: {total_frames_b} {feet_display_b}'
            self.labelTotalFrames.setText(total_frames_text)
        
        # 시간 정보 업데이트
        original_fps = self.cap_a.get(cv2.CAP_PROP_FPS)
        if original_fps > 0:
            current_time = (actual_frame_pos - 1) / original_fps if actual_frame_pos > 0 else 0
            total_time = (total_frames - 1) / original_fps if total_frames > 1 else 0
            self.timeLabel.setText(f"{self.format_time(current_time)} / {self.format_time(total_time)}")
        
        # 오버레이 슬라이더 업데이트
        if hasattr(self, 'overlaySlider'):
            self.overlaySlider.blockSignals(True)
            self.overlaySlider.setValue(frame_idx)
            self.overlaySlider.blockSignals(False)
        
        # 오버레이 현재 프레임 라벨 업데이트
        if hasattr(self, 'overlayCurrentFrameLabel'):
            self.overlayCurrentFrameLabel.setText(f'{frame_idx + 1}')
        
        # 시작 프레임 라벨도 업데이트
        if hasattr(self, 'overlayStartFrameLabel'):
            self.overlayStartFrameLabel.setText(f'{frame_idx + 1}')
        
        # 드래그 중이 아닐 때만 추가 업데이트
        if not self.positionScroll.isSliderDown():
            self.update_frame()

    def sync_audio_on_release(self):
        self._flush_drag_preview_failures()  # 이 드래그의 미리보기 실패 수 (있으면 한 줄)
        if self.cap_a:
            # 드래그 표지 해제(on_overlay_slider_released와 같음): 드래그 미리보기가 슬라이더 값을 blockSignals로 먼저 써 두면 놓을 때
            # valueChanged가 안 와 on_slider_value_changed의 해제가 안 걸려 True로 남음 — 아래 이동이 와이프 B를 다시 그리도록 맨 앞에서
            self.is_dragging = False
            # 드래그가 끝났을 때 정확한 위치로 조정
            total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
            current_scroll_value = self.positionScroll.value()
            
            # 오른쪽 끝에 가까우면 마지막 프레임으로 설정
            if current_scroll_value >= self.positionScroll.maximum() - 1:
                print("드래그 완료: 오른쪽 끝 - 마지막 프레임으로 설정")
                self._seek_to_last_frame(total_frames)
            else:
                target_frame_idx = round((current_scroll_value / self.positionScroll.maximum()) * (total_frames - 1))
                target_frame_idx = max(0, min(target_frame_idx, total_frames - 1))
                
                # 현재 실제 프레임 위치 확인
                actual_frame_idx = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
                if actual_frame_idx < 0:
                    actual_frame_idx = 0
                
                # 오차가 크면 정확한 위치로 조정 — 드래그가 프레임 캐시에 맞으면 그림만 바꾸고 캡처는 옮기지 않아(그래서 드래그가 즉시 반응함) 이 차이가 남.
                # 0번부터 순차로 읽지 않고 직접 이동(_precise_seek): 예전 _seek_sequential은 멈춤이 목표 번호에 비례해 25분 영상의 30000번에서 119초 GUI가 멈췄음
                # (사용자 보고 2026-11-05 — tests/test_drag_release_seek.py)
                # 와이프에 B가 있으면 허용 오차 0: 캐시 적중 뒤 캡처(c)는 그림(t)과 다른 자리라 B만 t에 맞추면 update_frame의 update_position_info가 캡처 c 기준으로
                # 슬라이더·라벨을 c로 되돌려 그림(t)과 어긋나 튀고, A 캡처(c+1)·B 캡처(t+1)가 갈려 이어지는 재생이 |c−t|장 어긋남 — 정밀 이동이 A 캡처·B·슬라이더·라벨을 함께 t로 맞춤
                wipe_b = bool(self.cap_b and self.videoWidget.wipeEnabled)
                tolerance = 0 if wipe_b else 5
                if abs(actual_frame_idx - target_frame_idx) > tolerance:
                    print(f"드래그 완료: 정확한 위치로 조정 {actual_frame_idx} -> {target_frame_idx}")
                    self._precise_seek(target_frame_idx, total_frames)
                    if wipe_b and int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1 != target_frame_idx:
                        # _precise_seek가 아무것도 안 할 수 있음: 끝에서 3장째(목표 ≥ 총 − 3)는 _seek_conservative의 기존 가드(목표 == POS — POS는 '다음에 읽을 번호'라 A가
                        # 목표 − 1에 있을 때 참)가 이동 없이 False를 돌려줌. 허용 오차 0이라 이 가드에 닿으면 그림(캐시 적중)만 목표이고 A 캡처는 한 장 앞, B는 드래그 중의 옛 장으로
                        # 남으므로 직접 이동으로 A 캡처·B·슬라이더·라벨을 함께 맞춤
                        self._seek_direct(target_frame_idx, total_frames)
                elif wipe_b and (self.frame_b is None or max(0, int(self.cap_b.get(cv2.CAP_PROP_POS_FRAMES)) - 1) != target_frame_idx):
                    # 캡처는 목표에 있으나(캐시 미적중 드래그) B가 없거나 다른 자리: 드래그 미리보기(_quick_preview_seek)가 B 동기화를 통째로 건너뛰어 frame_b가 None이거나
                    # 드래그 전 장으로 남으므로, 놓을 때 A가 보여 주는 장(target_frame_idx)에 B를 맞추고 다시 그림 (와이프 B가 검게 남음 — 사용자 보고).
                    # B가 이미 그 자리면(평범한 클릭 — 누를 때 정밀 이동이 맞춤, 오버레이 슬라이더 놓기 — _overlay_slider_final_seek가 맞춤) 다시 읽지도 그리지도 않음
                    self.cap_b.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
                    ret_b, frame_b = self.cap_b.read()
                    self.frame_b = self.process_frame(frame_b) if ret_b and frame_b is not None else None
                    self.update_frame()
            
            # 개선된 오디오 동기화 - 동적 오프셋 계산
            original_fps = self.cap_a.get(cv2.CAP_PROP_FPS)
            if original_fps > 0:
                current_frame_idx = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
                if current_frame_idx < 0:
                    current_frame_idx = 0
                
                # 영상 길이에 따른 동적 오프셋 계산
                video_duration = total_frames / original_fps
                dynamic_offset = self._calculate_audio_offset(video_duration, current_frame_idx, original_fps)
                
                # 오디오 위치 설정 (음수 방지)
                audio_position = max(0, round(current_frame_idx / original_fps * 1000) - dynamic_offset)
                # 더 부드러운 동기화 (지연 시간 증가)
                QTimer.singleShot(5, lambda: self.set_media_position(audio_position))
                print(f"오디오 동기화: 프레임 {current_frame_idx}, 위치 {audio_position}ms, 오프셋 {dynamic_offset}ms")

    def _calculate_audio_offset(self, video_duration, current_frame, fps):
        """영상 길이와 현재 프레임에 따른 동적 오디오 오프셋 계산"""
        # 기본 오프셋 (짧은 영상용) - 더 작게
        base_offset = 20
        
        # 영상 길이에 따른 오프셋 조정
        if video_duration > 300:  # 5분 이상
            # 긴 영상에서는 더 큰 오프셋 사용
            duration_factor = min(video_duration / 300, 1.5)  # 최대 1.5배로 감소
            base_offset = int(20 * duration_factor)
        elif video_duration > 60:  # 1분 이상
            # 중간 길이 영상
            base_offset = 40
        
        # 현재 프레임 위치에 따른 미세 조정
        frame_progress = current_frame / (video_duration * fps)
        if frame_progress > 0.8:  # 영상 후반부
            base_offset += 10
        elif frame_progress < 0.2:  # 영상 초반부
            base_offset -= 3
            
        return max(0, base_offset)

    def _smooth_audio_sync(self, target_position, current_position):
        """점진적으로 오디오 위치를 조정하여 끊김 방지"""
        if abs(target_position - current_position) < 100:  # 차이가 작으면 즉시 조정
            QTimer.singleShot(1, lambda: self.set_media_position(target_position))
        else:
            # 큰 차이는 더 점진적으로 조정
            steps = 5  # 3에서 5로 증가
            step_size = (target_position - current_position) / steps
            for i in range(1, steps + 1):
                intermediate_pos = current_position + (step_size * i)
                QTimer.singleShot(i * 3, lambda pos=intermediate_pos: self.set_media_position(int(pos)))  # 2에서 3으로 증가

    def update_position_info(self):
        if self.cap_a and self.cap_a.isOpened():
            # 스크롤바 드래그 중일 때는 스크롤바 업데이트를 건너뜀
            if self.positionScroll.isSliderDown():
                return
                
            total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
            # 다음 읽을 프레임 인덱스(0-based)를 현재 프레임 번호(1-based)로 변환
            current_frame_num = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES))
            
            # 오른쪽 끝에 정확히 있을 때만 Total frame과 일치하도록 표시
            current_scroll_value = self.positionScroll.value()
            if current_scroll_value == self.positionScroll.maximum():
                print(f"update_position_info: 정확한 오른쪽 끝 감지, Current={total_frames}로 강제 설정")
                self.labelFrameCount.setText(f'Current: {total_frames}')
            else:
                self.labelFrameCount.setText(f'Current: {current_frame_num}')

            if total_frames > 1:
                scroll_val = round(((current_frame_num - 1) / (total_frames - 1)) * self.positionScroll.maximum())
                if scroll_val != self.positionScroll.value():
                    self.positionScroll.blockSignals(True)
                    self.positionScroll.setValue(scroll_val)
                    self.positionScroll.blockSignals(False)
                
                # 오버레이 슬라이더도 함께 업데이트
                if hasattr(self, 'overlaySlider'):
                    overlay_val = current_frame_num - 1
                    if overlay_val != self.overlaySlider.value():
                        self.overlaySlider.blockSignals(True)
                        self.overlaySlider.setValue(overlay_val)
                        self.overlaySlider.blockSignals(False)
                
                # 오버레이 현재 프레임 라벨 업데이트
                if hasattr(self, 'overlayCurrentFrameLabel'):
                    self.overlayCurrentFrameLabel.setText(f'{current_frame_num}')
                
                # 시작 프레임 라벨도 업데이트
                if hasattr(self, 'overlayStartFrameLabel'):
                    self.overlayStartFrameLabel.setText(f'{current_frame_num}')
            
            # --- 피트 표시 포함 Total 프레임 표시 ---
            feet_display = self.get_feet_display(total_frames)
            total_frames_text = f'Total: {total_frames} {feet_display}'
            if self.videoWidget.wipeEnabled and self.cap_b:
                total_frames_b = int(self.cap_b.get(cv2.CAP_PROP_FRAME_COUNT))
                feet_display_b = self.get_feet_display(total_frames_b)
                total_frames_text = f'Total A: {total_frames} {feet_display}, B: {total_frames_b} {feet_display_b}'
            self.labelTotalFrames.setText(total_frames_text)
            # --- 피트 표시 끝 ---

            # 비디오의 원래 FPS를 사용하여 시간 계산
            original_fps = self.cap_a.get(cv2.CAP_PROP_FPS)
            if original_fps > 0:
                # 오른쪽 끝에 정확히 있을 때만 Total frame 기준으로 시간 계산
                if current_scroll_value == self.positionScroll.maximum():
                    current_time = (total_frames - 1) / original_fps if total_frames > 1 else 0
                else:
                    current_time = (current_frame_num - 1) / original_fps if current_frame_num > 0 else 0
                total_time = (total_frames - 1) / original_fps if total_frames > 1 else 0
                self.timeLabel.setText(f"{self.format_time(current_time)} / {self.format_time(total_time)}")

    def format_time(self, seconds):
        if seconds < 0: seconds = 0
        m, s = divmod(seconds, 60)
        h, m = divmod(m, 60)
        return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"

    def get_feet_display(self, total_frames):
        """프레임 수를 피트로 변환하여 표시 형식으로 반환"""
        try:
            sheet_length = FrameCalculator.calculate_sheet_length(total_frames)
            feet_display = FrameCalculator.format_feet_display(sheet_length)
            return f"({feet_display})"
        except:
            return "(0F 00f)"

    def next_frame_playback(self):
        if not self.cap_a or not self.timer.isActive(): 
            return
        clock = self._playback_clock
            
        # 재생 중 주기적 오디오 동기화 (긴 영상에서 누적 오차 방지)
        current_frame = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
        if current_frame < 0:
            current_frame = 0
            
        # 주기적 오디오 동기화 (더 부드럽게)
        if hasattr(self, '_sync_counter'):
            self._sync_counter += 1
        else:
            self._sync_counter = 0
            
        # 매 180프레임마다 동기화 (훨씬 적게)
        if self._sync_counter >= 180:
            self._sync_counter = 0
            # 재생 중일 때만 동기화 (재생기를 만든 적이 없으면 소리도 재생 중이 아님)
            media_player = self._media_player
            if media_player is not None and media_player.state() == QMediaPlayer.PlayingState:
                original_fps = self.cap_a.get(cv2.CAP_PROP_FPS)
                if original_fps > 0:
                    total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
                    video_duration = total_frames / original_fps
                    dynamic_offset = self._calculate_audio_offset(video_duration, current_frame, original_fps)
                    audio_position = max(0, round(current_frame / original_fps * 1000) - dynamic_offset)
                    
                    # 현재 오디오 위치와 차이가 클 때만 동기화 (임계값 더 증가)
                    current_audio_pos = media_player.position()
                    if abs(audio_position - current_audio_pos) > 400:  # 250ms에서 400ms로 증가
                        # 더 부드러운 동기화를 위해 점진적 조정
                        self._smooth_audio_sync(audio_position, current_audio_pos)
                        print(f"부드러운 동기화: 프레임 {current_frame}, 오디오 위치 {audio_position}ms (차이: {audio_position - current_audio_pos}ms)")
            
        ret_a, frame_a = self.cap_a.read()
        if ret_a:
            self.increment_fps_counter()  # 진행한 프레임 — 실제 fps(update_playback_fps). 그리기를 건너뛰어도(OCR 검토 창) 셈, 탐색 그리기는 안 셈
            self.frame_a = self.process_frame(frame_a)
            if self.cap_b and self.videoWidget.wipeEnabled:
                ret_b, frame_b = self.cap_b.read()
                self.frame_b = self.process_frame(frame_b) if ret_b else None
            self.update_frame()
            self._measure_tick()
        else:
            self._print_measurement()  # 프레임 수를 크게 알리는 캡처(cv2)는 끝을 여기서 앎 — 마지막 틱이 이미 찍었으면 아무것도 안 함
            print("Video end detected in next_frame_playback")
            self.handle_video_end()
        # 다음 틱 시각 — 이 틱이 재생을 멈췄거나 다시 시작했으면(끝·선택 재생의 다음 파일) 그쪽 시각표가 정함
        if clock is not None and clock is self._playback_clock and self.timer.isActive():
            self.timer.start(clock.next_delay_ms(time.perf_counter()))

    def _measure_tick(self):
        """[측정] 재생 틱이 프레임 하나를 진행해 그린 뒤: 장 수·시각을 적고, 마지막 프레임(다음 읽을 번호 ≥ 프레임 수)에 닿았으면 줄을 찍음."""
        run = self._measure_run
        if run is None:
            return
        position = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES))
        run.note_tick(time.perf_counter(), position)
        if position >= int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT)):
            self._print_measurement()

    def _print_measurement(self):
        """[측정] 이 Play의 줄을 찍고 기록을 닫음 — Play마다 한 번(모든 캡처). 진행한 장이 없거나 이미 찍었으면 아무것도 안 함.
        네이티브 = A가 네이티브 프레임, 와이프 = B를 읽어 실어 그림(B가 열림·와이프 체크·X 또는 Y 축 — 찍는 때의 상태), 표시 = videoWidget.display_path()."""
        run, self._measure_run = self._measure_run, None
        if run is None or run.frames == 0:
            return
        widget = self.videoWidget
        wipe = bool(self.cap_b) and widget.wipeEnabled and (widget.wipe_enabled_x or widget.wipe_enabled_y)
        print(measurement_line(run.frames, run.last - run.t0, native_surface_of(self.frame_a) is not None, wipe,
                               widget.display_path(), os.path.basename(self.filename_a), max_gap=run.max_gap, stalls=run.stalls), flush=True)
        self._last_measure_end = (run.last, os.path.basename(self.filename_a))

    def next_frame(self):
        if not self.cap_a: 
            return
            
        total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
        if total_frames <= 1:
            return
            
        # 실제 현재 프레임 위치 가져오기 (CAP_PROP_POS_FRAMES는 다음 읽을 프레임)
        current_frame_idx = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
        if current_frame_idx < 0:
            current_frame_idx = 0
        
        print(f"next_frame: 실제 현재 프레임 = {current_frame_idx}")
        
        # 다음 프레임으로 이동 - 범위 제한 강화
        next_frame_idx = min(current_frame_idx + 1, total_frames - 1)
        next_frame_idx = max(0, next_frame_idx)  # 음수 방지
        
        # 추가 안전장치: 음수나 범위를 벗어나는 경우 처리
        if next_frame_idx < 0 or next_frame_idx >= total_frames:
            print(f"Next frame: 잘못된 프레임 인덱스 {next_frame_idx}, 현재 위치 유지")
            return
        
        # 현재 위치와 동일하면 이동하지 않음
        if next_frame_idx == current_frame_idx:
            print(f"Next frame: 이미 마지막 프레임입니다 ({current_frame_idx})")
            return
        
        print(f"Next frame: {current_frame_idx} -> {next_frame_idx}")
        
        # 효율적인 프레임 이동 - 직접 프레임 설정 시도
        if self._seek_direct_fast(next_frame_idx, total_frames):
            print(f"Next frame {next_frame_idx} 직접 이동 성공")
        else:
            # 실패 시 순차적 읽기로 폴백
            print(f"Next frame {next_frame_idx} 직접 이동 실패, 순차적 읽기로 폴백")
            self._seek_sequential_fast(next_frame_idx, total_frames)

    def prev_frame(self):
        if not self.cap_a: 
            return
            
        total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
        if total_frames <= 1:
            return
            
        # 실제 현재 프레임 위치 가져오기 (CAP_PROP_POS_FRAMES는 다음 읽을 프레임)
        current_frame_idx = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
        if current_frame_idx < 0:
            current_frame_idx = 0
        
        print(f"prev_frame: 실제 현재 프레임 = {current_frame_idx}")
        
        # 이전 프레임으로 이동 - 범위 제한 강화
        prev_frame_idx = max(current_frame_idx - 1, 0)  # 음수 방지
        prev_frame_idx = min(prev_frame_idx, total_frames - 1)  # 최대값 제한
        
        # 추가 안전장치: 음수나 범위를 벗어나는 경우 처리
        if prev_frame_idx < 0 or prev_frame_idx >= total_frames:
            print(f"Prev frame: 잘못된 프레임 인덱스 {prev_frame_idx}, 현재 위치 유지")
            return
        
        # 현재 위치와 동일하면 이동하지 않음
        if prev_frame_idx == current_frame_idx:
            print(f"Prev frame: 이미 첫 번째 프레임입니다 ({current_frame_idx})")
            return
        
        print(f"Prev frame: {current_frame_idx} -> {prev_frame_idx}")
        
        # 최적화된 이전 프레임 이동
        if self._seek_prev_frame_optimized(prev_frame_idx, total_frames):
            print(f"Prev frame {prev_frame_idx} 최적화 이동 성공")
        else:
            # 실패 시 기존 방법으로 폴백
            print(f"Prev frame {prev_frame_idx} 최적화 실패, 기존 방법으로 폴백")
            if self._seek_direct_fast(prev_frame_idx, total_frames):
                print(f"Prev frame {prev_frame_idx} 직접 이동 성공")
            else:
                self._seek_sequential_fast(prev_frame_idx, total_frames)

    def _seek_prev_frame_optimized(self, target_frame_idx, total_frames):
        """이전 프레임 이동 최적화 - 직접 프레임 설정 우선"""
        try:
            # 이전 프레임은 항상 직접 프레임 설정이 가장 빠름
            self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
            ret_a, frame_a = self.cap_a.read()
            if ret_a and frame_a is not None:
                self.frame_a = self.process_frame(frame_a)
                self._update_ui_fast(target_frame_idx, total_frames)
                return True
            return False
            
        except Exception as e:
            print(f"이전 프레임 최적화 이동 실패: {e}")
            return False

    def _seek_direct_fast(self, target_frame_idx, total_frames):
        """빠른 직접 프레임 이동 - 단축키용"""
        try:
            # 현재 위치 정확히 계산 (CAP_PROP_POS_FRAMES는 다음 읽을 프레임)
            current_pos = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
            if current_pos < 0:
                current_pos = 0
            
            print(f"_seek_direct_fast: 현재위치={current_pos}, 목표위치={target_frame_idx}")
                
            if abs(target_frame_idx - current_pos) <= 5:
                # 가까운 경우 현재 위치에서 순차적 읽기
                if target_frame_idx > current_pos:
                    # 앞으로 이동 - 현재 위치에서 시작하여 목표까지 읽기
                    frames_to_read = target_frame_idx - current_pos
                    for _ in range(frames_to_read + 1):
                        ret_a, frame_a = self.cap_a.read()
                        if ret_a and frame_a is not None:
                            current_pos += 1
                            if current_pos == target_frame_idx:
                                self.frame_a = self.process_frame(frame_a)
                                self._update_ui_fast(target_frame_idx, total_frames)
                                return True
                        else:
                            break
                else:
                    # 뒤로 이동하는 경우 - 최적화된 방법
                    frames_to_go_back = current_pos - target_frame_idx
                    if frames_to_go_back <= 10:
                        # 가까운 경우 현재 위치에서 뒤로 읽기 (캐시 활용)
                        # 현재 위치에서 목표 위치까지 다시 읽기
                        self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
                        ret_a, frame_a = self.cap_a.read()
                        if ret_a and frame_a is not None:
                            self.frame_a = self.process_frame(frame_a)
                            self._update_ui_fast(target_frame_idx, total_frames)
                            return True
                    else:
                        # 먼 경우 직접 프레임 설정
                        self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
                        ret_a, frame_a = self.cap_a.read()
                        if ret_a and frame_a is not None:
                            self.frame_a = self.process_frame(frame_a)
                            self._update_ui_fast(target_frame_idx, total_frames)
                            return True
            else:
                # 먼 경우 직접 프레임 설정
                self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
                ret_a, frame_a = self.cap_a.read()
                if ret_a and frame_a is not None:
                    self.frame_a = self.process_frame(frame_a)
                    self._update_ui_fast(target_frame_idx, total_frames)
                    return True
                    
            return False
            
        except Exception as e:
            print(f"빠른 직접 프레임 이동 실패: {e}")
            return False

    def _seek_sequential_fast(self, target_frame_idx, total_frames):
        """빠른 순차적 프레임 읽기 - 단축키용"""
        try:
            # 현재 위치에서 시작하여 목표 프레임까지 읽기
            current_pos = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
            if current_pos < 0:
                current_pos = 0
            
            print(f"_seek_sequential_fast: 현재위치={current_pos}, 목표위치={target_frame_idx}")
                
            if target_frame_idx >= current_pos:
                # 앞으로 이동하는 경우 — read()는 current_pos 다음 프레임을 주므로 '증가 → 비교' 순서여야 함
                # (_seek_direct_fast와 같음; 예전엔 읽기 전 위치와 비교해 목표의 다음 프레임을 보여 줬음 — 한 칸 어긋남)
                frames_to_read = target_frame_idx - current_pos
                for _ in range(frames_to_read + 1):
                    ret_a, frame_a = self.cap_a.read()
                    if ret_a and frame_a is not None:
                        current_pos += 1
                        if current_pos == target_frame_idx:
                            self.frame_a = self.process_frame(frame_a)
                            self._update_ui_fast(target_frame_idx, total_frames)
                            return True
                    else:
                        break
            else:
                # 뒤로 이동하는 경우 - 최적화된 방법
                frames_to_go_back = current_pos - target_frame_idx
                if frames_to_go_back <= 10:
                    # 가까운 경우 직접 프레임 설정이 더 빠름
                    self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
                    ret_a, frame_a = self.cap_a.read()
                    if ret_a and frame_a is not None:
                        self.frame_a = self.process_frame(frame_a)
                        self._update_ui_fast(target_frame_idx, total_frames)
                        return True
                else:
                    # 먼 경우에도 직접 프레임 설정이 더 효율적
                    self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_frame_idx)
                    ret_a, frame_a = self.cap_a.read()
                    if ret_a and frame_a is not None:
                        self.frame_a = self.process_frame(frame_a)
                        self._update_ui_fast(target_frame_idx, total_frames)
                        return True
                        
            return False
            
        except Exception as e:
            print(f"빠른 순차적 프레임 읽기 실패: {e}")
            return False

    def _read_wipe_b(self, frame_idx, quick=False):
        """와이프의 B를 frame_idx 장으로 읽어 frame_b에 (못 읽으면 None). B 캡처가 바로 그 장을 줄 차례(POS == frame_idx)면 탐색 없이 이어 읽음 —
        cv2의 set은 같은 자리여도 키프레임부터 다시 디코드함(리뷰 실측 2026-11-20: → 키 한 번 93ms 대 18ms). quick: 드래그 미리보기 — 색 변환만."""
        if int(self.cap_b.get(cv2.CAP_PROP_POS_FRAMES)) != frame_idx:
            self.cap_b.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ret_b, raw_b = self.cap_b.read()
        if not ret_b or raw_b is None:
            self.frame_b = None
        else:
            self.frame_b = self.process_frame(raw_b, gpu=False) if quick else self.process_frame(raw_b)

    def _drag_wipe_b(self, frame_idx):
        """와이프 중 슬라이더 드래그 미리보기가 보여 줄 B (없으면 None) — 예전에는 끄는 동안 B 자리가 검게 깜빡였음(사용자 보고·결정 2026-11-20):
        B가 1920×1080 이하(화소 수 DRAG_B_MAX_PIXELS)면 끄는 동안에도 A와 같은 장을 읽어 frame_b로, 더 크면(4K 등 — 읽으면 드래그가 느려짐)
        읽지 않고 끄기 전 그림(frame_b) 그대로 — 놓을 때 sync_audio_on_release·_overlay_slider_final_seek가 A와 같은 장으로 맞춤.
        와이프 축이 꺼져 있으면(B가 안 보임) 읽지 않고 None."""
        widget = self.videoWidget
        if not (self.cap_b and widget.wipeEnabled and (widget.wipe_enabled_x or widget.wipe_enabled_y)):
            return None
        if self._drag_reads_b() and (self.frame_b is None or int(self.cap_b.get(cv2.CAP_PROP_POS_FRAMES)) - 1 != frame_idx):
            self._read_wipe_b(frame_idx, quick=True)
        return self.frame_b

    def _drag_reads_b(self):
        """끄는 동안 B도 A와 같은 장으로 읽는가 (_drag_wipe_b의 조건 — 드래그 문턱 _drag_limits도 씀): B가 있고 와이프 축이 켜져 있고
        B의 화소 수가 0보다 크고 DRAG_B_MAX_PIXELS 이하."""
        widget = self.videoWidget
        if not (self.cap_b and widget.wipeEnabled and (widget.wipe_enabled_x or widget.wipe_enabled_y)):
            return False
        pixels = int(self.cap_b.get(cv2.CAP_PROP_FRAME_WIDTH)) * int(self.cap_b.get(cv2.CAP_PROP_FRAME_HEIGHT))
        return 0 < pixels <= DRAG_B_MAX_PIXELS

    def _update_ui_fast(self, frame_idx, total_frames):
        """빠른 UI 업데이트 - 단축키용 (오버레이 반영)"""
        # 프레임 범위 체크 강화
        frame_idx = max(0, min(frame_idx, total_frames - 1))

        # 와이프 중 ←→: B도 A와 같은 프레임으로 (휠·슬라이더의 seek_to_frame과 같은 규칙 — 사용자 결정 2026-11-20; 예전엔 A만 움직여 B가 제자리).
        # 이 함수는 ←→의 이동(next_frame·prev_frame)만 부름. B가 이미 그 자리면 다시 읽지 않음
        if self.cap_b and self.videoWidget.wipeEnabled and (self.frame_b is None or int(self.cap_b.get(cv2.CAP_PROP_POS_FRAMES)) - 1 != frame_idx):
            self._read_wipe_b(frame_idx)

        # 오버레이 반영
        frame_a_to_show = self.frame_a
        if hasattr(self, "prepare_frame_for_display"):
            frame_a_to_show = self.prepare_frame_for_display(self.frame_a)
        elif frame_a_to_show is not None and self.show_overlay:
            frame_a_to_show = self.frame_a.copy()
            self.overlay_text(frame_a_to_show)
        frame_b_to_show = self.frame_b if (self.videoWidget.wipe_enabled_x or self.videoWidget.wipe_enabled_y) else None
        self.videoWidget.updateFrame(frame_a_to_show, frame_b_to_show)
        if hasattr(self, "refresh_frame_annotations_display"):
            self.refresh_frame_annotations_display()
        
        # 프레임 라벨 직접 업데이트 (중복 방지)
        current_frame_num = frame_idx + 1
        self.labelFrameCount.setText(f'Current: {current_frame_num}')
        
        # 스크롤바 업데이트
        if total_frames > 1:
            scroll_val = round((frame_idx / (total_frames - 1)) * self.positionScroll.maximum())
            scroll_val = max(0, min(scroll_val, self.positionScroll.maximum()))
            self.positionScroll.blockSignals(True)
            self.positionScroll.setValue(scroll_val)
            self.positionScroll.blockSignals(False)

        # 오버레이(V 모드) 슬라이더·라벨도 함께 — 휠 경로(update_frame)는 부르는데 여기만 빠져 있어서
        # 화살표 프레임 이동 때 오버레이 핸들이 멈춰 있었음 (Mac·Windows 공통, 2026-10-28 사용자 보고)
        self.update_overlay_controls()
        
        # 시간 정보 업데이트
        original_fps = self.cap_a.get(cv2.CAP_PROP_FPS)
        if original_fps > 0:
            current_time = frame_idx / original_fps
            total_time = (total_frames - 1) / original_fps if total_frames > 1 else 0
            self.timeLabel.setText(f"{self.format_time(current_time)} / {self.format_time(total_time)}")

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()
        text = event.text()
        
        # 앱이 활성화되어 있지 않으면 포커스 강제 설정
        if not self.isActiveWindow():
            self.force_focus()
        
        # V 키 처리 (한글 ㅍ과 영문 V 모두 지원)
        if key == Qt.Key_V or text == 'ㅍ':
            self.toggle_controls()  # 컨트롤 전체 숨기기/되돌리기 + 오버레이 (player_tools — eventFilter의 V와 같은 일)
            QTimer.singleShot(100, self.force_focus)  # V키 후 포커스 복원
            event.accept()
            return

        # N 키 처리 (한글 ㅜ와 영문 N 모두 지원) — 도구 패널(주석·OCR) 열고 닫기
        if key == Qt.Key_N or text == 'ㅜ':
            self.toggle_tool_panel()
            QTimer.singleShot(100, self.force_focus)
            event.accept()
            return

        # P 키 처리 (한글 ㅔ와 영문 P 모두 지원) — 북마크 관리 창 (Bookmarks 단추와 같음)
        if key == Qt.Key_P or text == 'ㅔ':
            self.show_bookmarks()
            event.accept()
            return

        # 메뉴 항목의 단축키 O·I·L·W (한글 ㅐ·ㅑ·ㅣ·ㅈ — player_menus.KEY_SHORTCUTS)와 사이드바 우클릭 메뉴의 키
        # C·J·M·R·[·] (ITEM_KEY_SHORTCUTS — sidebar_keys)
        if self.handle_pencil_undo_key(event):  # ⌘Z/Ctrl+Z 펜슬 획 되돌리기 — run_key_shortcut은 Ctrl 키를 받지 않음
            event.accept(); return
        if self.handle_screenshot_escape_key(event):  # Esc 스크린샷 틀 닫기 — 주석 모드보다 먼저 (player_screenshot)
            event.accept(); return
        if self.handle_annotation_escape_key(event):  # Esc 주석 모드 끄기 (player_annotations)
            event.accept(); return
        if self.run_key_shortcut(event):
            event.accept()
            return

        # 한글 자판 대응 단축키 매핑 (V 키 제외 — R·ㄱ은 위 run_key_shortcut의 ITEM_KEY_SHORTCUTS)
        # T-ㅅ, B-ㅠ, F-ㄹ
        # ㅅ: '\u3145', ㅠ: '\u315C', ㄹ: '\u3139'
        if text in ['ㅅ', 'ㅠ', 'ㄹ']:
            if text == 'ㅅ':  # T
                self.toggle_theme()
                event.accept()
                return
            elif text == 'ㅠ':  # B
                self.show_overlay = not self.show_overlay
                self.update_frame()
                self.activateWindow()  # 윈도우를 활성화
                self.setFocus(Qt.OtherFocusReason)  # 포커스를 메인 윈도우로 강제 이동
                # 모든 위젯의 포커스를 해제
                for widget in self.control_widgets:
                    if hasattr(widget, 'clearFocus'):
                        widget.clearFocus()
                event.accept()
                return
            elif text == 'ㄹ':  # F
                if modifiers == Qt.ShiftModifier:
                    self.toggle_video_only_fullscreen()
                else:
                    self.toggle_fullscreen()
                event.accept()
                return
        
        # 기존 영문 단축키 처리
        # Shift + F 단축키 처리 (더 정확한 감지)
        if key == Qt.Key_F:
            if modifiers == Qt.ShiftModifier:
                print("Shift + F detected!")  # 디버깅 출력 추가
                self.toggle_video_only_fullscreen()
                event.accept()
                return
            else:
                # 단독 F 키 처리
                self.toggle_fullscreen()
                event.accept()
                return
        elif key == Qt.Key_T:
            self.toggle_theme()
            event.accept()
            return
        elif key == Qt.Key_B: 
            self.show_overlay = not self.show_overlay; 
            self.update_frame()
        elif key in [Qt.Key_Comma, Qt.Key_Left]: 
            self.prev_frame()
        elif key in [Qt.Key_Period, Qt.Key_Right]: 
            self.next_frame()
        elif key == Qt.Key_Space:
            self.toggle_play_pause()
        elif key == Qt.Key_Home:  # 재생 줄의 '처음' 단추와 같음 (player_transport)
            self.go_to_first()
        elif key == Qt.Key_End:  # 재생 줄의 '끝' 단추와 같음
            self.go_to_last()
        elif key in [Qt.Key_Plus, Qt.Key_Equal, Qt.Key_2]:
            print("Zoom in triggered");
            # 마우스 커서 위치를 비디오 위젯 좌표로 변환하여 전달
            cursor_pos = self.videoWidget.mapFromGlobal(self.cursor().pos())
            self.videoWidget.zoom_in(cursor_pos)
        elif key in [Qt.Key_Minus, Qt.Key_1]: 
            print("Zoom out triggered"); 
            # 마우스 커서 위치를 비디오 위젯 좌표로 변환하여 전달
            cursor_pos = self.videoWidget.mapFromGlobal(self.cursor().pos())
            self.videoWidget.zoom_out(cursor_pos)
        elif key == Qt.Key_3: 
            self.videoWidget.reset_view()
        elif key == Qt.Key_4: 
            self.videoWidget.show_original_size()
        # Ctrl+H는 eventFilter에서 처리하므로 여기서는 제거
        else: 
            super().keyPressEvent(event)

    def toggle_video_only_fullscreen(self):
        """동영상만 전체화면에 표시하는 모드 전환"""
        print(f"toggle_video_only_fullscreen called, current state: {getattr(self, 'video_only_fullscreen', False)}")
        
        if not hasattr(self, 'video_only_fullscreen'):
            self.video_only_fullscreen = False
            self.previous_ui_state = {}
        
        if self.video_only_fullscreen:
            print("Exiting video-only fullscreen mode")
            # 동영상 전용 전체화면 모드 해제
            self.exit_video_only_fullscreen()
        else:
            print("Entering video-only fullscreen mode")
            # 동영상 전용 전체화면 모드 진입
            self.enter_video_only_fullscreen()

    def enter_video_only_fullscreen(self):
        """동영상 전용 전체화면 모드 진입"""
        if not self.cap_a:
            return  # 비디오가 로드되지 않은 경우 무시
        
        try:
            # 현재 UI 상태 저장
            self.previous_ui_state = {
                'window_geometry': self.geometry(),
                'window_state': self.windowState(),
                'controls_visible': self.controls_visible
            }
            
            # 모든 UI 요소 숨기기
            self.hide_all_ui_elements()
            
            # 전체화면으로 설정
            self.showFullScreen()
            self.video_only_fullscreen = True
            
            # 비디오 위젯 크기 조정
            self.videoWidget.fit_to_window()
            
            # 오디오 동기화 유지
            if self.timer.isActive():
                original_fps = self.cap_a.get(cv2.CAP_PROP_FPS)
                if original_fps > 0:
                    current_frame = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
                    if current_frame < 0:
                        current_frame = 0
                    # 오디오를 약간 앞당기기 위해 50ms 오프셋 추가
                    self.set_media_position(round(current_frame / original_fps * 1000) - 50)
            
            # V 키 모드 진입 시 오버레이 컨트롤러 표시
            if hasattr(self, 'overlayFrame') and not self.controls_visible:
                self.show_overlay_controls()
            
            # 포커스를 강제로 설정하여 키보드 이벤트가 정상 작동하도록 함
            QTimer.singleShot(100, self.force_focus)
            
            print("동영상 전용 전체화면 모드 진입")
        except Exception as e:
            print(f"동영상 전용 전체화면 모드 진입 실패: {e}")

    def exit_video_only_fullscreen(self):
        """동영상 전용 전체화면 모드 해제"""
        try:
            # 전체화면 해제
            self.showNormal()
            self.video_only_fullscreen = False
            
            # 앱 처음 실행 시의 창 크기로 복원
            if hasattr(self, 'initial_geometry'):
                self.setGeometry(self.initial_geometry)
            
            # 항상 일반 창 상태로 복원 (F 키 상태 무시)
            self.setWindowState(Qt.WindowNoState)
            self.isFullScreen = False
            self.fullscreenButton.setText('Full screen')
            
            # UI 요소 복원
            self.restore_ui_elements()
            
            # 비디오 위젯 크기 재조정
            self.videoWidget.fit_to_window()
            
            # 오디오 동기화 유지
            if self.timer.isActive():
                original_fps = self.cap_a.get(cv2.CAP_PROP_FPS)
                if original_fps > 0:
                    current_frame = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
                    if current_frame < 0:
                        current_frame = 0
                    # 오디오를 약간 앞당기기 위해 50ms 오프셋 추가
                    self.set_media_position(round(current_frame / original_fps * 1000) - 50)
            
            # V 키 모드 해제 시 오버레이 컨트롤러 숨김
            if hasattr(self, 'overlayFrame'):
                self.hide_overlay_controls()
            
            print("동영상 전용 전체화면 모드 해제")
        except Exception as e:
            print(f"동영상 전용 전체화면 모드 해제 실패: {e}")
            # 실패 시 기본 상태로 복원
            try:
                self.showNormal()
                self.video_only_fullscreen = False
                self.restore_ui_elements()
            except:
                pass

    def hide_all_ui_elements(self):
        """모든 UI 요소를 숨깁니다"""
        # 메뉴바 숨기기
        if self.menuBar():
            self.menuBar().hide()
        
        # 상태바 숨기기
        if self.statusBar():
            self.statusBar().hide()
        
        # 툴바 숨기기
        for toolbar in self.findChildren(QWidget):
            if isinstance(toolbar, type(self.menuBar())):  # 툴바 타입 확인
                toolbar.hide()
        
        # 컨트롤 위젯들 숨기기
        valid_widgets = self.get_valid_control_widgets()
        for widget in valid_widgets:
            try:
                widget.hide()
            except (RuntimeError, AttributeError):
                continue

    def get_valid_control_widgets(self):
        """유효한 컨트롤 위젯들만 반환합니다"""
        valid_widgets = []
        if hasattr(self, 'control_widgets'):
            for widget in self.control_widgets:
                try:
                    if widget and hasattr(widget, 'setVisible'):
                        valid_widgets.append(widget)
                except (RuntimeError, AttributeError):
                    continue
        return valid_widgets

    def restore_ui_elements(self):
        """UI 요소를 복원합니다"""
        # 메뉴바 복원
        if self.menuBar():
            self.menuBar().show()
        
        # 상태바 복원
        if self.statusBar():
            self.statusBar().show()
        
        # 툴바 복원
        for toolbar in self.findChildren(QWidget):
            if isinstance(toolbar, type(self.menuBar())):  # 툴바 타입 확인
                toolbar.show()
        
        # 컨트롤 위젯들 상태 복원 - 안전하게 처리
        valid_widgets = self.get_valid_control_widgets()
        for widget in valid_widgets:
            try:
                widget.setVisible(self.controls_visible)
            except (RuntimeError, AttributeError):
                continue

    def wheelEvent(self, event):
        """전역 휠 이벤트 처리 - 사이드바를 제외한 모든 영역에서 프레임 이동"""
        # 사이드바 영역(Mov·Seq·All 목록)에서는 휠 이벤트를 무시
        if self.sidebar.underMouse() or self.seq_sidebar.underMouse() or self.all_sidebar.underMouse():
            event.ignore()
            return
            
        # 비디오가 로드되지 않은 경우 무시
        if not self.cap_a:
            event.ignore()
            return
            
        delta = event.angleDelta().y()
        frame_step = 1  # 3에서 1로 변경
        
        # CAP_PROP_POS_FRAMES는 다음 읽을 프레임의 0-based 인덱스
        current_frame_idx = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
        if current_frame_idx < 0:
            current_frame_idx = 0
        
        if delta < 0:  # 휠 다운 (이전)
            target_frame_idx = max(0, current_frame_idx - frame_step)
        else:  # 휠 업 (다음)
            total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
            target_frame_idx = min(total_frames - 1, current_frame_idx + frame_step)
        
        # 프레임 이동
        self.seek_to_frame(target_frame_idx + 1)  # seek_to_frame은 1-based
        event.accept()

    def handle_video_end(self):
        print(f"handle_video_end called - is_playlist_playing: {self.is_playlist_playing}")
        self.timer.stop()
        
        if self.is_playlist_playing: 
            print("Current video ended, moving to next in playlist")
            self.play_next_in_playlist()
        elif self.loopEnabled:
            print("Loop enabled, restarting current video")
            self.seek_to_frame(1)
            self.play_video()
        else:
            print("Video ended, stopping playback")
            self.stop_video()
            self.playPauseButton.setText('Play')
            self.playPauseButton.setStyleSheet("")

    def toggle_fullscreen(self):
        if self.isFullScreen:
            self.showNormal(); self.isFullScreen = False
            self.fullscreenButton.setText('Full screen')
        else:
            self.showFullScreen(); self.isFullScreen = True
            self.fullscreenButton.setText('Exit Full screen')

    def toggle_loop_play(self, state):
        self.loopEnabled = state == Qt.Checked

    def play_video(self):
        if not self.timer.isActive() and self.cap_a:
            current_frame = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES))
            total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
            if current_frame >= total_frames: 
                self.seek_to_frame(1)
            # 비디오의 원래 FPS를 사용하여 재생 속도 설정
            original_fps = self.cap_a.get(cv2.CAP_PROP_FPS)
            if original_fps > 0: 
                self._playback_clock = PlaybackClock(original_fps, time.perf_counter())  # Play마다 새 시각표 — 멈춘 시간을 밀린 것으로 치지 않게
                self.timer.start(self._playback_clock.first_delay_ms())
                self._harmony_busy = True  # 하모니 씬 찾기: 다음 틱(최대 SEARCH_TICK_MS)을 기다리지 않고 곧바로 바쁠 때 갈래로 (SidebarHarmonyMixin)
                self._measure_run = _MeasureRun(time.perf_counter(), 1 / original_fps)  # [측정] 이 Play부터 (Play마다 새로)
                
                # 현재 프레임 위치를 비디오의 원래 FPS로 계산하여 오디오 동기화
                current_frame = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)) - 1
                if current_frame < 0:
                    current_frame = 0
                
                # 개선된 오디오 동기화 - 동적 오프셋 사용
                video_duration = total_frames / original_fps
                dynamic_offset = self._calculate_audio_offset(video_duration, current_frame, original_fps)
                audio_position = max(0, round(current_frame / original_fps * 1000) - dynamic_offset)  # 음수 방지
                # 재생 시작 시 즉시 동기화
                self.set_media_position(audio_position)
                
                print(f"재생 시작: 프레임 {current_frame}, 오디오 위치 {audio_position}ms, 오프셋 {dynamic_offset}ms")
                
            if self._media_player is not None:  # 영상 A를 열면(setMedia) 만들어져 있음
                self._media_player.play()
            self.playPauseButton.setText('Pause')
            self.playPauseButton.setStyleSheet("background-color: yellow;")
            
            # 동기화 카운터 초기화
            self._sync_counter = 0
            
            # 오버레이 재생 버튼도 업데이트
            if hasattr(self, 'overlayPlayPause'):
                self.overlayPlayPause.setText('⏸')  # 재생 중일 때 일시정지 아이콘
            
            print(f"play_video called - is_playlist_playing: {self.is_playlist_playing}")

    def pause_video(self):
        if self.timer.isActive():
            self.timer.stop()
            if self._media_player is not None:
                self._media_player.pause()
            self.playPauseButton.setText('Play')
            self.playPauseButton.setStyleSheet("")
            self.labelPlaybackFPS.setText('재생: 일시정지')
            
            # 오버레이 재생 버튼도 업데이트
            if hasattr(self, 'overlayPlayPause'):
                self.overlayPlayPause.setText('▶')  # 정지 상태일 때 재생 아이콘
            
            print(f"pause_video called - is_playlist_playing: {self.is_playlist_playing}")

    def stop_video(self):
        """Stop 단추·재생이 끝났을 때: 멈추고 처음(1번 프레임)으로 되감음. 영상을 바꿀 때의 멈춤은 되감지 않는 _stop_playback_for_open."""
        self.timer.stop(); self.stop_media_player()
        if self.cap_a: self.seek_to_frame(1)
        self._show_stopped()

    def _show_stopped(self):
        """멈춘 상태의 단추·표시 (stop_video와 영상을 바꿀 때의 멈춤이 함께 씀 — 프레임 자리는 건드리지 않음)."""
        self.playPauseButton.setText('Play'); self.playPauseButton.setStyleSheet("")
        self.labelPlaybackFPS.setText('재생: 정지')
        
        # 오버레이 재생 버튼도 업데이트
        if hasattr(self, 'overlayPlayPause'):
            self.overlayPlayPause.setText('▶')  # 정지 상태일 때 재생 아이콘
        
        if self.is_playlist_playing:
            self.is_playlist_playing = False; self.reset_sidebar_colors()
        self.playSelectedPauseButton.setText('Selected Play'); self.playSelectedPauseButton.setStyleSheet("")
        self._sync_selected_play_buttons()  # Seq 탭이면 선택 재생이 끝난 이 단추는 꺼짐

    def seek_to_frame(self, frame_number, update_audio=True):
        if not self.cap_a:
            return
            
        target_index = max(0, frame_number - 1)
        total_frames = int(self.cap_a.get(cv2.CAP_PROP_FRAME_COUNT))
        
        # 비표준 해상도 파일을 위한 재시도 로직
        max_retries = 3
        for attempt in range(max_retries):
            try:
                # 프레임 위치 설정
                self.cap_a.set(cv2.CAP_PROP_POS_FRAMES, target_index)
                
                # 실제로 설정된 프레임 위치 확인
                actual_pos = int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES))
                
                # 프레임 읽기
                ret_a, frame_a = self.cap_a.read()
                
                if ret_a and frame_a is not None:
                    self.frame_a = self.process_frame(frame_a)
                    
                    # 비디오 B도 동기화
                    if self.cap_b and self.videoWidget.wipeEnabled:
                        self.cap_b.set(cv2.CAP_PROP_POS_FRAMES, target_index)
                        ret_b, frame_b = self.cap_b.read()
                        self.frame_b = self.process_frame(frame_b) if ret_b else None
                    
                    # 개선된 오디오 동기화
                    if update_audio:
                        # 비디오의 원래 FPS를 사용하여 오디오 동기화
                        original_fps = self.cap_a.get(cv2.CAP_PROP_FPS)
                        if original_fps > 0:
                            # 동적 오프셋 계산
                            video_duration = total_frames / original_fps
                            dynamic_offset = self._calculate_audio_offset(video_duration, actual_pos, original_fps)
                            audio_position = max(0, round(actual_pos / original_fps * 1000) - dynamic_offset)  # 음수 방지
                            # 프레임 이동 시 부드러운 동기화 (지연 시간 증가)
                            QTimer.singleShot(3, lambda: self.set_media_position(audio_position))
                            print(f"프레임 이동: {actual_pos}, 오디오 위치 {audio_position}ms, 오프셋 {dynamic_offset}ms")
                    
                    self.update_frame()
                    break
                    
                else:
                    # 프레임 읽기 실패 시 다음 프레임 시도
                    if attempt < max_retries - 1:
                        target_index += 1
                        continue
                        
            except Exception as e:
                print(f"Seek attempt {attempt + 1} failed: {e}")
                if attempt == max_retries - 1:
                    print(f"Failed to seek to frame {frame_number} after {max_retries} attempts")
                    break

    def setVolume(self, volume):
        # 재생기를 아직 만들지 않았으면 기억만 해 두고 만들 때 적용 (볼륨 때문에 만들지 않음)
        self._media_volume = volume
        if self._media_player is not None:
            self._media_player.setVolume(volume)
        # 재생 줄의 볼륨 슬라이더(와 그 툴팁의 퍼센트)를 실제 볼륨에 맞춤 — V 모드의 오버레이 볼륨으로 바꿨을 때도.
        # (슬라이더가 스스로 바뀌어 여기 온 것이면 값이 이미 같아 아무것도 안 함; 2026-11-16 전에는 퍼센트 라벨을 고쳤음)
        slider = getattr(self, 'volumeSlider', None)
        if slider is not None and slider.value() != volume:
            slider.setValue(volume)

    def on_fit_to_window_changed(self, is_fit):
        self.is_fit_to_window = is_fit

    def toggle_play_pause(self):
        if self.timer.isActive(): 
            self.pause_video()
        elif self.cap_a:
            # 플레이리스트 재생 중이 아닐 때만 일반 재생 모드로 설정
            if not self.is_playlist_playing:
                self.is_playlist_playing = False
            self.play_video()

    def toggle_play_pause_selected(self):
        if self.is_playlist_playing:
            if self.timer.isActive():
                self.pause_video(); self.playSelectedPauseButton.setText('Selected Play'); self.playSelectedPauseButton.setStyleSheet("")
            else:
                self.play_video(); self.playSelectedPauseButton.setText('Selected Pause'); self.playSelectedPauseButton.setStyleSheet("background-color: yellow;")
        else:
            self.play_selected_files()

    def open_b_and_wipe(self, file_path=None):
        """B로 열고, 열었으면 와이프까지 켬 → 열었으면 True (사용자 결정 2026-11-20 — 사이드바 A·B 단추와 함께).

        B를 여는 길(사이드바 B 단추·] 키·Mov·Seq 우클릭·File 메뉴)은 모두 이것: 예전에는 B를 열어도 와이프(W)를 켜고 X나 Y를
        눌러야 B가 보였음. 와이프가 꺼져 있으면 켜고(toggle_wipe_effect — X·Y 단추가 켜짐), X·Y가 둘 다 꺼져 있으면 X(좌우)를 켬 —
        이미 켜 둔 축은 그대로. 열지 못하면(없는 파일·파일 창 취소) 아무것도 켜지 않음. A가 없으면(종류가 달라 open_file이 A를
        닫았음 — 영상 A에 시퀀스 B) 볼 것이 B뿐이라 켜지 않음. file_path가 None이면 파일 창(open_file('B') — 인자 하나로).
        """
        opened = self.open_file('B') if file_path is None else self.open_file('B', file_path)
        if not opened or self.cap_a is None:
            return bool(opened)
        turned_on = not self.wipeCheckBox.isChecked()
        if turned_on:
            self.wipeCheckBox.setChecked(True)
            # 와이프가 꺼진 채 연 B는 그림을 읽지 않았음(seek_to_frame은 와이프가 켜졌을 때만 B를 읽음) — 지금 프레임으로 다시 가서 B를 A와 같은
            # 프레임으로 읽음 (안 그러면 B 자리가 검게 남아 한 번 더 눌러야 그림이 들어왔음 — 사용자 보고 2026-11-20)
            self.seek_to_frame(int(self.cap_a.get(cv2.CAP_PROP_POS_FRAMES)))
        if not self.wipeXButton.isChecked() and not self.wipeYButton.isChecked():
            self.wipeXButton.setChecked(True)
            turned_on = True
        if turned_on:
            print(f"[와이프] B를 열어 와이프를 켬: {os.path.basename(self.filename_b)}")
        return True

    def toggle_wipe_effect(self, state):
        enabled = state == Qt.Checked
        self.videoWidget.toggleWipeEffect(enabled)
        if not enabled and (self.cap_b is not None or self.filename_b):
            # 와이프를 끄면 B를 닫음 — 다시 켜면 새 B를 열 때까지 B 자리는 검정 (사용자 결정 2026-11-18: 예전에는 B가 열린 채 남아
            # 다시 켜고 X·Y를 누르면 같은 B가 다시 보였음; 닫으면 B 캡처의 메모리도 돌아옴)
            print(f"[와이프] 와이프를 꺼서 B를 닫음: {os.path.basename(self.filename_b)}")
            self._release_side('B')
        self.show_file_names()  # B 이름은 와이프가 켜진 동안만
        self.wipeXButton.setEnabled(enabled)
        self.wipeYButton.setEnabled(enabled)
        if not enabled:
            self.wipeXButton.setChecked(False); self.wipeYButton.setChecked(False)
        self.update_frame()

    def toggle_wipe_x(self, checked):
        self.videoWidget.wipe_enabled_x = checked; self.update_frame()

    def toggle_wipe_y(self, checked):
        self.videoWidget.wipe_enabled_y = checked; self.update_frame()

    def show_video_info(self, index):
        """사이드바 우클릭 → 미디어 정보: ffprobe 한 번으로 코덱 프로파일·태그·픽셀 형식·색·비트레이트·음성·컨테이너까지 (media_info).
        창 글은 HTML(굵은 라벨 — 예전의 `**`가 글자로 보이던 것 고침), '자세히'는 ffprobe JSON 원본, 글은 마우스로 골라 복사할 수 있음.
        읽지 못하면(깨진 파일·ffprobe 없음) 기록에 트레이스백 + 창에 그 사유(평문)."""
        file_path = self.sidebar.item(index.row()).toolTip()
        if not file_path: return
        self.show_media_info(file_path)

    def show_media_info(self, file_path):
        """file_path의 미디어 정보 창 (우클릭 '미디어 정보'와 M 키 — sidebar_keys)."""
        msg_box = QMessageBox(self); msg_box.setWindowTitle("미디어 정보")
        msg_box.setProperty("ycTitle", "미디어 정보")  # macOS의 QMessageBox는 창 제목을 버림 — 시험·기록용
        try:
            msg, details = media_info.media_info_html(file_path)
            msg_box.setTextFormat(Qt.RichText)
            msg_box.setDetailedText(details)
        except Exception as e:
            print(f"[미디어 정보] 실패: {file_path}", file=sys.stderr, flush=True)
            traceback.print_exc()
            msg = f"미디어 정보를 가져오는 데 실패했습니다 ({type(e).__name__}): {e}\n파일: {file_path}"
            msg_box.setTextFormat(Qt.PlainText)  # 경로에 <b> 같은 글자가 있어도 태그로 읽지 않게 (기본 AutoText는 읽음)
            msg_box.setIcon(QMessageBox.Warning)
            msg_box.setDetailedText(traceback.format_exc())
        msg_box.setTextInteractionFlags(Qt.TextSelectableByMouse)
        msg_box.setText(msg)
        msg_box.exec_()
        msg_box.deleteLater()

    def get_cached_frame(self, frame_idx):
        """캐시에서 프레임 가져오기"""
        if frame_idx in self.frame_cache:
            self.cache_hits += 1
            frame = self.frame_cache[frame_idx]
            if native_surface_of(frame) is not None:
                native_drag_cache.touch(self.frame_cache, frame_idx)  # 네이티브는 가장 오래 전에 쓴 것부터 놓음 (cv2는 예전 규칙 그대로)
            return frame
        self.cache_misses += 1
        return None

    def cache_frame(self, frame_idx, frame):
        """프레임을 캐시에 저장. 네이티브 프레임(색을 켠 H.264·ProRes — 코덱 무관)은 copy()하지 않고 같은 객체를 손잡이째(픽셀 접근 없이) —
        한도(장수·표면 바이트)와 놓는 차례는 native_drag_cache (과제 9 — 2026-12-04; 예전에는 넣지 않아 지나간 구간도 다시 디코드했음).
        RGB(cv2) 프레임은 예전 그대로 복사본, 장수 한도에서 가장 작은 번호부터."""
        handle = native_surface_of(frame)
        if handle is not None:
            native_drag_cache.put(self.frame_cache, frame_idx, frame, handle, self.cache_size)
            return
        if len(self.frame_cache) >= self.cache_size:
            # LRU 캐시: 가장 오래된 항목 제거
            oldest_key = min(self.frame_cache.keys())
            del self.frame_cache[oldest_key]
        self.frame_cache[frame_idx] = frame.copy()

    def clear_cache(self):
        """캐시 초기화"""
        self.frame_cache.clear()
        self.cache_hits = 0
        self.cache_misses = 0

    def get_cache_stats(self):
        """캐시 통계 반환"""
        total_requests = self.cache_hits + self.cache_misses
        hit_rate = (self.cache_hits / total_requests * 100) if total_requests > 0 else 0
        return {
            'hits': self.cache_hits,
            'misses': self.cache_misses,
            'hit_rate': hit_rate,
            'cache_size': len(self.frame_cache)
        }

    def optimize_for_4k(self, frame):
        """4K 프레임 최적화 처리 — 네이티브 프레임은 그대로(process_frame과 같은 이유; 이 함수의 색 변환과 process_frame_gpu_optimized 모두 건너뜀)"""
        if native_surface_of(frame) is not None:
            return frame
        height, width = frame.shape[:2]
        
        # 4K 이상 해상도 감지
        if width >= 3840 or height >= 2160:
            # performance_mode에 따른 처리 (늘 'auto' — Settings의 4K 성능 모드는 2026-11-12에 뺌)
            if self.performance_mode == 'ultra':
                # 극한 속도: 최소한의 처리만 (컬러 변환만)
                return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            elif self.performance_mode == 'speed':
                # 속도 우선: 컬러 변환만 수행 (GPU 스킵)
                return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            elif self.performance_mode == 'quality':
                # 품질 우선: GPU 가속 활용
                if self.use_gpu and self.gpu_backend:
                    return self.process_frame_gpu_optimized(frame)
                else:
                    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            else:  # auto 모드
                # 자동 최적화: 드래그 중이면 최소 처리
                if self.is_dragging:
                    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                elif self.use_gpu and self.gpu_backend:
                    return self.process_frame_gpu_optimized(frame)
                else:
                    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        else:
            # HD 이하: 기존 처리
            return self.process_frame(frame)

    def process_frame_gpu_optimized(self, frame):
        """GPU 최적화된 프레임 처리"""
        try:
            if self.gpu_backend == 'cuda':
                # CUDA 최적화
                if not hasattr(self, '_cuda_gpu_mat'):
                    self._cuda_gpu_mat = cv2.cuda_GpuMat()
                
                self._cuda_gpu_mat.upload(frame)
                gpu_result = cv2.cuda.cvtColor(self._cuda_gpu_mat, cv2.COLOR_BGR2RGB)
                return gpu_result.download()
                
            elif self.gpu_backend == 'opencl':
                # OpenCL 최적화
                if not hasattr(self, '_opencl_umat'):
                    self._opencl_umat = cv2.UMat()
                
                self._opencl_umat = cv2.UMat(frame)
                result_umat = cv2.cvtColor(self._opencl_umat, cv2.COLOR_BGR2RGB)
                return result_umat.get()
                
        except Exception as e:
            # GPU 실패 시 CPU로 폴백
            return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    def update_playback_fps(self, now=None):
        """1초마다(playback_fps_timer): 영상의 원래 fps와, 재생 중이면 **실제 fps**(지난 틱 뒤로 재생 틱 next_frame_playback이 진행한 프레임 수 ÷ 걸린 시간)를
        `재생: 24 FPS · 실제 23.8`처럼 함께 — 실제가 원래 fps에 한참 못 미치면 리얼타임 재생이 아님(4K 확인용; 1초 표본이라 ±1 정도 흔들림). 진행한 프레임을 세므로 OCR 검토 창이 그리기를 건너뛰어도·탐색이 그려도 값이 흔들리지 않음.
        재생 중이 아니면 원래 fps만, 재생을 시작한 뒤 첫 틱도 원래 fps만(부분 구간). now는 시험용(기본 time.monotonic)."""
        if now is None:
            now = time.monotonic()
        elapsed = now - self._playback_fps_tick
        advanced, self.playback_fps_counter = self.playback_fps_counter, 0
        self._playback_fps_tick = now
        playing = self.timer.isActive()
        # 지난 틱과 이번 틱 사이에 재생을 시작했으면 부분 구간이라 적지 않음 (첫 값이 반으로 보이던 것 — 검토)
        continuous = playing and self._playback_fps_was_playing
        self._playback_fps_was_playing = playing
        self.playback_fps_measured = advanced / elapsed if continuous and elapsed > 0 else None
        original_fps = self.cap_a.get(cv2.CAP_PROP_FPS) if self.cap_a else 0
        if not (original_fps > 0) or not math.isfinite(original_fps):  # 0·음수·NaN·무한 — 죽은 파이프 캡처는 0.0
            self.playback_fps_measured = None
            self.labelPlaybackFPS.setText('재생: 0 FPS')
            return
        # 소수점 FPS는 정확히 표시 (23.976 등)
        fps_str = str(int(original_fps)) if original_fps == int(original_fps) else f"{original_fps:.3f}"
        text = f'재생: {fps_str} FPS'
        if self.playback_fps_measured is not None:
            text += f' · 실제 {self.playback_fps_measured:.1f}'
        self.labelPlaybackFPS.setText(text)

    def increment_fps_counter(self):
        """프레임 카운터를 증가시킵니다."""
        self.playback_fps_counter += 1
