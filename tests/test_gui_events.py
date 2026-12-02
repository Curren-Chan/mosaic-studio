"""
マウスイベント対話テスト (test_gui_events.py)
ユーザーのマウスドラッグ（矩形選択およびブラシストローク）をシミュレート
"""

from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QImage, QColor
from PySide6.QtTest import QTest

from mosaic_editor.main_window import MainWindow
from mosaic_editor.canvas import ToolMode


def test_mouse_drag_rect_selection(qtbot):
    """矩形ドラッグ操作のシミュレーションテスト"""
    win = MainWindow()
    qtbot.addWidget(win)

    # 200x200のチェック柄テスト画像を用意
    img = QImage(200, 200, QImage.Format.Format_ARGB32)
    for y in range(200):
        for x in range(200):
            c = 255 if ((x // 20) + (y // 20)) % 2 == 0 else 50
            img.setPixelColor(x, y, QColor(c, c, c, 255))

    win._load_qimage(img)
    win.show()

    viewport = win.canvas.viewport()

    # ビューポート上で (50, 50) から (100, 100) までドラッグ
    p1 = win.canvas.mapFromScene(50, 50)
    p2 = win.canvas.mapFromScene(100, 100)

    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p1)
    QTest.mouseMove(viewport, p2)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p2)

    # 履歴に反映されていること
    assert win.history.can_undo()


def test_mouse_drag_brush_selection(qtbot):
    """ブラシドラッグ操作のシミュレーションテスト"""
    win = MainWindow()
    qtbot.addWidget(win)

    img = QImage(200, 200, QImage.Format.Format_ARGB32)
    img.fill(QColor(100, 100, 100))
    win._load_qimage(img)
    win.show()

    win.radio_brush.setChecked(True)
    assert win.canvas.tool_mode == ToolMode.BRUSH

    viewport = win.canvas.viewport()

    p1 = win.canvas.mapFromScene(40, 40)
    p2 = win.canvas.mapFromScene(60, 60)
    p3 = win.canvas.mapFromScene(80, 80)

    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p1)
    QTest.mouseMove(viewport, p2)
    QTest.mouseMove(viewport, p3)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p3)

    assert win.history.can_undo()


def test_mouse_drag_in_light_mode(qtbot):
    """ライトモード下での矩形モザイク操作テスト"""
    from mosaic_editor.theme import ThemeMode

    win = MainWindow()
    qtbot.addWidget(win)

    img = QImage(200, 200, QImage.Format.Format_ARGB32)
    img.fill(QColor(200, 200, 200))
    win._load_qimage(img)
    win.show()

    # ライトモードに切り替え
    win.set_theme(ThemeMode.LIGHT, save_setting=False)

    viewport = win.canvas.viewport()
    p1 = win.canvas.mapFromScene(30, 30)
    p2 = win.canvas.mapFromScene(80, 80)

    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p1)
    QTest.mouseMove(viewport, p2)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p2)

    assert win.history.can_undo()


def test_drag_and_drop_file_on_canvas(qtbot):
    """キャンバスへの画像ドラッグ＆ドロップテスト"""
    import os
    from PySide6.QtCore import QMimeData, QUrl, QPointF
    from PySide6.QtGui import QDragEnterEvent, QDropEvent

    win = MainWindow()
    qtbot.addWidget(win)
    win.show()

    sample_path = os.path.abspath("sample.png")
    assert os.path.exists(sample_path)

    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(sample_path)])

    # キャンバスへのドラッグエンター
    enter_event = QDragEnterEvent(
        QPoint(50, 50),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.canvas.dragEnterEvent(enter_event)
    assert enter_event.isAccepted()

    # キャンバスへのドロップ
    drop_event = QDropEvent(
        QPointF(50, 50),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.canvas.dropEvent(drop_event)
    assert drop_event.isAccepted()

    # 画像が読み込まれていること
    img = win.canvas.get_current_image()
    assert img is not None
    assert img.width() == 640
    assert img.height() == 480


