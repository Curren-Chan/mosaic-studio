"""
履歴管理モジュール (History Management Module)
アンドゥ（元に戻す）およびリドゥ（やり直す）の履歴スタックを管理します。
"""

from typing import Optional, List
from PySide6.QtGui import QImage


class HistoryItem:
    """単一の履歴ステップを保持するクラス"""

    _id_counter: int = 0

    def __init__(self, image: QImage, description: str = "", payload=None):
        HistoryItem._id_counter += 1
        self.step_id: int = HistoryItem._id_counter
        # QImage は copy() して独立したバッファを保持する
        self.image = image.copy()
        self.description = description
        # この操作に付随する情報（例: 適用した候補の枠。Undo で枠を戻すために使う）
        self.payload = payload


class HistoryManager:
    """
    アンドゥ・リドゥ操作を管理するクラス。
    最大保持件数を制御し、メモリの肥大化を防止します。
    また、ファイルの保存状態（未保存変更があるかどうか）も各ステップ固有のIDで追跡します。
    """

    # 履歴全体のメモリ上限の既定値。大きな画像でも履歴がメモリを使い切らないようにする
    DEFAULT_MAX_BYTES = 1024 * 1024 * 1024

    def __init__(self, max_depth: int = 30, max_bytes: Optional[int] = DEFAULT_MAX_BYTES):
        self.max_depth = max(1, max_depth)
        self.max_bytes = max_bytes  # None で無制限
        self._undo_stack: List[HistoryItem] = []
        self._redo_stack: List[HistoryItem] = []
        # 保存時のステップIDを記録して未保存変更判定を行う
        self._saved_step_id: Optional[int] = None

    def reset(self, initial_image: QImage) -> None:
        """
        新しい画像を開いた際に履歴を初期化します。

        Args:
            initial_image: 読み込まれた初期画像
        """
        self._undo_stack.clear()
        self._redo_stack.clear()
        if not initial_image.isNull():
            item = HistoryItem(initial_image, "画像読み込み")
            self._undo_stack.append(item)
            self._saved_step_id = item.step_id
        else:
            self._saved_step_id = None

    def push(self, image: QImage, description: str = "", payload=None) -> None:
        """
        新しい編集状態を履歴に追加します。
        この操作により、リドゥスタックはクリアされます。

        Args:
            image: 編集後の画像
            description: 操作の説明（例: 'モザイク適用'）
            payload: この操作に付随する情報（undone_payload / current_payload で取り出す）
        """
        if image.isNull():
            return

        self._undo_stack.append(HistoryItem(image, description, payload))
        self._redo_stack.clear()
        self._trim()

    def _trim(self) -> None:
        """件数またはメモリの上限を超えた分だけ、最古の履歴を破棄します（現在の状態は必ず残す）"""
        while len(self._undo_stack) > 1 and (
            len(self._undo_stack) > self.max_depth
            or (self.max_bytes is not None and self.memory_bytes() > self.max_bytes)
        ):
            self._undo_stack.pop(0)

    def memory_bytes(self) -> int:
        """履歴（Undo・Redo）が保持している画像の合計バイト数"""
        return sum(item.image.sizeInBytes() for item in self._undo_stack + self._redo_stack)

    def undone_payload(self):
        """直前の undo() で取り消した操作の payload（Redo できる操作がなければ None）"""
        return self._redo_stack[-1].payload if self._redo_stack else None

    def current_payload(self):
        """現在の状態を作った操作の payload"""
        return self._undo_stack[-1].payload if self._undo_stack else None

    def can_undo(self) -> bool:
        """アンドゥ可能かどうかを返します（初期状態より手数が進んでいる場合 True）"""
        return len(self._undo_stack) > 1

    def can_redo(self) -> bool:
        """リドゥ可能かどうかを返します"""
        return len(self._redo_stack) > 0

    def undo(self) -> Optional[QImage]:
        """
        1手前の状態に戻します。

        Returns:
            Optional[QImage]: 復元された画像。戻せない場合は None
        """
        if not self.can_undo():
            return None

        # 現在の状態を redo スタックへ移動
        current_item = self._undo_stack.pop()
        self._redo_stack.append(current_item)

        # 戻った先の最新画像を返す
        return self._undo_stack[-1].image.copy()

    def redo(self) -> Optional[QImage]:
        """
        1手やり直します。

        Returns:
            Optional[QImage]: やり直した画像。やり直せない場合は None
        """
        if not self.can_redo():
            return None

        # redo スタックから1手取り出して undo スタックへ戻す
        item = self._redo_stack.pop()
        self._undo_stack.append(item)

        return item.image.copy()

    def current_image(self) -> Optional[QImage]:
        """現在のアクティブな画像を返します"""
        if not self._undo_stack:
            return None
        return self._undo_stack[-1].image.copy()

    def mark_saved(self) -> None:
        """現在の状態を『保存済み』としてマークします"""
        if self._undo_stack:
            self._saved_step_id = self._undo_stack[-1].step_id
        else:
            self._saved_step_id = None

    def is_modified(self) -> bool:
        """未保存の変更があるかどうかを返します"""
        current_step_id = self._undo_stack[-1].step_id if self._undo_stack else None
        return current_step_id != self._saved_step_id
