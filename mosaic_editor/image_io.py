"""
画像入出力モジュール (Image I/O Module)
対応形式の判定、フォルダ内画像の列挙、読み込み（EXIFの向きを反映）、保存（品質指定）をまとめます。
"""

import os
import re
from functools import lru_cache
from typing import List, Optional

from PySide6.QtCore import QMimeData
from PySide6.QtGui import QImage, QImageReader, QImageWriter

# 対応する画像拡張子（小文字）
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tiff", ".tif", ".ico")

# 品質指定が効く形式（非可逆圧縮）
QUALITY_EXTENSIONS = (".jpg", ".jpeg", ".webp")
DEFAULT_SAVE_QUALITY = 95  # Qt の既定（75相当）は再保存のたびに劣化が目立つため高めにする
MIN_SAVE_QUALITY = 1
MAX_SAVE_QUALITY = 100

# 書き出せない形式（GIF など）の画像を保存するときの代替形式
FALLBACK_EXTENSION = ".png"

SAVE_DIALOG_FILTER = "PNG画像 (*.png);;JPEG画像 (*.jpg *.jpeg);;WebP画像 (*.webp);;BMP画像 (*.bmp)"


def is_supported_image(path: str) -> bool:
    """対応している画像拡張子か判定"""
    return os.path.splitext(path)[1].lower() in IMAGE_EXTENSIONS


def open_dialog_filter() -> str:
    """「開く」ダイアログのフィルタ（対応拡張子の定義から生成）"""
    patterns = " ".join(f"*{ext}" for ext in IMAGE_EXTENSIONS)
    return f"画像ファイル ({patterns});;すべてのファイル (*.*)"


def natural_sort_key(name: str) -> list:
    """数字部分を数値として比較する並び替えキー（img2 < img10）"""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def list_image_files(folder_path: str) -> List[str]:
    """フォルダ直下の対応画像をファイル名の自然順で返す（サブフォルダは対象外）"""
    try:
        names = os.listdir(folder_path)
    except OSError:
        return []
    files = [
        os.path.join(folder_path, name)
        for name in names
        if is_supported_image(name) and os.path.isfile(os.path.join(folder_path, name))
    ]
    return sorted(files, key=lambda p: natural_sort_key(os.path.basename(p)))


def same_path(a: str, b: str) -> bool:
    """同じファイル・フォルダを指すパスか（大文字小文字・相対表記の違いを吸収）"""
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


@lru_cache(maxsize=1)
def _writable_extensions() -> frozenset:
    return frozenset("." + bytes(fmt).decode("ascii").lower() for fmt in QImageWriter.supportedImageFormats())


def can_write(path: str) -> bool:
    """この拡張子で書き出せるか（GIF は読み込みのみ対応）"""
    return os.path.splitext(path)[1].lower() in _writable_extensions()


def writable_path(path: str) -> str:
    """書き出せる拡張子ならそのまま、書き出せなければ PNG に置き換えたパスを返します"""
    if can_write(path):
        return path
    return os.path.splitext(path)[0] + FALLBACK_EXTENSION


def load_image(path: str) -> QImage:
    """
    画像を読み込みます。EXIF の向き（スマホ写真の回転など）を反映した、見た目どおりの画像を返します。
    読み込めなければ null の QImage を返します。
    """
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    reader.setDecideFormatFromContent(True)  # 拡張子と中身が違うファイルも開けるようにする
    return reader.read()


def save_image(image: QImage, path: str, quality: int = DEFAULT_SAVE_QUALITY) -> bool:
    """画像を保存します。JPEG / WebP は quality（1〜100）で圧縮します"""
    if image is None or image.isNull():
        return False
    if os.path.splitext(path)[1].lower() in QUALITY_EXTENSIONS:
        quality = max(MIN_SAVE_QUALITY, min(MAX_SAVE_QUALITY, int(quality)))
        return image.save(path, None, quality)
    return image.save(path)


def dropped_path(mime: QMimeData) -> Optional[str]:
    """ドロップされた内容のうち、開ける最初のパス（フォルダまたは対応画像）。なければ None"""
    if not mime.hasUrls():
        return None
    for url in mime.urls():
        if not url.isLocalFile():
            continue
        path = url.toLocalFile()
        if os.path.isdir(path) or is_supported_image(path):
            return path
    return None
