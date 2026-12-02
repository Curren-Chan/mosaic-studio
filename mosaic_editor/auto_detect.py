"""
自動検出モジュール (Auto Detect Module)
画像内のモザイク対象領域を検出器で自動的に見つけ、候補矩形として返します。

検出器は2種類を用意しています（どちらも依存関係に含めない任意機能です）。
  - AnimeCensorDetector : アニメ・イラスト向け。ONNX モデルを onnxruntime で直接実行します。
  - NudeNetDetector     : 実写向け。NudeNet (ONNX) を使います。
未導入・モデル未取得の環境では DetectorUnavailableError を送出し、
手動のモザイク編集機能には一切影響しません。

検出器は「BGR の ndarray を受け取り、次の形式の dict のリストを返す呼び出し可能オブジェクト」
であれば差し替え可能です（テストでは偽物を注入します）。
    [{"class": "penis", "score": 0.83, "box": [x, y, w, h]}, ...]
"""

import sys
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from mosaic_editor.geometry import DetectionBox, box_mask  # noqa: F401  (従来の import 元を維持)

# ---------------- モザイク対象ラベル ----------------

# NudeNet (実写) のクラス名
NUDENET_TARGET_LABELS = frozenset(
    {
        "FEMALE_GENITALIA_EXPOSED",
        "MALE_GENITALIA_EXPOSED",
        "ANUS_EXPOSED",
    }
)
# アニメ・イラスト用モデルのクラス名（nipple_f は既定では対象外）
ANIME_TARGET_LABELS = frozenset({"penis", "pussy"})

# ラベル名は両モデルで重なりません。どちらのモデルの出力にもこの集合を使えます。
DEFAULT_TARGET_LABELS = NUDENET_TARGET_LABELS | ANIME_TARGET_LABELS

# 検出対象の選択肢（UIのチェック項目）: (キー, 表示名, 対応するラベル, 既定で対象にするか)
# ラベルは両モデル分をまとめて持つ。選択中のモデルが返さないラベルは単に一致しないだけ。
LABEL_GROUPS = (
    ("male", "男性器", frozenset({"penis", "MALE_GENITALIA_EXPOSED"}), True),
    ("female", "女性器", frozenset({"pussy", "FEMALE_GENITALIA_EXPOSED"}), True),
    ("anus", "肛門（実写モデルのみ）", frozenset({"ANUS_EXPOSED"}), True),
    ("breast", "乳首・胸", frozenset({"nipple_f", "FEMALE_BREAST_EXPOSED"}), False),
)


def labels_for_groups(keys) -> frozenset:
    """選択された検出対象のキーから、対象ラベルの集合を作ります"""
    selected = set(keys)
    labels = set()
    for key, _title, group_labels, _default in LABEL_GROUPS:
        if key in selected:
            labels |= group_labels
    return frozenset(labels)


DEFAULT_MIN_SCORE = 0.25
DEFAULT_MARGIN_RATIO = 0.15

# ---------------- アニメ・イラスト用モデル ----------------
# deepghs/anime_censor_detection (MIT) の censor_detect_v1.0_s (YOLOv8s, ONNX)
ANIME_LABELS: Tuple[str, ...] = ("nipple_f", "penis", "pussy")
ANIME_MODEL_FILENAME = "censor_detect_v1.0_s.onnx"
ANIME_MODEL_URL = (
    "https://huggingface.co/deepghs/anime_censor_detection/resolve/main/censor_detect_v1.0_s/model.onnx"
)
ANIME_MODEL_SIZE = 44586353
ANIME_MODEL_SHA256 = "2c2524824d7d320c5619a0a73702a2e2186f619067c823d211e94f7cfe489cba"

DEFAULT_INPUT_SIZE = 640
RAW_SCORE_FLOOR = 0.05  # 検出器が返す最低スコア。UIの信頼度しきい値はこれ以上で選べる
NMS_IOU_THRESHOLD = 0.7

Detector = Callable[[np.ndarray], List[dict]]


class DetectorUnavailableError(RuntimeError):
    """検出器（モデル・ライブラリ）が利用できないときに送出されます"""


def default_model_path() -> Path:
    """アニメ・イラスト用モデルの既定の保存先（exe実行時はexe横、開発時はプロジェクト直下の models フォルダ）"""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        direct = exe_dir / "models" / ANIME_MODEL_FILENAME
        if direct.is_file():
            return direct
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            bundled = Path(meipass) / "models" / ANIME_MODEL_FILENAME
            if bundled.is_file():
                return bundled
        return direct
    return Path(__file__).resolve().parent.parent / "models" / ANIME_MODEL_FILENAME


# ---------------- NudeNet（実写向け） ----------------


class NudeNetDetector:
    """NudeNet を遅延読み込みでラップする検出器（BGR ndarray -> dict のリスト）"""

    INSTALL_HINT = (
        "NudeNet が見つかりません。次のコマンドで導入してください:\n"
        "    pip install --no-deps nudenet\n"
        "    pip install onnxruntime\n"
        "（opencv-python が入っている環境では --no-deps が必要です。付けないと cv2 が衝突します）"
    )

    def __init__(self) -> None:
        self._detector = None

    def _ensure_loaded(self):
        if self._detector is not None:
            return self._detector
        try:
            from nudenet import NudeDetector  # 任意依存のため遅延 import
        except ImportError as exc:
            raise DetectorUnavailableError(self.INSTALL_HINT) from exc
        try:
            self._detector = NudeDetector()
        except Exception as exc:  # モデル読み込み失敗など
            raise DetectorUnavailableError(f"NudeNet の初期化に失敗しました: {exc}") from exc
        return self._detector

    def __call__(self, bgr: np.ndarray) -> List[dict]:
        return self._ensure_loaded().detect(bgr)


# ---------------- アニメ・イラスト向け (YOLOv8 ONNX) ----------------


def letterbox(bgr: np.ndarray, size: int = DEFAULT_INPUT_SIZE) -> Tuple[np.ndarray, float, int, int]:
    """
    縦横比を保ったまま size x size に収め、余白を灰色(114)で埋めてモデル入力を作ります。

    Returns:
        (tensor, scale, pad_x, pad_y)
        tensor: (1, 3, size, size) の float32, RGB, 0..1
        scale : 元画像 -> 入力の拡大率
        pad_x, pad_y: 入力上での画像の左上オフセット
    """
    height, width = bgr.shape[:2]
    scale = min(size / height, size / width)
    new_w = max(1, int(round(width * scale)))
    new_h = max(1, int(round(height * scale)))
    interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    resized = cv2.resize(bgr, (new_w, new_h), interpolation=interpolation)

    pad_x = (size - new_w) // 2
    pad_y = (size - new_h) // 2
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    canvas[pad_y : pad_y + new_h, pad_x : pad_x + new_w] = resized

    rgb = canvas[:, :, ::-1]  # BGR -> RGB
    tensor = np.ascontiguousarray(rgb.transpose(2, 0, 1), dtype=np.float32) / 255.0
    return tensor[np.newaxis], scale, pad_x, pad_y


def _nms(boxes_xyxy: np.ndarray, scores: np.ndarray, iou_threshold: float) -> List[int]:
    """単純な非極大抑制。残す要素のインデックスをスコア降順で返します"""
    order = scores.argsort()[::-1]
    keep: List[int] = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        rest = order[1:]
        x1 = np.maximum(boxes_xyxy[i, 0], boxes_xyxy[rest, 0])
        y1 = np.maximum(boxes_xyxy[i, 1], boxes_xyxy[rest, 1])
        x2 = np.minimum(boxes_xyxy[i, 2], boxes_xyxy[rest, 2])
        y2 = np.minimum(boxes_xyxy[i, 3], boxes_xyxy[rest, 3])
        inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
        area_i = (boxes_xyxy[i, 2] - boxes_xyxy[i, 0]) * (boxes_xyxy[i, 3] - boxes_xyxy[i, 1])
        area_rest = (boxes_xyxy[rest, 2] - boxes_xyxy[rest, 0]) * (boxes_xyxy[rest, 3] - boxes_xyxy[rest, 1])
        iou = inter / np.maximum(area_i + area_rest - inter, 1e-9)
        order = rest[iou <= iou_threshold]
    return keep


def decode_yolo_output(
    output: np.ndarray,
    labels: Sequence[str],
    img_w: int,
    img_h: int,
    scale: float,
    pad_x: int,
    pad_y: int,
    score_floor: float = RAW_SCORE_FLOOR,
    nms_iou: float = NMS_IOU_THRESHOLD,
) -> List[dict]:
    """
    YOLOv8 形式の出力 (1, 4+nc, N) を、元画像座標の検出 dict のリストに変換します。
    (1, N, 4+nc) の転置形や、objectness を持つ (…, 5+nc) 形にも対応します。
    想定外の形状は ValueError にして、黙って誤った枠を返さないようにします。
    """
    raw = np.asarray(output)
    pred = raw.astype(np.float32)
    if pred.ndim == 3 and pred.shape[0] == 1:
        pred = pred[0]
    if pred.ndim != 2:
        raise ValueError(f"想定外のモデル出力形状です: {tuple(raw.shape)}")
    if pred.shape[0] < pred.shape[1]:
        pred = pred.T  # (C, N) -> (N, C)

    num_classes = len(labels)
    columns = pred.shape[1]
    if columns == 4 + num_classes:
        scores = pred[:, 4:]
    elif columns == 5 + num_classes:
        scores = pred[:, 5:] * pred[:, 4:5]  # objectness x クラス確率
    else:
        raise ValueError(f"想定外のモデル出力形状です: {tuple(raw.shape)}（クラス数 {num_classes}）")

    class_ids = scores.argmax(axis=1)
    confidences = scores[np.arange(len(scores)), class_ids]
    keep = confidences >= score_floor
    if not keep.any():
        return []

    boxes = pred[keep, :4]
    class_ids = class_ids[keep]
    confidences = confidences[keep]

    cx, cy, bw, bh = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    x1 = np.clip((cx - bw / 2 - pad_x) / scale, 0, img_w)
    y1 = np.clip((cy - bh / 2 - pad_y) / scale, 0, img_h)
    x2 = np.clip((cx + bw / 2 - pad_x) / scale, 0, img_w)
    y2 = np.clip((cy + bh / 2 - pad_y) / scale, 0, img_h)
    xyxy = np.stack([x1, y1, x2, y2], axis=1)

    results: List[dict] = []
    for class_id in np.unique(class_ids):
        indices = np.where(class_ids == class_id)[0]  # クラスごとにNMSをかける
        for k in _nms(xyxy[indices], confidences[indices], nms_iou):
            i = indices[k]
            width = xyxy[i, 2] - xyxy[i, 0]
            height = xyxy[i, 3] - xyxy[i, 1]
            if width < 1 or height < 1:
                continue
            results.append(
                {
                    "class": labels[int(class_id)],
                    "score": float(confidences[i]),
                    "box": [int(round(xyxy[i, 0])), int(round(xyxy[i, 1])), int(round(width)), int(round(height))],
                }
            )
    results.sort(key=lambda d: -d["score"])
    return results


class AnimeCensorDetector:
    """
    アニメ・イラスト向けのモザイク対象検出器（YOLOv8 ONNX を onnxruntime で直接実行）。
    モデルは scripts/download_model.py で取得します。アプリが自動でダウンロードすることはありません。
    """

    MISSING_MODEL_HINT = (
        "アニメ・イラスト用の検出モデルが見つかりません:\n"
        "    {path}\n"
        "次のコマンドで取得してください（約45MB・1回だけ）:\n"
        "    python scripts\\download_model.py"
    )

    def __init__(
        self,
        model_path: Optional[Path] = None,
        labels: Sequence[str] = ANIME_LABELS,
        session_factory: Optional[Callable[[str], object]] = None,
    ) -> None:
        self.model_path = Path(model_path) if model_path else default_model_path()
        self.labels = tuple(labels)
        self._session_factory = session_factory or self._default_session_factory
        self._session = None
        self._input_name = ""
        self._input_size = DEFAULT_INPUT_SIZE
        self.last_output_shape: Optional[Tuple[int, ...]] = None  # 診断用

    @staticmethod
    def _default_session_factory(path: str):
        try:
            import onnxruntime as ort  # 任意依存のため遅延 import
        except ImportError as exc:
            raise DetectorUnavailableError("onnxruntime が見つかりません。次のコマンドで導入してください:\n    pip install onnxruntime") from exc
        return ort.InferenceSession(path, providers=["CPUExecutionProvider"])

    def _ensure_loaded(self):
        if self._session is not None:
            return self._session
        if not self.model_path.is_file():
            raise DetectorUnavailableError(self.MISSING_MODEL_HINT.format(path=self.model_path))
        try:
            session = self._session_factory(str(self.model_path))
        except DetectorUnavailableError:
            raise
        except Exception as exc:
            raise DetectorUnavailableError(f"検出モデルの読み込みに失敗しました: {exc}") from exc

        model_input = session.get_inputs()[0]
        self._input_name = model_input.name
        shape = list(model_input.shape)
        if len(shape) == 4 and isinstance(shape[2], int) and isinstance(shape[3], int) and shape[2] == shape[3] > 0:
            self._input_size = shape[2]
        self._session = session
        return session

    def __call__(self, bgr: np.ndarray) -> List[dict]:
        session = self._ensure_loaded()
        height, width = bgr.shape[:2]
        tensor, scale, pad_x, pad_y = letterbox(bgr, self._input_size)
        outputs = session.run(None, {self._input_name: tensor})
        self.last_output_shape = tuple(np.asarray(outputs[0]).shape)
        return decode_yolo_output(outputs[0], self.labels, width, height, scale, pad_x, pad_y)


# ---------------- 共通処理 ----------------


def to_bgr(image: np.ndarray) -> np.ndarray:
    """RGBA / RGB / グレースケールの ndarray を検出器向けの BGR (H, W, 3) に変換します"""
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_RGBA2BGR)
    return cv2.cvtColor(image, cv2.COLOR_RGB2BGR)


def expand_box(box: DetectionBox, margin_ratio: float, img_w: int, img_h: int) -> Optional[DetectionBox]:
    """矩形を余白分だけ広げ、画像内にクリップします。面積が残らなければ None"""
    margin_x = box.w * margin_ratio
    margin_y = box.h * margin_ratio
    x1 = max(0, int(np.floor(box.x - margin_x)))
    y1 = max(0, int(np.floor(box.y - margin_y)))
    x2 = min(img_w, int(np.ceil(box.right + margin_x)))
    y2 = min(img_h, int(np.ceil(box.bottom + margin_y)))
    if x2 - x1 < 2 or y2 - y1 < 2:
        return None
    return DetectionBox(x1, y1, x2 - x1, y2 - y1, box.label, box.score)


def filter_detections(
    raw: Iterable[dict],
    img_w: int,
    img_h: int,
    labels: Iterable[str] = DEFAULT_TARGET_LABELS,
    min_score: float = DEFAULT_MIN_SCORE,
    margin_ratio: float = DEFAULT_MARGIN_RATIO,
) -> List[DetectionBox]:
    """
    検出器の生出力から、対象ラベル・信頼度で絞り込んだ候補矩形を作ります。
    結果は信頼度の高い順です。
    """
    target = set(labels)
    boxes: List[DetectionBox] = []
    for det in raw:
        label = str(det.get("class", ""))
        score = float(det.get("score", 0.0))
        if label not in target or score < min_score:
            continue
        x, y, w, h = det["box"]
        base = DetectionBox(int(round(x)), int(round(y)), int(round(w)), int(round(h)), label, score)
        expanded = expand_box(base, margin_ratio, img_w, img_h)
        if expanded is not None:
            boxes.append(expanded)
    boxes.sort(key=lambda b: b.score, reverse=True)
    return boxes


def detect_regions(
    image: np.ndarray,
    detector: Optional[Detector] = None,
    labels: Iterable[str] = DEFAULT_TARGET_LABELS,
    min_score: float = DEFAULT_MIN_SCORE,
    margin_ratio: float = DEFAULT_MARGIN_RATIO,
) -> List[DetectionBox]:
    """
    画像（RGBA / RGB の ndarray）から候補矩形を検出して返します。

    Raises:
        DetectorUnavailableError: 検出器が使えないとき
    """
    if image.size == 0:
        return []
    if detector is None:
        detector = AnimeCensorDetector()
    height, width = image.shape[:2]
    raw = detector(to_bgr(image))
    return filter_detections(raw, width, height, labels, min_score, margin_ratio)
