"""
一括処理モジュール (Batch Module)
フルオート（検出 → 適用 → 保存）の、画面に依存しない部分です。
保存先の決定、1ファイルの処理、結果の集計と報告文の作成を担当します。
"""

import os
import shutil
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from mosaic_editor.auto_detect import Detector
from mosaic_editor.image_io import (
    DEFAULT_SAVE_QUALITY,
    load_image,
    same_path,
    save_image,
    writable_path,
)
from mosaic_editor.image_processor import copy_image_metadata, ndarray_to_qimage, qimage_to_ndarray
from mosaic_editor.pipeline import DetectSettings, apply_boxes, auto_effect_size, detect_boxes

AUTO_OUTPUT_SUFFIX = "_mosaic"  # フルオートの保存ファイル名・フォルダ名に付ける接尾辞
REPORT_INLINE_LIMIT = 10  # 終了報告の本文に載せるファイル名の上限（全件は詳細欄）


# ---------------- 保存先 ----------------


def auto_output_dir(folder_path: str) -> str:
    """一括フルオートの保存先フォルダ（対象フォルダ内の「<フォルダ名>_mosaic」）"""
    folder_name = os.path.basename(os.path.normpath(folder_path)) or "images"
    return os.path.join(folder_path, f"{folder_name}{AUTO_OUTPUT_SUFFIX}")


def is_auto_output_dir(folder_path: str) -> bool:
    """一括フルオートの出力フォルダ（「<親フォルダ名>_mosaic」）かどうか"""
    folder = os.path.normpath(folder_path)
    parent_name = os.path.basename(os.path.dirname(folder))
    return bool(parent_name) and os.path.basename(folder) == f"{parent_name}{AUTO_OUTPUT_SUFFIX}"


def auto_output_path(file_path: str) -> str:
    """フルオートの保存先（元の名前_mosaic.拡張子）。既に _mosaic 付きなら同じパスへ上書きする"""
    stem, ext = os.path.splitext(file_path)
    if stem.endswith(AUTO_OUTPUT_SUFFIX):
        return file_path
    return f"{stem}{AUTO_OUTPUT_SUFFIX}{ext}"


def batch_output_path(path: str, output_dir: str) -> str:
    """一括処理で、処理後の画像を書き出すパス（書き出せない形式は PNG にする）"""
    return writable_path(os.path.join(output_dir, os.path.basename(path)))


def existing_outputs(targets: Sequence[str], output_dir: str) -> List[str]:
    """一括処理で上書きされうる、保存先フォルダの既存ファイル（対象ファイル自身は除く）"""
    found = []
    for path in targets:
        candidates = {os.path.join(output_dir, os.path.basename(path)), batch_output_path(path, output_dir)}
        for candidate in sorted(candidates):
            if os.path.exists(candidate) and not same_path(candidate, path):
                found.append(candidate)
    return found


# ---------------- 1ファイルの処理 ----------------


def process_file(
    path: str,
    output_dir: str,
    detector: Detector,
    settings: DetectSettings,
    effect: str,
    quality: int = DEFAULT_SAVE_QUALITY,
) -> Tuple[int, str]:
    """
    1ファイルを読み込んで 検出 → 適用 → 保存先フォルダへ保存 します（画面には触れません）。

    モザイクの大きさは画像ごとに長辺の1%です。
    候補がなかった画像は、再エンコードによる画質の変化を避けるため元ファイルをそのままコピーします。

    Returns:
        (適用した候補数, 保存したパス)。候補数が 0 なら元ファイルをコピーした

    Raises:
        OSError: 読み込み・保存・コピーに失敗した場合
        DetectorUnavailableError / Exception: 検出に失敗した場合
    """
    image = load_image(path)
    if image.isNull():
        raise OSError("画像を読み込めませんでした")

    arr = qimage_to_ndarray(image)
    boxes, _orient_errors = detect_boxes(arr, detector, settings)  # 回転推定の失敗は四角のまま適用する

    if not boxes:
        output = os.path.join(output_dir, os.path.basename(path))
        if not same_path(path, output):  # 出力フォルダ内での再実行なら、そのまま残す
            shutil.copy2(path, output)
        return 0, output

    size = auto_effect_size(image.width(), image.height())
    result = ndarray_to_qimage(apply_boxes(arr, boxes, effect, size))
    copy_image_metadata(image, result)
    output = batch_output_path(path, output_dir)
    if not save_image(result, output, quality):
        raise OSError(f"保存に失敗しました: {output}")
    return len(boxes), output


# ---------------- 結果の集計と報告 ----------------


@dataclass
class BatchResult:
    """一括処理の結果"""

    total: int
    processed: int = 0
    saved: List[Tuple[str, int]] = field(default_factory=list)  # (ファイル名, 適用件数)
    no_candidates: List[str] = field(default_factory=list)
    failed: List[str] = field(default_factory=list)
    converted: List[str] = field(default_factory=list)  # 形式を変えて保存したファイル（"a.gif → a.png"）
    unavailable: Optional[str] = None  # 検出器が利用できず中止した理由

    @property
    def canceled(self) -> bool:
        return self.processed < self.total

    @property
    def any_saved(self) -> bool:
        return bool(self.saved or self.no_candidates)

    def record(self, path: str, count: int, output: str) -> None:
        """1ファイルの成功を記録"""
        name = os.path.basename(path)
        if count > 0:
            self.saved.append((name, count))
            if os.path.basename(output) != name:
                self.converted.append(f"{name} → {os.path.basename(output)}")
        else:
            self.no_candidates.append(name)

    def record_failure(self, path: str, exc: Exception) -> None:
        self.failed.append(f"{os.path.basename(path)}: {exc}")


def _report_items(items: Sequence[str]) -> List[str]:
    """終了報告の本文に載せる一覧（先頭 REPORT_INLINE_LIMIT 件まで。残りは件数のみ）"""
    lines = [f"  ・{item}" for item in items[:REPORT_INLINE_LIMIT]]
    if len(items) > REPORT_INLINE_LIMIT:
        lines.append(f"  ・ほか {len(items) - REPORT_INLINE_LIMIT} 枚")
    return lines


def build_report(result: BatchResult, output_dir: str, in_place: bool) -> Tuple[str, str, str, str]:
    """
    終了報告の文面を作ります。

    Returns:
        (タイトル, 本文, 詳細欄（全件。なければ空文字）, ステータスバーの文)
    """
    no_candidates_heading = (
        f"候補なし（元のままコピー。見逃しがないか確認してください）: {len(result.no_candidates)} 枚"
    )
    failed_heading = f"失敗（保存していません）: {len(result.failed)} 枚"
    applied = sum(count for _, count in result.saved)
    lines = [f"モザイク処理して保存: {len(result.saved)} 枚（適用した候補 合計 {applied} 件）"]
    lines += [no_candidates_heading] + _report_items(result.no_candidates)
    lines += [failed_heading] + _report_items(result.failed)
    if result.converted:
        lines += [f"形式を変えて保存（元の形式では書き出せないため）: {len(result.converted)} 枚"]
        lines += _report_items(result.converted)
    if result.canceled:
        lines.append(f"中止しました（未処理: {result.total - result.processed} 枚）")
    if in_place:
        lines.append(f"保存先: {output_dir}（このフォルダの画像を上書きしました）")
    else:
        lines.append(f"保存先: {output_dir}（元画像は変更していません）")
    if max(len(result.no_candidates), len(result.failed), len(result.converted)) > REPORT_INLINE_LIMIT:
        lines.append("全件は「詳細の表示」で確認できます")

    # 詳細欄（スクロール可能）には全件を載せる
    details: List[str] = []
    for heading, items in (
        (no_candidates_heading, result.no_candidates),
        (failed_heading, result.failed),
        ("形式を変えて保存", result.converted),
    ):
        if items:
            details += ([""] if details else []) + [heading] + list(items)

    title = "フルオートを中止しました" if result.canceled else "フルオート完了"
    status = (
        f"{title}: {result.processed} / {result.total} 枚を処理"
        f"（モザイク {len(result.saved)} / 候補なし {len(result.no_candidates)} / 失敗 {len(result.failed)}）"
    )
    return title, "\n".join(lines), "\n".join(details), status
