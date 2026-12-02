"""
画像処理モジュール (Image Processor Module)
モザイク処理（ピクセル化）およびガウスぼかし処理を提供します。
OpenCVとNumPyを使用して高速・高精度な画像編集を実行します。
"""

import cv2
import numpy as np
from PySide6.QtGui import QImage


def qimage_to_ndarray(qimage: QImage) -> np.ndarray:
    """
    QImage を NumPy 配列 (RGBA または RGB) に変換します。

    Args:
        qimage: 変換元の QImage

    Returns:
        np.ndarray: shape (H, W, 4) または (H, W, 3) の uint8 配列
    """
    if qimage.isNull():
        return np.zeros((0, 0, 4), dtype=np.uint8)

    # 確実に Format_RGBA8888 に変換して統一的な扱いを可能にする
    converted = qimage.convertToFormat(QImage.Format.Format_RGBA8888)
    width = converted.width()
    height = converted.height()
    bytes_per_line = converted.bytesPerLine()

    ptr = converted.bits()
    # bits() は sip/shiboken のメモリポインタ。適切なサイズで ndarray 化
    arr = np.frombuffer(ptr, dtype=np.uint8).reshape((height, bytes_per_line))
    # パディングを除去して純粋な (H, W, 4) 配列をコピーして返す
    return arr[:, : width * 4].reshape((height, width, 4)).copy()


def ndarray_to_qimage(arr: np.ndarray) -> QImage:
    """
    NumPy 配列を QImage に変換します。

    Args:
        arr: shape (H, W, 4) または (H, W, 3) の uint8 配列

    Returns:
        QImage: 変換後の QImage
    """
    if arr.size == 0:
        return QImage()

    height, width = arr.shape[:2]

    # メモリレイアウトを C-contiguous に揃える
    arr_c = np.ascontiguousarray(arr)

    if arr.ndim == 3 and arr.shape[2] == 4:
        # RGBA
        bytes_per_line = width * 4
        qimg = QImage(arr_c.data, width, height, bytes_per_line, QImage.Format.Format_RGBA8888)
        return qimg.copy()
    elif arr.ndim == 3 and arr.shape[2] == 3:
        # RGB
        bytes_per_line = width * 3
        qimg = QImage(arr_c.data, width, height, bytes_per_line, QImage.Format.Format_RGB888)
        return qimg.copy()
    elif arr.ndim == 2:
        # グレースケール
        bytes_per_line = width
        qimg = QImage(arr_c.data, width, height, bytes_per_line, QImage.Format.Format_Grayscale8)
        return qimg.copy()
    else:
        raise ValueError(f"未対応の配列形状です: {arr.shape}")


def copy_image_metadata(source: QImage, target: QImage) -> None:
    """
    解像度（DPI）・カラープロファイル・テキスト情報を source から target へ引き継ぎます。
    ndarray を経由した画像はこれらを失うため、編集結果を作ったあとに呼びます。
    """
    if source is None or source.isNull() or target.isNull():
        return
    target.setDotsPerMeterX(source.dotsPerMeterX())
    target.setDotsPerMeterY(source.dotsPerMeterY())
    if source.colorSpace().isValid():
        target.setColorSpace(source.colorSpace())
    for key in source.textKeys():
        target.setText(key, source.text(key))


def apply_pixelate_to_rect(
    image: np.ndarray, x: int, y: int, w: int, h: int, block_size: int, inplace: bool = False
) -> np.ndarray:
    """
    指定された矩形領域にモザイク（ピクセル化）処理を施します。

    Args:
        image: 元画像 (H, W, C)
        x, y: 矩形の左上座標
        w, h: 矩形の幅と高さ
        block_size: モザイクのブロックサイズ（ピクセル数）

    Returns:
        np.ndarray: モザイク処理後の画像（inplace=True なら image 自体を書き換えて返す）
    """
    if block_size <= 1 or w <= 0 or h <= 0:
        return image if inplace else image.copy()

    height, width = image.shape[:2]
    # 画像外の領域をクリッピング
    x1 = max(0, min(x, width - 1))
    y1 = max(0, min(y, height - 1))
    x2 = max(0, min(x + w, width))
    y2 = max(0, min(y + h, height))

    if x2 <= x1 or y2 <= y1:
        return image if inplace else image.copy()

    result = image if inplace else image.copy()
    roi = result[y1:y2, x1:x2]

    roi_h, roi_w = roi.shape[:2]
    # 縮小時の解像度（最低1px）
    small_w = max(1, roi_w // block_size)
    small_h = max(1, roi_h // block_size)

    # 面積平均で縮小（ブロック内の全画素の平均色）し、最近傍法で元のサイズへ拡大してブロックモザイクを生成
    small = cv2.resize(roi, (small_w, small_h), interpolation=cv2.INTER_AREA)
    pixelated = cv2.resize(small, (roi_w, roi_h), interpolation=cv2.INTER_NEAREST)

    result[y1:y2, x1:x2] = pixelated
    return result


def apply_pixelate_to_mask(
    image: np.ndarray, mask: np.ndarray, block_size: int, inplace: bool = False
) -> np.ndarray:
    """
    指定されたマスク領域（0〜255）にモザイク処理を施します。

    Args:
        image: 元画像 (H, W, C)
        mask: マスク画像 (H, W) または (H, W, 1)（0=変更なし、255=モザイク100%）
        block_size: モザイクのブロックサイズ（ピクセル数）

    Returns:
        np.ndarray: モザイク処理後の画像
    """
    if block_size <= 1 or not np.any(mask > 0):
        return image if inplace else image.copy()

    height, width = image.shape[:2]
    if mask.ndim == 3:
        mask_2d = mask[:, :, 0]
    else:
        mask_2d = mask

    # マスクが存在するバウンディングボックスを抽出して高速化
    coords = np.argwhere(mask_2d > 0)
    if coords.size == 0:
        return image if inplace else image.copy()

    y1, x1 = coords.min(axis=0)
    y2, x2 = coords.max(axis=0) + 1  # 境界を含む

    result = image if inplace else image.copy()
    roi_img = image[y1:y2, x1:x2]
    roi_mask = mask_2d[y1:y2, x1:x2]

    roi_h, roi_w = roi_img.shape[:2]
    small_w = max(1, roi_w // block_size)
    small_h = max(1, roi_h // block_size)

    small = cv2.resize(roi_img, (small_w, small_h), interpolation=cv2.INTER_AREA)
    pixelated = cv2.resize(small, (roi_w, roi_h), interpolation=cv2.INTER_NEAREST)

    # マスクに基づきアルファブレンド合成
    alpha = (roi_mask.astype(np.float32) / 255.0)[:, :, np.newaxis]
    blended = (pixelated.astype(np.float32) * alpha + roi_img.astype(np.float32) * (1.0 - alpha)).astype(np.uint8)

    result[y1:y2, x1:x2] = blended
    return result


def apply_blur_to_rect(
    image: np.ndarray, x: int, y: int, w: int, h: int, radius: int, inplace: bool = False
) -> np.ndarray:
    """
    指定された矩形領域にガウスぼかし処理を施します。

    Args:
        image: 元画像 (H, W, C)
        x, y: 矩形の左上座標
        w, h: 矩形の幅と高さ
        radius: ぼかし半径（ピクセル数）

    Returns:
        np.ndarray: ぼかし処理後の画像
    """
    if radius <= 0 or w <= 0 or h <= 0:
        return image if inplace else image.copy()

    height, width = image.shape[:2]
    x1 = max(0, min(x, width - 1))
    y1 = max(0, min(y, height - 1))
    x2 = max(0, min(x + w, width))
    y2 = max(0, min(y + h, height))

    if x2 <= x1 or y2 <= y1:
        return image if inplace else image.copy()

    result = image if inplace else image.copy()
    roi = result[y1:y2, x1:x2]

    # カーネルサイズは奇数でなければならない
    ksize = radius * 2 + 1
    blurred = cv2.GaussianBlur(roi, (ksize, ksize), 0)

    result[y1:y2, x1:x2] = blurred
    return result


def apply_blur_to_mask(
    image: np.ndarray, mask: np.ndarray, radius: int, inplace: bool = False
) -> np.ndarray:
    """
    指定されたマスク領域（0〜255）にガウスぼかし処理を施します。

    Args:
        image: 元画像 (H, W, C)
        mask: マスク画像 (H, W) または (H, W, 1)
        radius: ぼかし半径（ピクセル数）

    Returns:
        np.ndarray: ぼかし処理後の画像
    """
    if radius <= 0 or not np.any(mask > 0):
        return image if inplace else image.copy()

    if mask.ndim == 3:
        mask_2d = mask[:, :, 0]
    else:
        mask_2d = mask

    coords = np.argwhere(mask_2d > 0)
    if coords.size == 0:
        return image if inplace else image.copy()

    y1, x1 = coords.min(axis=0)
    y2, x2 = coords.max(axis=0) + 1

    # ガウスぼかしによる境界滲みを考慮して、少しROIを広げる
    pad = radius + 2
    height, width = image.shape[:2]
    y1_pad = max(0, y1 - pad)
    x1_pad = max(0, x1 - pad)
    y2_pad = min(height, y2 + pad)
    x2_pad = min(width, x2 + pad)

    result = image if inplace else image.copy()
    roi_img = image[y1_pad:y2_pad, x1_pad:x2_pad]
    roi_mask = mask_2d[y1_pad:y2_pad, x1_pad:x2_pad]

    ksize = radius * 2 + 1
    blurred = cv2.GaussianBlur(roi_img, (ksize, ksize), 0)

    alpha = (roi_mask.astype(np.float32) / 255.0)[:, :, np.newaxis]
    blended = (blurred.astype(np.float32) * alpha + roi_img.astype(np.float32) * (1.0 - alpha)).astype(np.uint8)

    result[y1_pad:y2_pad, x1_pad:x2_pad] = blended
    return result
