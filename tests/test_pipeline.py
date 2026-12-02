"""画面に依存しない処理のテスト: pipeline（検出・適用）、batch（1ファイル処理・報告）、cli、worker"""

import io
import threading
import time

import numpy as np
import pytest
from PIL import Image  # GIF のテスト画像を作るために使用（Qt は GIF を書き出せない）
from PySide6.QtGui import QImage

from mosaic_editor import batch, cli
from mosaic_editor.auto_detect import DEFAULT_TARGET_LABELS, LABEL_GROUPS, DetectorUnavailableError, labels_for_groups
from mosaic_editor.geometry import DetectionBox
from mosaic_editor.image_processor import qimage_to_ndarray
from mosaic_editor.modes import EffectMode
from mosaic_editor.pipeline import (
    DetectSettings,
    apply_boxes,
    auto_effect_size,
    detect_boxes,
    is_noop_effect,
)
from mosaic_editor.worker import run_in_thread
from tests.gui_helpers import FakeDetector, RaisingDetector, _gradient_image, _raw

HIT = [_raw("penis", 0.9, (50, 60, 40, 30))]
PLAIN = DetectSettings()  # 四角・余白なし・既定の対象


# ---------------- pipeline ----------------


@pytest.mark.parametrize(
    "size, expected",
    [((80, 80), 2), ((200, 150), 2), ((201, 10), 3), ((1300, 1000), 13), ((1000, 1301), 14), ((20000, 10), 100)],
)
def test_auto_effect_size_is_one_percent_with_floor_of_two(size, expected):
    assert auto_effect_size(*size) == expected


def test_one_pixel_mosaic_is_a_noop_but_one_pixel_blur_is_not():
    assert is_noop_effect(EffectMode.PIXELATE, 1)
    assert not is_noop_effect(EffectMode.PIXELATE, 2)
    assert not is_noop_effect(EffectMode.BLUR, 1)


def test_default_label_groups_match_default_target_labels():
    defaults = [key for key, _title, _labels, default in LABEL_GROUPS if default]
    assert labels_for_groups(defaults) == DEFAULT_TARGET_LABELS
    assert "nipple_f" in labels_for_groups(["breast"])
    assert labels_for_groups([]) == frozenset()


def test_apply_boxes_changes_only_inside_and_keeps_input(qapp):
    arr = qimage_to_ndarray(_gradient_image())
    original = arr.copy()
    boxes = [DetectionBox(50, 60, 40, 30), DetectionBox.from_center(150, 150, 60, 12, 30.0)]
    out = apply_boxes(arr, boxes, EffectMode.PIXELATE, 8)

    assert np.array_equal(arr, original)  # 入力は変更しない
    assert not np.array_equal(out[60:90, 50:90], original[60:90, 50:90])
    assert not np.array_equal(out[140:160, 130:170], original[140:160, 130:170])
    assert np.array_equal(out[0:40, 0:200], original[0:40, 0:200])


def test_detect_boxes_filters_by_selected_labels(qapp):
    arr = qimage_to_ndarray(_gradient_image())
    detector = FakeDetector([_raw("penis", 0.9, (10, 10, 30, 30)), _raw("nipple_f", 0.9, (100, 100, 30, 30))])

    boxes, errors = detect_boxes(arr, detector, PLAIN)
    assert [b.label for b in boxes] == ["penis"] and errors == []

    with_breast = DetectSettings(labels=labels_for_groups(["male", "breast"]))
    boxes, _ = detect_boxes(arr, detector, with_breast)
    assert sorted(b.label for b in boxes) == ["nipple_f", "penis"]


# ---------------- batch ----------------


def _save(path, size=200):
    assert _gradient_image(size).save(str(path))
    return path


def test_process_file_saves_mosaic_with_auto_size(qapp, tmp_path):
    src = _save(tmp_path / "a.png", 400)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    count, output = batch.process_file(str(src), str(out_dir), FakeDetector(HIT), PLAIN, EffectMode.PIXELATE)

    assert count == 1 and output == str(out_dir / "a.png")
    before = qimage_to_ndarray(QImage(str(src)))
    after = qimage_to_ndarray(QImage(output))
    assert not np.array_equal(before[60:90, 50:90], after[60:90, 50:90])
    # 400px の画像は 4px のブロックになる: 枠内の最初のブロック (4x4) は単色
    assert len(np.unique(after[60:64, 50:54].reshape(-1, 4), axis=0)) == 1


def test_process_file_mosaics_small_images_too(qapp, tmp_path):
    """長辺100px以下でも（以前は 1px = 無加工だった）必ず加工される"""
    src = _save(tmp_path / "small.png", 80)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    detector = FakeDetector([_raw("penis", 0.9, (10, 10, 40, 40))])
    count, output = batch.process_file(str(src), str(out_dir), detector, PLAIN, EffectMode.PIXELATE)
    assert count == 1
    assert not np.array_equal(qimage_to_ndarray(QImage(str(src))), qimage_to_ndarray(QImage(output)))


def test_process_file_copies_original_when_nothing_detected(qapp, tmp_path):
    src = _save(tmp_path / "a.png")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    count, output = batch.process_file(str(src), str(out_dir), FakeDetector([]), PLAIN, EffectMode.PIXELATE)
    assert count == 0 and (out_dir / "a.png").read_bytes() == src.read_bytes()


def test_process_file_writes_png_for_gif_and_reports_it(qapp, tmp_path):
    """GIF は書き出せないので PNG で保存し、報告に載せる"""
    src = tmp_path / "anim.gif"
    Image.fromarray(qimage_to_ndarray(_gradient_image())[:, :, :3]).save(str(src))
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    count, output = batch.process_file(str(src), str(out_dir), FakeDetector(HIT), PLAIN, EffectMode.PIXELATE)
    assert count == 1 and output == str(out_dir / "anim.png") and (out_dir / "anim.png").exists()

    result = batch.BatchResult(total=1)
    result.record(str(src), count, output)
    result.processed = 1
    _title, text, details, _status = batch.build_report(result, str(out_dir), in_place=False)
    assert "anim.gif → anim.png" in text and "anim.gif → anim.png" in details


def test_process_file_raises_for_unreadable_file(qapp, tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"x")
    with pytest.raises(OSError):
        batch.process_file(str(bad), str(tmp_path), FakeDetector(HIT), PLAIN, EffectMode.PIXELATE)


def test_existing_outputs_lists_files_that_would_be_overwritten(tmp_path):
    folder = tmp_path / "pics"
    out_dir = folder / "pics_mosaic"
    out_dir.mkdir(parents=True)
    targets = [str(folder / "a.png"), str(folder / "b.png")]
    assert batch.existing_outputs(targets, str(out_dir)) == []
    (out_dir / "b.png").write_bytes(b"x")
    assert batch.existing_outputs(targets, str(out_dir)) == [str(out_dir / "b.png")]
    # 出力フォルダ内での再実行（対象ファイル自身）は数えない
    assert batch.existing_outputs([str(out_dir / "b.png")], str(out_dir)) == []


# ---------------- cli ----------------


def test_cli_processes_folder_into_mosaic_dir(qapp, tmp_path):
    folder = tmp_path / "pics"
    folder.mkdir()
    _save(folder / "a.png")
    _save(folder / "b.png")
    out = io.StringIO()

    code = cli.main([str(folder), "--shape", "none"], detector=FakeDetector(HIT), out=out)
    assert code == cli.EXIT_OK
    assert sorted(p.name for p in (folder / "pics_mosaic").iterdir()) == ["a.png", "b.png"]
    assert "モザイク処理して保存: 2 枚" in out.getvalue()

    # 2回目は上書きになるので、--overwrite なしでは実行しない
    assert cli.main([str(folder), "--shape", "none"], detector=FakeDetector(HIT), out=io.StringIO()) == cli.EXIT_USAGE
    assert cli.main([str(folder), "--shape", "none", "--overwrite"], detector=FakeDetector(HIT), out=io.StringIO()) == cli.EXIT_OK


def test_cli_reports_unavailable_detector_and_bad_arguments(qapp, tmp_path):
    folder = tmp_path / "pics"
    folder.mkdir()
    _save(folder / "a.png")
    detector = RaisingDetector(DetectorUnavailableError("モデルがありません"))
    out = io.StringIO()
    assert cli.main([str(folder)], detector=detector, out=out) == cli.EXIT_UNAVAILABLE
    assert "モデルがありません" in out.getvalue()
    assert cli.main([str(tmp_path / "missing")], detector=FakeDetector(HIT), out=io.StringIO()) == cli.EXIT_USAGE
    assert cli.main([str(folder), "--targets", ""], detector=FakeDetector(HIT), out=io.StringIO()) == cli.EXIT_USAGE


# ---------------- worker ----------------


def test_run_in_thread_returns_value_from_another_thread(qapp):
    main_thread = threading.current_thread()
    assert run_in_thread(lambda: threading.current_thread() is not main_thread) is True


def test_run_in_thread_waits_for_slow_work_and_reraises(qapp):
    def slow():
        time.sleep(0.15)  # イベントループを回して待つ経路
        return 42

    assert run_in_thread(slow, block_input=True) == 42

    def boom():
        time.sleep(0.05)
        raise ValueError("失敗")

    with pytest.raises(ValueError, match="失敗"):
        run_in_thread(boom)
