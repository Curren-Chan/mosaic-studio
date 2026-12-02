"""
画面まわりの回帰テスト (test_gui_behaviors.py)
1px モザイクの拒否、形式・品質つきの保存、Undo での候補の復元、設定の保存、検出対象の選択などを検証します。
"""

import os
import threading

import numpy as np
from PIL import Image  # GIF のテスト画像を作るために使用（Qt は GIF を書き出せない）
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QCloseEvent, QColorSpace, QFocusEvent, QKeyEvent
from PySide6.QtWidgets import QApplication, QFileDialog

from mosaic_editor.geometry import DetectionBox
from mosaic_editor.image_processor import qimage_to_ndarray
from mosaic_editor.main_window import MainWindow
from tests.gui_helpers import FakeDetector, _gradient_image, _raw

RECT = QRectF(10, 10, 50, 50)


# ---------------- 1px のモザイク（何も変わらない設定）は適用しない ----------------


def test_one_pixel_mosaic_is_rejected_without_touching_history(win):
    win.spin_intensity.setValue(1)

    win.canvas._apply_rect_edit(RECT)
    assert not win.history.can_undo() and not win.history.is_modified()
    assert "1px" in win.lbl_status_msg.text()

    win.lbl_status_msg.setText("")
    win.canvas._apply_brush_edit([QPointF(20, 20), QPointF(60, 60)])
    assert not win.history.can_undo() and "1px" in win.lbl_status_msg.text()

    win.canvas.set_candidates([DetectionBox(50, 60, 40, 30)])
    win.apply_candidates()
    assert win.canvas.candidate_count() == 1  # 候補は残す（大きさを直して再実行できる）
    assert not win.history.can_undo() and "1px" in win.lbl_status_msg.text()


def test_one_pixel_blur_is_still_applied(win):
    win.radio_blur.setChecked(True)
    win.spin_intensity.setValue(1)
    win.canvas._apply_rect_edit(RECT)
    assert win.history.can_undo()


def test_loading_small_image_sets_two_pixel_mosaic(win):
    win._load_qimage(_gradient_image(80))
    assert win.spin_intensity.value() == 2
    win._load_qimage(_gradient_image(200))
    assert win.spin_intensity.value() == 2
    win._load_qimage(_gradient_image(201))
    assert win.spin_intensity.value() == 3


# ---------------- 保存 ----------------


def test_saving_edited_gif_asks_for_another_format(win, tmp_path, monkeypatch):
    """GIF は書き出せないので、上書き保存は「名前を付けて保存」（既定は PNG）になる"""
    gif = tmp_path / "anim.gif"
    Image.fromarray(qimage_to_ndarray(_gradient_image())[:, :, :3]).save(str(gif))
    win.open_file(str(gif))
    win.canvas._apply_rect_edit(RECT)

    asked = []
    out = str(tmp_path / "saved.png")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda parent, title, default, *a, **k: asked.append(default) or (out, ""))
    assert win.save_file()
    assert asked and asked[0].endswith("anim.png")
    assert os.path.exists(out) and win.current_file_path == out
    assert not win.history.is_modified()


def test_save_as_rejects_unwritable_extension_and_adds_missing_one(win, tmp_path, monkeypatch, dialog_calls):
    win.canvas._apply_rect_edit(RECT)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "x.gif"), ""))
    assert not win.save_file_as()
    assert dialog_calls["critical"] and win.history.is_modified()

    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "noext"), ""))
    assert win.save_file_as()
    assert (tmp_path / "noext.png").exists()


def test_save_quality_setting_is_used_for_jpeg(win, tmp_path):
    win.save_quality = 30
    assert win._save_image_to(str(tmp_path / "low.jpg"))
    win.save_quality = 95
    assert win._save_image_to(str(tmp_path / "high.jpg"))
    assert os.path.getsize(tmp_path / "high.jpg") > os.path.getsize(tmp_path / "low.jpg")


def test_edit_keeps_resolution_and_color_profile(win):
    img = _gradient_image()
    img.setDotsPerMeterX(11811)  # 300dpi
    img.setDotsPerMeterY(11811)
    img.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.AdobeRgb))
    win._load_qimage(img)

    win.canvas._apply_rect_edit(RECT)
    edited = win.canvas.get_current_image()
    assert edited.dotsPerMeterX() == 11811 and edited.dotsPerMeterY() == 11811
    assert edited.colorSpace() == img.colorSpace()

    win.canvas.set_candidates([DetectionBox(100, 100, 40, 30)])
    win.apply_candidates()
    assert win.canvas.get_current_image().colorSpace() == img.colorSpace()


# ---------------- Undo / Redo と候補の枠 ----------------


def test_undo_of_apply_restores_candidates_and_redo_clears_them(win):
    boxes = [DetectionBox(50, 60, 40, 30, "penis", 0.9), DetectionBox.from_center(140, 140, 60, 16, 30.0, "pussy", 0.8)]
    win.canvas.set_candidates(boxes)
    win.apply_candidates()
    assert win.canvas.candidate_count() == 0

    win.undo()
    assert win.canvas.candidate_boxes() == boxes  # 適用前の枠が戻り、手直ししてから再適用できる
    assert win.act_apply_candidates.isEnabled()

    win.redo()
    assert win.canvas.candidate_count() == 0


def test_undo_of_manual_edit_does_not_create_candidates(win):
    win.canvas._apply_rect_edit(RECT)
    win.undo()
    assert win.canvas.candidate_count() == 0


# ---------------- 検出: 対象の選択・別スレッド・設定の保存 ----------------


def test_detection_target_menu_selects_labels(win):
    win._detector = FakeDetector([_raw("nipple_f", 0.9, (50, 60, 40, 30)), _raw("penis", 0.9, (120, 120, 30, 30))])
    assert win.auto_detect()
    assert [b.label for b in win.canvas.candidate_boxes()] == ["penis"]  # 乳首・胸は既定では対象外

    win.label_actions["breast"].setChecked(True)
    win.label_actions["male"].setChecked(False)
    assert win.auto_detect()
    assert [b.label for b in win.canvas.candidate_boxes()] == ["nipple_f"]

    for action in win.label_actions.values():
        action.setChecked(False)
    assert not win.auto_detect()
    assert "検出対象" in win.lbl_status_msg.text()


def test_detection_runs_off_the_gui_thread(win):
    seen = []

    def detector(bgr):
        seen.append(threading.current_thread())
        return [_raw("penis", 0.9, (50, 60, 40, 30))]

    win._detector = detector
    assert win.auto_detect()
    assert seen and seen[0] is not threading.main_thread()
    assert not win._busy and QApplication.overrideCursor() is None


def test_close_is_refused_while_processing(win):
    win._busy = True
    event = QCloseEvent()
    win.closeEvent(event)
    assert not event.isAccepted()
    win._busy = False
    event = QCloseEvent()
    win.closeEvent(event)
    assert event.isAccepted()


def test_detection_settings_persist_between_windows(win, qtbot):
    win.combo_detect_model.setCurrentIndex(win.combo_detect_model.findData("nudenet"))
    win.combo_orient.setCurrentIndex(win.combo_orient.findData("edges"))
    win.spin_detect_score.setValue(40)
    win.spin_detect_margin.setValue(10)
    win.label_actions["breast"].setChecked(True)
    win.label_actions["anus"].setChecked(False)
    win.radio_blur.setChecked(True)
    win.save_quality = 80
    win._save_settings()

    restored = MainWindow()
    qtbot.addWidget(restored)
    assert restored.combo_detect_model.currentData() == "nudenet"
    assert restored.combo_orient.currentData() == "edges"
    assert restored.spin_detect_score.value() == 40 and restored.spin_detect_margin.value() == 10
    assert restored.label_actions["breast"].isChecked() and not restored.label_actions["anus"].isChecked()
    assert restored.radio_blur.isChecked() and restored.canvas.effect_mode == "blur"
    assert restored.save_quality == 80


def test_fresh_window_uses_defaults(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.combo_detect_model.currentData() == "anime"
    assert window.combo_orient.currentData() == "grabcut"
    assert window.save_quality == 95
    assert [k for k, a in window.label_actions.items() if a.isChecked()] == ["male", "female", "anus"]


# ---------------- キャンバス ----------------


def test_space_pan_state_is_released_when_focus_is_lost(win):
    canvas = win.canvas
    canvas.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier))
    assert canvas._space_pressed
    QApplication.sendEvent(canvas, QFocusEvent(QEvent.Type.FocusOut))
    assert not canvas._space_pressed and not canvas._is_panning


def test_mosaic_block_is_the_average_of_its_pixels(win):
    """縮小は面積平均: ブロックの色は、元のブロック内の全画素の平均になる"""
    before = qimage_to_ndarray(win.canvas.get_current_image())
    win.spin_intensity.setValue(10)
    win.canvas._apply_rect_edit(QRectF(20, 20, 40, 40))
    after = qimage_to_ndarray(win.canvas.get_current_image())
    block = before[20:30, 20:30, :3].reshape(-1, 3).astype(np.float64)
    assert np.allclose(after[20, 20, :3], block.mean(axis=0), atol=1.0)
    assert len(np.unique(after[20:30, 20:30].reshape(-1, 4), axis=0)) == 1
