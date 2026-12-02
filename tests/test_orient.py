"""
回転矩形の推定・幾何のテスト (test_orient.py)
合成画像（斜めの棒・円）と、画像から対象を見つける「理想的な偽の検出器」を使って、
角度の符号（時計回りが正）・推定の精度・「効果がなければ四角のまま」の安全装置を検証します。
GUI にも本物のモデルにも依存しません。
"""

import math

import cv2
import numpy as np

from mosaic_editor.auto_detect import DetectionBox, DetectorUnavailableError, box_mask
from mosaic_editor.orient import (
    ORIENT_EDGES,
    ORIENT_GRABCUT,
    ORIENT_NONE,
    ORIENT_REDETECT,
    box_from_corners,
    estimate_by_edges,
    estimate_by_grabcut,
    estimate_by_redetect,
    inflate_box,
    long_axis_deg,
    normalize_rotation,
    orient_box,
    orient_boxes,
)

BAR_COLOR = (60, 90, 220)  # BGR
LABEL = "penis"


def _angle_diff(a, b):
    """向き（180度周期）の差の絶対値"""
    return abs(((a - b) + 90.0) % 180.0 - 90.0)


def make_bar_image(angle, length=200, width=50, size=420, seed=0):
    """背景に細長い棒を angle 度（時計回り）で描いた画像と、その真の回転矩形を返す"""
    rng = np.random.default_rng(seed)
    img = np.full((size, size, 3), 200, dtype=np.int16) + rng.integers(-6, 7, (size, size, 3))
    img = np.clip(img, 0, 255).astype(np.uint8)
    truth = DetectionBox.from_center(size / 2.0, size / 2.0, length, width, angle, LABEL, 0.9)
    pts = np.round(np.array(truth.corners())).astype(np.int32)
    cv2.fillPoly(img, [pts], BAR_COLOR)
    cv2.polylines(img, [pts], True, (20, 20, 60), 2)
    return img, truth


def make_disc_image(radius=60, size=420):
    img = np.full((size, size, 3), 200, dtype=np.uint8)
    cv2.circle(img, (size // 2, size // 2), radius, BAR_COLOR, -1)
    cv2.circle(img, (size // 2, size // 2), radius, (20, 20, 60), 2)
    return img, DetectionBox.from_center(size / 2.0, size / 2.0, radius * 2, radius * 2, 0.0, LABEL, 0.9)


def tight_axis_aligned(truth):
    x1, y1, x2, y2 = truth.bounds()
    return DetectionBox(float(round(x1)), float(round(y1)), float(round(x2 - x1)), float(round(y2 - y1)), LABEL, 0.9)


def perfect_detector(bgr):
    """画像中の棒（赤系の領域＋暗い輪郭）の軸に平行な外接矩形を返す、理想的な偽の検出器"""
    b, g, r = (bgr[:, :, i].astype(np.int32) for i in range(3))
    fill = (abs(b - BAR_COLOR[0]) + abs(g - BAR_COLOR[1]) + abs(r - BAR_COLOR[2])) < 90
    outline = (b < 80) & (g < 80) & (r < 110)
    ys, xs = np.nonzero(fill | outline)
    if len(xs) < 20:
        return []
    x, y = int(xs.min()), int(ys.min())
    return [{"class": LABEL, "score": 0.9, "box": [x, y, int(xs.max() - x + 1), int(ys.max() - y + 1)]}]


# ---------------- 幾何 ----------------


def test_corners_contains_and_bounds_follow_clockwise_rotation():
    box = DetectionBox.from_center(100, 100, 80, 20, 90.0)  # 横長を時計回りに90度 -> 縦長
    xs = [p[0] for p in box.corners()]
    ys = [p[1] for p in box.corners()]
    assert (round(min(xs)), round(max(xs)), round(min(ys)), round(max(ys))) == (90, 110, 60, 140)
    assert box.contains(100, 65) and not box.contains(125, 100)

    tilted = DetectionBox.from_center(100, 100, 100, 10, 45.0)  # 時計回りに45度: 右下がり
    assert tilted.contains(130, 130)  # 右下方向の軸上
    assert not tilted.contains(130, 70)  # 右上方向は軸の外
    assert tilted.is_rotated and not DetectionBox(0, 0, 10, 10).is_rotated
    assert not DetectionBox(0, 0, 10, 10, angle=180.0).is_rotated


def test_box_mask_covers_rotated_rectangle_only():
    box = DetectionBox.from_center(100, 100, 120, 30, 45.0)
    mask = box_mask(box, 200, 200)
    area = mask.astype(np.float64).sum() / 255.0
    assert 120 * 30 <= area < 120 * 30 * 1.10  # 縁のピクセルを含めて塗るため、わずかに大きい（覆い漏れを避ける側）
    ys, xs = np.nonzero(mask)
    assert abs(xs.mean() - 99.5) < 0.2 and abs(ys.mean() - 99.5) < 0.2  # 中心が 0.5px ずれていない
    assert mask[100, 100] == 255
    bx1, by1, bx2, by2 = box.bounds()
    assert mask[int(by1) + 1, int(bx1) + 1] == 0  # 外接矩形の隅は枠の外


def test_box_mask_is_clipped_to_image():
    box = DetectionBox.from_center(5, 5, 60, 20, 30.0)
    assert box_mask(box, 40, 40).shape == (40, 40)


def test_normalize_rotation_keeps_same_rectangle():
    cx, cy, w, h, angle = normalize_rotation(50, 60, 100, 20, 100.0)
    assert (w, h) == (20, 100) and abs(angle - 10.0) < 1e-9
    before = DetectionBox.from_center(50, 60, 100, 20, 100.0)
    after = DetectionBox.from_center(cx, cy, w, h, angle)
    assert sorted(round(x) for x, _ in before.corners()) == sorted(round(x) for x, _ in after.corners())
    assert sorted(round(y) for _, y in before.corners()) == sorted(round(y) for _, y in after.corners())


def test_box_from_corners_recovers_geometry():
    truth = DetectionBox.from_center(120, 90, 160, 40, 25.0)
    result = box_from_corners(np.array(truth.corners()))
    assert _angle_diff(long_axis_deg(result), 25.0) < 1e-6
    assert abs(result.w * result.h - 160 * 40) < 1e-6
    assert -45.0 <= result.angle <= 45.0


def test_inflate_box_for_axis_aligned_and_rotated():
    plain = inflate_box(DetectionBox(10, 10, 20, 20), 0.5, 100, 100)
    assert (plain.x, plain.y, plain.w, plain.h) == (0, 0, 40, 40)  # 画像内にクリップ

    rotated = inflate_box(DetectionBox.from_center(50, 50, 100, 20, 30.0), 0.1, 200, 200)
    assert abs(rotated.w - 120) < 1e-9 and abs(rotated.h - 24) < 1e-9
    assert rotated.angle == 30.0 and rotated.center == (50.0, 50.0)


# ---------------- 方式1: 再検出 ----------------


def test_redetect_recovers_angle_sign_and_size():
    for truth_angle in (30.0, -20.0, 60.0, 100.0, 12.0):
        img, truth = make_bar_image(truth_angle)
        result = estimate_by_redetect(img, tight_axis_aligned(truth), perfect_detector)

        assert result is not None, f"angle {truth_angle}: no rotation found"
        assert _angle_diff(long_axis_deg(result), long_axis_deg(truth)) <= 3.0, (truth_angle, result)
        assert abs(result.w * result.h - 200 * 50) < 200 * 50 * 0.15, (truth_angle, result)
        assert abs(result.center[0] - 210) < 4 and abs(result.center[1] - 210) < 4
        assert result.label == LABEL


def test_redetect_keeps_axis_aligned_when_object_is_already_straight():
    img, truth = make_bar_image(0.0)
    assert estimate_by_redetect(img, tight_axis_aligned(truth), perfect_detector) is None


def test_redetect_keeps_axis_aligned_for_round_object():
    img, truth = make_disc_image()
    assert estimate_by_redetect(img, truth, perfect_detector) is None


def test_redetect_ignores_detections_of_other_labels_and_far_objects():
    img, truth = make_bar_image(30.0)

    def wrong_label(bgr):
        return [dict(d, **{"class": "pussy"}) for d in perfect_detector(bgr)]

    assert estimate_by_redetect(img, tight_axis_aligned(truth), wrong_label) is None


# ---------------- 方式2: GrabCut ----------------


def test_grabcut_finds_rotated_rectangle_of_bar():
    for truth_angle in (30.0, -35.0):
        img, truth = make_bar_image(truth_angle)
        result = estimate_by_grabcut(img, tight_axis_aligned(truth))

        assert result is not None, truth_angle
        assert _angle_diff(long_axis_deg(result), long_axis_deg(truth)) <= 8.0, (truth_angle, result)
        assert result.w * result.h < 0.88 * (tight_axis_aligned(truth).w * tight_axis_aligned(truth).h)


def test_grabcut_keeps_axis_aligned_for_round_object():
    img, truth = make_disc_image()
    assert estimate_by_grabcut(img, truth) is None


# ---------------- 方式3: エッジの向き ----------------


def test_edges_estimates_direction_of_bar():
    for truth_angle in (30.0, -35.0):
        img, truth = make_bar_image(truth_angle)
        result = estimate_by_edges(img, tight_axis_aligned(truth))

        assert result is not None, truth_angle
        assert _angle_diff(long_axis_deg(result), long_axis_deg(truth)) <= 10.0, (truth_angle, result)


def test_edges_keeps_axis_aligned_for_round_object():
    img, truth = make_disc_image()
    assert estimate_by_edges(img, truth) is None


# ---------------- 入口 ----------------


def test_orient_box_dispatch_and_fallback():
    img, truth = make_bar_image(30.0)
    box = tight_axis_aligned(truth)

    assert orient_box(img, box, ORIENT_NONE) is box
    assert orient_box(img, box, ORIENT_REDETECT, perfect_detector).is_rotated
    assert orient_box(img, box, ORIENT_GRABCUT).is_rotated
    assert orient_box(img, box, ORIENT_EDGES).is_rotated

    round_img, round_box = make_disc_image()
    assert orient_box(round_img, round_box, ORIENT_REDETECT, perfect_detector) is round_box  # 効果なし -> 元のまま

    raised = False
    try:
        orient_box(img, box, "unknown")
    except ValueError:
        raised = True
    assert raised


def test_orient_boxes_adds_margin_and_survives_failures():
    img, truth = make_bar_image(30.0)
    box = tight_axis_aligned(truth)

    boxes = orient_boxes(img, [box], ORIENT_GRABCUT, margin_ratio=0.1)
    assert len(boxes) == 1 and boxes[0].is_rotated
    plain = orient_boxes(img, [box], ORIENT_GRABCUT, margin_ratio=0.0)[0]
    assert abs(boxes[0].w - plain.w * 1.2) < 1e-6

    errors = []

    def broken_detector(_bgr):
        raise RuntimeError("boom")

    result = orient_boxes(
        img, [box], ORIENT_REDETECT, detector=broken_detector, on_error=lambda b, e: errors.append(str(e))
    )
    assert errors == ["boom"]
    assert len(result) == 1 and not result[0].is_rotated  # 失敗しても枠は残る

    def unavailable(_bgr):
        raise DetectorUnavailableError("no model")

    raised = False
    try:
        orient_boxes(img, [box], ORIENT_REDETECT, detector=unavailable)
    except DetectorUnavailableError:
        raised = True
    assert raised


# ---------------- 診断情報 ----------------


def test_info_explains_why_round_object_stays_axis_aligned():
    img, truth = make_disc_image()
    for method in (ORIENT_REDETECT, ORIENT_GRABCUT, ORIENT_EDGES):
        info = {}
        assert orient_box(img, truth, method, perfect_detector, info=info) is truth
        assert info.get("reason"), method  # 採用しなかった理由が入る


def test_info_has_metrics_when_rotation_is_adopted():
    img, truth = make_bar_image(30.0)
    box = tight_axis_aligned(truth)
    info = {}
    assert orient_box(img, box, ORIENT_EDGES, info=info).is_rotated
    assert info["coherence"] > 0.5 and info["area_ratio"] < 0.88 and "reason" not in info
    info = {}
    assert orient_box(img, box, ORIENT_REDETECT, perfect_detector, info=info).is_rotated
    assert info["area_ratio"] < 0.88 and info["angles_detected"].endswith("/7")
