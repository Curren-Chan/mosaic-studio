"""
メインウィンドウの自動検出・フルオート (Window Auto Module)
候補の検出、候補の編集欄、フルオート（単体・フォルダ一括）の画面側を担当します。
検出と加工そのものは pipeline / batch（画面に依存しない）にあり、別スレッドで実行します。
"""

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog

from mosaic_editor import batch, image_io
from mosaic_editor.auto_detect import (
    AnimeCensorDetector,
    DetectorUnavailableError,
    NudeNetDetector,
    labels_for_groups,
)
from mosaic_editor.image_processor import qimage_to_ndarray
from mosaic_editor.orient import ORIENT_NONE
from mosaic_editor.pipeline import DetectSettings, detect_boxes
from mosaic_editor.worker import run_in_thread

NO_LABELS_MESSAGE = "検出対象が1つも選ばれていません（[編集] → [検出対象] で選んでください）"


class AutoDetectMixin:
    """MainWindow の自動検出・候補編集・フルオート"""

    # 保存先の決め方（batch モジュールの関数。従来の呼び出し名を維持）
    _auto_output_dir = staticmethod(batch.auto_output_dir)
    _is_auto_output_dir = staticmethod(batch.is_auto_output_dir)
    _auto_output_path = staticmethod(batch.auto_output_path)

    # ---------------- 検出 ----------------

    def _get_detector(self):
        """選択中の検出モデルに対応する検出器を返します（初回のみ生成。_detector があればそれを優先）"""
        if self._detector is not None:
            return self._detector
        key = self.combo_detect_model.currentData()
        if key not in self._detector_cache:
            self._detector_cache[key] = NudeNetDetector() if key == "nudenet" else AnimeCensorDetector()
        return self._detector_cache[key]

    def _detect_settings(self) -> DetectSettings:
        """ツールバーとメニューの内容から、検出の設定を作ります"""
        return DetectSettings(
            min_score=self.spin_detect_score.value() / 100.0,
            margin_ratio=self.spin_detect_margin.value() / 100.0,
            orient=self.combo_orient.currentData(),
            labels=labels_for_groups(key for key, action in self.label_actions.items() if action.isChecked()),
        )

    def auto_detect(self) -> bool:
        """
        モザイク対象の候補を自動検出し、枠として表示します（画像は変更しません）

        検出は別スレッドで行い、その間も画面は固まりません（処理中の操作は受け付けません）。

        Returns:
            bool: 検出を実行できた場合 True（候補0件を含む）。画像なし・検出器の利用不可・失敗時は False
        """
        if self._busy or not self.canvas.has_image():
            return False
        settings = self._detect_settings()
        if not settings.labels:
            self.lbl_status_msg.setText(NO_LABELS_MESSAGE)
            return False

        unavailable = None
        failure = None
        boxes = []
        orient_errors = []
        arr = qimage_to_ndarray(self.canvas.get_current_image())
        detector = self._get_detector()

        self.lbl_status_msg.setText("候補を検出しています…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self._busy = True
        try:
            boxes, orient_errors = run_in_thread(lambda: detect_boxes(arr, detector, settings), block_input=True)
        except DetectorUnavailableError as exc:
            unavailable = str(exc)
        except Exception as exc:  # 検出器内部の予期しない失敗でアプリを落とさない
            failure = f"{type(exc).__name__}: {exc}"
        finally:
            self._busy = False
            QApplication.restoreOverrideCursor()

        if unavailable is not None:
            QMessageBox.information(self, "自動検出を利用できません", unavailable)
            self.lbl_status_msg.setText("自動検出を利用できません（手動の選択は通常どおり使えます）")
            return False
        if failure is not None:
            QMessageBox.critical(self, "自動検出エラー", f"自動検出に失敗しました:\n{failure}")
            self.lbl_status_msg.setText("自動検出に失敗しました")
            return False

        self.canvas.set_candidates(boxes)
        if orient_errors:
            self.lbl_status_msg.setText(
                f"回転の推定に失敗した枠は四角のままです（{len(orient_errors)} 件: {orient_errors[0]}）"
            )
        elif not boxes:
            self.lbl_status_msg.setText("候補が見つかりませんでした（信頼度を下げるか、手動で選択してください）")
        elif settings.orient != ORIENT_NONE and not any(box.is_rotated for box in boxes):
            self.lbl_status_msg.setText(
                f"候補: {len(boxes)} 件（回転できた枠は 0 件 = 四角のまま。"
                "理由は scripts\\compare_orientation.py で確認できます）"
            )
        return True

    # ---------------- フルオート ----------------

    def full_auto(self) -> bool:
        """
        検出 → 適用 → 保存 を自動で行います。

        フォルダを開いて画像一覧があるときは、一覧の全画像を一括処理します（進捗ダイアログを表示）。
        それ以外は表示中の画像1枚を処理します。

        Returns:
            bool: 1枚以上を適用・保存できた場合 True
        """
        if self._busy:
            return False
        if self.current_folder and self.file_list.count() > 0:
            return self._full_auto_folder()
        return self._full_auto_current()

    def _full_auto_current(self) -> bool:
        """
        表示中の画像1枚に 検出 → 適用 → 保存 を行います。

        現在の検出設定・効果・モザイクの大きさを使います。保存先は元ファイルと同じフォルダの
        「元の名前_mosaic.拡張子」で、元画像は上書きしません（ファイル未設定の画像は「名前を付けて保存」を開きます）。
        同名の別ファイルが既にあるときは上書きを確認します。
        候補が0件のとき・画像が変わらない設定（1px のモザイク）のときは、画像を変更せず保存もしません。

        Returns:
            bool: 適用と保存まで完了した場合 True
        """
        if not self.canvas.has_image():
            return False
        if self.canvas.effect_is_noop():
            self.lbl_status_msg.setText("フルオート: " + self.canvas.NOOP_EFFECT_MESSAGE)
            return False
        if not self.auto_detect():
            return False  # 理由はダイアログ・ステータスバーで通知済み

        count = self.canvas.apply_candidates()
        if count == 0:
            self.lbl_status_msg.setText("フルオート: 候補が見つからなかったため、適用・保存は行いませんでした")
            return False

        if self.current_file_path:
            output = image_io.writable_path(batch.auto_output_path(self.current_file_path))
            overwrites_other = os.path.exists(output) and not image_io.same_path(output, self.current_file_path)
            saved = (not overwrites_other or self._confirm_overwrite_file(output)) and self._save_image_to(output)
        else:
            saved = self.save_file_as()
        if not saved:
            self.lbl_status_msg.setText(f"フルオート: {count} 件を適用しましたが、保存していません")
            return False

        self.lbl_status_msg.setText(
            f"フルオート完了: {count} 件を適用して保存しました: {os.path.basename(self.current_file_path)}"
        )
        return True

    def _full_auto_folder(self) -> bool:
        """
        画像一覧の全画像に 検出 → 適用 → 保存 を行います（進捗ダイアログで中止可能）。

        保存先は対象フォルダ内の「<フォルダ名>_mosaic」フォルダで、ファイル名は元のままです
        （GIF など書き出せない形式だけ PNG になります）。モザイクの大きさは画像ごとに長辺の1%です。
        画像集に抜けが出ないよう、候補なしの画像も元ファイルをそのままコピーします。
        保存先に同名のファイルが既にあるとき、表示中のフォルダ自体が出力フォルダのときは、確認のうえ上書きします。
        画像ごとの失敗はダイアログを出さずに記録し、最後にまとめて報告します（失敗した画像は保存しません）。
        検出器が利用できない場合は全体を中止します。
        終了後は一覧と表示を出力フォルダ（処理後の画像）へ切り替えます。

        Returns:
            bool: 1枚以上を保存先フォルダへ保存できた場合 True
        """
        targets = self._listed_paths()
        settings = self._detect_settings()
        if not settings.labels:
            self.lbl_status_msg.setText(NO_LABELS_MESSAGE)
            return False
        if not self._confirm_discard_changes():
            return False

        in_place = batch.is_auto_output_dir(self.current_folder)
        if in_place:
            output_dir = self.current_folder
            if not self._confirm_overwrite_outputs(output_dir, len(targets)):
                return False
        else:
            output_dir = batch.auto_output_dir(self.current_folder)
            existing = batch.existing_outputs(targets, output_dir)
            if existing and not self._confirm_overwrite_existing(output_dir, len(existing)):
                return False
            try:
                os.makedirs(output_dir, exist_ok=True)
            except OSError as exc:
                QMessageBox.critical(self, "フルオート", f"保存先フォルダを作成できませんでした:\n{output_dir}\n{exc}")
                return False

        detector = self._get_detector()
        effect = self.canvas.effect_mode
        quality = self.save_quality
        result = batch.BatchResult(total=len(targets))

        progress = QProgressDialog("フルオートを準備しています…", "中止", 0, result.total, self)
        progress.setWindowTitle("フルオート（一括処理）")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)
        self._busy = True
        try:
            for index, path in enumerate(targets):
                QApplication.processEvents()
                if progress.wasCanceled():
                    break
                name = os.path.basename(path)
                progress.setLabelText(f"{index + 1} / {result.total} 枚目を処理中: {name}")
                self.lbl_status_msg.setText(f"フルオート: {index + 1} / {result.total} 枚目を処理中: {name}")
                try:
                    # 画面に触れない処理なので別スレッドで実行する（進捗ダイアログは操作できるまま）
                    count, output = run_in_thread(
                        lambda p=path: batch.process_file(p, output_dir, detector, settings, effect, quality)
                    )
                except DetectorUnavailableError as exc:
                    result.unavailable = str(exc)
                    break
                except Exception as exc:  # 1枚の失敗で一括処理全体を止めない
                    result.record_failure(path, exc)
                else:
                    result.record(path, count, output)
                result.processed = index + 1
                progress.setValue(result.processed)
        finally:
            self._busy = False
            progress.close()

        if result.unavailable is not None:
            QMessageBox.information(self, "自動検出を利用できません", result.unavailable)
            self.lbl_status_msg.setText("自動検出を利用できないため、フルオートを中止しました")
            return False

        title, text, details, status = batch.build_report(result, output_dir, in_place)
        # 一覧と表示を処理後の画像（出力フォルダ）へ切り替える（未保存の変更は開始前に確認済み）
        output_images = self._list_image_files(output_dir)
        if output_images:
            self._show_folder(output_dir, output_images)
        self.lbl_status_msg.setText(status)
        self._show_full_auto_report(title, text, details)
        return result.any_saved

    def _show_full_auto_report(self, title: str, text: str, details: str) -> None:
        """一括フルオートの終了報告を表示（details があれば「詳細の表示」に全件を載せる）"""
        box = QMessageBox(QMessageBox.Icon.Information, title, text, QMessageBox.StandardButton.Ok, self)
        if details:
            box.setDetailedText(details)
        box.exec()

    def _confirm_overwrite(self, text: str) -> bool:
        reply = QMessageBox.warning(
            self,
            "上書きの確認",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return reply == QMessageBox.StandardButton.Yes

    def _confirm_overwrite_outputs(self, folder_path: str, count: int) -> bool:
        """出力フォルダ内で再実行するときの上書き確認"""
        return self._confirm_overwrite(
            f"表示中のフォルダはフルオートの出力フォルダです。\n{folder_path}\n\n"
            f"このフォルダの画像 {count} 枚を、処理結果で上書きします（元に戻せません）。\n"
            "元のフォルダの画像は変更しません。続行しますか？"
        )

    def _confirm_overwrite_existing(self, folder_path: str, count: int) -> bool:
        """保存先フォルダに前回の結果などが残っているときの上書き確認"""
        return self._confirm_overwrite(
            f"保存先フォルダに同じ名前のファイルが {count} 枚あります。\n{folder_path}\n\n"
            "処理結果で上書きします（手直しして保存した画像も置き換わり、元に戻せません）。続行しますか？"
        )

    def _confirm_overwrite_file(self, file_path: str) -> bool:
        """フルオート（単体）の保存先に別のファイルが既にあるときの上書き確認"""
        return self._confirm_overwrite(f"保存先に同じ名前のファイルがあります。\n{file_path}\n\n上書きしますか？")

    # ---------------- 候補の操作 ----------------

    def apply_candidates(self):
        """表示中の候補すべてにモザイク／ぼかしを適用"""
        if self.canvas.candidate_count() == 0:
            self.lbl_status_msg.setText("適用する候補がありません")
            return
        self.canvas.apply_candidates()  # 適用しなかった場合の理由は edit_rejected で通知される

    def clear_candidates(self):
        """表示中の候補をすべて破棄"""
        self.canvas.clear_candidates()
        self.lbl_status_msg.setText("候補をクリアしました")

    def _on_candidates_changed(self, count: int):
        """候補数の変化に合わせてUI状態を更新"""
        self._update_ui_state()
        if count > 0:
            rotated = sum(1 for box in self.canvas.candidate_boxes() if box.is_rotated)
            rotated_text = f"（うち回転 {rotated} 件）" if rotated else ""
            self.lbl_status_msg.setText(
                f"候補: {count} 件{rotated_text}"
                "（枠をクリックで選択 → ハンドルで拡縮・回転 / 右クリックで削除 / Ctrl+Enter で一括適用）"
            )

    def _refresh_candidate_editors(self):
        """選択中の候補の値を編集欄へ反映します（候補が選択されていなければ無効化）"""
        if not hasattr(self, "spin_cand_angle"):
            return  # 画面構築の途中（ツールバー生成前）に呼ばれた場合
        box = self.canvas.selected_candidate()
        editors = (self.spin_cand_angle, self.spin_cand_w, self.spin_cand_h)
        for editor in editors:
            editor.blockSignals(True)
        if box is not None:
            self.spin_cand_angle.setValue(box.angle)
            self.spin_cand_w.setValue(int(round(box.w)))
            self.spin_cand_h.setValue(int(round(box.h)))
        for editor in editors:
            editor.setEnabled(box is not None)
            editor.blockSignals(False)
        self.act_reset_rotation.setEnabled(box is not None and box.is_rotated)

    def _on_candidate_angle_changed(self, value: float):
        self.canvas.edit_selected_candidate(angle=value)

    def _on_candidate_width_changed(self, value: int):
        self.canvas.edit_selected_candidate(w=float(value))

    def _on_candidate_height_changed(self, value: int):
        self.canvas.edit_selected_candidate(h=float(value))

    def reset_candidate_rotation(self):
        """選択中の候補の回転を解除"""
        self.canvas.reset_selected_candidate_rotation()
