"""
処理パイプライン (Pipeline Module)
「検出 → 回転の推定 → 効果の適用」を、画面に依存しない関数として提供します。
画面（1枚ずつ）・一括処理・コマンドラインの3か所から同じ処理を使います。
"""

import math
from dataclasses import dataclass
from typing import List, Sequence, Tuple

import numpy as np

from mosaic_editor.auto_detect import (
    DEFAULT_MIN_SCORE,
    DEFAULT_TARGET_LABELS,
    Detector,
    detect_regions,
    to_bgr,
)
from mosaic_editor.geometry import DetectionBox, box_mask
from mosaic_editor.image_processor import (
    apply_blur_to_mask,
    apply_blur_to_rect,
    apply_pixelate_to_mask,
    apply_pixelate_to_rect,
)
from mosaic_editor.modes import EffectMode
from mosaic_editor.orient import ORIENT_NONE, orient_boxes

# モザイクの大きさ（ブロック）の自動設定: 長辺の 1/100。1px では何も変わらないため下限は 2px
AUTO_SIZE_DIVISOR = 100
MIN_EFFECT_SIZE = 2
MAX_EFFECT_SIZE = 100  # 画面のスライダー上限と同じ


@dataclass(frozen=True)
class DetectSettings:
    """検出の設定（ツールバーの内容に対応）"""

    min_score: float = DEFAULT_MIN_SCORE
    margin_ratio: float = 0.0
    orient: str = ORIENT_NONE
    labels: frozenset = DEFAULT_TARGET_LABELS


def auto_effect_size(width: int, height: int) -> int:
    """画像サイズに応じたモザイクの大きさ（長辺の1%・切り上げ。200px以下は一律2px）"""
    size = math.ceil(max(width, height) / AUTO_SIZE_DIVISOR)
    return max(MIN_EFFECT_SIZE, min(MAX_EFFECT_SIZE, size))


def is_noop_effect(effect: str, size: int) -> bool:
    """この設定では画像が変わらないか（1px のモザイクは元の画素そのもの）"""
    return effect == EffectMode.PIXELATE and size <= 1


def detect_boxes(
    image: np.ndarray, detector: Detector, settings: DetectSettings
) -> Tuple[List[DetectionBox], List[Exception]]:
    """
    画像（RGBA / RGB の ndarray）から候補の枠を検出します。

    Returns:
        (候補の枠のリスト, 回転推定に失敗した例外のリスト)

    Raises:
        DetectorUnavailableError: 検出器（モデル・ライブラリ）が利用できない場合
    """
    orient_errors: List[Exception] = []
    rotate = settings.orient != ORIENT_NONE
    # 回転矩形にする場合は、余白なしの枠から角度を推定し、最後に余白を足す
    boxes = detect_regions(
        image,
        detector=detector,
        labels=settings.labels,
        min_score=settings.min_score,
        margin_ratio=0.0 if rotate else settings.margin_ratio,
    )
    if rotate and boxes:
        boxes = orient_boxes(
            to_bgr(image),
            boxes,
            settings.orient,
            detector=detector,
            margin_ratio=settings.margin_ratio,
            on_error=lambda _box, exc: orient_errors.append(exc),
        )
    return boxes, orient_errors


def apply_boxes(image: np.ndarray, boxes: Sequence[DetectionBox], effect: str, size: int) -> np.ndarray:
    """
    枠すべてにモザイク／ぼかしを適用した画像を返します（元の配列は変更しません）。
    回転した枠は、その形のマスクで適用します。
    """
    result = image.copy()
    height, width = result.shape[:2]
    for box in boxes:
        if box.is_rotated:
            mask = box_mask(box, height, width)
            if effect == EffectMode.PIXELATE:
                apply_pixelate_to_mask(result, mask, size, inplace=True)
            else:
                apply_blur_to_mask(result, mask, size, inplace=True)
        else:
            x, y, w, h = int(round(box.x)), int(round(box.y)), int(round(box.w)), int(round(box.h))
            if effect == EffectMode.PIXELATE:
                apply_pixelate_to_rect(result, x, y, w, h, size, inplace=True)
            else:
                apply_blur_to_rect(result, x, y, w, h, size, inplace=True)
    return result


def describe_boxes_edit(boxes: Sequence[DetectionBox], effect: str, size: int) -> str:
    """履歴・ステータスバーに出す操作名"""
    rotated = sum(1 for box in boxes if box.is_rotated)
    count_text = f"{len(boxes)}箇所" + (f" うち回転{rotated}" if rotated else "")
    if effect == EffectMode.PIXELATE:
        return f"自動検出モザイク ({count_text}, 粗さ: {size})"
    return f"自動検出ぼかし ({count_text}, 半径: {size})"
