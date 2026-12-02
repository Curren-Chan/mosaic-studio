"""画像入出力 (image_io) のテスト: EXIFの向き、書き出せる形式、保存品質、ドロップの判定"""

import os

from PIL import Image  # EXIF 付き JPEG のテスト画像を作るために使用
from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtGui import QImage

from mosaic_editor import image_io
from tests.gui_helpers import _gradient_image


def test_load_image_applies_exif_orientation(qapp, tmp_path):
    """EXIF で「90度回転」と記録された JPEG（スマホ写真など）は、回した状態（見た目どおり）で読み込む"""
    path = str(tmp_path / "rotated.jpg")
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: 時計回りに90度回して表示する
    Image.new("RGB", (40, 20), (200, 30, 30)).save(path, exif=exif)

    assert QImage(path).size().toTuple() == (40, 20)  # Qt の既定は EXIF を無視する（修正前の読み方）
    assert image_io.load_image(path).size().toTuple() == (20, 40)


def test_load_image_returns_null_for_broken_file(qapp, tmp_path):
    path = tmp_path / "broken.png"
    path.write_bytes(b"not an image")
    assert image_io.load_image(str(path)).isNull()


def test_gif_is_readable_but_not_writable(qapp):
    assert image_io.is_supported_image("a.GIF")
    assert not image_io.can_write("a.gif")
    assert image_io.can_write("a.png") and image_io.can_write("a.JPG")
    assert image_io.writable_path(r"C:\x\a.gif") == r"C:\x\a.png"
    assert image_io.writable_path(r"C:\x\a.webp") == r"C:\x\a.webp"


def test_save_image_uses_quality_for_jpeg(qapp, tmp_path):
    img = _gradient_image()
    low, high = str(tmp_path / "low.jpg"), str(tmp_path / "high.jpg")
    assert image_io.save_image(img, low, 30)
    assert image_io.save_image(img, high, 95)
    assert os.path.getsize(high) > os.path.getsize(low)
    assert not image_io.save_image(QImage(), str(tmp_path / "null.png"))


def test_open_dialog_filter_covers_every_supported_extension():
    dialog_filter = image_io.open_dialog_filter()
    for ext in image_io.IMAGE_EXTENSIONS:
        assert f"*{ext}" in dialog_filter


def test_dropped_path_picks_first_folder_or_image(tmp_path):
    text_file = tmp_path / "note.txt"
    text_file.write_text("x")
    mime = QMimeData()
    assert image_io.dropped_path(mime) is None
    mime.setUrls([QUrl.fromLocalFile(str(text_file))])
    assert image_io.dropped_path(mime) is None
    mime.setUrls([QUrl.fromLocalFile(str(text_file)), QUrl.fromLocalFile(str(tmp_path / "a.png"))])
    assert os.path.basename(image_io.dropped_path(mime)) == "a.png"
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path))])
    assert image_io.same_path(image_io.dropped_path(mime), str(tmp_path))
