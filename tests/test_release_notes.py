"""버전별 바뀐 점(release_notes) — 사용법 매뉴얼의 '업데이트 내역'과 배포 노트의 한 출처."""
import os
import re
import subprocess
import sys

import pytest

from yesoncheck import release_notes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def test_releases_are_newest_first_without_duplicates():
    keys = [release_notes.version_key(release.version) for release in release_notes.RELEASES]
    assert keys == sorted(keys, reverse=True)
    assert len(set(keys)) == len(keys)


def test_every_release_has_a_summary_and_items():
    for release in release_notes.RELEASES:
        assert release.summary.strip(), release.version
        assert release.groups, release.version
        for title, items in release.groups:
            assert isinstance(title, str) and items, (release.version, title)
            assert all(isinstance(item, str) and item.strip() for item in items), (release.version, title)


def test_only_the_newest_release_may_lack_a_date():
    """날짜가 없는 항목은 아직 배포하지 않은 맨 위 하나뿐 — 그 아래는 배포한 날(한국 시각)이 적혀 있어야 함."""
    for index, release in enumerate(release_notes.RELEASES):
        if release.date is None:
            assert index == 0, release.version
        else:
            assert DATE_RE.fullmatch(release.date), (release.version, release.date)


def test_notes_have_no_private_paths():
    """저장소가 공개 — 배포 노트·매뉴얼에 이 PC·NAS의 경로나 작품 폴더 이름(`…_Animatic` 꼴)이 들어가면 안 됨."""
    for release in release_notes.RELEASES:
        text = release_notes.notes_text(release.version)
        for needle in ("/Volumes/", "/Users/", "colordata", "usadata"):
            assert needle not in text, (release.version, needle)
        assert "_animatic" not in text.lower(), release.version  # 작품 폴더 이름 꼴 — 대소문자와 상관없이


def test_notes_text_shape():
    release = release_notes.find("1.8.1")
    text = release_notes.notes_text("1.8.1")
    blocks = text.rstrip("\n").split("\n\n")
    assert blocks[0] == release.summary
    assert len(blocks) == 1 + len(release.groups)
    first_title, first_items = release.groups[0]
    assert blocks[1].split("\n") == [first_title] + [f"- {item}" for item in first_items]
    assert blocks[-1] == "- Mac은 B 키 글자 외에 바뀐 것이 없습니다."  # 제목 없는 묶음은 항목만
    assert text.endswith("\n") and not text.endswith("\n\n")


def test_unknown_version_is_not_invented():
    with pytest.raises(LookupError, match="9.9.9"):
        release_notes.find("9.9.9")
    with pytest.raises(LookupError):
        release_notes.notes_text("9.9.9")


@pytest.mark.parametrize("bad", ["1.9", "v1.9.0", "1.9.0+abc", ""])
def test_version_key_rejects_other_shapes(bad):
    with pytest.raises(ValueError):
        release_notes.version_key(bad)


def test_version_key_orders_by_number_not_text():
    assert release_notes.version_key("1.10.0") > release_notes.version_key("1.9.0")


def test_command_prints_the_notes_for_deploy():
    """배포할 때 `python -m yesoncheck.release_notes X.Y.Z > notes.md`로 노트 파일을 뽑음."""
    version = release_notes.RELEASES[0].version
    done = subprocess.run([sys.executable, "-m", "yesoncheck.release_notes", version], cwd=ROOT, capture_output=True,
                          env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert done.stdout.decode("utf-8").replace("\r\n", "\n") == release_notes.notes_text(version)


def test_command_fails_loudly_for_an_unknown_version():
    done = subprocess.run([sys.executable, "-m", "yesoncheck.release_notes", "9.9.9"], cwd=ROOT, capture_output=True,
                          env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    assert done.returncode != 0
    assert done.stdout == b""
    assert "9.9.9" in done.stderr.decode("utf-8", "replace")


def test_newest_release_is_the_ui_redesign():
    """2.0.0(UI 개편 — 사용자 결정 2026-11-17, 1.10.0이 아니라 2.0.0)의 노트가 두 언어로 맨 위에 — 날짜는 배포의 0번에서
    넣음 (BUILD.md 7-1)."""
    from yesoncheck import release_notes_en

    for notes in (release_notes, release_notes_en):
        assert [(r.version, r.date) for r in notes.RELEASES[:14]] == [
            ("2.7.0", "2026-12-21"), ("2.6.0", "2026-12-16"), ("2.5.1", "2026-12-11"), ("2.5.0", "2026-12-10"),
            ("2.4.0", "2026-12-08"), ("2.3.0", "2026-12-05"), ("2.2.1", "2026-12-02"), ("2.2.0", "2026-11-30"),
            ("2.1.3", "2026-11-25"), ("2.1.2", "2026-11-24"), ("2.1.1", "2026-11-23"), ("2.1.0", "2026-11-20"),
            ("2.0.1", "2026-11-18"), ("2.0.0", "2026-11-17")], notes.__name__
    # 2.7.0 — 스크린샷 틀이 Esc까지 남음·끌어 놓기·저장·Settings 저장 폴더·틀 다루기·Windows 셸 끌기와 창 안 틀(#112)
    # (사용자 지시 2026-12-21 "배포해줘", 버전 2.7.0)
    text = release_notes.notes_text("2.7.0")
    assert "닫기 (Esc)" in text and "채팅 창으로 끌어 놓기" in text and "EP101_SC001_TK1_f0042.jpg" in text and "JPG" in text
    assert "yesoncheck_screenshot" in text and "스크린샷 저장 폴더" in text and "세 줄" in text
    assert "YESONCHECK_SHOT_HOST=overlay" in text
    # 2.6.0 — 사이드바 고른 개수(#106) · 주석 펜슬(#107) · 스크린샷 복사(#108) · 스크린샷 틀 안 표시(#109) (사용자 지시 2026-12-15 "배포해줘")
    text = release_notes.notes_text("2.6.0")
    assert "펜슬" in text and "스크린샷 복사" in text and "EP101_SC001_TK1_f0042.png" in text and "화면 기록" in text
    assert "컬러팝업" in text and "지우개" in text and "120개 중 12개 선택" in text and "타블렛 펜으로는 아직 확인하지 못했습니다" in text
    # 2.5.1 — 공유가 맨 위가 아닌 자리에 붙는 Mac의 하모니로 씬 열기·버전 읽기 실패 때 다른 하모니로(#103) · 켤 때 받은 파일이 없으면
    # 창 없이(#104) (사용자 지시 2026-12-11 "너가 머지하고 배포해줘")
    text = release_notes.notes_text("2.5.1")
    assert "하모니로 씬 열기" in text and "씬 폴더가 없습니다" in text and "버전을 읽지 못함" in text
    assert "영상을 확인하지 못했습니다" in text and "기록 파일" in text and "No such job" in text
    text = release_notes.notes_text("2.5.0")  # 2.5.0 — 하모니로 씬 열기·씬 버전·H, 같은 파일 다시 열기·Apple Silicon 기본 끔 (사용자 지시 2026-12-10 '배포까지 진행해')
    assert "하모니로 씬 열기" in text and "Current Version" in text and "로컬 네트워크" in text and "Apple Silicon" in text
    text = release_notes.notes_text("2.0.0")
    assert "화면 언어" in text and "재생 줄" in text
    text = release_notes.notes_text("2.0.1")  # 2.0.1 — 사이드바 키·와이프를 끄면 B를 닫음·매뉴얼 설치 쪽 (사용자 지시 2026-11-18)
    assert "사이드바 단축키" in text and "와이프" in text and "설치" in text
    text = release_notes.notes_text("2.1.0")  # 2.1.0 — 사이드바 A·B 단추·와이프 중 B 글자와 ←→·슬라이더 끌기 (사용자 지시 2026-11-20 '2.10으로')
    assert "사이드바 A·B 단추" in text and "오른쪽 아래" in text and "슬라이더" in text
    text = release_notes.notes_text("2.1.1")  # 2.1.1 — 공유 설정을 찾지 못하면 시작 창 없음·업데이트 확인 창 고침 (사용자 지시 2026-11-23)
    assert "공유 설정 오류" in text and "업데이트 확인 실패" in text and "공유 설정 폴더 변경" in text
    text = release_notes.notes_text("2.1.2")  # 2.1.2 — Harmony 미리보기 파일(frames 폴더의 preview-…)을 목록에서 뺌 (사용자 지시 2026-11-24)
    assert "preview-" in text and "`frames` 폴더" in text and "썸네일을 만들지 못해" in text and "끌어다 놓으면" in text
    text = release_notes.notes_text("2.1.3")  # 2.1.3 — 폴더 열기로 파일도·가져온 영상은 어디서 열든 목록에 (사용자 지시 2026-11-25)
    assert "폴더 열기" in text and "파일 고르기…" in text and "더블클릭" in text and "Mov 목록" in text and "끌어다 놓" in text
    # 2.2.0 — 회사 밖 PC의 작품 목록·창 제목의 공유 설정 오류 제거(#85) · 다시 렌더링된 영상의 쉬운 말 알림(#84) (사용자 지시 2026-11-27
    # "85 머지하고 배포 해", 버전은 물어서 2.2.0)
    text = release_notes.notes_text("2.2.0")
    assert "작품 경로 관리" in text and "폴더를 몇 번 더 고를지" in text and "화면 언어" in text
    assert "공유 설정 오류 (작품 목록 없음)" in text and "다시 렌더링" in text and "Show Details..." in text
    # 노트 리뷰(2026-11-27): 알림은 ProRes 재생 길에만 있음 · 매뉴얼에서 고친 쪽은 '시작하기'가 아니라 '설치'
    assert "ProRes 영상" in text and "‘설치’" in text and "‘시작하기’" not in text
    newest = next(r for r in release_notes_en.RELEASES if r.version == "2.2.0")
    english = newest.summary + " ".join(item for _title, items in newest.groups for item in items)
    assert "Manage show paths" in english and "how many more folders" in english and "rendered again" in english
    assert "ProRes video" in english and "‘Installation’" in english and "‘Getting started’" not in english
    assert "shared settings error (no show list)" in english  # 영어 화면의 제목에 붙던 글 그대로 (2.1.3의 ui_text)
    # 2.2.1 — Mac: Dock 아이콘 클릭은 새 창 대신 떠 있는 창을 앞으로, 앱 아이콘 더블클릭은 그대로 새 창 (#89; 사용자 지시 2026-12-02
    # "너가 머지하고 2.2.1로 배포해줘")
    text = release_notes.notes_text("2.2.1")
    assert "Dock" in text and "떠 있는 창이 맨 앞으로" in text and "더블클릭" in text and "Windows는 바뀐 것이 없습니다" in text
    newest = next(r for r in release_notes_en.RELEASES if r.version == "2.2.1")
    english = newest.summary + " ".join(item for _title, items in newest.groups for item in items)
    assert newest.version == "2.2.1" and "Dock" in english and "comes to the front" in english and "double-click" in english
    assert "Nothing has changed on Windows" in english
    # 2.3.0 — Mac: QuickTime과 같은 색 기본 켬·H.264도 Mac 디코더·빠른 탐색(#92) · 소리 재생기가 영상을 한 번 더 디코드하지 않음(#91)
    text = release_notes.notes_text("2.3.0")
    assert "QuickTime과 같은 색 (Mac)" in text and "재생 디코더 (Mac) → 빠른 탐색" in text and "확인하지 못했습니다" in text
    assert "반복 재생" in text and "둘째 프레임" in text and "Windows는 바뀐 것이 없습니다" in text
    newest = next(r for r in release_notes_en.RELEASES if r.version == "2.3.0")
    english = newest.summary + " ".join(item for _title, items in newest.groups for item in items)
    assert newest.version == "2.3.0" and "Match QuickTime colors (Mac)" in english and "Fast seeking" in english
    assert "were not checked" in english and "Nothing has changed on Windows" in english
    # 2.4.0 — Mac: 4K H.264 메모리와 초록 줄(#94) · 재생 디코더 고르기를 뺌(#95) · 색 고침 둘 — macOS 12~14 오류 창, HDR 모드 외부 모니터(#96)
    text = release_notes.notes_text("2.4.0")
    assert "재생 디코더 (Mac) → 4K H.264 메모리" in text and "초록 줄" in text and "YESONCHECK_MAC_H264_CACHE" in text
    assert "YESONCHECK_MAC_NATIVE=off" in text and "macOS 12~14" in text and "HDR 모드" in text
    assert "확인하지 못했습니다" in text and "Windows는 바뀐 것이 없습니다" in text
    newest = next(r for r in release_notes_en.RELEASES if r.version == "2.4.0")
    english = newest.summary + " ".join(item for _title, items in newest.groups for item in items)
    assert newest.version == "2.4.0" and "Playback decoder (Mac) → 4K H.264 memory" in english and "green line" in english
    assert "YESONCHECK_MAC_NATIVE=off" in english and "macOS 12–14" in english and "HDR mode" in english
    assert "were not checked" in english and "Nothing has changed on Windows" in english
    newest = next(r for r in release_notes_en.RELEASES if r.version == "2.5.0")
    english = newest.summary + " ".join(item for _title, items in newest.groups for item in items)
    assert newest.version == "2.5.0" and "Open scene in Harmony" in english and "Current Version" in english
    assert "Apple Silicon" in english
    newest = next(r for r in release_notes_en.RELEASES if r.version == "2.5.1")
    english = newest.summary + " ".join(item for _title, items in newest.groups for item in items)
    assert newest.version == "2.5.1" and "Open scene in Harmony" in english and "No such job" in english
    assert "log file" in english and "no error window" in english.lower()
    newest = next(r for r in release_notes_en.RELEASES if r.version == "2.6.0")
    english = newest.summary + " ".join(item for _title, items in newest.groups for item in items)
    assert newest.version == "2.6.0" and "pencil" in english and "Copy screenshot" in english and "Screen Recording" in english
    assert "Type your own…" in english and "eraser" in english and "12 of 120 items selected" in english
    assert "not been checked with a tablet pen" in english
    # 2.7.0 영어 — 맨 위 항목
    newest = release_notes_en.RELEASES[0]
    english = newest.summary + " ".join(item for _title, items in newest.groups for item in items)
    assert newest.version == "2.7.0" and "Close (Esc)" in english and "Drag into a chat window" in english
    assert "EP101_SC001_TK1_f0042.jpg" in english and "yesoncheck_screenshot" in english and "Screenshot folder" in english
    assert "three rows" in english and "YESONCHECK_SHOT_HOST=overlay" in english
