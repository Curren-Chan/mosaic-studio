"""
枠の直接操作（伸縮・回転）の幾何計算のテスト (test_box_edit.py)
Qt に依存しない純粋なロジックのテストです。
"""

import math

import pytest

from mosaic_editor.auto_detect import DetectionBox
from mosaic_editor.box_edit import (
    RESIZE_HANDLES,
    cursor_bucket,
    handle_point,
    normalize_angle,
    resize_box,
    rotate_box,
    rotate_handle_point,
    to_local,
    to_world,
)


def _box(angle=0.0, cx=100.0, cy=80.0, w=60.0, h=20.0):
    return DetectionBox.from_center(cx, cy, w, h, angle, "penis", 0.9)


def test_local_world_roundtrip():
    box = _box(33.0)
    lx, ly = to_local(box, 150.0, 120.0)
    assert to_world(box, lx, ly) == pytest.approx((150.0, 120.0))
    assert to_local(box, *box.center) == pytest.approx((0.0, 0.0))


def test_handle_points_match_corners():
    box = _box(25.0)
    corners = box.corners()  # TL, TR, BR, BL
    for (sx, sy), corner in zip(((-1, -1), (1, -1), (1, 1), (-1, 1)), corners):
        assert handle_point(box, sx, sy) == pytest.approx(corner)


def test_rotate_handle_is_above_top_edge_in_box_direction():
    box = _box(90.0)  # 時計回りに90度: 上辺は右を向く
    x, y = rotate_handle_point(box, 30.0)
    assert x == pytest.approx(100.0 + 10.0 + 30.0)  # 中心 + h/2 + offset だけ右へ
    assert y == pytest.approx(80.0)


def test_resize_right_edge_keeps_left_edge_fixed():
    box = _box(0.0)  # x: 70..130
    out = resize_box(box, (1, 0), 160.0, 999.0)  # 縦方向のずれは無視される
    assert (out.w, out.h) == pytest.approx((90.0, 20.0))
    assert handle_point(out, -1, 0) == pytest.approx(handle_point(box, -1, 0))
    assert out.center == pytest.approx((115.0, 80.0))


def test_resize_corner_keeps_opposite_corner_fixed_when_rotated():
    box = _box(30.0)
    target = to_world(box, 50.0, 25.0)  # 右下の角を、枠の向きで (50, 25) の位置までドラッグ
    out = resize_box(box, (1, 1), *target)
    assert out.angle == 30.0
    assert (out.w, out.h) == pytest.approx((50.0 + 30.0, 25.0 + 10.0))
    assert handle_point(out, -1, -1) == pytest.approx(handle_point(box, -1, -1))
    assert handle_point(out, 1, 1) == pytest.approx(target)


def test_resize_left_top_handles_use_opposite_anchor():
    box = _box(0.0)
    out = resize_box(box, (-1, -1), 60.0, 60.0)
    assert handle_point(out, 1, 1) == pytest.approx(handle_point(box, 1, 1))
    assert handle_point(out, -1, -1) == pytest.approx((60.0, 60.0))


def test_resize_clamps_to_minimum_without_flipping():
    box = _box(0.0)
    out = resize_box(box, (1, 0), 0.0, 80.0)  # 反対側の辺を越えて引っ張る
    assert out.w == 2.0
    assert handle_point(out, -1, 0) == pytest.approx(handle_point(box, -1, 0))


def test_resize_keep_aspect_for_corner():
    box = _box(0.0, w=60.0, h=20.0)
    out = resize_box(box, (1, 1), 100.0 + 30.0 + 60.0, 80.0 + 10.0 + 5.0, keep_aspect=True)
    assert out.w / out.h == pytest.approx(3.0)
    assert handle_point(out, -1, -1) == pytest.approx(handle_point(box, -1, -1))
    assert out.w == pytest.approx(120.0)  # 幅の伸び(×2)が高さの伸び(×1.25)より大きいので幅に合わせる


def test_rotate_follows_mouse_clockwise():
    box = _box(0.0)
    start = rotate_handle_point(box, 30.0)  # 真上
    out = rotate_box(box, start, (100.0 + 50.0, 80.0))  # 中心の真右へ = 時計回りに90度
    assert out.angle == pytest.approx(90.0)
    assert out.center == pytest.approx(box.center) and (out.w, out.h) == (box.w, box.h)


def test_rotate_snap_and_wrap():
    box = _box(0.0)
    start = rotate_handle_point(box, 30.0)
    out = rotate_box(box, start, (100.0 + 50.0, 80.0 - 50.0 * math.tan(math.radians(-17.0)) * 0.0 - 4.0), snap=15.0)
    assert out.angle % 15.0 == pytest.approx(0.0)
    near = _box(170.0)
    out = rotate_box(near, rotate_handle_point(near, 30.0), (0.0, 0.0))
    assert -180.0 <= out.angle < 180.0


def test_normalize_angle_range():
    assert normalize_angle(190.0) == pytest.approx(-170.0)
    assert normalize_angle(-190.0) == pytest.approx(170.0)
    assert normalize_angle(180.0) == pytest.approx(-180.0)


def test_cursor_bucket_follows_box_rotation():
    straight = _box(0.0)
    assert cursor_bucket(straight, (1, 0)) == 0  # 左右
    assert cursor_bucket(straight, (0, -1)) == 2  # 上下
    assert cursor_bucket(straight, (1, 1)) == 1  # \
    assert cursor_bucket(straight, (1, -1)) == 3  # /
    tilted = _box(45.0)
    assert cursor_bucket(tilted, (1, 0)) == 1  # 右辺が右下を向く → \
    assert cursor_bucket(tilted, (1, 1)) == 2  # 角は真下を向く → 上下
    assert len(set(RESIZE_HANDLES)) == 8
