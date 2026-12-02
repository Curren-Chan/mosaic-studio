"""
GUI統合テスト (test_gui.py)
PySide6 / pytest-qt を用いたメインウィンドウとキャンバスの動作検証
ダイアログ（QMessageBox）をモックして自動化テストの停止を防ぎます。
"""

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QColor
from PySide6.QtWidgets import QApplication

from mosaic_editor.main_window import MainWindow
from mosaic_editor.canvas import ToolMode, EffectMode


@pytest.fixture
def main_window(qtbot):
    """MainWindow のテスト用フィクスチャ"""
    win = MainWindow()
    qtbot.addWidget(win)

    # 100x100のグラデーションテスト画像を用意
    test_img = QImage(100, 100, QImage.Format.Format_ARGB32)
    for y in range(100):
        for x in range(100):
            test_img.setPixelColor(x, y, QColor(x * 2, y * 2, (x + y), 255))

    win._load_qimage(test_img)
    return win


def test_default_margin_and_auto_intensity(main_window):
    """余白の既定は0、モザイクの大きさは長辺の1%（繰り上げ・最小1）"""
    assert main_window.spin_detect_margin.value() == 0
    # 100x100 -> 1
    assert main_window.spin_intensity.value() == 2  # 長辺200px以下は一律2px
    main_window._load_qimage(QImage(1234, 800, QImage.Format.Format_ARGB32))
    assert main_window.spin_intensity.value() == 13
    main_window.spin_intensity.setValue(7)
    assert main_window.canvas.intensity == 7


def test_main_window_initial_state(main_window):
    """初期ロード状態のテスト"""
    assert main_window.canvas.get_current_image() is not None
    assert not main_window.history.can_undo()
    assert not main_window.history.can_redo()
    assert main_window.radio_brush.isChecked()
    assert main_window.canvas.tool_mode == "brush"
    assert main_window.group_brush.isEnabled()
    assert main_window.radio_pixelate.isChecked()


def test_rect_mosaic_edit_and_undo_redo(main_window):
    """矩形モザイクの適用とアンドゥ・リドゥテスト"""
    original_img = main_window.canvas.get_current_image()
    orig_color = original_img.pixelColor(30, 30)

    # スライダーで粗さを設定
    main_window.slider_intensity.setValue(25)
    assert main_window.canvas.intensity == 25

    # 矩形編集を実行 (x=20, y=20, w=40, h=40)
    main_window.canvas._apply_rect_edit(QRectF(20, 20, 40, 40))

    # 編集後の画像取得
    edited_img = main_window.canvas.get_current_image()
    assert edited_img is not None
    assert main_window.history.can_undo()
    assert not main_window.history.can_redo()

    # アンドゥ実行
    main_window.undo()
    undone_img = main_window.canvas.get_current_image()
    assert undone_img.pixelColor(30, 30) == orig_color
    assert not main_window.history.can_undo()
    assert main_window.history.can_redo()

    # リドゥ実行
    main_window.redo()
    redone_img = main_window.canvas.get_current_image()
    assert redone_img.pixelColor(30, 30) == edited_img.pixelColor(30, 30)
    assert main_window.history.can_undo()
    assert not main_window.history.can_redo()


def test_brush_blur_edit(main_window):
    """ブラシ選択とぼかし効果のテスト"""
    # ツールをブラシに、効果をぼかしに変更
    main_window.radio_brush.setChecked(True)
    main_window.radio_blur.setChecked(True)

    assert main_window.canvas.tool_mode == ToolMode.BRUSH
    assert main_window.canvas.effect_mode == EffectMode.BLUR
    assert main_window.group_brush.isEnabled()

    main_window.slider_intensity.setValue(10)
    main_window.slider_brush.setValue(20)

    # ブラシストローク編集を実行
    points = [QPointF(30, 30), QPointF(50, 50), QPointF(70, 70)]
    main_window.canvas._apply_brush_edit(points)

    assert main_window.history.can_undo()
    assert main_window.lbl_status_msg.text().startswith("ブラシぼかし")


def test_clipboard_copy_paste(main_window):
    """クリップボードコピー＆ペーストのテスト"""
    # 現在の画像をコピー
    main_window.copy_to_clipboard()
    cb_img = QApplication.clipboard().image()
    assert not cb_img.isNull()

    # 新たに貼り付け
    main_window.paste_from_clipboard()
    assert main_window.canvas.get_current_image() is not None


def test_zoom_and_fit(main_window):
    """ズーム操作のテスト"""
    init_zoom = main_window.canvas._current_zoom
    main_window.canvas.zoom_in()
    assert main_window.canvas._current_zoom > init_zoom

    main_window.canvas.zoom_out()
    main_window.zoom_fit()
    assert main_window.canvas._current_zoom > 0


def test_theme_switch(main_window):
    """ライトモード・ダークモード切り替えテスト"""
    from mosaic_editor.theme import ThemeMode, get_canvas_bg_color

    # 初期状態はダークモード
    assert main_window.theme_mode == ThemeMode.DARK
    assert main_window.radio_theme_dark.isChecked()
    assert main_window.act_theme_dark.isChecked()
    assert main_window.canvas.backgroundBrush().color() == get_canvas_bg_color(ThemeMode.DARK)

    # ライトモードに切り替え
    main_window.set_theme(ThemeMode.LIGHT, save_setting=False)
    assert main_window.theme_mode == ThemeMode.LIGHT
    assert main_window.radio_theme_light.isChecked()
    assert not main_window.radio_theme_dark.isChecked()
    assert main_window.act_theme_light.isChecked()
    assert not main_window.act_theme_dark.isChecked()
    assert main_window.canvas.backgroundBrush().color() == get_canvas_bg_color(ThemeMode.LIGHT)

    # サイドパネルのラジオボタン操作でダークモードに戻す
    main_window.radio_theme_dark.setChecked(True)
    assert main_window.theme_mode == ThemeMode.DARK
    assert main_window.act_theme_dark.isChecked()
    assert main_window.canvas.backgroundBrush().color() == get_canvas_bg_color(ThemeMode.DARK)


def test_rect_edit_rounding_covers_boundary(main_window):
    """[P2指摘3検証] 小数座標の矩形選択で右端・下端のピクセルが確実に処理対象に含まれるテスト"""
    # 50x50の黒一色画像を用意
    black_img = QImage(50, 50, QImage.Format.Format_ARGB32)
    black_img.fill(QColor("black"))
    # (20, 20) に赤ピクセルを配置
    black_img.setPixelColor(20, 20, QColor("red"))
    main_window._load_qimage(black_img)

    # left=10.8, right=20.2 (width=9.4, height=9.4)
    # 以前の floor(left) + ceil(width) = 10 + 10 = [10, 20) では (20, 20) が漏れていた
    # 修正後は ceil(right)=21 となり [10, 21) で (20, 20) がカバーされる
    rect = QRectF(10.8, 10.8, 9.4, 9.4)
    main_window.canvas.set_intensity(5)
    main_window.canvas._apply_rect_edit(rect)

    edited_img = main_window.canvas.get_current_image()
    # (20, 20) のピクセルがモザイク処理で変化していること（元の純粋な赤ではないこと）
    assert edited_img.pixelColor(20, 20) != QColor("red")


def test_cursor_moved_uses_image_size_without_copy(main_window, monkeypatch):
    """[P2指摘4検証] カーソル移動時に QImage.copy() を伴う get_current_image が呼ばれず、image_size が使われるテスト"""
    get_image_called = False

    def fail_get_image():
        nonlocal get_image_called
        get_image_called = True
        return None

    monkeypatch.setattr(main_window.canvas, "get_current_image", fail_get_image)

    # カーソル移動イベントハンドラを実行
    main_window._on_cursor_moved(15, 25)
    assert not get_image_called
    assert "X: 15, Y: 25" in main_window.lbl_cursor_pos.text()

    # 画像外の座標
    main_window._on_cursor_moved(999, 999)
    assert not get_image_called
    assert "X: -, Y: -" in main_window.lbl_cursor_pos.text()


def test_settings_isolated_to_tmp_ini(main_window, tmp_path):
    """[P2指摘5検証] 設定変更が隔離されたテスト用INIに保存され、本番レジストリを汚染しないテスト"""
    from mosaic_editor.theme import ThemeMode

    main_window.set_theme(ThemeMode.LIGHT, save_setting=True)

    # 隔離先INIファイルが存在し、設定が書き込まれていることを確認
    test_ini = tmp_path / "test_settings.ini"
    assert test_ini.exists()
    content = test_ini.read_text(encoding="utf-8")
    assert "theme=light" in content.lower()


