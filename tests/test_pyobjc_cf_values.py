"""(Mac) 프레임워크에 넘기는 설정 사전은 순수 CF 값으로 — mac_pyobjc.cf_values (2026-12-04, 종료 충돌의 두 번째 얼굴).

왜: 파이썬 사전을 그대로 넘기면 PyObjC가 파이썬 값의 대리 객체(OC_PythonDictionary·OC_BuiltinPythonNumber)로 넘기고, 프레임워크는 그
사전을 쥐고 있다가 **자기 GCD 스레드에서 나중에**(픽셀 버퍼를 만들 때마다) 값을 읽음 — 읽을 때마다 GIL이 필요해 인터프리터 정리 중이면
CPython이 그 스레드를 pthread_exit로 끝내고 dispatch 큐 안이라 프로세스가 죽음(CI Apple Silicon — com.apple.coremedia.sharedRootQueue
스레드의 -[OC_PythonNumber intValue] → PyGILState_Ensure → pthread_exit). 파이썬 스레드를 기다리는 것(app.finish_native_threads)으로는 막지 못함.
"""

import ast
import pathlib
import sys
import warnings

import pytest

PACKAGE = pathlib.Path(__file__).resolve().parents[1] / "yesoncheck"
# 프레임워크가 호출 뒤에도 쥐는 설정 사전을 받는 선택자 → 사전 인자의 자리(0부터)
SETTINGS_SELECTORS = {
    "assetReaderTrackOutputWithTrack_outputSettings_": 1,
    "initWithPixelBufferAttributes_": 0,
    "URLAssetWithURL_options_": 1,
}


def _is_cf_values_call(node):
    return isinstance(node, ast.Call) and ast.unparse(node.func).split(".")[-1] == "cf_values"


def _settings_arguments():
    """(파일 이름, 줄, 선택자, 인자 노드, 그 함수 안에서 그 이름에 묶인 값들)."""
    found = []
    for path in sorted(PACKAGE.glob("*.py")):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            bound = {}
            for node in ast.walk(function):
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            bound.setdefault(target.id, []).append(node.value)
            for node in ast.walk(function):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr in SETTINGS_SELECTORS and len(node.args) > SETTINGS_SELECTORS[node.func.attr]):
                    arg = node.args[SETTINGS_SELECTORS[node.func.attr]]
                    values = bound.get(arg.id, []) if isinstance(arg, ast.Name) else []
                    found.append((path.name, node.lineno, node.func.attr, arg, values))
    return found


def _raw_settings(found):
    """cf_values를 거치지 않은 사전 인자(None은 괜찮음) → 글 목록."""
    bad = []
    for name, line, selector, arg, values in found:
        if isinstance(arg, ast.Constant) and arg.value is None:
            continue
        if _is_cf_values_call(arg):
            continue
        if isinstance(arg, ast.Name) and values and all(_is_cf_values_call(value) for value in values):
            continue
        bad.append(f"{name}:{line} {selector}({ast.unparse(arg)})")
    return bad


def test_every_settings_argument_goes_through_cf_values():
    """구조(PyObjC 없이 — 모든 플랫폼): 위 선택자들의 사전 인자는 cf_values(...)의 결과이거나(바로 또는 그 함수 안에서 그것에만 묶인 이름) None.
    깨지는 변경: 사전 리터럴·사전에 묶인 이름을 그대로 넘김 — 프레임워크 스레드가 파이썬 대리 값을 읽게 됨."""
    found = _settings_arguments()
    assert {selector for _, _, selector, _, _ in found} == set(SETTINGS_SELECTORS), found  # 스캔이 선택자마다 자리를 봄
    bad = _raw_settings(found)
    assert not bad, f"cf_values를 거치지 않은 설정 사전: {bad}"


def test_structure_check_catches_a_raw_dict(tmp_path, monkeypatch):
    """규칙 자체의 점검: 사전 리터럴·사전에 묶인 이름은 걸리고, cf_values·None은 통과."""
    source = ("def f(AVF, track, Q, cf_values, fw):\n"
              "    settings = {Q.k: 1}\n"
              "    AVF.AVAssetReaderTrackOutput.assetReaderTrackOutputWithTrack_outputSettings_(track, settings)\n"
              "    AVF.AVURLAsset.URLAssetWithURL_options_(1, {Q.k: True})\n"
              "    AVF.AVURLAsset.URLAssetWithURL_options_(1, None)\n"
              "    good = cf_values(fw.Foundation, {Q.k: 1})\n"
              "    AVF.AVPlayerItemVideoOutput.alloc().initWithPixelBufferAttributes_(good)\n")
    (tmp_path / "fake.py").write_text(source, encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "PACKAGE", tmp_path)
    bad = _raw_settings(_settings_arguments())
    assert [entry.split(" ")[1].split("(")[0] for entry in bad] == [
        "assetReaderTrackOutputWithTrack_outputSettings_", "URLAssetWithURL_options_"], bad


# ---------------------------------------------------------------- 진짜 PyObjC


def _class_names(foundation, values):
    """값 목록(NSArray)의 Objective-C 클래스 이름 — KVC(className)로 읽음 (파이썬으로 꺼내면 다시 변환돼 클래스가 바뀜)."""
    return sorted(str(name) for name in values.valueForKey_("className"))


def test_cf_values_gives_pure_cf_values():
    pytest.importorskip("AVFoundation")
    import Foundation
    import Quartz

    from yesoncheck import mac_pyobjc

    settings = {Quartz.kCVPixelBufferPixelFormatTypeKey: Quartz.kCVPixelFormatType_32BGRA, Quartz.kCVPixelBufferIOSurfacePropertiesKey: {}}
    raw = Foundation.NSDictionary.dictionaryWithDictionary_(settings)
    assert any(name.startswith("OC_") for name in _class_names(Foundation, raw.allValues()))  # 고치기 전의 모습 — 대리 값
    copied = mac_pyobjc.cf_values(Foundation, settings)
    names = _class_names(Foundation, copied.allValues())
    assert not [name for name in names if name.startswith("OC_")], names
    inner = copied[Quartz.kCVPixelBufferIOSurfacePropertiesKey]
    assert isinstance(inner, Foundation.NSDictionary) and not isinstance(inner, dict)
    assert int(copied[Quartz.kCVPixelBufferPixelFormatTypeKey]) == Quartz.kCVPixelFormatType_32BGRA  # 뜻은 그대로
    assert len(inner) == 0 and len(copied) == 2
    options = mac_pyobjc.cf_values(Foundation, {"AVURLAssetPreferPreciseDurationAndTimingKey": True})
    assert _class_names(Foundation, options.allValues()) == ["__NSCFBoolean"]
    assert bool(options["AVURLAssetPreferPreciseDurationAndTimingKey"]) is True


def test_cf_values_fails_loudly_on_a_non_plist_value():
    pytest.importorskip("AVFoundation")
    import Foundation

    from yesoncheck import mac_pyobjc

    class Thing:
        pass

    with pytest.raises(ValueError, match="Thing"):
        mac_pyobjc.cf_values(Foundation, {"x": Thing()})


def test_reader_output_holds_pure_cf_settings():
    """진짜 객체가 쥔 설정: 네이티브 캡처의 트랙 출력(_start_reader — 캡처가 리더를 띄우는 그 함수)의 outputSettings 값에 OC_가 없음."""
    pytest.importorskip("AVFoundation")
    from yesoncheck import mac_decoder_warmup, mac_native_source

    fw = mac_native_source.frameworks()
    probe = mac_decoder_warmup.clip_probe()
    movie = mac_native_source._Movie(fw, mac_decoder_warmup.clip_path(), probe.r, probe=probe)
    reader, output = mac_native_source._start_reader(fw, movie, 0)
    try:
        held = output.outputSettings()
        # 대리 값이면 PyObjC가 원래 파이썬 dict를 되돌려 줌 — 출력이 쥔 것이 파이썬 사전의 대리(OC_PythonDictionary)라는 뜻
        assert not isinstance(held, dict), f"트랙 출력이 파이썬 사전의 대리를 쥐고 있음: {held!r}"
        names =_class_names(fw.Foundation, held.allValues()) + _class_names(fw.Foundation, fw.Foundation.NSArray.arrayWithObject_(held))
        assert not [name for name in names if name.startswith("OC_")], names
    finally:
        reader.cancelReading()
