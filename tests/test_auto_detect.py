"""
自動検出ロジックのテスト (test_auto_detect.py)
検出器の出力の絞り込み・矩形の拡張・色順の変換・YOLO出力の復号など、GUIに依存しない部分を検証します。
NudeNet / ONNX モデル本体には依存せず、偽の検出器・偽のセッションを注入して確認します。
"""

import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from mosaic_editor.auto_detect import (
    ANIME_LABELS,
    ANIME_TARGET_LABELS,
    DEFAULT_TARGET_LABELS,
    NUDENET_TARGET_LABELS,
    AnimeCensorDetector,
    DetectionBox,
    DetectorUnavailableError,
    NudeNetDetector,
    decode_yolo_output,
    default_model_path,
    detect_regions,
    expand_box,
    filter_detections,
    letterbox,
    to_bgr,
)


def _raw(label, score, box):
    return {"class": label, "score": score, "box": list(box)}


# ---------------- 絞り込み・矩形処理 ----------------


def test_detection_box_contains():
    box = DetectionBox(10, 20, 30, 40)
    assert box.contains(10, 20)
    assert box.contains(40, 60)
    assert box.contains(25, 30)
    assert not box.contains(9, 30)
    assert not box.contains(25, 61)


def test_expand_box_adds_margin_and_clamps_to_image():
    box = DetectionBox(10, 10, 20, 20, "X", 0.5)
    expanded = expand_box(box, 0.5, 100, 100)
    # 幅・高さの50%（=10px）ぶん外側へ広がる
    assert (expanded.x, expanded.y, expanded.w, expanded.h) == (0, 0, 40, 40)
    assert expanded.label == "X" and expanded.score == 0.5

    # 画像端を超える分はクリップされる
    near_edge = DetectionBox(90, 90, 20, 20)
    clipped = expand_box(near_edge, 0.5, 100, 100)
    assert clipped.right == 100 and clipped.bottom == 100


def test_expand_box_returns_none_when_no_area_left():
    assert expand_box(DetectionBox(200, 200, 10, 10), 0.0, 100, 100) is None
    assert expand_box(DetectionBox(10, 10, 1, 1), 0.0, 100, 100) is None


def test_filter_detections_keeps_only_target_labels_above_score_sorted():
    raw = [
        _raw("FEMALE_GENITALIA_EXPOSED", 0.60, (10, 10, 20, 20)),
        _raw("FACE_FEMALE", 0.99, (50, 50, 20, 20)),  # 対象外ラベル
        _raw("MALE_GENITALIA_EXPOSED", 0.10, (60, 60, 20, 20)),  # 信頼度不足
        _raw("ANUS_EXPOSED", 0.90, (30, 30, 10, 10)),
    ]
    boxes = filter_detections(raw, 200, 200, min_score=0.25, margin_ratio=0.0)

    assert [b.label for b in boxes] == ["ANUS_EXPOSED", "FEMALE_GENITALIA_EXPOSED"]
    assert (boxes[0].x, boxes[0].y, boxes[0].w, boxes[0].h) == (30, 30, 10, 10)


def test_filter_detections_custom_labels_include_breast():
    raw = [_raw("FEMALE_BREAST_EXPOSED", 0.8, (10, 10, 30, 30))]
    assert filter_detections(raw, 100, 100, margin_ratio=0.0) == []
    boxes = filter_detections(raw, 100, 100, labels={"FEMALE_BREAST_EXPOSED"}, margin_ratio=0.0)
    assert len(boxes) == 1


def test_default_labels_cover_both_models_genitals_only():
    assert NUDENET_TARGET_LABELS == {"FEMALE_GENITALIA_EXPOSED", "MALE_GENITALIA_EXPOSED", "ANUS_EXPOSED"}
    assert ANIME_TARGET_LABELS == {"penis", "pussy"}
    assert DEFAULT_TARGET_LABELS == NUDENET_TARGET_LABELS | ANIME_TARGET_LABELS
    assert "nipple_f" not in DEFAULT_TARGET_LABELS  # 乳首は既定では対象外


def test_to_bgr_swaps_channels_and_drops_alpha():
    rgba = np.zeros((2, 2, 4), dtype=np.uint8)
    rgba[:, :] = (10, 20, 30, 255)
    bgr = to_bgr(rgba)
    assert bgr.shape == (2, 2, 3)
    assert tuple(bgr[0, 0]) == (30, 20, 10)

    rgb = np.zeros((2, 2, 3), dtype=np.uint8)
    rgb[:, :] = (10, 20, 30)
    assert tuple(to_bgr(rgb)[1, 1]) == (30, 20, 10)


def test_detect_regions_passes_bgr_to_detector_and_returns_boxes():
    image = np.zeros((100, 120, 4), dtype=np.uint8)
    image[:, :] = (10, 20, 30, 255)
    seen = []

    def fake_detector(bgr):
        seen.append(bgr)
        return [_raw("FEMALE_GENITALIA_EXPOSED", 0.7, (20, 30, 40, 20))]

    boxes = detect_regions(image, detector=fake_detector, margin_ratio=0.0)

    assert len(seen) == 1
    assert seen[0].shape == (100, 120, 3)
    assert tuple(seen[0][0, 0]) == (30, 20, 10)  # 検出器には BGR で渡る
    assert [(b.x, b.y, b.w, b.h) for b in boxes] == [(20, 30, 40, 20)]


def test_detect_regions_empty_image_does_not_call_detector():
    def must_not_be_called(_bgr):
        raise AssertionError("empty image must not reach the detector")

    assert detect_regions(np.zeros((0, 0, 4), dtype=np.uint8), detector=must_not_be_called) == []


def test_nudenet_detector_raises_unavailable_when_package_missing():
    saved = sys.modules.get("nudenet", "__absent__")
    sys.modules["nudenet"] = None  # import nudenet を ImportError にする
    try:
        raised = False
        try:
            NudeNetDetector()(np.zeros((8, 8, 3), dtype=np.uint8))
        except DetectorUnavailableError as exc:
            raised = True
            assert "pip install --no-deps nudenet" in str(exc)
        assert raised, "DetectorUnavailableError was not raised"
    finally:
        if saved == "__absent__":
            sys.modules.pop("nudenet", None)
        else:
            sys.modules["nudenet"] = saved


# ---------------- アニメ・イラスト用 (YOLOv8 ONNX) ----------------


def _yolo_output(anchors, num_classes=3, n=8400):
    """anchors: [(cx, cy, w, h, class_index, score), ...] -> (1, 4+nc, n) の YOLOv8 形式"""
    out = np.zeros((1, 4 + num_classes, n), dtype=np.float32)
    for i, (cx, cy, w, h, class_index, score) in enumerate(anchors):
        out[0, 0, i], out[0, 1, i], out[0, 2, i], out[0, 3, i] = cx, cy, w, h
        out[0, 4 + class_index, i] = score
    return out


# 1280x640 の画像を 640 に収めると scale=0.5, 余白は上下に 160px ずつ。
# 元画像の (x=400, y=200, w=200, h=100) は入力上で (cx=250, cy=285, w=100, h=50)
_ORIGINAL_BOX = [400, 200, 200, 100]
_ANCHOR = (250, 285, 100, 50)


def test_letterbox_geometry_and_tensor_layout():
    image = np.zeros((640, 1280, 3), dtype=np.uint8)
    image[:, :] = (10, 20, 30)  # B, G, R

    tensor, scale, pad_x, pad_y = letterbox(image, 640)

    assert tensor.shape == (1, 3, 640, 640) and tensor.dtype == np.float32
    assert (scale, pad_x, pad_y) == (0.5, 0, 160)
    assert abs(tensor[0, 0, 320, 320] - 30 / 255) < 1e-3  # チャンネル0 = R
    assert abs(tensor[0, 2, 320, 320] - 10 / 255) < 1e-3  # チャンネル2 = B
    assert abs(tensor[0, 0, 10, 10] - 114 / 255) < 1e-3  # 余白は灰色
    assert tensor.max() <= 1.0 and tensor.min() >= 0.0


def test_decode_maps_boxes_back_to_original_coordinates():
    output = _yolo_output([(*_ANCHOR, 1, 0.9)])

    result = decode_yolo_output(output, ANIME_LABELS, 1280, 640, 0.5, 0, 160)

    assert result == [{"class": "penis", "score": result[0]["score"], "box": _ORIGINAL_BOX}]
    assert abs(result[0]["score"] - 0.9) < 1e-6


def test_decode_applies_nms_per_class_and_sorts_by_score():
    output = _yolo_output(
        [
            (*_ANCHOR, 2, 0.90),  # pussy
            (_ANCHOR[0] + 2, _ANCHOR[1] + 2, 100, 50, 2, 0.80),  # ほぼ同じ位置の重複 -> 除去される
            (*_ANCHOR, 1, 0.70),  # 同じ位置でも別クラスは残る
        ]
    )

    result = decode_yolo_output(output, ANIME_LABELS, 1280, 640, 0.5, 0, 160)

    assert [(d["class"], round(d["score"], 2)) for d in result] == [("pussy", 0.9), ("penis", 0.7)]


def test_decode_drops_scores_below_floor():
    output = _yolo_output([(*_ANCHOR, 1, 0.02)])
    assert decode_yolo_output(output, ANIME_LABELS, 1280, 640, 0.5, 0, 160) == []


def test_decode_clips_boxes_to_image():
    # 入力上で画像の外へはみ出す矩形（上の余白に食い込む）
    output = _yolo_output([(320, 150, 200, 200, 1, 0.9)])
    result = decode_yolo_output(output, ANIME_LABELS, 1280, 640, 0.5, 0, 160)
    x, y, w, h = result[0]["box"]
    assert x >= 0 and y >= 0 and x + w <= 1280 and y + h <= 640


def test_decode_accepts_transposed_and_objectness_layouts():
    base = _yolo_output([(*_ANCHOR, 1, 0.9)])

    transposed = np.ascontiguousarray(base.transpose(0, 2, 1))  # (1, N, 7)
    result = decode_yolo_output(transposed, ANIME_LABELS, 1280, 640, 0.5, 0, 160)
    assert [d["box"] for d in result] == [_ORIGINAL_BOX]

    with_objectness = np.zeros((1, 8, 8400), dtype=np.float32)  # 4 + 1 + 3
    with_objectness[0, 0:4, 0] = _ANCHOR
    with_objectness[0, 4, 0] = 0.9  # objectness
    with_objectness[0, 6, 0] = 1.0  # class 1 = penis
    result = decode_yolo_output(with_objectness, ANIME_LABELS, 1280, 640, 0.5, 0, 160)
    assert result[0]["class"] == "penis" and abs(result[0]["score"] - 0.9) < 1e-6


def test_decode_unexpected_shape_raises_value_error():
    for bad in (np.zeros((1, 9, 8400), dtype=np.float32), np.zeros((8400,), dtype=np.float32)):
        raised = False
        try:
            decode_yolo_output(bad, ANIME_LABELS, 100, 100, 1.0, 0, 0)
        except ValueError as exc:
            raised = True
            assert "想定外" in str(exc)
        assert raised


class _FakeSession:
    def __init__(self, output, input_shape=(1, 3, 640, 640)):
        self.output = output
        self.input_shape = list(input_shape)
        self.feeds = []

    def get_inputs(self):
        return [SimpleNamespace(name="images", shape=self.input_shape)]

    def run(self, _names, feed):
        self.feeds.append(feed)
        return [self.output]


def _with_model_file(callback):
    with tempfile.TemporaryDirectory() as tmp:
        model = Path(tmp) / "fake.onnx"
        model.write_bytes(b"not a real model")
        callback(model)


def test_anime_detector_end_to_end_with_fake_session():
    def run(model):
        session = _FakeSession(_yolo_output([(*_ANCHOR, 2, 0.8)]))
        detector = AnimeCensorDetector(model_path=model, session_factory=lambda _path: session)
        image = np.zeros((640, 1280, 3), dtype=np.uint8)

        result = detector(image)

        assert [(d["class"], d["box"]) for d in result] == [("pussy", _ORIGINAL_BOX)]
        assert session.feeds[0]["images"].shape == (1, 3, 640, 640)
        assert detector.last_output_shape == (1, 7, 8400)

    _with_model_file(run)


def test_anime_detector_through_detect_regions_filters_non_target_labels():
    def run(model):
        session = _FakeSession(_yolo_output([(*_ANCHOR, 0, 0.95), (100, 400, 60, 60, 2, 0.8)]))  # nipple_f と pussy
        detector = AnimeCensorDetector(model_path=model, session_factory=lambda _path: session)
        image = np.zeros((640, 1280, 4), dtype=np.uint8)

        boxes = detect_regions(image, detector=detector, margin_ratio=0.0)

        assert [b.label for b in boxes] == ["pussy"]  # nipple_f は既定では対象外

    _with_model_file(run)


def test_anime_detector_missing_model_raises_unavailable_with_download_hint():
    with tempfile.TemporaryDirectory() as tmp:
        detector = AnimeCensorDetector(model_path=Path(tmp) / "missing.onnx")
        raised = False
        try:
            detector(np.zeros((8, 8, 3), dtype=np.uint8))
        except DetectorUnavailableError as exc:
            raised = True
            assert "download_model.py" in str(exc)
        assert raised


def test_anime_detector_wraps_session_creation_failure():
    def broken_factory(_path):
        raise RuntimeError("bad model")

    def run(model):
        detector = AnimeCensorDetector(model_path=model, session_factory=broken_factory)
        raised = False
        try:
            detector(np.zeros((8, 8, 3), dtype=np.uint8))
        except DetectorUnavailableError as exc:
            raised = True
            assert "bad model" in str(exc)
        assert raised

    _with_model_file(run)


def test_default_model_path_is_under_project_models_folder():
    path = default_model_path()
    assert path.name == "censor_detect_v1.0_s.onnx"
    assert path.parent.name == "models"


def test_default_model_path_when_frozen_prefers_exe_dir_and_falls_back_to_meipass(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        exe_path = root / "app" / "MosaicStudio.exe"
        exe_path.parent.mkdir(parents=True)
        meipass_dir = root / "internal"
        meipass_model = meipass_dir / "models" / "censor_detect_v1.0_s.onnx"
        meipass_model.parent.mkdir(parents=True)
        meipass_model.write_bytes(b"meipass")

        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "executable", str(exe_path))
        monkeypatch.setattr(sys, "_MEIPASS", str(meipass_dir), raising=False)

        # exe 直下にモデルが無ければ _MEIPASS へフォールバックする
        assert default_model_path() == meipass_model

        # exe 直下にモデルがある場合はそちらを優先する
        direct_model = exe_path.parent / "models" / "censor_detect_v1.0_s.onnx"
        direct_model.parent.mkdir(parents=True)
        direct_model.write_bytes(b"direct")
        assert default_model_path() == direct_model
