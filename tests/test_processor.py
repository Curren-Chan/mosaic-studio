"""
画像処理モジュールの単体テスト (test_processor.py)
"""

import numpy as np
import pytest
from PySide6.QtGui import QImage, QColor

from mosaic_editor.image_processor import (
    qimage_to_ndarray,
    ndarray_to_qimage,
    apply_pixelate_to_rect,
    apply_blur_to_rect,
    apply_pixelate_to_mask,
    apply_blur_to_mask,
)


def create_sample_image(width=100, height=100) -> np.ndarray:
    """グラデーションとノイズを含むテスト用画像（H, W, 4）を生成"""
    img = np.zeros((height, width, 4), dtype=np.uint8)
    for y in range(height):
        for x in range(width):
            img[y, x] = [x % 256, y % 256, (x + y) % 256, 255]
    return img


def test_qimage_conversion_roundtrip():
    """QImage と ndarray 間の相互変換テスト"""
    original_arr = create_sample_image(50, 40)
    qimg = ndarray_to_qimage(original_arr)

    assert not qimg.isNull()
    assert qimg.width() == 50
    assert qimg.height() == 40

    converted_back = qimage_to_ndarray(qimg)
    assert np.array_equal(original_arr, converted_back)


def test_apply_pixelate_to_rect():
    """矩形モザイク処理のテスト"""
    img = create_sample_image(100, 100)
    x, y, w, h = 20, 20, 40, 40
    block_size = 10

    result = apply_pixelate_to_rect(img, x, y, w, h, block_size)

    # 1. 矩形内部のピクセルが変化していること
    roi_original = img[y : y + h, x : x + w]
    roi_edited = result[y : y + h, x : x + w]
    assert not np.array_equal(roi_original, roi_edited)

    # 2. 矩形外部のピクセルは一切変化していないこと
    # 上側
    assert np.array_equal(img[:y, :], result[:y, :])
    # 下側
    assert np.array_equal(img[y + h :, :], result[y + h :, :])
    # 左側
    assert np.array_equal(img[y : y + h, :x], result[y : y + h, :x])
    # 右側
    assert np.array_equal(img[y : y + h, x + w :], result[y : y + h, x + w :])


def test_apply_pixelate_edge_cases():
    """モザイク処理の境界条件（block_size=1、画像外はみ出し座標等）テスト"""
    img = create_sample_image(50, 50)

    # block_size <= 1 の場合は変更なし
    res1 = apply_pixelate_to_rect(img, 10, 10, 20, 20, 1)
    assert np.array_equal(img, res1)

    # 画面外にはみ出る座標でもクラッシュせずクリップされること
    res2 = apply_pixelate_to_rect(img, -10, -10, 30, 30, 5)
    assert res2.shape == img.shape

    # 完全に画面外の矩形
    res3 = apply_pixelate_to_rect(img, 100, 100, 20, 20, 5)
    assert np.array_equal(img, res3)


def test_apply_blur_to_rect():
    """矩形ぼかし処理のテスト"""
    img = create_sample_image(80, 80)
    x, y, w, h = 15, 15, 30, 30
    radius = 5

    result = apply_blur_to_rect(img, x, y, w, h, radius)

    # 内部が変化していること
    assert not np.array_equal(img[y : y + h, x : x + w], result[y : y + h, x : x + w])
    # 外部が一切変化していないこと
    assert np.array_equal(img[:y, :], result[:y, :])
    assert np.array_equal(img[y + h :, :], result[y + h :, :])


def test_apply_pixelate_to_mask():
    """マスク（ブラシ領域）に対するモザイク処理テスト"""
    img = create_sample_image(60, 60)
    mask = np.zeros((60, 60), dtype=np.uint8)
    # 中央に円形マスク
    mask[20:40, 20:40] = 255

    result = apply_pixelate_to_mask(img, mask, block_size=8)

    # マスク領域が変化していること
    assert not np.array_equal(img[20:40, 20:40], result[20:40, 20:40])

    # マスク外（0の部分）が変化していないこと
    outside_mask = mask == 0
    assert np.array_equal(img[outside_mask], result[outside_mask])
