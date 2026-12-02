"""
回転矩形の推定モジュール (Orientation Module)
検出器が返す「軸に平行な枠」から、対象の向きに合わせた回転矩形を推定し、
斜めに描かれた対象でモザイクが必要以上に大きくならないようにします。

角度の規約: 度。時計回りが正（画面は y が下向きなので、+x 方向から +y 方向へ回る向き）。

推定方式（どれも「面積が十分小さくならなければ四角のまま」という安全装置つきです）:
  - redetect : 画像を回しながら検出器を再実行し、枠が最も細くなる角度を採用（新しいモデル不要）
  - grabcut  : 枠の中の対象を GrabCut で切り出し、最小外接の回転矩形を採用
  - edges    : 輪郭線（エッジ）の向きの偏りから角度を推定し、その向きで枠を作り直す
絵柄によって向き不向きが違うため、scripts/compare_orientation.py で見比べられます。
"""

import math
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from mosaic_editor.auto_detect import DetectionBox, Detector, DetectorUnavailableError, expand_box

ORIENT_NONE = "none"
ORIENT_REDETECT = "redetect"
ORIENT_GRABCUT = "grabcut"
ORIENT_EDGES = "edges"
ORIENT_METHODS = (ORIENT_REDETECT, ORIENT_GRABCUT, ORIENT_EDGES)

# 回転矩形の面積が、軸に平行な枠より少なくともこの割合だけ小さくならなければ採用しない
MIN_AREA_GAIN = 0.12


# ---------------- 幾何ヘルパー ----------------


def normalize_rotation(cx: float, cy: float, w: float, h: float, angle: float) -> Tuple[float, float, float, float, float]:
    """同じ矩形を表したまま、角度を [-45, 45] 度に収めます（90度ごとに幅と高さを入れ替える）"""
    k = int(round(angle / 90.0))
    angle -= 90.0 * k
    if k % 2:
        w, h = h, w
    return cx, cy, w, h, angle


def box_from_corners(corners: np.ndarray, label: str = "", score: float = 0.0) -> DetectionBox:
    """四隅（cv2.boxPoints の出力など、隣り合う順）から、正規化した回転矩形を作ります"""
    pts = np.asarray(corners, dtype=np.float64).reshape(4, 2)
    edge_w = pts[1] - pts[0]
    edge_h = pts[2] - pts[1]
    w = float(np.hypot(edge_w[0], edge_w[1]))
    h = float(np.hypot(edge_h[0], edge_h[1]))
    angle = math.degrees(math.atan2(edge_w[1], edge_w[0]))
    cx, cy = float(pts[:, 0].mean()), float(pts[:, 1].mean())
    cx, cy, w, h, angle = normalize_rotation(cx, cy, w, h, angle)
    return DetectionBox.from_center(cx, cy, w, h, angle, label, score)


def long_axis_deg(box: DetectionBox) -> float:
    """長い辺の向き（時計回り・水平から）を [-90, 90) 度で返します"""
    angle = box.angle if box.w >= box.h else box.angle + 90.0
    return (angle + 90.0) % 180.0 - 90.0


def inflate_box(box: DetectionBox, ratio: float, img_w: int, img_h: int) -> Optional[DetectionBox]:
    """
    枠を幅・高さに対する割合だけ外側へ広げます。
    軸に平行な枠は画像内にクリップし、回転した枠は中心を保ったまま拡大します（画像外へはみ出してもよい）。
    """
    if not box.is_rotated:
        return expand_box(box, ratio, img_w, img_h)
    cx, cy = box.center
    return DetectionBox.from_center(
        cx, cy, box.w * (1.0 + 2.0 * ratio), box.h * (1.0 + 2.0 * ratio), box.angle, box.label, box.score
    )


def _box_region(box: DetectionBox, img_w: int, img_h: int, pad_ratio: float = 0.0) -> Tuple[int, int, int, int]:
    """枠を囲む領域（余白つき）を画像内にクリップして (x1, y1, x2, y2) で返します"""
    bx1, by1, bx2, by2 = box.bounds()
    pad_x = (bx2 - bx1) * pad_ratio
    pad_y = (by2 - by1) * pad_ratio
    x1 = max(0, int(math.floor(bx1 - pad_x)))
    y1 = max(0, int(math.floor(by1 - pad_y)))
    x2 = min(img_w, int(math.ceil(bx2 + pad_x)))
    y2 = min(img_h, int(math.ceil(by2 + pad_y)))
    return x1, y1, x2, y2


# ---------------- 方式1: 画像を回して再検出 ----------------


def _patch_at(bgr: np.ndarray, cx: float, cy: float, side: int, alpha: float) -> Tuple[np.ndarray, np.ndarray]:
    """
    画像の内容を (cx, cy) を中心に時計回りに alpha 度回し、(cx, cy) を中心とする side x side を切り出します。
    返す行列は「元画像座標 -> 切り出し画像座標」のアフィン変換 (2x3) です。
    """
    matrix = cv2.getRotationMatrix2D((float(cx), float(cy)), -alpha, 1.0)  # OpenCV は反時計回りが正
    matrix[0, 2] += side / 2.0 - cx
    matrix[1, 2] += side / 2.0 - cy
    patch = cv2.warpAffine(bgr, matrix, (side, side), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return patch, matrix


def _pick_detection(dets: Iterable[dict], label: str, side: int, max_dist: float) -> Optional[dict]:
    """切り出し画像の中心に最も近い（同ラベルの）検出のうち、最もスコアが高いものを返します"""
    best = None
    for det in dets:
        if label and det.get("class") != label:
            continue
        x, y, w, h = det["box"]
        if math.hypot(x + w / 2.0 - side / 2.0, y + h / 2.0 - side / 2.0) > max_dist:
            continue
        if best is None or det["score"] > best["score"]:
            best = det
    return best


def estimate_by_redetect(
    bgr: np.ndarray,
    box: DetectionBox,
    detector: Detector,
    coarse_step: float = 15.0,
    refine_steps: Sequence[float] = (7.5, 3.75, 1.875),
    min_gain: float = MIN_AREA_GAIN,
    score_ratio: float = 0.5,
    info: Optional[dict] = None,
) -> Optional[DetectionBox]:
    """
    対象を [-45, 45] 度の範囲で回しながら検出器を再実行し、検出枠の面積が最小になる角度を探します。
    対象の軸が画面の縦横に揃ったとき、検出枠が最も細くなる、という性質を使います。
    """
    img_h, img_w = bgr.shape[:2]
    cx, cy = box.center
    side = max(32, int(math.ceil(math.hypot(box.w, box.h) * 1.6)))
    max_dist = max(box.w, box.h) * 0.5

    cache: dict = {}

    def run(alpha: float):
        key = round(alpha, 4)
        if key not in cache:
            patch, matrix = _patch_at(bgr, cx, cy, side, alpha)
            cache[key] = (_pick_detection(detector(patch), box.label, side, max_dist), matrix)
        return cache[key]

    if info is not None:
        info.clear()
    base_det, _ = run(0.0)
    base_area = base_det["box"][2] * base_det["box"][3] if base_det else box.w * box.h
    base_score = base_det["score"] if base_det else (box.score or 0.0)

    def area_at(alpha: float) -> Optional[float]:
        det = run(alpha)[0]
        if det is None or det["score"] < score_ratio * base_score:
            return None
        return float(det["box"][2] * det["box"][3])

    best_alpha = 0.0
    best_area = area_at(0.0)
    if best_area is None:
        best_area = base_area

    alpha = -45.0
    found = tried = 0
    while alpha <= 45.0 + 1e-9:
        area = area_at(alpha)
        tried += 1
        found += area is not None
        if area is not None and area < best_area - 1e-6:
            best_alpha, best_area = alpha, area
        alpha += coarse_step

    for step in refine_steps:
        for candidate in (best_alpha - step, best_alpha + step):
            area = area_at(candidate)
            if area is not None and area < best_area - 1e-6:
                best_alpha, best_area = candidate, area

    if info is not None:
        info.update(
            base_found=base_det is not None,
            angles_detected=f"{found}/{tried}",
            best_angle=-best_alpha,
            area_ratio=best_area / base_area if base_area else 1.0,
        )
    if best_alpha == 0.0 or best_area > (1.0 - min_gain) * base_area:
        if info is not None:
            if base_det is None:
                info["reason"] = "回さない状態で対象を再検出できなかった"
            elif found <= 1:
                info["reason"] = "回した画像ではほぼ検出されなかった（モデルが傾いた絵に反応しない）"
            elif best_alpha == 0.0:
                info["reason"] = "傾けるより元の向きの検出枠のほうが小さかった（すでに真っすぐ／丸い）"
            else:
                info["reason"] = "傾けても検出枠が十分小さくならなかった"
        return None

    det, matrix = run(best_alpha)
    x, y, w, h = det["box"]
    inverse = cv2.invertAffineTransform(matrix)
    ocx = inverse[0, 0] * (x + w / 2.0) + inverse[0, 1] * (y + h / 2.0) + inverse[0, 2]
    ocy = inverse[1, 0] * (x + w / 2.0) + inverse[1, 1] * (y + h / 2.0) + inverse[1, 2]
    # 内容を時計回りに alpha 回して揃ったので、元画像での対象の傾きは -alpha
    cx_n, cy_n, w_n, h_n, angle_n = normalize_rotation(float(ocx), float(ocy), float(w), float(h), -best_alpha)
    return DetectionBox.from_center(cx_n, cy_n, w_n, h_n, angle_n, box.label, float(det["score"]))


# ---------------- 方式2: GrabCut で輪郭を切り出す ----------------


def estimate_by_grabcut(
    bgr: np.ndarray,
    box: DetectionBox,
    iterations: int = 5,
    max_side: int = 320,
    min_ratio: float = 0.05,
    max_ratio: float = 1.0 - MIN_AREA_GAIN,
    info: Optional[dict] = None,
) -> Optional[DetectionBox]:
    """枠の中の対象を GrabCut で前景として切り出し、その最小外接の回転矩形を返します"""
    if info is not None:
        info.clear()
    img_h, img_w = bgr.shape[:2]
    x1, y1, x2, y2 = _box_region(box, img_w, img_h, pad_ratio=0.15)
    if x2 - x1 < 8 or y2 - y1 < 8:
        if info is not None:
            info["reason"] = "枠が小さすぎる"
        return None

    crop = bgr[y1:y2, x1:x2]
    scale = min(1.0, max_side / float(max(crop.shape[:2])))
    if scale < 1.0:
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    crop_h, crop_w = crop.shape[:2]

    bx1, by1, bx2, by2 = box.bounds()
    rx1 = int(np.clip(round((bx1 - x1) * scale), 0, crop_w - 1))
    ry1 = int(np.clip(round((by1 - y1) * scale), 0, crop_h - 1))
    rx2 = int(np.clip(round((bx2 - x1) * scale), rx1 + 1, crop_w))
    ry2 = int(np.clip(round((by2 - y1) * scale), ry1 + 1, crop_h))

    mask = np.full((crop_h, crop_w), cv2.GC_BGD, dtype=np.uint8)
    mask[ry1:ry2, rx1:rx2] = cv2.GC_PR_FGD
    # 枠の中心のごく小さな領域だけを確実に対象とみなす（広げすぎると細い対象の外側まで前景になる）
    core_w, core_h = max(1.0, (rx2 - rx1) * 0.03), max(1.0, (ry2 - ry1) * 0.03)
    mid_x, mid_y = (rx1 + rx2) / 2.0, (ry1 + ry2) / 2.0
    mask[int(mid_y - core_h) : int(mid_y + core_h) + 1, int(mid_x - core_w) : int(mid_x + core_w) + 1] = cv2.GC_FGD

    background_model = np.zeros((1, 65), dtype=np.float64)
    foreground_model = np.zeros((1, 65), dtype=np.float64)
    try:
        cv2.grabCut(crop, mask, None, background_model, foreground_model, iterations, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        if info is not None:
            info["reason"] = "GrabCut が失敗した"
        return None

    foreground = ((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)).astype(np.uint8)
    foreground = cv2.morphologyEx(foreground, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    _count, labels = cv2.connectedComponents(foreground)
    component = labels[int(np.clip(mid_y, 0, crop_h - 1)), int(np.clip(mid_x, 0, crop_w - 1))]
    if component == 0:
        if info is not None:
            info["reason"] = "枠の中心が前景として切り出されなかった"
        return None

    contours, _hier = cv2.findContours((labels == component).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        if info is not None:
            info["reason"] = "輪郭が取れなかった"
        return None
    points = np.vstack(contours).reshape(-1, 2).astype(np.float32)
    corners = cv2.boxPoints(cv2.minAreaRect(points)).astype(np.float64)
    corners = corners / scale + np.array([x1, y1], dtype=np.float64)

    result = box_from_corners(corners, box.label, box.score)
    ratio = (result.w * result.h) / max(box.w * box.h, 1e-9)
    if info is not None:
        info.update(area_ratio=ratio, angle=result.angle)
    if not (min_ratio <= ratio <= max_ratio):
        if info is not None:
            info["reason"] = (
                "切り出した領域が小さすぎる（対象を取り損ねた可能性）" if ratio < min_ratio
                else "切り出した領域が枠とほぼ同じ大きさ（背景と区別できない／丸い）"
            )
        return None
    return result


# ---------------- 方式3: エッジの向きから推定 ----------------


def _weighted_percentile(values: np.ndarray, weights: np.ndarray, q: float) -> float:
    order = np.argsort(values)
    values, weights = values[order], weights[order]
    cumulative = np.cumsum(weights)
    return float(np.interp(q / 100.0 * cumulative[-1], cumulative, values))


def estimate_by_edges(
    bgr: np.ndarray,
    box: DetectionBox,
    min_coherence: float = 0.2,
    percentiles: Tuple[float, float] = (3.0, 97.0),
    min_gain: float = MIN_AREA_GAIN,
    info: Optional[dict] = None,
) -> Optional[DetectionBox]:
    """
    枠の中の輪郭線（強いエッジ）の向きの偏りから対象の向きを推定し、その向きに沿った矩形を作ります。
    細長い対象は輪郭線の多くが長軸と平行になる、という性質を使います（中央寄りのエッジを重視）。
    """
    if info is not None:
        info.clear()
    img_h, img_w = bgr.shape[:2]
    x1, y1, x2, y2 = _box_region(box, img_w, img_h)
    if x2 - x1 < 8 or y2 - y1 < 8:
        if info is not None:
            info["reason"] = "枠が小さすぎる"
        return None

    gray = cv2.cvtColor(bgr[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (0, 0), 1.2).astype(np.float32)
    grad_x = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    grad_y = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    magnitude = np.hypot(grad_x, grad_y)

    crop_h, crop_w = gray.shape
    yy, xx = np.mgrid[0:crop_h, 0:crop_w].astype(np.float32)
    centre_weight = np.exp(
        -0.5 * (((xx - crop_w / 2.0) / (crop_w * 0.35)) ** 2 + ((yy - crop_h / 2.0) / (crop_h * 0.35)) ** 2)
    )
    threshold = np.percentile(magnitude, 70)
    weight = magnitude * centre_weight * (magnitude >= threshold)
    total = float(weight.sum())
    if total <= 0.0:
        if info is not None:
            info["reason"] = "輪郭線が見つからない"
        return None

    theta = np.arctan2(grad_y, grad_x)  # 勾配の向き（画面上で時計回りが正）
    sum_cos = float((weight * np.cos(2.0 * theta)).sum())
    sum_sin = float((weight * np.sin(2.0 * theta)).sum())
    coherence = math.hypot(sum_cos, sum_sin) / total
    if info is not None:
        info["coherence"] = coherence
    if coherence < min_coherence:
        if info is not None:
            info["reason"] = f"輪郭線の向きに偏りがない（{coherence:.2f} < {min_coherence}）"
        return None  # 向きに偏りがない（丸い対象など）

    edge_angle = math.degrees(0.5 * math.atan2(sum_sin, sum_cos)) + 90.0  # エッジに沿った向き
    rad = math.radians(edge_angle)
    cos_a, sin_a = math.cos(rad), math.sin(rad)

    ys, xs = np.nonzero(weight > 0)
    point_weights = weight[ys, xs]
    px = xs.astype(np.float64) - crop_w / 2.0
    py = ys.astype(np.float64) - crop_h / 2.0
    along = px * cos_a + py * sin_a
    across = -px * sin_a + py * cos_a
    lo, hi = percentiles
    u0, u1 = _weighted_percentile(along, point_weights, lo), _weighted_percentile(along, point_weights, hi)
    v0, v1 = _weighted_percentile(across, point_weights, lo), _weighted_percentile(across, point_weights, hi)
    if u1 - u0 < 2.0 or v1 - v0 < 2.0:
        if info is not None:
            info["reason"] = "輪郭線の範囲が狭すぎる"
        return None

    mid_u, mid_v = (u0 + u1) / 2.0, (v0 + v1) / 2.0
    cx = x1 + crop_w / 2.0 + mid_u * cos_a - mid_v * sin_a
    cy = y1 + crop_h / 2.0 + mid_u * sin_a + mid_v * cos_a
    cx, cy, w, h, angle = normalize_rotation(cx, cy, u1 - u0, v1 - v0, edge_angle)

    if info is not None:
        info.update(area_ratio=(w * h) / (box.w * box.h), angle=angle)
    if (w * h) > (1.0 - min_gain) * (box.w * box.h):
        if info is not None:
            info["reason"] = "傾けても枠が十分小さくならなかった"
        return None
    return DetectionBox.from_center(cx, cy, w, h, angle, box.label, box.score)


# ---------------- 入口 ----------------


def orient_box(
    bgr: np.ndarray,
    box: DetectionBox,
    method: str,
    detector: Optional[Detector] = None,
    info: Optional[dict] = None,
) -> DetectionBox:
    """
    方式を指定して回転矩形を推定します。推定できない・効果が小さいときは、元の枠をそのまま返します。
    info に dict を渡すと、判断の根拠（採用しなかった理由、面積比など）が入ります（診断用）。
    """
    if method == ORIENT_NONE:
        return box
    if method == ORIENT_REDETECT:
        if detector is None:
            raise ValueError("redetect には検出器が必要です")
        result = estimate_by_redetect(bgr, box, detector, info=info)
    elif method == ORIENT_GRABCUT:
        result = estimate_by_grabcut(bgr, box, info=info)
    elif method == ORIENT_EDGES:
        result = estimate_by_edges(bgr, box, info=info)
    else:
        raise ValueError(f"未知の方式です: {method}")
    return result if result is not None else box


def orient_boxes(
    bgr: np.ndarray,
    boxes: Iterable[DetectionBox],
    method: str,
    detector: Optional[Detector] = None,
    margin_ratio: float = 0.0,
    on_error: Optional[Callable[[DetectionBox, Exception], None]] = None,
) -> List[DetectionBox]:
    """
    枠（余白なしの軸に平行な枠）をまとめて回転矩形へ変換し、最後に余白を足します。
    1件で推定に失敗しても、その枠は軸に平行なまま残して処理を続けます（検出器が使えない例外だけは伝えます）。
    """
    img_h, img_w = bgr.shape[:2]
    result: List[DetectionBox] = []
    for box in boxes:
        try:
            oriented = orient_box(bgr, box, method, detector)
        except DetectorUnavailableError:
            raise
        except Exception as exc:  # 推定の失敗で全体を止めない
            if on_error is not None:
                on_error(box, exc)
            oriented = box
        inflated = inflate_box(oriented, margin_ratio, img_w, img_h)
        if inflated is not None:
            result.append(inflated)
    return result
