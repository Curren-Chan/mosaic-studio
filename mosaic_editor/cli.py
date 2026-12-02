"""
コマンドライン一括処理 (CLI Module)
画面を開かずに、フォルダ内の画像へ 検出 → 適用 → 保存 を行います（フルオートの一括処理と同じ処理）。

    python -m mosaic_editor.cli <フォルダ> [<フォルダ> ...] [オプション]

保存先は各フォルダ内の「<フォルダ名>_mosaic」で、元画像は変更しません。
"""

import argparse
import os
import sys
from typing import Optional, Sequence

from PySide6.QtCore import QCoreApplication

from mosaic_editor import batch, image_io
from mosaic_editor.auto_detect import (
    DEFAULT_MIN_SCORE,
    LABEL_GROUPS,
    AnimeCensorDetector,
    Detector,
    DetectorUnavailableError,
    NudeNetDetector,
    labels_for_groups,
)
from mosaic_editor.modes import EffectMode
from mosaic_editor.orient import ORIENT_GRABCUT, ORIENT_METHODS, ORIENT_NONE
from mosaic_editor.pipeline import DetectSettings

EXIT_OK = 0
EXIT_FAILED = 1  # 一部の画像で失敗した
EXIT_USAGE = 2  # 引数・保存先の問題で実行しなかった
EXIT_UNAVAILABLE = 3  # 検出器（モデル・ライブラリ）が利用できない

_app = None  # QCoreApplication を処理の間だけでなく保持する

DEFAULT_TARGETS = ",".join(key for key, _title, _labels, default in LABEL_GROUPS if default)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m mosaic_editor.cli",
        description="フォルダ内の画像に 検出 → モザイク適用 → 保存 を一括で行います。"
        "保存先は各フォルダ内の「<フォルダ名>_mosaic」です（元画像は変更しません）。",
    )
    parser.add_argument("folders", nargs="+", help="処理するフォルダ（直下の画像が対象。サブフォルダは対象外）")
    parser.add_argument("--model", choices=("anime", "nudenet"), default="anime", help="検出モデル（既定: anime）")
    parser.add_argument(
        "--shape",
        choices=(ORIENT_NONE,) + ORIENT_METHODS,
        default=ORIENT_GRABCUT,
        help="枠の形。none = 四角、それ以外は回転の推定方式（既定: grabcut）",
    )
    parser.add_argument("--score", type=int, default=int(round(DEFAULT_MIN_SCORE * 100)), help="信頼度のしきい値 %% (5〜95)")
    parser.add_argument("--margin", type=int, default=0, help="枠を外側へ広げる割合 %% (0〜50)")
    parser.add_argument(
        "--targets",
        default=DEFAULT_TARGETS,
        help="検出対象をカンマ区切りで指定: " + " / ".join(f"{key}={title}" for key, title, _l, _d in LABEL_GROUPS)
        + f"（既定: {DEFAULT_TARGETS}）",
    )
    parser.add_argument("--effect", choices=(EffectMode.PIXELATE, EffectMode.BLUR), default=EffectMode.PIXELATE, help="適用する効果")
    parser.add_argument("--quality", type=int, default=image_io.DEFAULT_SAVE_QUALITY, help="JPEG / WebP の保存品質 (1〜100)")
    parser.add_argument("--overwrite", action="store_true", help="保存先に同名のファイルがあっても上書きする")
    return parser


def _run_folder(folder, detector, settings, effect, quality, overwrite, out) -> batch.BatchResult:
    """1フォルダを処理します。実行しなかった場合は ValueError（理由つき）"""
    targets = image_io.list_image_files(folder)
    if not targets:
        raise ValueError(f"対応する画像ファイルが見つかりませんでした: {folder}")
    in_place = batch.is_auto_output_dir(folder)
    output_dir = folder if in_place else batch.auto_output_dir(folder)
    if not overwrite:
        if in_place:
            raise ValueError(f"出力フォルダ自体が指定されています（上書きするには --overwrite）: {folder}")
        existing = batch.existing_outputs(targets, output_dir)
        if existing:
            raise ValueError(f"保存先に同名のファイルが {len(existing)} 枚あります（上書きするには --overwrite）: {output_dir}")
    os.makedirs(output_dir, exist_ok=True)

    result = batch.BatchResult(total=len(targets))
    for index, path in enumerate(targets):
        print(f"[{index + 1}/{len(targets)}] {os.path.basename(path)} ... ", end="", file=out, flush=True)
        try:
            count, output = batch.process_file(path, output_dir, detector, settings, effect, quality)
        except DetectorUnavailableError as exc:
            result.unavailable = str(exc)
            print("中止", file=out)
            break
        except Exception as exc:  # 1枚の失敗で全体を止めない
            result.record_failure(path, exc)
            print(f"失敗: {exc}", file=out)
        else:
            result.record(path, count, output)
            print(f"{count} 件を適用" if count else "候補なし（コピー）", file=out)
        result.processed = index + 1

    if result.unavailable is None:
        _title, text, _details, _status = batch.build_report(result, output_dir, in_place)
        print(text, file=out)
    return result


def main(argv: Optional[Sequence[str]] = None, detector: Optional[Detector] = None, out=None) -> int:
    """
    コマンドラインの入口。

    Args:
        argv: 引数（None なら sys.argv[1:]）
        detector: 検出器の差し替え（テスト用。None なら --model に応じて生成）
        out: 出力先（None なら標準出力）
    """
    out = out or sys.stdout
    if hasattr(out, "reconfigure"):
        out.reconfigure(errors="replace")  # コンソールで表せない文字を含むファイル名でも止まらないようにする
    args = build_parser().parse_args(argv)

    labels = labels_for_groups(filter(None, (key.strip() for key in args.targets.split(","))))
    if not labels:
        print("検出対象が1つも指定されていません（--targets）", file=out)
        return EXIT_USAGE
    settings = DetectSettings(
        min_score=max(5, min(95, args.score)) / 100.0,
        margin_ratio=max(0, min(50, args.margin)) / 100.0,
        orient=args.shape,
        labels=labels,
    )
    if detector is None:
        detector = NudeNetDetector() if args.model == "nudenet" else AnimeCensorDetector()

    global _app
    _app = QCoreApplication.instance() or QCoreApplication([])  # 画像形式プラグインの読み込みに必要

    exit_code = EXIT_OK
    for folder in args.folders:
        if not os.path.isdir(folder):
            print(f"フォルダではありません: {folder}", file=out)
            exit_code = max(exit_code, EXIT_USAGE)
            continue
        print(f"== {folder}", file=out)
        try:
            result = _run_folder(folder, detector, settings, args.effect, args.quality, args.overwrite, out)
        except ValueError as exc:
            print(str(exc), file=out)
            exit_code = max(exit_code, EXIT_USAGE)
            continue
        if result.unavailable is not None:
            print(result.unavailable, file=out)
            return EXIT_UNAVAILABLE
        if result.failed:
            exit_code = max(exit_code, EXIT_FAILED)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
