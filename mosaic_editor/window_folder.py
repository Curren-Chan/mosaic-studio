"""
メインウィンドウのフォルダ一覧 (Window Folder Module)
フォルダ読込、画像一覧パネルの表示と、現在の画像との選択同期を担当します。
"""

import os
from typing import List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QListWidgetItem, QMessageBox

from mosaic_editor import image_io


class FolderListMixin:
    """MainWindow のフォルダ読込と画像一覧"""

    _list_image_files = staticmethod(image_io.list_image_files)

    def open_folder(self, folder_path: Optional[str] = None):
        """フォルダ直下の画像を一覧化し、先頭の画像を開く（サブフォルダは対象外）"""
        if not self._confirm_discard_changes():
            return

        if not folder_path:
            folder_path = QFileDialog.getExistingDirectory(self, "フォルダを開く", "")

        if not folder_path:
            return

        images = self._list_image_files(folder_path)
        if not images:
            QMessageBox.information(self, "フォルダを開く", f"対応する画像ファイルが見つかりませんでした:\n{folder_path}")
            return

        self._show_folder(folder_path, images)

    def _show_folder(self, folder_path: str, images: list) -> bool:
        """
        一覧をフォルダの画像に差し替えて、読み込める最初の画像を開く（未保存確認は呼び出し側で行う）。

        先頭の画像が壊れていても、一覧と表示中の画像が食い違わないよう次の画像を開きます。
        1枚も読み込めないときは一覧を切り替えません。

        Returns:
            bool: フォルダを表示できた場合 True
        """
        first_path, first_image = None, None
        for path in images:
            qimg = image_io.load_image(path)
            if not qimg.isNull():
                first_path, first_image = path, qimg
                break
        if first_image is None:
            QMessageBox.critical(self, "フォルダを開く", f"読み込める画像がありませんでした:\n{folder_path}")
            return False

        self.current_folder = folder_path
        self._populate_file_list(images)
        self._load_qimage(first_image, first_path)
        skipped = images.index(first_path)
        note = f"・先頭の {skipped} 枚は読み込めませんでした" if skipped else ""
        self.lbl_status_msg.setText(
            f"フォルダを読み込みました: {os.path.basename(os.path.normpath(folder_path))}（{len(images)} 枚{note}）"
        )
        return True

    def _populate_file_list(self, images: list) -> None:
        """一覧パネルに画像を登録して表示"""
        self._syncing_folder_list = True
        try:
            self.file_list.clear()
            for path in images:
                item = QListWidgetItem(os.path.basename(path))
                item.setData(Qt.ItemDataRole.UserRole, path)
                item.setToolTip(path)
                self.file_list.addItem(item)
        finally:
            self._syncing_folder_list = False
        self.lbl_folder.setText(f"{os.path.basename(os.path.normpath(self.current_folder))}\n{len(images)} 枚")
        self.lbl_folder.setToolTip(self.current_folder)
        self.file_list_panel.show()

    def _listed_paths(self) -> List[str]:
        """一覧に並んでいる画像のパス"""
        return [self.file_list.item(row).data(Qt.ItemDataRole.UserRole) for row in range(self.file_list.count())]

    def _clear_folder_list(self) -> None:
        """フォルダ一覧を閉じる"""
        self.current_folder = None
        # clear() の途中で削除中の項目を current とした currentItemChanged が発火する。
        # そのまま画像を開くと clear() が入れ子で走り、削除済み項目へアクセスしてクラッシュするため抑止する
        self._syncing_folder_list = True
        try:
            self.file_list.clear()
        finally:
            self._syncing_folder_list = False
        self.file_list_panel.hide()

    def _in_current_folder(self, file_path: Optional[str]) -> bool:
        """file_path が一覧のフォルダ直下のファイルか"""
        return bool(
            self.current_folder and file_path and image_io.same_path(os.path.dirname(file_path), self.current_folder)
        )

    def _update_folder_list_for(self, file_path: Optional[str]) -> None:
        """読み込んだ画像が一覧のフォルダ内なら選択を同期し、それ以外は一覧を閉じる"""
        if self._in_current_folder(file_path):
            self._sync_folder_list_selection(file_path)
        else:
            self._clear_folder_list()

    def _refresh_folder_list(self) -> None:
        """
        保存後に一覧を現状へ合わせる。

        一覧のフォルダへ新しい名前で保存したら一覧に加え、別の場所へ保存したら一覧の選択を外します
        （選択が古い画像のまま残ると、その項目をクリックしても開き直せないため）。
        """
        if not self.current_folder:
            return
        if not self._in_current_folder(self.current_file_path):
            self._syncing_folder_list = True
            try:
                self.file_list.setCurrentRow(-1)
            finally:
                self._syncing_folder_list = False
            return
        images = self._list_image_files(self.current_folder)
        if images and images != self._listed_paths():
            self._populate_file_list(images)
        self._sync_folder_list_selection(self.current_file_path)

    def _sync_folder_list_selection(self, file_path: Optional[str]) -> None:
        """一覧で現在の画像を選択状態にする"""
        if not file_path:
            return
        for row in range(self.file_list.count()):
            item = self.file_list.item(row)
            if image_io.same_path(item.data(Qt.ItemDataRole.UserRole), file_path):
                self._syncing_folder_list = True
                try:
                    self.file_list.setCurrentItem(item)
                    self.file_list.scrollToItem(item)
                finally:
                    self._syncing_folder_list = False
                return

    def _on_file_list_current_changed(self, current: Optional[QListWidgetItem], previous) -> None:
        """一覧の選択が変わったら（クリック・カーソル上下・Enter）その画像を開く"""
        if self._syncing_folder_list or current is None:
            return
        path = current.data(Qt.ItemDataRole.UserRole)
        if path and path != self.current_file_path:
            self.open_file(path)
        # 未保存確認でキャンセルされた場合も、選択表示を現在の画像に戻す
        self._sync_folder_list_selection(self.current_file_path)
