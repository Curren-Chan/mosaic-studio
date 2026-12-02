"""
回転矩形（DetectionBox）の直接操作の幾何計算（Qt に依存しない純粋なロジック）

Windows の図形編集のように、8方向のハンドルで伸縮し、上のハンドルで回転するための計算です。
- ハンドルは (sx, sy) で表します。sx, sy は -1 / 0 / +1 で、(+1, +1) が右下の角、(0, -1) が上辺の中央
  （「右」「下」は枠自身の向き＝回転後の枠から見た向き）
- 角度は度数で、時計回りが正（画面の y 軸は下向き）

関数はすべてドラッグ開始時の枠（box0）から結果を計算するため、マウスを動かしても誤差が溜まりません。
"""

import math
from typing import Tuple

from mosaic_editor.auto_detect import DetectionBox

MIN_SIZE = 2.0

# 8方向のハンドル（角 → 辺の順）
CORNER_HANDLES = ((-1, -1), (1, -1), (1, 1), (-1, 1))
EDGE_HANDLES = ((0, -1), (1, 0), (0, 1), (-1, 0))
RESIZE_HANDLES = CORNER_HANDLES + EDGE_HANDLES


def to_local(box: DetectionBox, x: float, y: float) -> Tuple[float, float]:
    """画像上の点を、枠の中心を原点・枠の向きを軸とする座標へ変換"""
    cx, cy = box.center
    theta = math.radians(box.angle)
    c, s = math.cos(theta), math.sin(theta)
    dx, dy = x - cx, y - cy
    return dx * c + dy * s, -dx * s + dy * c


def to_world(box: DetectionBox, lx: float, ly: float) -> Tuple[float, float]:
    """枠の座標（中心原点・枠の向き）の点を画像上の座標へ変換"""
    cx, cy = box.center
    theta = math.radians(box.angle)
    c, s = math.cos(theta), math.sin(theta)
    return cx + lx * c - ly * s, cy + lx * s + ly * c


def handle_point(box: DetectionBox, sx: int, sy: int) -> Tuple[float, float]:
    """ハンドル (sx, sy) の画像上の位置"""
    return to_world(box, sx * box.w / 2.0, sy * box.h / 2.0)


def rotate_handle_point(box: DetectionBox, offset: float) -> Tuple[float, float]:
    """回転ハンドル（上辺の中央から外側へ offset だけ離れた位置）の画像上の位置"""
    return to_world(box, 0.0, -box.h / 2.0 - offset)


def resize_box(box0: DetectionBox, handle: Tuple[int, int], mx: float, my: float, keep_aspect: bool = False) -> DetectionBox:
    """
    ハンドルを (mx, my) までドラッグしたときの枠を返します。
    ハンドルの反対側の辺／角は動かず、傾いた枠でも枠の向きに沿って伸縮します。
    keep_aspect=True（角のハンドルのみ有効）で縦横比を保ちます。
    """
    sx, sy = handle
    lx, ly = to_local(box0, mx, my)
    w0, h0 = box0.w, box0.h
    new_w, new_h = w0, h0
    anchor_x = -sx * w0 / 2.0  # 反対側の辺／角（動かさない）
    anchor_y = -sy * h0 / 2.0

    if sx:
        new_w = max(MIN_SIZE, (lx - anchor_x) * sx)
    if sy:
        new_h = max(MIN_SIZE, (ly - anchor_y) * sy)
    if keep_aspect and sx and sy:
        k = max(new_w / w0, new_h / h0)
        new_w, new_h = max(MIN_SIZE, w0 * k), max(MIN_SIZE, h0 * k)

    ncx = anchor_x + sx * new_w / 2.0 if sx else 0.0
    ncy = anchor_y + sy * new_h / 2.0 if sy else 0.0
    wx, wy = to_world(box0, ncx, ncy)
    return DetectionBox.from_center(wx, wy, new_w, new_h, box0.angle, box0.label, box0.score)


def normalize_angle(angle: float) -> float:
    """角度を [-180, 180) に正規化"""
    return (angle + 180.0) % 360.0 - 180.0


def rotate_box(box0: DetectionBox, start: Tuple[float, float], mouse: Tuple[float, float], snap: float = 0.0) -> DetectionBox:
    """
    回転ハンドルを start から mouse までドラッグしたときの枠を返します（中心を軸に回転）。
    snap > 0 のときは、結果の角度を snap 度の倍数に丸めます（例: 15）。
    """
    cx, cy = box0.center
    a0 = math.degrees(math.atan2(start[1] - cy, start[0] - cx))
    a1 = math.degrees(math.atan2(mouse[1] - cy, mouse[0] - cx))
    angle = box0.angle + (a1 - a0)
    if snap > 0:
        angle = round(angle / snap) * snap
    return DetectionBox.from_center(cx, cy, box0.w, box0.h, normalize_angle(angle), box0.label, box0.score)


def cursor_bucket(box: DetectionBox, handle: Tuple[int, int]) -> int:
    """
    ハンドル上で表示する伸縮カーソルの種類。
    0 = 左右 (↔), 1 = 右下がり (\\), 2 = 上下 (↕), 3 = 右上がり (/)
    枠が傾いているときは、ハンドルの実際の向きに合わせて選びます。
    """
    sx, sy = handle
    direction = math.degrees(math.atan2(sy, sx)) + box.angle
    return int(round((direction % 180.0) / 45.0)) % 4
