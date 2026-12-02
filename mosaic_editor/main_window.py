"""
メインウィンドウモジュール (Main Window Module)
PySide6 によるモザイク画像編集ツールのメインGUI。
状態（現在のファイル・履歴・設定）と、ファイル操作・編集操作の入口を持ちます。

画面の部品の生成は window_ui、自動検出とフルオートは window_auto、
フォルダ一覧は window_folder に分かれています（いずれも MainWindow に合成される Mixin）。
"""

import os
from typing import Optional

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtGui import QImage, QGuiApplication, QDropEvent, QDragEnterEvent, QDragMoveEvent
from PySide6.QtWidgets import QMainWindow, QFileDialog, QInputDialog, QMessageBox

from mosaic_editor import image_io
from mosaic_editor.auto_detect import DEFAULT_MIN_SCORE
from mosaic_editor.canvas import ToolMode, EffectMode
from mosaic_editor.history import HistoryManager
from mosaic_editor.orient import ORIENT_GRABCUT
from mosaic_editor.pipeline import auto_effect_size
from mosaic_editor.theme import ThemeMode, get_app_style_sheet
from mosaic_editor.window_auto import AutoDetectMixin
from mosaic_editor.window_folder import FolderListMixin
from mosaic_editor.window_ui import WindowUiMixin


class MainWindow(WindowUiMixin, AutoDetectMixin, FolderListMixin, QMainWindow):
    """
    モザイク画像編集ツールのメインウィンドウクラス。
    """

    SETTINGS_ORG = "MosaicStudio"
    SETTINGS_APP = "MosaicEditor"

    # 対応する画像拡張子（小文字）
    IMAGE_EXTENSIONS = image_io.IMAGE_EXTENSIONS

    def _get_settings(self) -> QSettings:
        """アプリケーション設定オブジェクトを取得"""
        return QSettings(self.SETTINGS_ORG, self.SETTINGS_APP)

    def __init__(self):
        super().__init__()

        self.setWindowTitle("モザイク画像編集ツール - Mosaic Studio")
        self.resize(1100, 750)
        self.setAcceptDrops(True)  # ドラッグ＆ドロップで画像を開く

        # 履歴管理インスタンス
        self.history = HistoryManager(max_depth=30)
        self.current_file_path: Optional[str] = None
        self.current_folder: Optional[str] = None  # フォルダから開いた場合のフォルダパス
        self._syncing_folder_list = False  # 一覧の選択を同期中は画像の読込を行わない
        self._busy = False  # 検出・一括処理の実行中（この間は二重実行と終了を受け付けない）
        self.save_quality = image_io.DEFAULT_SAVE_QUALITY  # JPEG / WebP の保存品質
        # 自動検出器。_detector は差し替え用（テスト等）で、通常は検出モデルの選択に応じて遅延生成してキャッシュする
        self._detector = None
        self._detector_cache = {}

        # 保存後の一覧更新は、一覧の選択変更シグナルの処理中に走らないよう次のイベントまで遅らせる
        self._folder_list_refresh_timer = QTimer(self)
        self._folder_list_refresh_timer.setSingleShot(True)
        self._folder_list_refresh_timer.setInterval(0)
        self._folder_list_refresh_timer.timeout.connect(self._refresh_folder_list)

        # テーマ設定の読み込み（デフォルト: ダーク）
        settings = self._get_settings()
        self.theme_mode = settings.value("theme", ThemeMode.DARK)

        # UIコンポーネントのセットアップ
        self._init_ui()
        self._create_actions()
        self._create_menus()
        self._create_toolbar()
        self._restore_settings()
        self.set_theme(self.theme_mode, save_setting=False)
        self._update_ui_state()

    # ---------------- 設定の保存・復元 ----------------

    @staticmethod
    def _setting_int(settings: QSettings, key: str, default: int) -> int:
        try:
            return int(settings.value(key, default))
        except (TypeError, ValueError):
            return default

    def _restore_settings(self):
        """前回の検出設定・効果・保存品質を復元し、以後の変更を保存するよう接続します"""
        s = self._get_settings()
        self.save_quality = max(
            image_io.MIN_SAVE_QUALITY,
            min(image_io.MAX_SAVE_QUALITY, self._setting_int(s, "save/quality", image_io.DEFAULT_SAVE_QUALITY)),
        )

        for combo, key, default in (
            (self.combo_detect_model, "detect/model", "anime"),
            (self.combo_orient, "detect/orient", ORIENT_GRABCUT),
        ):
            index = combo.findData(s.value(key, default))
            if index >= 0:
                combo.setCurrentIndex(index)
        self.spin_detect_score.setValue(self._setting_int(s, "detect/score", int(round(DEFAULT_MIN_SCORE * 100))))
        self.spin_detect_margin.setValue(self._setting_int(s, "detect/margin", 0))

        stored_labels = s.value("detect/labels", None)
        if isinstance(stored_labels, str):
            selected = set(filter(None, stored_labels.split(",")))
            for key, action in self.label_actions.items():
                action.setChecked(key in selected)

        if s.value("effect", EffectMode.PIXELATE) == EffectMode.BLUR:
            self.radio_blur.setChecked(True)

        self.combo_detect_model.currentIndexChanged.connect(self._save_settings)
        self.combo_orient.currentIndexChanged.connect(self._save_settings)
        self.spin_detect_score.valueChanged.connect(self._save_settings)
        self.spin_detect_margin.valueChanged.connect(self._save_settings)
        self.radio_pixelate.toggled.connect(self._save_settings)
        for action in self.label_actions.values():
            action.toggled.connect(self._save_settings)

    def _save_settings(self, *_args):
        """検出設定・効果・保存品質を保存"""
        s = self._get_settings()
        s.setValue("save/quality", self.save_quality)
        s.setValue("detect/model", self.combo_detect_model.currentData())
        s.setValue("detect/orient", self.combo_orient.currentData())
        s.setValue("detect/score", self.spin_detect_score.value())
        s.setValue("detect/margin", self.spin_detect_margin.value())
        s.setValue("detect/labels", ",".join(k for k, a in self.label_actions.items() if a.isChecked()))
        s.setValue("effect", EffectMode.BLUR if self.radio_blur.isChecked() else EffectMode.PIXELATE)

    # ---------------- 状態・イベント処理 ----------------

    def _update_ui_state(self):
        """履歴や画像の有無に応じてUIの有効/無効状態とタイトルを更新"""
        has_image = self.canvas.has_image()

        # 保存・コピー等の活性制御
        self.act_save.setEnabled(has_image)
        self.act_save_as.setEnabled(has_image)
        self.act_copy.setEnabled(has_image)
        self.act_zoom_in.setEnabled(has_image)
        self.act_zoom_out.setEnabled(has_image)
        self.act_zoom_100.setEnabled(has_image)
        self.act_zoom_fit.setEnabled(has_image)

        # 自動検出
        has_candidates = self.canvas.candidate_count() > 0
        self.act_auto_detect.setEnabled(has_image)
        self.act_full_auto.setEnabled(has_image)
        self.btn_full_auto.setEnabled(has_image)
        self.act_apply_candidates.setEnabled(has_candidates)
        self.act_clear_candidates.setEnabled(has_candidates)

        # アンドゥ・リドゥ
        can_undo = self.history.can_undo()
        can_redo = self.history.can_redo()
        self.act_undo.setEnabled(can_undo)
        self.act_redo.setEnabled(can_redo)
        self.btn_undo.setEnabled(can_undo)
        self.btn_redo.setEnabled(can_redo)

        # タイトルバー更新
        title = "Mosaic Studio"
        mod = " *" if self.history.is_modified() else ""
        if self.current_file_path:
            title = f"{os.path.basename(self.current_file_path)}{mod} - Mosaic Studio"
        elif has_image:
            title = f"新規画像{mod} - Mosaic Studio"
        self.setWindowTitle(title)

    def set_theme(self, theme_mode: str, save_setting: bool = True):
        """
        テーマ（ダーク/ライト）を切り替えます。
        スタイルシート、キャンバス背景色、UIボタン・メニューの状態を同期します。
        """
        self.theme_mode = theme_mode
        self.setStyleSheet(get_app_style_sheet(theme_mode))
        self.canvas.set_theme(theme_mode)

        # サイドパネルのラジオボタン状態を同期（無限シグナルループ防止のためblockSignals）
        self.radio_theme_dark.blockSignals(True)
        self.radio_theme_light.blockSignals(True)
        if theme_mode == ThemeMode.LIGHT:
            self.radio_theme_light.setChecked(True)
        else:
            self.radio_theme_dark.setChecked(True)
        self.radio_theme_dark.blockSignals(False)
        self.radio_theme_light.blockSignals(False)

        # メニューバーのアクションチェック状態を同期
        self.act_theme_dark.setChecked(theme_mode == ThemeMode.DARK)
        self.act_theme_light.setChecked(theme_mode == ThemeMode.LIGHT)

        if save_setting:
            settings = self._get_settings()
            settings.setValue("theme", theme_mode)

    def _on_theme_radio_changed(self):
        """サイドパネルのテーマラジオボタン変更ハンドラ"""
        if self.radio_theme_light.isChecked():
            self.set_theme(ThemeMode.LIGHT)
        else:
            self.set_theme(ThemeMode.DARK)

    def _on_tool_changed(self):
        """選択ツール（矩形/ブラシ）変更時のハンドラ"""
        if self.radio_rect.isChecked():
            self.canvas.set_tool_mode(ToolMode.RECT)
            self.group_brush.setEnabled(False)
        else:
            self.canvas.set_tool_mode(ToolMode.BRUSH)
            self.group_brush.setEnabled(True)

    def _on_effect_changed(self):
        """適用効果（モザイク/ぼかし）変更時のハンドラ"""
        if self.radio_pixelate.isChecked():
            self.canvas.set_effect_mode(EffectMode.PIXELATE)
            self.group_intensity.setTitle("モザイクの大きさ (ブロック)")
        else:
            self.canvas.set_effect_mode(EffectMode.BLUR)
            self.group_intensity.setTitle("ぼかしの半径")

    def _on_intensity_changed(self, value: int):
        """モザイク/ぼかし強度変更"""
        self.canvas.set_intensity(value)

    def _on_brush_size_changed(self, value: int):
        """ブラシ太さ変更"""
        self.canvas.set_brush_size(value)

    def _on_image_modified(self, new_image: QImage, description: str):
        """画像が編集されたときのハンドラ（候補の一括適用なら、Undo で枠を戻せるよう枠も履歴に残す）"""
        self.history.push(new_image, description, payload=self.canvas.last_edit_boxes)
        self._update_ui_state()
        self.lbl_status_msg.setText(f"{description} を適用しました")

    def _on_edit_rejected(self, reason: str):
        """キャンバスが編集を適用しなかったときの通知"""
        self.lbl_status_msg.setText(reason)

    def _on_zoom_changed(self, zoom: float):
        """ズーム倍率変更通知"""
        percent = int(round(zoom * 100))
        self.lbl_zoom.setText(f"ズーム: {percent}%")

    def _on_cursor_moved(self, x: int, y: int):
        """カーソル座標変更通知"""
        size = self.canvas.image_size()
        if size is not None and 0 <= x < size.width() and 0 <= y < size.height():
            self.lbl_cursor_pos.setText(f"座標: X: {x}, Y: {y}")
        else:
            self.lbl_cursor_pos.setText("座標: X: -, Y: -")

    # ---------------- 編集操作（アンドゥ / リドゥ / ズーム） ----------------

    def undo(self):
        """元に戻す（候補の一括適用を取り消したときは、適用前の候補の枠も戻す）"""
        img = self.history.undo()
        if img is None:
            return
        self.canvas.set_image(img, reset_zoom=False)
        boxes = self.history.undone_payload()
        if boxes:
            self.canvas.set_candidates(boxes)
        self._update_ui_state()
        self.lbl_status_msg.setText("操作を元に戻しました" + ("（適用前の候補を戻しました）" if boxes else ""))

    def redo(self):
        """やり直す（候補の一括適用をやり直したときは、候補の枠を消す）"""
        img = self.history.redo()
        if img is None:
            return
        self.canvas.set_image(img, reset_zoom=False)
        if self.history.current_payload():
            self.canvas.clear_candidates()
        self._update_ui_state()
        self.lbl_status_msg.setText("操作をやり直しました")

    def zoom_fit(self):
        """ウィンドウに画像をフィット"""
        self.canvas.fit_to_view()

    # ---------------- ファイル操作 ----------------

    def open_path(self, path: str):
        """パスの種類に応じて開く（フォルダなら一覧、ファイルなら画像）"""
        if os.path.isdir(path):
            self.open_folder(path)
        else:
            self.open_file(path)

    def open_file(self, file_path: Optional[str] = None):
        """画像ファイルを開く"""
        if not self._confirm_discard_changes():
            return

        if not file_path:
            file_path, _ = QFileDialog.getOpenFileName(self, "画像を開く", "", image_io.open_dialog_filter())

        if not file_path:
            return

        self._load_image_file(file_path)

    def _load_image_file(self, file_path: str) -> bool:
        """画像ファイルを読み込んでキャンバスへセット（未保存確認は呼び出し側で行う）"""
        qimg = image_io.load_image(file_path)
        if qimg.isNull():
            QMessageBox.critical(self, "エラー", f"画像ファイルの読み込みに失敗しました:\n{file_path}")
            return False

        self._load_qimage(qimg, file_path)
        return True

    def _load_qimage(self, qimg: QImage, file_path: Optional[str] = None):
        """QImage をキャンバスおよび履歴にセット"""
        self.current_file_path = file_path
        self.canvas.clear_candidates()
        self.history.reset(qimg)
        self.canvas.set_image(qimg, reset_zoom=True)
        self._update_folder_list_for(file_path)

        w = qimg.width()
        h = qimg.height()
        self.lbl_image_info.setText(f"解像度: {w} x {h} px")
        # モザイクの大きさ: 長辺の1%（200px以下は一律2px）
        self.spin_intensity.setValue(auto_effect_size(w, h))
        self.lbl_status_msg.setText(f"画像を読み込みました: {os.path.basename(file_path) if file_path else 'クリップボード'}")
        self._update_ui_state()

    def save_file(self) -> bool:
        """上書き保存（ファイル未設定・書き出せない形式（GIF など）の場合は名前を付けて保存へ）"""
        if not self.current_file_path or not image_io.can_write(self.current_file_path):
            return self.save_file_as()

        return self._save_image_to(self.current_file_path)

    def save_file_as(self) -> bool:
        """名前を付けて保存"""
        img = self.canvas.get_current_image()
        if img is None:
            return False

        if self.current_file_path:
            default_name = image_io.writable_path(self.current_file_path)  # GIF などは PNG を既定にする
        else:
            default_name = "mosaic_output.png"
        file_path, _ = QFileDialog.getSaveFileName(self, "名前を付けて保存", default_name, image_io.SAVE_DIALOG_FILTER)

        if not file_path:
            return False
        if not os.path.splitext(file_path)[1]:
            file_path += image_io.FALLBACK_EXTENSION
        if not image_io.can_write(file_path):
            QMessageBox.critical(
                self,
                "保存エラー",
                f"この形式では保存できません（PNG・JPEG・WebP・BMP などを指定してください）:\n{file_path}",
            )
            return False

        return self._save_image_to(file_path)

    def _save_image_to(self, file_path: str) -> bool:
        """現在の画像を指定パスへ保存し、成功したら現在のファイル・保存位置として記録する（失敗はダイアログで通知）"""
        if self._write_image_to(file_path):
            self.lbl_status_msg.setText(f"保存しました: {file_path}")
            self._folder_list_refresh_timer.start()  # 新しい名前で保存した画像を一覧へ反映
            return True
        if self.canvas.get_current_image() is not None:
            QMessageBox.critical(self, "保存エラー", f"ファイルの保存に失敗しました:\n{file_path}")
        return False

    def _write_image_to(self, file_path: str) -> bool:
        """現在の画像を指定パスへ書き出し、成功したら現在のファイル・保存位置として記録する（ダイアログは出さない）"""
        img = self.canvas.get_current_image()
        if img is None or not image_io.save_image(img, file_path, self.save_quality):
            return False
        self.current_file_path = file_path
        self.history.mark_saved()
        self._update_ui_state()
        return True

    def choose_save_quality(self):
        """JPEG / WebP の保存品質を変更"""
        value, ok = QInputDialog.getInt(
            self,
            "保存品質",
            "JPEG / WebP で保存するときの品質（1〜100。大きいほど高画質・大きなファイル）:",
            self.save_quality,
            image_io.MIN_SAVE_QUALITY,
            image_io.MAX_SAVE_QUALITY,
        )
        if ok:
            self.save_quality = value
            self._save_settings()
            self.lbl_status_msg.setText(f"保存品質を {value} にしました（JPEG / WebP）")

    def copy_to_clipboard(self):
        """現在の画像をクリップボードにコピー"""
        img = self.canvas.get_current_image()
        if img is None:
            return

        clipboard = QGuiApplication.clipboard()
        clipboard.setImage(img)
        self.lbl_status_msg.setText("画像をクリップボードにコピーしました")

    def paste_from_clipboard(self):
        """クリップボードから画像を貼り付け"""
        if not self._confirm_discard_changes():
            return

        clipboard = QGuiApplication.clipboard()
        qimg = clipboard.image()
        if qimg.isNull():
            QMessageBox.information(self, "クリップボード貼り付け", "クリップボードに有効な画像データがありません。")
            return

        self._load_qimage(qimg, file_path=None)

    def _confirm_discard_changes(self) -> bool:
        """未保存の変更がある場合に破棄確認ダイアログを表示"""
        if not self.history.is_modified():
            return True

        reply = QMessageBox.question(
            self,
            "変更の保存確認",
            "画像に変更が加えられています。保存せずに続行しますか？",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )

        if reply == QMessageBox.StandardButton.Save:
            return self.save_file()
        elif reply == QMessageBox.StandardButton.Discard:
            return True
        else:  # Cancel
            return False

    # ---------------- ドラッグ＆ドロップ ----------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """ドラッグ侵入時の受付判定"""
        if image_io.dropped_path(event.mimeData()) is not None:
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        """ドラッグ移動時の受付判定"""
        if image_io.dropped_path(event.mimeData()) is not None:
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        """ドロップ時の画像・フォルダ読み込み"""
        path = image_io.dropped_path(event.mimeData())
        if path is None:
            super().dropEvent(event)
            return
        event.acceptProposedAction()
        self.open_path(path)

    def closeEvent(self, event) -> None:
        """ウィンドウを閉じる際の未保存変更確認（検出・一括処理の実行中は閉じない）"""
        if self._busy:
            self.lbl_status_msg.setText("処理中は終了できません（一括処理は進捗ダイアログの「中止」で止められます）")
            event.ignore()
        elif self._confirm_discard_changes():
            event.accept()
        else:
            event.ignore()

    def _show_about_dialog(self):
        """アプリ説明ダイアログの表示"""
        QMessageBox.about(
            self,
            "Mosaic Studio について",
            "<h3>モザイク画像編集ツール (Mosaic Studio)</h3>"
            "<p>選択した領域へ直感的にモザイク・ぼかしを適用できる画像編集ツールです。</p>"
            "<ul>"
            "<li><b>矩形選択 / ブラシ選択</b>: 囲むか塗るかで簡単モザイク</li>"
            "<li><b>モザイク & ぼかし</b>: スライダーで粗さ・半径を調整可能</li>"
            "<li><b>自動検出 / フルオート</b>: 対象を検出して候補の枠を表示。検出→適用→保存の一括処理も可能</li>"
            "<li><b>アンドゥ・リドゥ</b>: Ctrl+Z / Ctrl+Y でいつでもやり直し可能</li>"
            "<li><b>ナビゲーション</b>: マウスホイール拡大縮小、Space+ドラッグで移動</li>"
            "<li><b>クリップボード</b>: Ctrl+V で貼り付け、Ctrl+C でコピー</li>"
            "</ul>",
        )
