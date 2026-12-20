"""화면 픽셀 비교 검사(ci/screenshot_check.py) 자체의 시험.

진짜 앱 창을 찍는 시험(같은 작업 트리에서 두 번 찍어 비교 → 같음)은 느리므로 장면 2개(main_window·ocr_review)만 찍는다.
나머지는 손으로 만든 작은 장면 폴더(PNG + 트리 JSON)로 compare가 '같음·다른 픽셀 영역·다른 트리·없는 장면·환경이 다름'을
가려내는지 보고(하위 프로세스로 돌려 종료 코드와 출력을 봄), 정착(settle)·트리 덤프·경로 정리는 작은 위젯으로 같은 프로세스에서
직접 부른다."""

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest
from PyQt5 import sip
from PyQt5.QtGui import QColor, QImage, QPainter
from PyQt5.QtWidgets import QLabel, QWidget

from tests.conftest import ROOT
from tests.shot_slot_errors import slot_errors  # noqa: F401 (autouse 픽스처 — Qt 슬롯에서 빠져나간 예외를 실패로)

SCRIPT = os.path.join(ROOT, "ci", "screenshot_check.py")
REAL_SCENES = ["main_window", "ocr_review"]  # 진짜 창을 찍는 시험은 이 둘만 (느림)
SCENE_ARGS = [arg for scene in REAL_SCENES for arg in ("--scene", scene)]


def run(*args):
    # 한글 출력이 Windows 파이프의 기본 인코딩에 걸리지 않게 UTF-8로 고정 (도구 안에서 죽어도 종료 코드 1이라 출력까지 확인)
    env = {**os.environ, "PYTHONUTF8": "1"}
    return subprocess.run(
        [sys.executable, SCRIPT, *map(str, args)], capture_output=True, text=True, encoding="utf-8", cwd=ROOT, env=env
    )


def capture(out):
    result = run("capture", "--out", out, *SCENE_ARGS)
    assert result.returncode == 0, result.stdout + result.stderr
    return result


@pytest.fixture(scope="module")
def real_captures(tmp_path_factory):
    """같은 작업 트리에서 두 번 찍은 폴더 둘 + 각 capture의 출력 (두 시험이 함께 씀)."""
    base = tmp_path_factory.mktemp("shots")
    first, second = base / "first", base / "second"
    return first, second, capture(first), capture(second)


# ---------------------------------------------------------------- 진짜 창


def test_capture_twice_compare_equal(real_captures):
    first, second, first_output, _second_output = real_captures
    for scene in REAL_SCENES:
        for folder in (first, second):
            assert (folder / f"{scene}.png").stat().st_size > 0
            assert (folder / f"{scene}.tree.json").stat().st_size > 0
        # 정착(1.5초 뒤 연속 두 번 grab이 같음)이 장면마다 출력에 남음
        assert f"{scene}: 정착" in first_output.stdout and "연속 두 번 같음" in first_output.stdout

    result = run("compare", "--baseline", first, "--current", second, *SCENE_ARGS)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "차이 없음" in result.stdout

    # 트리 덤프는 클래스·objectName·geometry·보임·글자·styleSheet 해시를 담음
    tree = json.loads((first / "main_window.tree.json").read_text(encoding="utf-8"))["tree"]
    for key in ("class", "name", "geometry", "visible", "text", "style_sha256", "children"):
        assert key in tree
    assert tree["class"] == "VideoPlayer" and tree["visible"] is True and tree["geometry"][2:] == [1200, 800]


def test_compare_detects_difference(real_captures, tmp_path):
    first, second, _first_output, _second_output = real_captures
    changed = tmp_path / "changed"
    shutil.copytree(second, changed)
    png = changed / "main_window.png"
    data = bytearray(png.read_bytes())
    data[len(data) // 2] ^= 0x01  # PNG 한 바이트만 바꾼 사본
    png.write_bytes(bytes(data))

    result = run("compare", "--baseline", first, "--current", changed, *SCENE_ARGS)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "== main_window: 다름" in result.stdout and "PNG 바이트가 다름" in result.stdout
    assert "== ocr_review: 같음" in result.stdout  # 바꾸지 않은 장면은 같다고 나옴
    assert "차이 있음: 1/2 장면 (main_window)" in result.stdout


# ---------------------------------------------------------------- 손으로 만든 장면 폴더

ALL_SCENES = ["main_window", "light_theme", "video_a_open", "wipe_ab", "thumbnail_mode", "ocr_panel",
              "overlay_visible", "annotation_mode", "ocr_review"]  # 이름이 고정된 장면 9개
ONE_SCENE = ("--scene", "main_window")  # 손으로 만든 폴더에는 장면 하나만 있으므로 그 장면만 비교
ENVIRONMENT = {"python": "3.10.0", "qt": "5.15.14", "pyqt": "5.15.11", "platform": "x", "machine": "x86_64",
               "style": "fusion", "font": "A 12", "screen": [800, 600, 1.0, 100.0]}


def node(name="", children=(), **fields):
    base = {"class": "QWidget", "meta_class": "QWidget", "name": name, "geometry": [0, 0, 100, 80], "visible": True,
            "enabled": True, "text": "", "values": {}, "style_sha256": "", "children": list(children)}
    base.update(fields)
    return base


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_scene(folder, scene="main_window", rect=None, tree=None, dialogs=(), environment=None, media=None,
                complete=True):
    """100x80 PNG(바탕 한 색, rect=(x, y, w, h)이면 그 사각형만 다른 색)·트리 JSON·meta JSON을 씀. meta는 capture가 끝까지
    성공했을 때와 같게 완료 표시와 PNG·트리의 sha256을 담음 (complete=False면 완료 표시만 뺌)."""
    folder.mkdir(parents=True, exist_ok=True)
    image = QImage(100, 80, QImage.Format_ARGB32)
    image.fill(QColor(10, 20, 30))
    if rect:
        x, y, w, h = rect
        for px in range(x, x + w):
            for py in range(y, y + h):
                image.setPixelColor(px, py, QColor(200, 100, 50))
    assert image.save(str(folder / f"{scene}.png"), "PNG")
    document = {"scene": scene, "dialogs": list(dialogs), "tree": tree or node("root", [node("child")])}
    (folder / f"{scene}.tree.json").write_text(json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8")
    meta = {"scene": scene, "environment": environment or ENVIRONMENT, "media_sha256": media or {},
            "png_sha256": sha256_of(folder / f"{scene}.png"), "tree_sha256": sha256_of(folder / f"{scene}.tree.json")}
    if complete:
        meta["complete"] = True
    (folder / f"{scene}.meta.json").write_text(json.dumps(meta), encoding="utf-8")


def write_all_scenes(folder):
    for scene in ALL_SCENES:
        write_scene(folder, scene=scene)


def compare(baseline, current, *extra):
    return run("compare", "--baseline", baseline, "--current", current, *extra)


def test_compare_identical_folders(tmp_path):
    write_scene(tmp_path / "a")
    write_scene(tmp_path / "b")
    result = compare(tmp_path / "a", tmp_path / "b", *ONE_SCENE)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "차이 없음" in result.stdout


def test_compare_reports_the_changed_pixel_region(tmp_path):
    write_scene(tmp_path / "a")
    write_scene(tmp_path / "b", rect=(30, 20, 5, 4))
    result = compare(tmp_path / "a", tmp_path / "b", *ONE_SCENE)
    assert result.returncode == 1
    assert "main_window" in result.stdout
    assert "20개" in result.stdout  # 다른 픽셀 5 x 4
    assert "x=30..34" in result.stdout and "y=20..23" in result.stdout  # 다른 곳의 바운딩 박스


def test_compare_reports_separate_regions(tmp_path):
    write_scene(tmp_path / "a")
    write_scene(tmp_path / "b")
    image = QImage(str(tmp_path / "b" / "main_window.png"))
    for x, y in ((2, 3), (90, 70)):  # 멀리 떨어진 두 곳
        image.setPixelColor(x, y, QColor(255, 255, 255))
    assert image.save(str(tmp_path / "b" / "main_window.png"), "PNG")
    reseal(tmp_path / "b")
    result = compare(tmp_path / "a", tmp_path / "b", *ONE_SCENE)
    assert result.returncode == 1
    assert "2곳" in result.stdout and "x=2..2 y=3..3" in result.stdout and "x=90..90 y=70..70" in result.stdout


def reseal(folder, scene="main_window"):
    """손으로 바꾼 PNG·트리의 sha256을 meta에 다시 적음 (찍은 뒤 바뀐 파일로 걸리지 않고 내용 차이만 보게)."""
    meta_path = folder / f"{scene}.meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["png_sha256"] = sha256_of(folder / f"{scene}.png")
    meta["tree_sha256"] = sha256_of(folder / f"{scene}.tree.json")
    meta_path.write_text(json.dumps(meta), encoding="utf-8")


def test_compare_reports_size_change(tmp_path):
    write_scene(tmp_path / "a")
    write_scene(tmp_path / "b")
    small = QImage(60, 40, QImage.Format_ARGB32)
    small.fill(QColor(10, 20, 30))
    assert small.save(str(tmp_path / "b" / "main_window.png"), "PNG")
    reseal(tmp_path / "b")
    result = compare(tmp_path / "a", tmp_path / "b", *ONE_SCENE)
    assert result.returncode == 1
    assert "100x80" in result.stdout and "60x40" in result.stdout


def test_compare_reports_tree_difference_with_identical_pixels(tmp_path):
    write_scene(tmp_path / "a", tree=node("root", [node("title", text="재생: 대기", geometry=[1, 2, 30, 10])]))
    write_scene(tmp_path / "b", tree=node("root", [node("title", text="재생: 0 FPS", geometry=[1, 2, 31, 10]),
                                                   node("extra")]))
    result = compare(tmp_path / "a", tmp_path / "b", *ONE_SCENE)
    assert result.returncode == 1
    out = result.stdout
    assert "PNG 동일" in out and "PNG 바이트가 다름" not in out  # 그림은 같음 → 트리 차이만 보고
    assert "text" in out and "재생: 대기" in out and "재생: 0 FPS" in out
    assert "geometry" in out and "[1, 2, 30, 10]" in out and "[1, 2, 31, 10]" in out
    assert "QWidget#title" in out and "QWidget#extra" in out  # 바뀐 곳·새로 생긴 곳의 경로


def test_compare_reports_changed_dialogs(tmp_path):
    write_scene(tmp_path / "a", dialogs=[{"kind": "information", "title": "완료", "text": "3개"}])
    write_scene(tmp_path / "b", dialogs=[{"kind": "information", "title": "완료", "text": "4개"}])
    result = compare(tmp_path / "a", tmp_path / "b", *ONE_SCENE)
    assert result.returncode == 1
    assert "대화 상자" in result.stdout and "3개" in result.stdout and "4개" in result.stdout


def test_compare_reports_scene_missing_on_one_side(tmp_path):
    write_scene(tmp_path / "a", scene="ocr_review")
    write_scene(tmp_path / "a", scene="main_window")
    write_scene(tmp_path / "b", scene="main_window")
    result = compare(tmp_path / "a", tmp_path / "b", "--scene", "ocr_review", "--scene", "main_window")
    assert result.returncode == 1
    assert "== ocr_review: 다름" in result.stdout and "ocr_review.png이(가) 현재 폴더에 없음" in result.stdout
    assert "== main_window: 같음" in result.stdout


def test_compare_without_scene_names_requires_all_nine_scenes(tmp_path):
    write_all_scenes(tmp_path / "a")
    write_all_scenes(tmp_path / "b")
    result = compare(tmp_path / "a", tmp_path / "b")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "차이 없음: 9개 장면" in result.stdout

    for scene in ("wipe_ab", "ocr_review"):  # 두 폴더에서 같은 장면이 같이 빠짐 — 조용히 건너뛰면 안 됨
        for folder in ("a", "b"):
            for suffix in ("png", "tree.json", "meta.json"):
                (tmp_path / folder / f"{scene}.{suffix}").unlink()
    result = compare(tmp_path / "a", tmp_path / "b")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "== wipe_ab: 다름" in result.stdout and "== ocr_review: 다름" in result.stdout
    assert "wipe_ab.png이(가) 기준 폴더에 없음" in result.stdout and "wipe_ab.png이(가) 현재 폴더에 없음" in result.stdout
    assert "차이 있음: 2/9 장면 (ocr_review, wipe_ab)" in result.stdout


def test_compare_of_two_empty_folders_fails(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    result = compare(tmp_path / "a", tmp_path / "b")
    assert result.returncode == 1
    assert "차이 있음: 9/9 장면" in result.stdout


def test_compare_also_compares_extra_scenes_found_on_disk(tmp_path):
    write_all_scenes(tmp_path / "a")
    write_all_scenes(tmp_path / "b")
    write_scene(tmp_path / "a", scene="extra_scene")  # 고정된 장면 밖의 PNG는 한쪽에만 있어도 차이
    result = compare(tmp_path / "a", tmp_path / "b")
    assert result.returncode == 1
    assert "== extra_scene: 다름" in result.stdout and "extra_scene.png이(가) 현재 폴더에 없음" in result.stdout
    assert "차이 있음: 1/10 장면 (extra_scene)" in result.stdout


def test_compare_rejects_a_scene_without_the_completion_mark(tmp_path):
    write_scene(tmp_path / "a")
    write_scene(tmp_path / "b", complete=False)  # PNG·트리는 멀쩡하지만 찍기가 끝까지 성공했다는 표시가 없음
    result = compare(tmp_path / "a", tmp_path / "b", *ONE_SCENE)
    assert result.returncode == 1
    assert "현재 폴더의 main_window.meta.json에 완료 표시가 없음" in result.stdout

    (tmp_path / "b" / "main_window.meta.json").unlink()  # meta 자체가 없는 옛 형식·중간 실패도 같음
    result = compare(tmp_path / "a", tmp_path / "b", *ONE_SCENE)
    assert result.returncode == 1 and "main_window.meta.json이(가) 현재 폴더에 없음" in result.stdout


def test_compare_rejects_files_changed_after_capture(tmp_path):
    write_scene(tmp_path / "a")
    write_scene(tmp_path / "b")
    tree_path = tmp_path / "b" / "main_window.tree.json"
    tree_path.write_text(tree_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")  # 내용은 같아도 meta의 해시와 다름
    result = compare(tmp_path / "a", tmp_path / "b", *ONE_SCENE)
    assert result.returncode == 1
    assert "main_window.tree.json이(가) meta에 적힌 tree_sha256와 다름" in result.stdout


def test_compare_unknown_scene_or_missing_folder_is_a_usage_error(tmp_path):
    write_scene(tmp_path / "a")
    assert compare(tmp_path / "a", tmp_path / "no_such").returncode == 2
    assert run("capture", "--out", tmp_path / "x", "--scene", "no_such_scene").returncode == 2


def test_compare_notes_a_different_environment_without_failing(tmp_path):
    write_scene(tmp_path / "a", environment={**ENVIRONMENT, "qt": "5.15.14"}, media={"clip": "a"})
    write_scene(tmp_path / "b", environment={**ENVIRONMENT, "qt": "5.15.19"}, media={"clip": "b"})
    result = compare(tmp_path / "a", tmp_path / "b", *ONE_SCENE)
    assert result.returncode == 0, result.stdout + result.stderr  # 그림·트리가 같으면 통과, 환경은 알리기만
    assert "[주의]" in result.stdout and "qt" in result.stdout and "5.15.19" in result.stdout
    assert "합성 영상 파일이 다름" in result.stdout


def test_compare_limits_the_tree_lines_per_scene(tmp_path):
    many = [node(f"w{i}", text="before") for i in range(5)]
    changed = [node(f"w{i}", text="after") for i in range(5)]
    write_scene(tmp_path / "a", tree=node("root", many))
    write_scene(tmp_path / "b", tree=node("root", changed))
    result = compare(tmp_path / "a", tmp_path / "b", *ONE_SCENE, "--max-diff", 2)
    assert result.returncode == 1
    assert "트리: 5곳 다름" in result.stdout and "외 3곳" in result.stdout
    assert result.stdout.count("~ ") == 2


# ---------------------------------------------------------------- 저장 뒤에 실패한 장면


def test_scene_that_fails_after_saving_leaves_no_outputs_for_compare(tmp_path):
    """자식은 정리(창 닫기·뒤 스레드 기다림)보다 먼저 PNG·트리·meta를 쓴다. 정리에서 실패한 장면의 산출물이 남아 compare를
    통과하면 안 됨: capture는 종료 1, PNG·트리·meta는 지워지고 로그(실패 원인)만 남음."""
    root = tmp_path / "root"
    shutil.copytree(os.path.join(ROOT, "yesoncheck"), root / "yesoncheck", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(os.path.join(ROOT, "apted"), root / "apted", ignore=shutil.ignore_patterns("__pycache__"))
    with open(root / "yesoncheck" / "main_window.py", "a", encoding="utf-8") as fh:
        fh.write('\n\ndef _fail_when_closed(self):\n    raise RuntimeError("cleanup boom")\n\n\n'
                 "VideoPlayer.close = _fail_when_closed\n")  # 장면이 다 찍힌 뒤 창을 닫을 때 실패

    out = tmp_path / "out"
    result = run("capture", "--out", out, "--root", root, "--scene", "main_window")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "[실패] main_window" in result.stderr and "cleanup boom" in result.stderr
    assert sorted(path.name for path in out.iterdir()) == ["main_window.log"]  # 로그만 남음
    assert "cleanup boom" in (out / "main_window.log").read_text(encoding="utf-8")

    # 정상으로 찍은 폴더와 비교하면 이 장면의 결과가 없다는 차이
    write_scene(tmp_path / "good", scene="main_window")
    compared = compare(tmp_path / "good", out, *ONE_SCENE)
    assert compared.returncode == 1 and "main_window.png이(가) 현재 폴더에 없음" in compared.stdout


# ---------------------------------------------------------------- 도구 안의 부품 (작은 위젯으로 직접)


@pytest.fixture
def tool(monkeypatch):
    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # ci/__pycache__에 .pyc를 남기지 않음
    spec = importlib.util.spec_from_file_location("screenshot_check_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "FIXED_WAIT_S", 0.05)  # 작은 위젯이라 짧게
    monkeypatch.setattr(module, "GAP_S", 0.05)
    monkeypatch.setattr(module, "SETTLE_MAX_S", 0.6)
    return module


def test_settle_returns_once_two_consecutive_grabs_match(qapp, tool):
    label = QLabel("고정")
    label.resize(80, 30)
    label.show()
    image, info = tool.settle(qapp, label)
    sip.delete(label)
    assert not image.isNull() and (image.width(), image.height()) == (80, 30)
    assert info["rounds"] == 1 and info["consecutive_identical"] == 2 and info["fixed_wait_s"] == 0.05


class AlwaysChanging(QWidget):
    """그릴 때마다 다른 색으로 칠하는 위젯 — grab()이 부르는 paintEvent가 매번 다른 그림을 만듦 (타이머·이벤트 처리
    타이밍에 기대지 않으므로 플랫폼과 상관없이 settle의 연속 두 번 grab은 반드시 다름)."""

    def __init__(self):
        super().__init__()
        self.paints = 0

    def paintEvent(self, event):
        self.paints += 1
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self.paints % 250, (self.paints * 7) % 250, 100))
        painter.end()


def test_settle_fails_loudly_when_the_picture_keeps_changing(qapp, tool):
    widget = AlwaysChanging()
    widget.resize(80, 30)
    widget.show()
    try:
        with pytest.raises(RuntimeError, match=r"정착하지 않음.*x=0\.\.79 y=0\.\.29"):  # 바뀐 곳은 위젯 전체
            tool.settle(qapp, widget)
        assert widget.paints >= 4  # 시간이 다 되도록 되풀이해 찍었음 (처음 두 번에 포기하지 않음)
    finally:
        sip.delete(widget)


def test_tree_dump_does_not_depend_on_creation_order(qapp, tool):
    def build(order):
        root = QWidget()
        root.resize(200, 100)
        for name in order:
            label = QLabel(name, root)
            label.setObjectName(name)
            label.setGeometry("abc".index(name) * 50, 0, 40, 20)
        return root

    first, second = build("abc"), build("cba")  # 같은 자리에 만든 차례만 다름
    identity = tool.normalizer("/no/such/work")
    try:
        assert tool.dump_widget(first, identity) == tool.dump_widget(second, identity)
    finally:
        sip.delete(first)
        sip.delete(second)


def test_tree_dump_records_class_name_geometry_visibility_text_and_style_hash(qapp, tool):
    root = QWidget()
    root.resize(200, 100)
    label = QLabel("제목 /no/such/work/media/clip.mp4", root)
    label.setObjectName("title")
    label.setGeometry(5, 6, 70, 20)
    label.setStyleSheet("color: red;")
    try:
        tree = tool.dump_widget(root, tool.normalizer("/no/such/work"))
        (child,) = tree["children"]
        assert (child["class"], child["name"], child["geometry"], child["visible"]) == ("QLabel", "title", [5, 6, 70, 20], False)
        assert child["text"] == "제목 <TMP>/media/clip.mp4"  # 임시 폴더 경로는 고정 문자열로
        assert child["style_sha256"] == hashlib.sha256(b"color: red;").hexdigest()
        assert tree["style_sha256"] == ""  # 스타일시트가 없으면 빈 값
    finally:
        sip.delete(root)


def test_normalizer_hides_values_that_change_every_run(tool):
    normalize = tool.normalizer("/tmp/yc_work")
    assert normalize("ws://127.0.0.1:50321/?token=AbC_123-x 끝") == "ws://127.0.0.1:<PORT>/?token=<TOKEN> 끝"
    assert normalize(["/tmp/yc_work/home", {"k": "/tmp/yc_work/media/a.mp4"}, 3]) == ["<TMP>/home", {"k": "<TMP>/media/a.mp4"}, 3]


def test_normalizer_folds_the_screenshot_folder_whatever_the_home_prefix(tool):
    """Settings → 스크린샷 저장 폴더의 첫 줄은 기본 폴더 경로 — 장면마다 달라지는 임시 홈 앞부분(Windows의 '/'·'\\' 섞임 포함)과
    Mac에서 QStandardPaths가 주는 진짜 사진 폴더(사용자 이름)가 덤프에 남지 않아야 두 번 찍어도 같고 개인 경로도 안 샘."""
    first = tool.normalizer("C:\\Users\\RUNNER~1\\Temp\\yc_shots_aaaa\\main_window", locations=())
    second = tool.normalizer("C:\\Users\\RUNNER~1\\Temp\\yc_shots_bbbb\\main_window", locations=())
    line_a = ["C:/Users/RUNNER~1/Temp/yc_shots_aaaa/main_window/home/Downloads\\yesoncheck_screenshot"]
    line_b = ["C:/Users/RUNNER~1/Temp/yc_shots_bbbb/main_window/home/Downloads\\yesoncheck_screenshot"]
    assert first(line_a) == second(line_b) == ["<TMP>/home/Downloads\\yesoncheck_screenshot"]
    # 같은 글에서 폴더가 아닌 곳이 다르면 그대로 다름
    assert first(["<x>" + line_a[0]]) != second(["<y>" + line_b[0]])


def test_normalizer_folds_real_standard_locations_on_mac(tool):
    normalize = tool.normalizer("/tmp/yc_work", locations=("/Users/someone/Pictures", "/Users/someone/Downloads"))
    assert normalize({"actions": ["/Users/someone/Pictures/yesoncheck_screenshot"]}) == {"actions": ["<STD>/yesoncheck_screenshot"]}
    assert "someone" not in json.dumps(normalize(["/Users/someone/Downloads/x"]))
    assert normalize("/Users/other/Pictures/yesoncheck_screenshot") == "/Users/other/Pictures/yesoncheck_screenshot"


def test_normalizer_default_locations_hide_this_machines_pictures_and_downloads(tool):
    from PyQt5.QtCore import QStandardPaths

    for kind in (QStandardPaths.PicturesLocation, QStandardPaths.DownloadLocation):
        real = QStandardPaths.writableLocation(kind)
        if real:
            assert tool.normalizer("/tmp/yc_work")(real + "/yesoncheck_screenshot") == "<STD>/yesoncheck_screenshot"


def test_isolated_environment_check_takes_the_expected_language(tool, tmp_path, monkeypatch):
    """매뉴얼 그림 도구는 English 화면으로도 찍음 — 기대하는 화면 언어를 인자로(기본 ko: 이 도구의 장면들은 그대로 한국어)."""
    work = str(tmp_path)
    home = os.path.join(work, "home")
    os.makedirs(home)
    for key, value in {"QT_QPA_PLATFORM": "offscreen", "HOME": home, "USERPROFILE": home,
                       "YESONCHECK_CONFIG_DIR": os.path.join(work, "share", ".yesoncheck"),
                       "YESONCHECK_INSTANCES_DIR": os.path.join(work, "instances")}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("YESONCHECK_LANGUAGE", "en")
    tool.check_isolated_environment(work, "en")
    with pytest.raises(RuntimeError, match="YESONCHECK_LANGUAGE"):
        tool.check_isolated_environment(work)  # 기본은 ko
    monkeypatch.setenv("YESONCHECK_LANGUAGE", "ko")
    tool.check_isolated_environment(work)


# ---------------------------------------------------------------- 장면 자식의 하모니 막기 (끝 검토 I1)


def test_scene_child_blocks_this_machines_harmony_before_building_the_scene(tool, tmp_path, monkeypatch):
    """장면 자식에는 tests/conftest.py의 막이 없음 — 목록에 넣은 합성 영상(썸네일 모드 장면)은 하모니 이름 찾기 대상이라, 막지 않으면
    이 기계에 깔린 하모니를 찾고 1초 뒤 진짜 하모니 데이터베이스를 훑음. run_scene이 장면을 만들기 전에 막는지 — 프로세스를 띄우지
    않고 이 프로세스에서 run_scene을 부르되 QApplication·대화 상자 막기·장면은 대역, '이 기계에 하모니와 데이터베이스가 있는' 상태에서."""
    from PyQt5 import QtWidgets

    from yesoncheck import harmony_apps, harmony_scene

    drive = tmp_path / "machine_drive"
    (drive / harmony_scene.DB_FOLDER_NAME / "jobs").mkdir(parents=True)
    machine_db = str(drive / harmony_scene.DB_FOLDER_NAME)
    machine_app = harmony_apps.HarmonyApp("Harmony 99 Premium", (99,), "Premium", "/no/such/Harmony.app", "/no/such/dbu")
    monkeypatch.setattr(harmony_apps, "find_harmony_apps", lambda platform=None, roots=None: [machine_app])
    monkeypatch.setattr(harmony_scene, "MAC_DB_ROOT", machine_db)
    monkeypatch.setattr(harmony_scene, "DB_FOLDER_NAME", harmony_scene.DB_FOLDER_NAME)  # 막기가 바꾼 값을 시험 뒤 되돌림
    monkeypatch.setattr(harmony_scene.paths, "to_native", lambda mac_path: mac_path)  # 이 OS·마운트 맵에 기대지 않게

    def visible():
        apps = [harmony_apps.find_harmony_apps(platform) for platform in ("darwin", "win32")]
        roots = []
        for platform in ("darwin", "win32"):
            try:
                roots.append(harmony_scene.db_root(platform, drive_root=str(drive)))
            except harmony_scene.HarmonyDbMissing:
                roots.append(None)
        return apps, roots

    assert visible() == ([[machine_app], [machine_app]], [machine_db, machine_db])  # 막기 전: 이 기계의 것이 보임

    class Built(Exception):
        pass

    seen = []

    def build(ctx):
        seen.append(visible())
        raise Built  # 찍기·정리까지 가지 않음

    work = str(tmp_path / "work")
    home = os.path.join(work, "home")
    os.makedirs(home)
    for key, value in {"QT_QPA_PLATFORM": "offscreen", "HOME": home, "USERPROFILE": home, "YESONCHECK_LANGUAGE": "ko",
                       "YESONCHECK_CONFIG_DIR": os.path.join(work, "share", ".yesoncheck"),
                       "YESONCHECK_INSTANCES_DIR": os.path.join(work, "instances")}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sys, "path", list(sys.path))  # run_scene이 앞에 넣는 저장소 경로를 시험 뒤 되돌림
    monkeypatch.setattr(QtWidgets, "QApplication", lambda argv: SimpleNamespace(setCursorFlashTime=lambda ms: None))
    monkeypatch.setattr(tool, "install_dialog_guards", lambda: [])
    monkeypatch.setattr(tool, "SCENES", {"probe": tool.Scene(build, (), "막기 확인")})
    with pytest.raises(Built):
        tool.run_scene(SimpleNamespace(work=work, root=ROOT, scene="probe", out=str(tmp_path / "out")))
    assert seen == [([[], []], [None, None])]  # 장면을 만들 때: 깔린 하모니 없음, 데이터베이스 뿌리는 없는 곳 (Mac·Windows)


def test_harmony_block_leaves_a_checkout_without_the_harmony_modules_alone(tool, monkeypatch):
    """--root로 하모니 기능이 없는 옛 체크아웃을 찍을 때는 막을 것이 없음 — 모듈이 없다고 실패하지 않음."""
    import importlib.util as util

    from yesoncheck import harmony_apps, harmony_scene

    real_find_spec = util.find_spec
    monkeypatch.setattr(util, "find_spec", lambda name, *args: None if name.startswith("yesoncheck.harmony") else real_find_spec(name, *args))
    before = (harmony_apps.find_harmony_apps, harmony_scene.MAC_DB_ROOT, harmony_scene.DB_FOLDER_NAME)
    tool.isolate_harmony()
    assert (harmony_apps.find_harmony_apps, harmony_scene.MAC_DB_ROOT, harmony_scene.DB_FOLDER_NAME) == before
