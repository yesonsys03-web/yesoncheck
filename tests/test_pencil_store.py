"""주석 저장소의 펜슬 종류 — 읽을 때 검사, id로 획 더하기·빼기, has_pencil."""

import json
import os

import pytest

from yesoncheck import frame_annotations as fa
from yesoncheck import pencil_strokes as ps


def rect(item_id="r1"):
    return {"type": "rect", "id": item_id, "norm_x1": .1, "norm_y1": .1, "norm_x2": .2, "norm_y2": .2}


def new_store(tmp_path):
    s = fa.FrameAnnotationStore()
    s.set_video(str(tmp_path / "scene.mov"), 24.0)
    return s


def ann_path(tmp_path):
    return fa.annotation_file_path(str(tmp_path / "scene.mov"))


def write_annotation_file(tmp_path, items, frame=0):
    path = ann_path(tmp_path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = {"video_path": str(tmp_path / "scene.mov"), "fps": 24.0,
            "annotations": {str(frame): items}, "deleted_ids": []}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)


def read_json(tmp_path):
    with open(ann_path(tmp_path), encoding="utf-8") as fh:
        return json.load(fh)


def load_fresh(store):
    """디스크에서 새 저장소로 읽어 {id: 항목}."""
    other = fa.FrameAnnotationStore()
    other.set_video(store.video_path, 24.0)
    assert other.load()
    return {i["id"]: i for items in other.annotations.values() for i in items}


@pytest.fixture
def store(tmp_path):
    return new_store(tmp_path)


def test_pencil_is_a_known_type():
    assert "pencil" in fa.ANNOTATION_TYPES


def test_append_and_pop_by_id_with_bounds(store):
    store.add(3, ps.new_pencil_item("0,0 100,100", "#ff3333", 3, "p1"))
    assert store.append_pencil_stroke("p1", "65535,65535") == 2
    _, found = store.find_item_by_id("p1")
    assert found["strokes"] == ["0,0 100,100", "65535,65535"] and found["norm_x2"] == 1.0
    assert store.pop_pencil_stroke("p1") == 1 and store.pop_pencil_stroke("p1") == 0
    assert store.find_item_by_id("p1") == (None, None)
    assert store.append_pencil_stroke("p1", "1,1") is None and store.pop_pencil_stroke("p1") is None


def test_append_to_non_pencil_is_a_bug(store):
    store.add(0, rect())
    with pytest.raises(ValueError):
        store.append_pencil_stroke("r1", "1,1")
    with pytest.raises(ValueError):
        store.pop_pencil_stroke("r1")


def test_has_pencil_tracks_every_change(store, tmp_path):
    def scan():
        return any(i.get("type") == "pencil" for items in store.annotations.values() for i in items)

    def check():
        assert store.has_pencil() is scan()

    check()
    store.add(1, ps.new_pencil_item("1,1", "#ff3333", 3, "p1"))
    assert store.has_pencil() is True
    store.add(2, ps.new_pencil_item("2,2", "#ff3333", 3, "p2"))
    check()
    store.remove_by_id("p1")
    assert store.has_pencil() is True
    store.clear_visible_on_frame(2)
    assert store.has_pencil() is False
    store.add(1, ps.new_pencil_item("1,1 2,2", "#ff3333", 3, "p3"))
    store.append_pencil_stroke("p3", "3,3")
    assert store.pop_pencil_stroke("p3") == 1 and store.pop_pencil_stroke("p3") == 0
    check()
    assert store.has_pencil() is False
    store.add(1, ps.new_pencil_item("1,1", "#ff3333", 3, "p4"))
    store.save()
    check()
    assert store.has_pencil() is True
    other = new_store(tmp_path)
    assert other.has_pencil() is False
    assert other.load()
    assert other.has_pencil() is True
    other.set_video(str(tmp_path / "other.mov"), 24.0)
    assert other.has_pencil() is False
    store.clear()
    assert store.has_pencil() is False


def test_append_works_after_save_replaced_objects(store):
    store.add(0, ps.new_pencil_item("1,1", "#ff3333", 3, "p1"))
    store.save()
    store.add(5, rect())
    _, before = store.find_item_by_id("p1")
    store.save()  # p1은 바뀌지 않아 디스크의 새 객체로 바뀜
    _, after = store.find_item_by_id("p1")
    assert after is not before
    assert store.append_pencil_stroke("p1", "2,2") == 2
    store.save()
    assert load_fresh(store)["p1"]["strokes"] == ["1,1", "2,2"]


@pytest.mark.parametrize("strokes", ["1,2", ["1,2", ""], ["1,2,3,4"], ["70000,1"], [5]])
def test_bad_strokes_make_the_file_unreadable(tmp_path, strokes):
    write_annotation_file(tmp_path, [{"type": "pencil", "id": "p", "strokes": strokes}])
    with pytest.raises(fa.AnnotationFileError) as info:
        new_store(tmp_path).load()
    assert isinstance(info.value.__cause__, ValueError)


def test_missing_strokes_is_unreadable_but_empty_list_is_kept(tmp_path):
    write_annotation_file(tmp_path, [{"type": "pencil", "id": "p"}])
    with pytest.raises(fa.AnnotationFileError):
        new_store(tmp_path).load()
    write_annotation_file(tmp_path, [{"type": "pencil", "id": "p", "strokes": []}])
    store = new_store(tmp_path)
    assert store.load()
    _, item = store.find_item_by_id("p")
    assert item["strokes"] == []


def test_more_than_the_writer_limit_is_still_read(tmp_path):
    strokes = ["1,1"] * (ps.PENCIL_MAX_STROKES + 5)
    write_annotation_file(tmp_path, [{"type": "pencil", "id": "p", "strokes": strokes}])
    store = new_store(tmp_path)
    assert store.load()
    assert store.find_item_by_id("p")[1]["strokes"] == strokes


def test_pressure_values_survive_load_and_save(tmp_path):
    write_annotation_file(tmp_path, [{"type": "pencil", "id": "p", "strokes": ["1,2,300 3,4,310"],
                                      "color": "#ff3333", "stroke_width": 3}])
    store = new_store(tmp_path)
    assert store.load()
    store.add(0, rect())
    store.save()
    assert read_json(tmp_path)["annotations"]["0"][0]["strokes"] == ["1,2,300 3,4,310"]


def test_pencil_is_never_picked_for_editing(store):
    store.add(0, ps.new_pencil_item("0,0 65535,65535", "#ff3333", 3, "p1"))
    assert store.find_edit_candidate(0, 0.5, 0.5) == (None, None)
    assert store.find_at_point(0, 0.5, 0.5) is None
    assert fa.FrameAnnotationStore.find_edit_target(store.find_item_by_id("p1")[1], 0.5, 0.5) is None


def test_pencil_unaware_read_merge_save_keeps_strokes(tmp_path, monkeypatch):
    """2.5.1처럼 펜슬을 모르는 길(검사 없는 읽기)로 읽고 다른 항목을 더해 저장해도 펜슬 항목은 글자 그대로."""
    monkeypatch.setattr(fa, "_check_pencil_item", lambda item, path: None)
    original = {"type": "pencil", "id": "p", "color": "#ff3333", "stroke_width": 3, "start_frame": 2,
                "end_frame": 2, "strokes": ["1,2 3,4", "5,6,7"], "norm_x1": 0.0, "norm_y1": 0.0,
                "norm_x2": 0.1, "norm_y2": 0.1}
    write_annotation_file(tmp_path, [original], frame=2)
    store = new_store(tmp_path)
    assert store.load()
    store.add(4, rect())
    store.save()
    assert read_json(tmp_path)["annotations"]["2"] == [original]


def test_unknown_type_with_strokes_round_trips_untouched(tmp_path):
    """미래의 다른 종류도 읽기·합치기·저장에서 그대로 (strokes 검사 없음)."""
    original = {"type": "pencil2", "id": "q", "color": "#ff3333", "stroke_width": 3, "start_frame": 1,
                "end_frame": 1, "strokes": "not-a-list", "norm_x1": 0.0, "norm_y1": 0.0,
                "norm_x2": 0.5, "norm_y2": 0.5}
    write_annotation_file(tmp_path, [original], frame=1)
    store = new_store(tmp_path)
    assert store.load()
    store.add(4, rect())
    store.save()
    assert read_json(tmp_path)["annotations"]["1"] == [original]


def _count_parses(monkeypatch):
    calls = []
    real = ps.parse_stroke

    def counting(text):
        calls.append(text)
        return real(text)

    monkeypatch.setattr(ps, "parse_stroke", counting)  # frame_annotations·pencil_strokes 모두 모듈 속성으로 부름
    return calls


def _note(store, count):
    strokes = [f"{i * 100},{i * 50} {i * 100 + 40},{i * 50 + 30}" for i in range(count)]
    item = ps.new_pencil_item(strokes[0], "#ff3333", 3, "p1")
    item["strokes"] = strokes
    ps.apply_bounds(item)
    store.add(0, item)


def test_append_parses_only_the_new_stroke(store, monkeypatch):
    counts = []
    for size in (10, 100):
        s = fa.FrameAnnotationStore()
        s.set_video(store.video_path, 24.0)
        _note(s, size)
        calls = _count_parses(monkeypatch)
        assert s.append_pencil_stroke("p1", "5000,5000 60000,60000") == size + 1
        counts.append(len(calls))
        monkeypatch.undo()
    assert counts[0] == counts[1] and counts[1] <= 3


def test_append_bounds_match_full_recompute_after_many_appends(store):
    import random
    rng = random.Random(3)
    store.add(0, ps.new_pencil_item("30000,30000", "#ff3333", 3, "p1"))
    for _ in range(40):
        pts = " ".join(f"{rng.randint(0, 65535)},{rng.randint(0, 65535)}" for _ in range(rng.randint(1, 6)))
        store.append_pencil_stroke("p1", pts)
        _, item = store.find_item_by_id("p1")
        expected = {"strokes": list(item["strokes"])}
        ps.apply_bounds(expected)
        for key in ("norm_x1", "norm_y1", "norm_x2", "norm_y2"):
            assert item[key] == expected[key]


# ---------------------------------------------------------------- 낡은 사본의 굵기·범위 고침이 다른 창의 획을 되돌리지 않음 (최종 리뷰 F5)


def _stroke(i):
    return f"{100 + i * 10},{200 + i} {300 + i * 10},{400 + i}"


def _strokes_of(store, note_id="p1"):
    return store.find_item_by_id(note_id)[1]["strokes"]


def test_stale_style_change_keeps_strokes_written_since(tmp_path):
    """A가 10획 저장 → B가 읽음 → A가 30획 더해 저장(40) → B가 그 메모의 굵기를 바꿔 저장: 파일은 40획 + 새 굵기, A의 다음 저장 뒤 A도 40획."""
    a = new_store(tmp_path)
    a.add(0, ps.new_pencil_item(_stroke(0), "#ff3333", 3, "p1"))
    for i in range(1, 10):
        a.append_pencil_stroke("p1", _stroke(i))
    a.save()
    b = new_store(tmp_path)
    assert b.load()
    for i in range(10, 40):
        a.append_pencil_stroke("p1", _stroke(i))
    a.save()
    assert len(load_fresh(a)["p1"]["strokes"]) == 40
    assert b.update_by_id("p1", {"stroke_width": 9, "end_frame": 4})
    b.save()
    on_disk = load_fresh(a)["p1"]
    assert len(on_disk["strokes"]) == 40 and on_disk["stroke_width"] == 9 and on_disk["end_frame"] == 4
    expected_bounds = {"strokes": list(on_disk["strokes"])}
    ps.apply_bounds(expected_bounds)
    assert all(on_disk[k] == expected_bounds[k] for k in ("norm_x1", "norm_y1", "norm_x2", "norm_y2"))
    assert len(_strokes_of(b)) == 40  # B의 메모리도 합친 결과
    a.save()
    assert len(_strokes_of(a)) == 40 and a.find_item_by_id("p1")[1]["stroke_width"] == 9


def test_writer_that_changed_strokes_keeps_its_whole_item(tmp_path):
    """반대 방향: B의 굵기 변경이 먼저 저장되고, A는 그동안 획을 더함 → A의 저장은 A의 항목 통째 (지금 규칙)."""
    a = new_store(tmp_path)
    a.add(0, ps.new_pencil_item(_stroke(0), "#ff3333", 3, "p1"))
    a.save()
    b = new_store(tmp_path)
    assert b.load()
    b.update_by_id("p1", {"stroke_width": 9})
    b.save()
    a.append_pencil_stroke("p1", _stroke(1))
    a.save()
    on_disk = load_fresh(a)["p1"]
    assert len(on_disk["strokes"]) == 2 and on_disk["stroke_width"] == 3


def test_stale_style_change_of_a_deleted_note_stays_deleted(tmp_path):
    a = new_store(tmp_path)
    a.add(0, ps.new_pencil_item(_stroke(0), "#ff3333", 3, "p1"))
    a.save()
    b = new_store(tmp_path)
    assert b.load()
    assert a.remove_by_id("p1")
    a.save()
    b.update_by_id("p1", {"stroke_width": 9})
    b.save()
    assert "p1" not in load_fresh(a)


def test_merge_keeps_disk_strokes_without_touching_inputs():
    base_item = {"type": "pencil", "id": "p1", "stroke_width": 3, "strokes": ["1,1"], "norm_x1": 0.0, "norm_y1": 0.0,
                 "norm_x2": 0.1, "norm_y2": 0.1}
    disk_item = dict(base_item, strokes=["1,1", "9,9"], norm_x2=0.5)
    local_item = dict(base_item, stroke_width=9)
    disk, base, local = {"p1": (0, disk_item)}, {"p1": (0, dict(base_item))}, {"p1": (0, local_item)}
    snapshot = repr((disk, base, local))
    result, _deleted = fa.merge_annotations(disk, set(), base, local)
    assert repr((disk, base, local)) == snapshot
    frame, merged = result["p1"]
    assert frame == 0 and merged["strokes"] == ["1,1", "9,9"] and merged["norm_x2"] == 0.5 and merged["stroke_width"] == 9
    assert merged is not local_item and merged is not disk_item
