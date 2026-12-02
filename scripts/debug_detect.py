"""
検出器の生の結果を確認する診断スクリプト

使い方（プロジェクト直下で）:
    python scripts\\debug_detect.py 画像ファイル [画像ファイル ...]
    python scripts\\debug_detect.py --model nudenet 画像ファイル     (実写向けモデルで試す)

ラベル・信頼度のフィルタ（アプリ側の絞り込み）をかけず、検出器が返した内容をそのまま表示します。
元画像は変更せず、枠を描き込んだ画像を「<元の名前>_debug.png」として同じフォルダへ保存します。
"""

import argparse
import os
import sys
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
)


def load_bgr(path):
    data = np.fromfile(path, dtype=np.uint8)  # 日本語パスでも読めるようバイト列経由で読む
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def save_png(path, image):
    ok, buf = cv2.imencode(".png", image)
    if ok:
        buf.tofile(path)


def main(argv):
    parser = argparse.ArgumentParser(description="検出器の生の結果を表示します")
    parser.add_argument("images", nargs="+", help="画像ファイル")
    parser.add_argument("--model", choices=["anime", "nudenet"], default="anime", help="検出モデル（既定: anime）")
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
            results = detector(bgr)
        except DetectorUnavailableError as exc:
            print(exc)
            return 1

        shape = getattr(detector, "last_output_shape", None)
        if shape is not None:
            print(f"モデル出力の形状: {shape}")

        print(f"生の検出: {len(results)} 件（アプリの既定では対象ラベルかつ信頼度 {DEFAULT_MIN_SCORE:.0%} 以上が候補になります）")
        for det in sorted(results, key=lambda d: -d["score"]):
            target = "対象" if det["class"] in DEFAULT_TARGET_LABELS else "対象外"
            print(f"   {det['score']:.2f}  {det['class']:<28} box={det['box']}  [{target}]")

        annotated = bgr.copy()
        for det in results:
            x, y, w, h = [int(v) for v in det["box"]]
            color = (0, 140, 255) if det["class"] in DEFAULT_TARGET_LABELS else (200, 200, 200)
            cv2.rectangle(annotated, (x, y), (x + w, y + h), color, 2)
            cv2.putText(
                annotated,
                f"{det['class']} {det['score']:.2f}",
                (x, max(12, y - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                color,
                1,
                cv2.LINE_AA,
            )

        base, _ext = os.path.splitext(path)
        out_path = f"{base}_debug.png"
        save_png(out_path, annotated)
        print(f"枠つき画像を保存しました: {out_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
