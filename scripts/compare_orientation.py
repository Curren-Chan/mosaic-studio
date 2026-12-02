"""
回転矩形の推定方式を、自分の画像で見比べるスクリプト

使い方（プロジェクト直下で）:
    python scripts\\compare_orientation.py 画像ファイル [画像ファイル ...]
    python scripts\\compare_orientation.py --model nudenet 画像ファイル

検出された各候補について、次の方式を実行して結果を表で表示します。
    四角(軸に平行) / 再検出 / 輪郭抽出 / エッジ向き
表の「面積比」は、四角の面積を 1.0 としたときの枠の面積です（小さいほど対象にぴったり）。
「角度」は時計回りが正、「回転なし」は効果が見込めず四角のままになった場合です。

元画像は変更しません。枠を色分けして描き込んだ画像を「<元の名前>_orient.png」として同じフォルダへ保存します。
    灰=四角 / 橙=再検出 / 緑=輪郭抽出 / 青=エッジ向き
"""

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from mosaic_editor.auto_detect import (  # noqa: E402
    DEFAULT_MIN_SCORE,
    DEFAULT_TARGET_LABELS,
    AnimeCensorDetector,
    DetectorUnavailableError,
    NudeNetDetector,
    filter_detections,
)
from mosaic_editor.orient import (  # noqa: E402
    ORIENT_EDGES,
    ORIENT_GRABCUT,
    ORIENT_REDETECT,
    orient_box,
)

METHODS = [
    (ORIENT_REDETECT, "再検出", (0, 140, 255)),
    (ORIENT_GRABCUT, "輪郭抽出", (60, 200, 60)),
    (ORIENT_EDGES, "エッジ向き", (230, 120, 40)),
]
PLAIN_COLOR = (170, 170, 170)


def load_bgr(path):
    data = np.fromfile(path, dtype=np.uint8)  # 日本語パスでも読めるようバイト列経由で読む
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def save_png(path, image):
    ok, buf = cv2.imencode(".png", image)
    if ok:
        buf.tofile(path)


def draw_box(image, box, color, thickness):
    pts = np.round(np.array(box.corners())).astype(np.int32)
    cv2.polylines(image, [pts], True, color, thickness, cv2.LINE_AA)


def main(argv):
    parser = argparse.ArgumentParser(description="回転矩形の推定方式を比較します")
    parser.add_argument("images", nargs="+", help="画像ファイル")
    parser.add_argument("--model", choices=["anime", "nudenet"], default="anime", help="検出モデル（既定: anime）")
    parser.add_argument("--min-score", type=float, default=DEFAULT_MIN_SCORE, help="信頼度の下限（既定: 0.25）")
    args = parser.parse_args(argv)

    detector = AnimeCensorDetector() if args.model == "anime" else NudeNetDetector()
    print(f"検出モデル: {args.model}")

    for path in args.images:
        bgr = load_bgr(path)
        if bgr is None:
            print(f"読み込めませんでした: {path}")
            continue

        height, width = bgr.shape[:2]
        print(f"\n=== {path}  ({width} x {height})")

        try:
            raw = detector(bgr)
        except DetectorUnavailableError as exc:
            print(exc)
            return 1

        boxes = filter_detections(
            raw, width, height, labels=DEFAULT_TARGET_LABELS, min_score=args.min_score, margin_ratio=0.0
        )
        if not boxes:
            print("候補が見つかりませんでした（scripts\\debug_detect.py で生の検出を確認できます）")
            continue

        annotated = bgr.copy()
        for index, box in enumerate(boxes, start=1):
            plain_area = max(1.0, box.w * box.h)
            print(f"\n[{index}] {box.label}  信頼度 {box.score:.2f}  四角: x={box.x:.0f} y={box.y:.0f} w={box.w:.0f} h={box.h:.0f}")
            print(f"    {'方式':<10}{'角度':>9}{'面積比':>9}{'時間':>9}   結果")
            print(f"    {'四角':<10}{'-':>9}{1.0:>9.2f}{'-':>9}   基準")
            draw_box(annotated, box, PLAIN_COLOR, 1)

            for key, name, color in METHODS:
                started = time.perf_counter()
                info = {}
                try:
                    result = orient_box(bgr, box, key, detector, info=info)
                except DetectorUnavailableError as exc:
                    print(exc)
                    return 1
                except Exception as exc:  # 1方式の失敗で全体を止めない
                    print(f"    {name:<10}{'-':>9}{'-':>9}{'-':>9}   失敗: {type(exc).__name__}: {exc}")
                    continue
                elapsed = time.perf_counter() - started

                if result.is_rotated:
                    ratio = (result.w * result.h) / plain_area
                    print(f"    {name:<10}{result.angle:>8.1f}°{ratio:>9.2f}{elapsed:>8.2f}s   回転あり")
                    draw_box(annotated, result, color, 2)
                else:
                    reason = info.get("reason", "")
                    print(f"    {name:<10}{'-':>9}{1.0:>9.2f}{elapsed:>8.2f}s   回転なし: {reason}")
                details = ", ".join(
                    f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in info.items() if k != "reason"
                )
                if details:
                    print(f"        └ 詳細: {details}")

            cv2.putText(
                annotated,
                str(index),
                (int(box.x), max(14, int(box.y) - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 0, 255),
                2,
                cv2.LINE_AA,
            )

        base, _ext = os.path.splitext(path)
        out_path = f"{base}_orient.png"
        save_png(out_path, annotated)
        print(f"\n比較画像を保存しました: {out_path}  (灰=四角 / 橙=再検出 / 緑=輪郭抽出 / 青=エッジ向き)")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
