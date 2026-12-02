"""
フォルダ読込と画像一覧パネル (test_folder_list.py) の検証
ダイアログ（QMessageBox）をモックして自動化テストの停止を防ぎます。
"""

import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QMessageBox

from mosaic_editor.main_window import MainWindow


@pytest.fixture
def win(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    return window


def _make_png(path, size=20):
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(QColor(10, 20, 30, 255))
    assert img.save(str(path))


@pytest.fixture
def folder(tmp_path):
    """画像3枚・非画像1枚・サブフォルダ内画像1枚を含むフォルダ"""
    d = tmp_path / "pics"
    d.mkdir()
    for name in ["img10.png", "img2.png", "img1.png"]:
        _make_png(d / name)
    (d / "notes.txt").write_text("not an image", encoding="utf-8")
    (d / "sub").mkdir()
    _make_png(d / "sub" / "hidden.png")
    return d


def test_list_image_files_natural_order_and_filter(folder):
    names = [os.path.basename(p) for p in MainWindow._list_image_files(str(folder))]
    assert names == ["img1.png", "img2.png", "img10.png"]


def test_open_folder_populates_list_and_loads_first_image(win, folder):
    win.open_folder(str(folder))

    assert win.file_list.count() == 3
    assert os.path.basename(win.current_file_path) == "img1.png"
    assert win.file_list.currentItem().text() == "img1.png"
    assert not win.file_list_panel.isHidden()


def test_selecting_item_opens_that_image(win, folder):
    win.open_folder(str(folder))
    item = win.file_list.item(2)

    win.file_list.setCurrentItem(item)

    assert os.path.basename(win.current_file_path) == "img10.png"
    assert win.file_list.currentItem() is item


def test_arrow_keys_open_images(win, folder, qtbot):
    win.open_folder(str(folder))
    win.show()
    qtbot.waitExposed(win)
    win.file_list.setFocus()

    qtbot.keyClick(win.file_list, Qt.Key.Key_Down)
    assert os.path.basename(win.current_file_path) == "img2.png"

    qtbot.keyClick(win.file_list, Qt.Key.Key_Down)
    assert os.path.basename(win.current_file_path) == "img10.png"

    qtbot.keyClick(win.file_list, Qt.Key.Key_Up)
    assert os.path.basename(win.current_file_path) == "img2.png"
    assert win.file_list.currentItem().text() == "img2.png"


def test_cancelled_discard_keeps_current_image_selected(win, folder, monkeypatch):
    win.open_folder(str(folder))
    monkeypatch.setattr(win, "_confirm_discard_changes", lambda: False)

    win.file_list.setCurrentRow(1)

    assert os.path.basename(win.current_file_path) == "img1.png"
    assert win.file_list.currentItem().text() == "img1.png"


def test_single_file_from_other_folder_closes_list(win, folder, tmp_path):
    win.open_folder(str(folder))
    other = tmp_path / "other.png"
    _make_png(other)

    win.open_file(str(other))

    assert win.current_folder is None
    assert win.file_list.count() == 0
    assert win.file_list_panel.isHidden()


def test_single_file_from_same_folder_keeps_list(win, folder):
    win.open_folder(str(folder))

    win.open_file(str(folder / "img2.png"))

    assert win.current_folder == str(folder)
    assert not win.file_list_panel.isHidden()
    assert win.file_list.currentItem().text() == "img2.png"


def test_empty_folder_shows_message_and_no_list(win, tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: shown.append(args))

    win.open_folder(str(empty))

    assert shown
    assert win.current_file_path is None
    assert win.file_list_panel.isHidden()


# ---------------- 壊れた画像・起動引数のフォルダ・保存後の一覧 ----------------


def test_open_path_opens_folder_or_file(win, folder):
    win.open_path(str(folder))
    assert win.file_list.count() == 3 and not win.file_list_panel.isHidden()
    win.open_path(str(folder / "img2.png"))
    assert win.current_file_path == str(folder / "img2.png")


def test_folder_with_broken_first_image_opens_the_next_one(win, tmp_path):
    d = tmp_path / "mixed"
    d.mkdir()
    (d / "0_broken.png").write_bytes(b"not an image")
    _make_png(d / "1_ok.png")
    win.open_folder(str(d))

    # 一覧と表示中の画像が食い違わない（以前は一覧だけ切り替わり、表示と保存先は前の画像のままだった）
    assert win.current_folder == str(d) and win.file_list.count() == 2
    assert win.current_file_path == str(d / "1_ok.png")
    assert win.file_list.currentItem().text() == "1_ok.png"


def test_folder_with_only_broken_images_keeps_previous_state(win, folder, tmp_path, dialog_calls):
    win.open_folder(str(folder))
    shown = win.current_file_path
    d = tmp_path / "broken"
    d.mkdir()
    (d / "a.png").write_bytes(b"x")
    win.open_folder(str(d))

    assert dialog_calls["critical"]
    assert win.current_folder == str(folder) and win.file_list.count() == 3
    assert win.current_file_path == shown


def test_save_as_into_same_folder_adds_file_to_list(win, folder, qtbot):
    win.open_folder(str(folder))
    count = win.file_list.count()
    assert win._save_image_to(str(folder / "added_copy.png"))
    qtbot.wait(10)  # 一覧の更新は次のイベントで行う
    assert win.file_list.count() == count + 1
    assert win.file_list.currentItem().text() == "added_copy.png"


def test_save_as_elsewhere_clears_selection_so_items_can_be_reopened(win, folder, tmp_path, qtbot):
    win.open_folder(str(folder))
    first = win.current_file_path
    count = win.file_list.count()
    assert win._save_image_to(str(tmp_path / "elsewhere.png"))
    qtbot.wait(10)
    assert win.file_list.count() == count and win.file_list.currentItem() is None

    win.file_list.setCurrentRow(0)  # さっきまで選択されていた先頭の項目を、もう一度開ける
    assert win.current_file_path == first
