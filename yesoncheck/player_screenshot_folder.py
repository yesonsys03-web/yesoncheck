# -*- coding: utf-8 -*-
"""Settings → 스크린샷 저장 폴더 ▸ — 지금 폴더 보기·열기·바꾸기·기본 폴더로 (PlayerScreenshotFolderMixin).

폴더를 기억하고 읽는 일은 screenshot_save의 몫이고, 이 모듈은 메뉴를 만들고 슬롯에서 그것을 부르기만 한다. 바꾸거나 되돌린 뒤에는
_screenshot_refresh_save_folder(PlayerScreenshotMixin)를 불러 열려 있는(또는 비워 둔) 틀의 저장 단추 툴팁이 새 폴더를 보이게 한다.

실패는 삼키지 않는다: 설정을 읽지 못하면(깨진 파일·나쁜 값) 메뉴 첫 줄이 안내 글이고 트레이스백은 stderr, 열기는 오류 창(트레이스백째)이며
깨진 설정 파일은 어떤 경우에도 덮지 않는다. 바꾸기는 깨진 파일이면 오류 창(창을 열지 않음), 값만 나쁘면(글이 아님·빈 글·상대 경로) 트레이스백을
기록하고 기본 폴더에서 고르기 창을 열어 고른 폴더로 그 값을 고쳐 씀(명시적 선택). 시험은 `_screenshot_choose_folder_dialog`·`_screenshot_reveal_folder`를 인스턴스에서 바꿔 진짜 창·Finder를 열지 않는다.

VideoPlayerBase의 부모 클래스로 붙음 (PlayerScreenshotMixin 바로 뒤). 이름은 모두 `screenshot`을 품음. player_base를 모듈 수준에서 import하지 말 것 (순환).
"""

import os
import sys
import traceback

from PyQt5.QtWidgets import QFileDialog

from yesoncheck import error_window, screenshot_save, ui_text

LOG_PREFIX = "[스크린샷]"
OPEN_FAILED = f"{LOG_PREFIX} 저장 폴더를 열지 못했습니다"
CHANGE_FAILED = f"{LOG_PREFIX} 저장 폴더를 바꾸지 못했습니다 (설정은 그대로)"
RESET_FAILED = f"{LOG_PREFIX} 기본 폴더로 되돌리지 못했습니다 (설정은 그대로)"


class PlayerScreenshotFolderMixin:
    """VideoPlayer의 Settings → 스크린샷 저장 폴더 메뉴 (모듈 설명)."""

    def _add_screenshot_folder_menu(self, settings_menu) -> None:
        """하위 메뉴 하나: 꺼진 첫 줄(지금 폴더) · 열기 · 바꾸기 · 기본 폴더로. create_menu_bar가 슬라이더 썸네일 항목 바로 뒤에서 부름."""
        menu = settings_menu.addMenu("")
        self._menu_text(menu.menuAction(), "settings.shot_folder")
        menu.setToolTipsVisible(True)
        self.screenshot_folder_menu = menu
        self.screenshot_folder_path_action = menu.addAction("")
        self.screenshot_folder_path_action.setEnabled(False)
        self.screenshot_folder_path_action.setMenuRole(self.screenshot_folder_path_action.NoRole)
        menu.addSeparator()
        self.screenshot_folder_open_action = self._menu_text(menu.addAction(""), "settings.shot_folder.open")
        self.screenshot_folder_open_action.triggered.connect(self.open_screenshot_folder)
        self.screenshot_folder_change_action = self._menu_text(menu.addAction(""), "settings.shot_folder.change")
        self.screenshot_folder_change_action.triggered.connect(self.change_screenshot_folder)
        self.screenshot_folder_reset_action = self._menu_text(menu.addAction(""), "settings.shot_folder.reset")
        self.screenshot_folder_reset_action.triggered.connect(self.reset_screenshot_folder)
        menu.aboutToShow.connect(self._sync_screenshot_folder_menu)
        self._sync_screenshot_folder_menu()

    def _sync_screenshot_folder_menu(self) -> None:
        """첫 줄·'기본 폴더로'의 활성을 지금 설정에 맞춤 (메뉴를 만들 때·열 때·바꾼 뒤·언어를 바꾼 뒤).
        설정을 읽지 못하면 첫 줄은 안내 글(트레이스백은 stderr)이고 '기본 폴더로'는 켬 — 눌러도 깨진 파일은 덮이지 않고 오류 창이 뜸."""
        try:
            folder, is_default = screenshot_save.current_folder()
        except Exception:
            print(f"{LOG_PREFIX} 저장 폴더 설정을 읽지 못했습니다:\n{traceback.format_exc()}", file=sys.stderr, flush=True)
            self.screenshot_folder_path_action.setText(ui_text.text("settings.shot_folder.unreadable"))
            self.screenshot_folder_reset_action.setEnabled(True)
            return
        if is_default:
            self.screenshot_folder_path_action.setText(ui_text.text("settings.shot_folder.default", path=folder))
        else:
            self.screenshot_folder_path_action.setText(folder)
        self.screenshot_folder_reset_action.setEnabled(not is_default)

    def _screenshot_choose_folder_dialog(self, start: str) -> str:
        """폴더 고르기 창 (취소면 ""). 시험이 인스턴스에서 바꿈."""
        return QFileDialog.getExistingDirectory(self, ui_text.text("settings.shot_folder.pick"), start)

    def _screenshot_reveal_folder(self, folder: str) -> None:
        """폴더를 Finder/탐색기로 엶. 시험이 인스턴스에서 바꿈."""
        screenshot_save.open_folder(folder)

    @staticmethod
    def _screenshot_dialog_start(folder: str) -> str:
        """폴더 고르기 창의 시작 자리: 지금 폴더, 없으면 그 위, 그것도 없으면 홈."""
        if os.path.isdir(folder):
            return folder
        parent = os.path.dirname(folder)
        if parent and os.path.isdir(parent):
            return parent
        return os.path.expanduser("~")

    def open_screenshot_folder(self, _checked=False) -> None:
        """저장 폴더를 엶. 기본 폴더가 없으면 만들고, 고른 폴더가 없으면 오류 창 (아무것도 만들지 않음)."""
        try:
            folder, is_default = screenshot_save.current_folder()
            if not os.path.isdir(folder):
                if not is_default:
                    raise screenshot_save.SaveFolderError(screenshot_save.MISSING_FOLDER.format(folder=folder))
                os.makedirs(folder, exist_ok=True)
            self._screenshot_reveal_folder(folder)
        except Exception:
            error_window.show_unexpected(LOG_PREFIX, OPEN_FAILED)

    def change_screenshot_folder(self, _checked=False) -> None:
        """폴더 고르기 창 → 저장 → 메뉴·틀 툴팁 갱신 → 기록. 취소면 아무것도 안 함.
        설정 파일이 깨졌으면(UserFileError) 창을 열지 않고 오류 창(파일은 덮지 않음). 값만 나쁘면(ValueError — 글이 아님·빈 글·상대 경로)
        막지 않음: 트레이스백은 기록, 창은 기본 폴더에서 열고, 고른 폴더가 그 값을 고쳐 씀(명시적 선택 — 지어낸 값이 아님; 슬라이더 썸네일
        메뉴와 같은 규칙), 취소면 파일 그대로."""
        try:
            try:
                current, _is_default = screenshot_save.current_folder()
            except ValueError:
                print(f"{LOG_PREFIX} 저장 폴더 설정 값이 나빠 기본 폴더에서 고르기 창을 엶 — 고르면 그 값을 고쳐 씀:\n"
                      f"{traceback.format_exc()}", file=sys.stderr, flush=True)
                current = screenshot_save.default_folder()
            chosen = self._screenshot_choose_folder_dialog(self._screenshot_dialog_start(current))
            if not chosen:
                return
            chosen = screenshot_save.native_path(chosen)        # QFileDialog는 Windows에서도 '/' 경로를 줌
            screenshot_save.set_folder(chosen)
            self._sync_screenshot_folder_menu()
            self._screenshot_refresh_save_folder()
            print(f"{LOG_PREFIX} 저장 폴더: {chosen} (Settings 메뉴)", flush=True)
        except Exception:
            error_window.show_unexpected(LOG_PREFIX, CHANGE_FAILED)

    def reset_screenshot_folder(self, _checked=False) -> None:
        """고른 폴더를 잊고 기본 폴더로 → 메뉴·틀 툴팁 갱신 → 기록."""
        try:
            screenshot_save.clear_folder()
            self._sync_screenshot_folder_menu()
            self._screenshot_refresh_save_folder()
            print(f"{LOG_PREFIX} 저장 폴더: 기본 ({screenshot_save.default_folder()})", flush=True)
        except Exception:
            error_window.show_unexpected(LOG_PREFIX, RESET_FAILED)
