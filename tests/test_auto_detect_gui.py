"""
自動検出のGUIテスト (test_auto_detect_gui.py)
偽の検出器を注入し、候補表示・一括適用・履歴・右クリック削除・手動操作との共存を検証します。
設定の隔離とダイアログのモック、検出テスト用の win は conftest.py にあります。
"""

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from mosaic_editor import pipeline as pipeline_module
from mosaic_editor import window_auto as window_auto_module
from mosaic_editor.auto_detect import AnimeCensorDetector, DetectorUnavailableError, NudeNetDetector
from mosaic_editor.image_processor import qimage_to_ndarray
from mosaic_editor.main_window import MainWindow
from tests.gui_helpers import FakeDetector, RaisingDetector, _gradient_image, _raw


def test_auto_detect_shows_candidates_without_changing_image(win):
    original = win.canvas.get_current_image()
    win._detector = FakeDetector(
        [
            _raw("FEMALE_GENITALIA_EXPOSED", 0.90, (50, 60, 40, 30)),
            _raw("FACE_FEMALE", 0.99, (10, 10, 30, 30)),  # 対象外
            _raw("MALE_GENITALIA_EXPOSED", 0.05, (120, 120, 20, 20)),  # 信頼度不足
        ]
    )

    win.auto_detect()

    assert win._detector.calls == 1
    assert win.canvas.candidate_count() == 1
    box = win.canvas.candidate_boxes()[0]
    assert (box.x, box.y, box.w, box.h) == (50, 60, 40, 30)
    # 検出だけでは画像も履歴も変わらない
    assert win.canvas.get_current_image() == original
    assert not win.history.can_undo()
    assert win.act_apply_candidates.isEnabled()


def test_default_margin_expands_candidates(win):
    win.spin_detect_margin.setValue(25)
    win._detector = FakeDetector([_raw("ANUS_EXPOSED", 0.8, (100, 100, 40, 40))])

    win.auto_detect()

    box = win.canvas.candidate_boxes()[0]
    assert (box.x, box.y, box.w, box.h) == (90, 90, 60, 60)


def test_apply_candidates_is_one_history_step_and_undoable(win):
    before = qimage_to_ndarray(win.canvas.get_current_image())
    win._detector = FakeDetector(
        [
            _raw("FEMALE_GENITALIA_EXPOSED", 0.9, (50, 60, 40, 30)),
            _raw("ANUS_EXPOSED", 0.8, (120, 130, 30, 30)),
        ]
    )
    win.slider_intensity.setValue(10)
    win.auto_detect()
    assert win.canvas.candidate_count() == 2

    win.apply_candidates()

    after = qimage_to_ndarray(win.canvas.get_current_image())
    assert win.canvas.candidate_count() == 0
    assert not win.act_apply_candidates.isEnabled()
    assert win.lbl_status_msg.text().startswith("自動検出モザイク (2箇所")

    # 検出領域の内側だけが変わり、外側は元のまま
    changed = np.any(before != after, axis=2)
    assert changed[60:90, 50:90].any()
    assert changed[130:160, 120:150].any()
    inside = np.zeros(changed.shape, dtype=bool)
    inside[60:90, 50:90] = True
    inside[130:160, 120:150] = True
    assert not changed[~inside].any()

    # 2箇所まとめて履歴は1ステップ → 1回のUndoで元に戻る
    win.undo()
    assert np.array_equal(qimage_to_ndarray(win.canvas.get_current_image()), before)
    assert not win.history.can_undo()


def test_apply_with_blur_effect(win):
    win.radio_blur.setChecked(True)
    win.slider_intensity.setValue(5)
    win._detector = FakeDetector([_raw("FEMALE_GENITALIA_EXPOSED", 0.9, (50, 60, 40, 30))])
    win.auto_detect()

    win.apply_candidates()

    assert win.lbl_status_msg.text().startswith("自動検出ぼかし (1箇所")


def test_right_click_removes_only_the_clicked_candidate(win):
    win._detector = FakeDetector(
        [
            _raw("FEMALE_GENITALIA_EXPOSED", 0.9, (20, 20, 40, 40)),
            _raw("ANUS_EXPOSED", 0.8, (120, 120, 40, 40)),
        ]
    )
    win.auto_detect()
    win.show()

    pos = win.canvas.mapFromScene(140, 140)
    QTest.mouseClick(win.canvas.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)

    assert win.canvas.candidate_count() == 1
    remaining = win.canvas.candidate_boxes()[0]
    assert (remaining.x, remaining.y) == (20, 20)
    assert not win.history.can_undo()  # 候補の削除は履歴に積まない


def test_right_click_outside_candidates_does_nothing(win):
    win._detector = FakeDetector([_raw("ANUS_EXPOSED", 0.8, (20, 20, 40, 40))])
    win.auto_detect()
    win.show()

    pos = win.canvas.mapFromScene(180, 180)
    QTest.mouseClick(win.canvas.viewport(), Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, pos)

    assert win.canvas.candidate_count() == 1


def test_candidates_do_not_block_manual_rect_selection(win):
    win._detector = FakeDetector([_raw("FEMALE_GENITALIA_EXPOSED", 0.9, (50, 50, 80, 80))])
    win.auto_detect()
    win.show()

    # 候補の真上でも、Shift を押しながらのドラッグは通常の矩形選択として動作する
    shift = Qt.KeyboardModifier.ShiftModifier
    p1 = win.canvas.mapFromScene(60, 60)
    p2 = win.canvas.mapFromScene(100, 100)
    QTest.mousePress(win.canvas.viewport(), Qt.MouseButton.LeftButton, shift, p1)
    QTest.mouseMove(win.canvas.viewport(), p2)
    QTest.mouseRelease(win.canvas.viewport(), Qt.MouseButton.LeftButton, shift, p2)

    assert win.history.can_undo()
    assert win.canvas.candidate_count() == 1  # 候補は残る


def test_clear_candidates(win):
    win._detector = FakeDetector([_raw("ANUS_EXPOSED", 0.8, (20, 20, 40, 40))])
    win.auto_detect()
    assert win.act_clear_candidates.isEnabled()

    win.clear_candidates()

    assert win.canvas.candidate_count() == 0
    assert not win.act_clear_candidates.isEnabled()
    assert not win.history.can_undo()


def test_loading_new_image_discards_candidates(win):
    win._detector = FakeDetector([_raw("ANUS_EXPOSED", 0.8, (20, 20, 40, 40))])
    win.auto_detect()
    assert win.canvas.candidate_count() == 1

    win._load_qimage(_gradient_image(120))

    assert win.canvas.candidate_count() == 0


def test_no_detection_reports_message_and_keeps_state(win):
    win._detector = FakeDetector([])

    win.auto_detect()

    assert win.canvas.candidate_count() == 0
    assert "見つかりませんでした" in win.lbl_status_msg.text()
    assert not win.act_apply_candidates.isEnabled()


def test_detector_unavailable_shows_message_and_manual_edit_still_works(win, dialog_calls):
    win._detector = RaisingDetector(DetectorUnavailableError("pip install nudenet onnxruntime"))

    win.auto_detect()

    assert len(dialog_calls["information"]) == 1
    assert win.canvas.candidate_count() == 0

    from PySide6.QtCore import QRectF

    win.canvas._apply_rect_edit(QRectF(20, 20, 40, 40))
    assert win.history.can_undo()


def test_unexpected_detector_error_is_reported_not_raised(win, dialog_calls):
    win._detector = RaisingDetector(RuntimeError("boom"))

    win.auto_detect()

    assert len(dialog_calls["critical"]) == 1
    assert win.canvas.candidate_count() == 0


def test_auto_detect_without_image_is_noop(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window._detector = FakeDetector([_raw("ANUS_EXPOSED", 0.8, (1, 1, 10, 10))])

    window.auto_detect()

    assert window._detector.calls == 0
    assert not window.act_auto_detect.isEnabled()


def test_detection_model_selection_chooses_and_caches_detector(win):
    assert win.combo_detect_model.currentData() == "anime"  # 既定はアニメ・イラスト
    first = win._get_detector()
    assert isinstance(first, AnimeCensorDetector)
    assert win._get_detector() is first

    win.combo_detect_model.setCurrentIndex(win.combo_detect_model.findData("nudenet"))
    assert isinstance(win._get_detector(), NudeNetDetector)


def test_missing_anime_model_shows_download_hint(win, dialog_calls, monkeypatch, tmp_path):
    missing = tmp_path / "missing.onnx"
    monkeypatch.setattr(window_auto_module, "AnimeCensorDetector", lambda: AnimeCensorDetector(model_path=missing))

    win.auto_detect()

    assert len(dialog_calls["information"]) == 1
    assert "download_model.py" in dialog_calls["information"][0][2]
    assert win.canvas.candidate_count() == 0


# ---------------- 回転した候補 ----------------


def _rotated_box(cx=100.0, cy=100.0, w=100.0, h=20.0, angle=45.0):
    from mosaic_editor.auto_detect import DetectionBox

    return DetectionBox.from_center(cx, cy, w, h, angle, "penis", 0.9)


def test_orient_combo_rotates_candidates_via_orient_boxes(win, monkeypatch):
    seen = {}

    def fake_orient_boxes(bgr, boxes, method, detector=None, margin_ratio=0.0, on_error=None):
        seen["method"] = method
        seen["margin"] = margin_ratio
        return [_rotated_box()]

    monkeypatch.setattr(pipeline_module, "orient_boxes", fake_orient_boxes)
    win._detector = FakeDetector([_raw("ANUS_EXPOSED", 0.8, (60, 60, 80, 80))])
    win.combo_orient.setCurrentIndex(win.combo_orient.findData("redetect"))

    win.auto_detect()

    assert seen["method"] == "redetect"
    assert win.canvas.candidate_count() == 1
    assert win.canvas.candidate_boxes()[0].is_rotated


def test_orient_none_keeps_axis_aligned_and_does_not_call_orient(win, monkeypatch):
    monkeypatch.setattr(
        pipeline_module, "orient_boxes", lambda *a, **k: pytest.fail("orient_boxes must not be called")
    )
    win._detector = FakeDetector([_raw("ANUS_EXPOSED", 0.8, (60, 60, 80, 80))])

    win.auto_detect()

    assert not win.canvas.candidate_boxes()[0].is_rotated


def test_apply_rotated_candidate_changes_only_inside_the_rotated_shape(win):
    before = qimage_to_ndarray(win.canvas.get_current_image())
    box = _rotated_box(100, 100, 120, 16, 45.0)
    win.canvas.set_candidates([box])
    win.slider_intensity.setValue(8)

    win.apply_candidates()

    after = qimage_to_ndarray(win.canvas.get_current_image())
    changed = np.any(before != after, axis=2)
    assert changed[95:105, 95:105].any()  # 斜めの棒の中心付近は変わる
    x1, y1, x2, y2 = box.bounds()
    assert not changed[int(y1) : int(y1) + 6, int(x1) : int(x1) + 6].any()  # 外接矩形の隅は変わらない
    assert win.lbl_status_msg.text().startswith("自動検出モザイク (1箇所 うち回転1")
    win.undo()
    assert np.array_equal(qimage_to_ndarray(win.canvas.get_current_image()), before)


def test_ctrl_click_selects_candidate_and_syncs_editors(win):
    win.canvas.set_candidates([_rotated_box(100, 100, 100, 20, 30.0)])
    win.show()
    assert not win.spin_cand_angle.isEnabled()

    pos = win.canvas.mapFromScene(100, 100)
    QTest.mouseClick(win.canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, pos)

    assert win.canvas.selected_candidate() is not None
    assert win.spin_cand_angle.isEnabled()
    assert win.spin_cand_angle.value() == pytest.approx(30.0)
    assert win.spin_cand_w.value() == 100 and win.spin_cand_h.value() == 20
    assert win.act_reset_rotation.isEnabled()
    assert not win.history.can_undo()  # 選択しただけでは履歴に積まない


def test_spin_boxes_edit_selected_candidate(win):
    win.canvas.set_candidates([_rotated_box(100, 100, 100, 20, 0.0)])
    win.canvas.select_candidate(0)

    win.spin_cand_angle.setValue(40.0)
    win.spin_cand_w.setValue(150)
    win.spin_cand_h.setValue(30)

    box = win.canvas.selected_candidate()
    assert box.angle == pytest.approx(40.0) and box.w == 150 and box.h == 30
    assert box.center == pytest.approx((100.0, 100.0))  # 中心は動かない


def test_reset_rotation_action_returns_to_axis_aligned(win):
    win.canvas.set_candidates([_rotated_box(100, 100, 100, 20, 30.0)])
    win.canvas.select_candidate(0)

    win.act_reset_rotation.trigger()

    box = win.canvas.selected_candidate()
    assert not box.is_rotated
    assert not win.act_reset_rotation.isEnabled()


def test_ctrl_drag_moves_candidate_without_touching_image(win):
    win.canvas.set_candidates([_rotated_box(100, 100, 100, 20, 30.0)])
    win.show()
    p1 = win.canvas.mapFromScene(100, 100)
    p2 = win.canvas.mapFromScene(130, 120)
    vp = win.canvas.viewport()

    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, p1)
    QTest.mouseMove(vp, p2)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, p2)

    cx, cy = win.canvas.selected_candidate().center
    assert cx > 110 and cy > 105  # 動いた（ズーム倍率に依らず右下へ）
    assert not win.history.can_undo()


def _drag(win, start_view, end_view, mods=Qt.KeyboardModifier.NoModifier):
    vp = win.canvas.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, mods, start_view)
    QTest.mouseMove(vp, end_view)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, mods, end_view)


def test_plain_drag_inside_candidate_moves_it_and_keeps_image_untouched(win):
    win.canvas.set_candidates([_rotated_box(100, 100, 100, 40, 0.0)])
    win.show()

    _drag(win, win.canvas.mapFromScene(100, 100), win.canvas.mapFromScene(120, 110))

    cx, cy = win.canvas.selected_candidate().center
    assert cx > 105 and cy > 102
    assert not win.history.can_undo()


def test_drag_handle_resizes_candidate_with_mouse(win):
    win.canvas.set_candidates([_rotated_box(100, 100, 80, 40, 0.0)])
    win.canvas.select_candidate(0)
    win.show()
    win.canvas.zoom_original()  # 等倍にして、画面の1pxと画像の1pxを一致させる（ズームに依存しない判定にする）
    handles = dict((part, pt) for part, pt in win.canvas._handle_view_points(win.canvas.selected_candidate()))
    from PySide6.QtCore import QPoint

    # 辺のハンドルは画面上で辺が短いと出ない（ズーム次第）ので、必ずある角のハンドルで試す
    corner = handles[("resize", (1, 1))]
    start = QPoint(int(corner[0]), int(corner[1]))
    end = QPoint(start.x() + 40, start.y())

    _drag(win, start, end)

    box = win.canvas.selected_candidate()
    assert box.w == pytest.approx(120.0, abs=3.0) and box.h == pytest.approx(40.0, abs=3.0)  # 横に40pxだけ動かした
    assert win.spin_cand_w.value() == int(round(box.w))  # 数値欄にも反映される


def test_drag_rotate_handle_rotates_candidate_with_mouse(win):
    win.canvas.set_candidates([_rotated_box(100, 100, 80, 40, 0.0)])
    win.canvas.select_candidate(0)
    win.show()
    win.canvas.zoom_original()  # 等倍にして、画面の1pxと画像の1pxを一致させる（ズームに依存しない判定にする）
    handles = dict((part, pt) for part, pt in win.canvas._handle_view_points(win.canvas.selected_candidate()))
    from PySide6.QtCore import QPoint

    hx, hy = handles[("rotate",)]
    center = win.canvas.mapFromScene(100, 100)
    # 回転ハンドルを、中心から見て真右の位置へ動かす（約90度の時計回り）
    radius = abs(center.y() - hy)
    _drag(win, QPoint(int(hx), int(hy)), QPoint(center.x() + int(radius), center.y()))

    assert win.canvas.selected_candidate().angle == pytest.approx(90.0, abs=3.0)
    assert win.spin_cand_angle.value() == pytest.approx(win.canvas.selected_candidate().angle, abs=0.1)


def test_default_shape_is_contour_extraction(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.combo_orient.currentData() == "grabcut"
