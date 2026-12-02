"""
幾何モジュール (Geometry Module)
画像座標系の検出矩形（回転可）と、そのマスク生成。Qt・検出器に依存しません。
"""

import math
from dataclasses import dataclass
from typing import List, Tuple

import cv2
import numpy as np


@dataclass(frozen=True)
class DetectionBox:
    """
    画像座標系（左上原点・ピクセル）の検出矩形。

    (x, y, w, h) は回転前の矩形で、angle（度・時計回りが正）だけ、その中心を軸に回した矩形を表します。
    angle が 0 のときは従来どおりの軸に平行な矩形です。
    """

    x: float
    y: float
    w: float
    h: float
    label: str = ""
    score: float = 0.0
    angle: float = 0.0

    @classmethod
    def from_center(
        cls, cx: float, cy: float, w: float, h: float, angle: float = 0.0, label: str = "", score: float = 0.0
    ) -> "DetectionBox":
        """中心・大きさ・角度から矩形を作ります"""
        return cls(cx - w / 2.0, cy - h / 2.0, w, h, label, score, angle)

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def center(self) -> Tuple[float, float]:
        return (self.x + self.w / 2.0, self.y + self.h / 2.0)

    @property
    def is_rotated(self) -> bool:
        """軸に平行でない（180度の倍数でない）角度を持つか"""
        return abs(math.sin(math.radians(self.angle))) > 1e-6

    def corners(self) -> List[Tuple[float, float]]:
        """回転後の四隅（左上, 右上, 右下, 左下 の順）。画像座標"""
        cx, cy = self.center
        rad = math.radians(self.angle)
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        points = []
        for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            lx, ly = dx * self.w / 2.0, dy * self.h / 2.0
            points.append((cx + lx * cos_a - ly * sin_a, cy + lx * sin_a + ly * cos_a))
        return points

    def bounds(self) -> Tuple[float, float, float, float]:
        """回転後の矩形を囲む、軸に平行な矩形 (x1, y1, x2, y2)"""
        pts = self.corners()
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    def contains(self, px: float, py: float) -> bool:
        if not self.is_rotated:
            return self.x <= px <= self.right and self.y <= py <= self.bottom
        cx, cy = self.center
        rad = math.radians(self.angle)
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        dx, dy = px - cx, py - cy
        local_x = dx * cos_a + dy * sin_a  # -angle 回転して矩形の座標系へ
        local_y = -dx * sin_a + dy * cos_a
        return abs(local_x) <= self.w / 2.0 and abs(local_y) <= self.h / 2.0


def box_mask(box: DetectionBox, height: int, width: int) -> np.ndarray:
    """矩形（回転していてもよい）を塗りつぶした 0..255 のマスク (H, W) を返します。縁はなめらかです"""
    mask = np.zeros((height, width), dtype=np.uint8)
    # 画像座標（ピクセルの左上が整数）から OpenCV の座標（ピクセルの中心が整数）へ 0.5px ずらす
    pts = np.round((np.array(box.corners(), dtype=np.float64) - 0.5) * 16.0).astype(np.int32)
    cv2.fillPoly(mask, [pts], 255, lineType=cv2.LINE_AA, shift=4)  # shift=4: 1/16px 単位の座標
    return mask
