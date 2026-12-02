"""
キャンバスモジュール (Canvas Module)
QGraphicsView / QGraphicsScene を基盤とした画像表示および対話的編集キャンバス。
ズーム、パン、矩形ドラッグ選択、ブラシドラッグ選択の操作を提供します。
"""

import math
import os
from typing import Optional, List, Sequence, Tuple
import cv2
import numpy as np

from PySide6.QtCore import Qt, QPointF, QRectF, QSize, Signal
from PySide6.QtGui import (
    QImage,
    QPixmap,
    QPainter,
    QColor,
    QPen,
    QBrush,
    QWheelEvent,
    QMouseEvent,
    QKeyEvent,
    QPainterPath,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QFocusEvent,
)
from PySide6.QtWidgets import (
    QGraphicsView,
    QGraphicsScene,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsPathItem,
    QGraphicsPolygonItem,
)

from mosaic_editor.auto_detect import DetectionBox
from mosaic_editor.canvas_candidates import CandidateMixin
from mosaic_editor.image_io import dropped_path
from mosaic_editor.image_processor import (
    qimage_to_ndarray,
    ndarray_to_qimage,
    copy_image_metadata,
    apply_pixelate_to_rect,
    apply_pixelate_to_mask,
    apply_blur_to_rect,
    apply_blur_to_mask,
)
from mosaic_editor.modes import EffectMode, ToolMode
from mosaic_editor.pipeline import is_noop_effect
from mosaic_editor.theme import (
    ThemeMode,
    get_canvas_bg_color,
    get_selection_colors,
)


class EditorCanvas(CandidateMixin, QGraphicsView):
    """
    画像編集用キャンバスビュークラス。
    ズーム・パン・矩形選択・ブラシ選択を描画・制御します。
    """

    # シグナル定義
    image_modified = Signal(QImage, str)  # 編集完了時 (更新後QImage, 操作名)
    zoom_changed = Signal(float)          # ズーム率変更時 (1.0 = 100%)
    cursor_position_changed = Signal(int, int)  # カーソル位置変更時 (x, y)
    folder_dropped = Signal(str)          # フォルダドロップ時 (フォルダパス)
    file_dropped = Signal(str)            # 画像ファイルドロップ時 (ファイルパス)
    candidates_changed = Signal(int)      # 自動検出の候補数が変わったとき (現在の候補数)
    selected_candidate_changed = Signal() # 選択中の候補が変わった・編集されたとき
    edit_rejected = Signal(str)           # 編集を適用しなかったとき (理由)

    def __init__(self, parent=None):
        super().__init__(parent)

        # ドラッグ＆ドロップの受付
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)

        # シーンの初期化
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)

        # スムーズなレンダリングとインタラクション設定
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)  # ピクセル確認のため縮小拡大時はシャープに
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setMouseTracking(True)
        self.theme_mode: str = ThemeMode.DARK
        self.setBackgroundBrush(QBrush(get_canvas_bg_color(self.theme_mode)))

        # 画像表示用アイテム
        self._pixmap_item: Optional[QGraphicsPixmapItem] = None
        self._current_qimage: Optional[QImage] = None

        # ツール・パラメータ設定
        self.tool_mode: str = ToolMode.RECT
        self.effect_mode: str = EffectMode.PIXELATE
        self.intensity: int = 20    # モザイクブロックサイズ or ぼかし半径
        self.brush_size: int = 30   # ブラシ直径（px）

        # 編集ドラッグ状態
        self._is_drawing = False
        self._is_panning = False
        self._space_pressed = False
        self._pan_start = QPointF()

        # 矩形選択用
        self._rect_start = QPointF()
        self._selection_rect_item: Optional[QGraphicsRectItem] = None

        # ブラシ選択用
        self._brush_points: List[QPointF] = []
        self._brush_path_item: Optional[QGraphicsPathItem] = None

        # 自動検出の候補（矩形, 表示アイテム）。マウス操作は透過させる。矩形は回転していてもよい
        self._candidates: List[Tuple[DetectionBox, QGraphicsPolygonItem]] = []
        self._selected_candidate: Optional[int] = None  # 選択中の候補のインデックス
        self._candidate_drag: Optional[str] = None      # 候補のドラッグ操作中の種類: "move" / "resize" / "rotate"
        self._drag_handle: Tuple[int, int] = (0, 0)     # 伸縮中のハンドル
        self._drag_box0: Optional[DetectionBox] = None  # ドラッグ開始時の枠（誤差を溜めないための基準）
        self._drag_start = QPointF()                    # ドラッグ開始位置（画像座標）
        self._move_last = QPointF()
        self._hover_cursor = None                       # 候補の上で変更中のカーソル（None = 通常）
        # 直前の編集で適用した候補の枠（手動の矩形・ブラシ編集なら None）。image_modified の受け手が履歴に残す
        self.last_edit_boxes: Optional[List[DetectionBox]] = None

        # ズーム範囲設定
        self._min_zoom = 0.05   # 5%
        self._max_zoom = 32.0   # 3200%
        self._current_zoom = 1.0

        self.update_cursor()

    def set_image(self, qimage: QImage, reset_zoom: bool = False) -> None:
        """
        新しい画像をキャンバスにセットします。

        Args:
            qimage: 表示する画像
            reset_zoom: True の場合、全体フィットにズームをリセット
        """
        if self._current_qimage is not None and qimage.size() != self._current_qimage.size():
            # 画像サイズが変わると候補座標が無効になるため破棄する
            self.clear_candidates()

        self._current_qimage = qimage.copy()

        if self._pixmap_item is None:
            self._pixmap_item = self._scene.addPixmap(QPixmap.fromImage(self._current_qimage))
        else:
            self._pixmap_item.setPixmap(QPixmap.fromImage(self._current_qimage))

        self._scene.setSceneRect(QRectF(self._pixmap_item.boundingRect()))

        if reset_zoom:
            self.fit_to_view()
        else:
            self.zoom_changed.emit(self._current_zoom)

    def get_current_image(self) -> Optional[QImage]:
        """現在表示されている QImage を取得します"""
        if self._current_qimage is None or self._current_qimage.isNull():
            return None
        return self._current_qimage.copy()

    def image_size(self) -> Optional[QSize]:
        """現在表示されている画像のサイズを返します（画像データはコピーしません）"""
        if self._current_qimage is None or self._current_qimage.isNull():
            return None
        return self._current_qimage.size()

    def has_image(self) -> bool:
        """画像が読み込まれているかどうかを返します（画像データはコピーしません）"""
        return self._current_qimage is not None and not self._current_qimage.isNull()

    def set_tool_mode(self, mode: str) -> None:
        """ツールモードを設定（矩形 or ブラシ）"""
        self.tool_mode = mode
        self.update_cursor()

    def set_effect_mode(self, mode: str) -> None:
        """効果モードを設定（モザイク or ぼかし）"""
        self.effect_mode = mode

    def set_intensity(self, value: int) -> None:
        """モザイクブロックサイズ / ぼかし半径を設定"""
        self.intensity = max(1, value)

    def set_brush_size(self, value: int) -> None:
        """ブラシサイズ（直径px）を設定"""
        self.brush_size = max(2, value)

    def set_theme(self, theme_mode: str) -> None:
        """キャンバスのテーマ（ライト/ダーク）を設定し背景色を更新"""
        self.theme_mode = theme_mode
        self.setBackgroundBrush(QBrush(get_canvas_bg_color(self.theme_mode)))

    def update_cursor(self) -> None:
        """現在のツールや状態に応じてマウスカーソルを更新"""
        if self._space_pressed:
            self.setCursor(Qt.CursorShape.ClosedHandCursor if self._is_panning else Qt.CursorShape.OpenHandCursor)
        elif self.tool_mode == ToolMode.RECT:
            self.setCursor(Qt.CursorShape.CrossCursor)
        elif self.tool_mode == ToolMode.BRUSH:
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    # ---------------- ズーム & ナビゲーション ----------------

    def zoom_in(self) -> None:
        """1段階拡大"""
        self._apply_zoom(1.25)

    def zoom_out(self) -> None:
        """1段階縮小"""
        self._apply_zoom(0.8)

    def zoom_original(self) -> None:
        """100%（等倍）表示にする"""
        if self._pixmap_item is None:
            return
        factor = 1.0 / self._current_zoom
        self._apply_zoom(factor)

    def fit_to_view(self) -> None:
        """ウィンドウサイズに合わせて画像を自動フィット"""
        if self._pixmap_item is None or self._pixmap_item.pixmap().isNull():
            return
        self.resetTransform()
        rect = self._pixmap_item.boundingRect()
        if rect.width() == 0 or rect.height() == 0:
            return

        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        # 現在のスケールを算出
        transform = self.transform()
        self._current_zoom = transform.m11()
        self.zoom_changed.emit(self._current_zoom)

    def _apply_zoom(self, factor: float) -> None:
        """ズーム倍率を更新"""
        new_zoom = self._current_zoom * factor
        if new_zoom < self._min_zoom:
            factor = self._min_zoom / self._current_zoom
            new_zoom = self._min_zoom
        elif new_zoom > self._max_zoom:
            factor = self._max_zoom / self._current_zoom
            new_zoom = self._max_zoom

        self.scale(factor, factor)
        self._current_zoom = new_zoom
        self.zoom_changed.emit(self._current_zoom)

    # ---------------- イベント処理 ----------------

    def wheelEvent(self, event: QWheelEvent) -> None:
        """マウスホイールによるズーム（Alt+ホイールは選択中の候補の回転）"""
        if event.modifiers() & Qt.KeyboardModifier.AltModifier:
            notch = event.angleDelta().y() or event.angleDelta().x()  # Alt 中は横方向の値になる環境がある
            if notch and self._selected_candidate is not None:
                self.rotate_selected_candidate(2.0 if notch > 0 else -2.0)  # 上方向 = 時計回り
            event.accept()
            return

        delta = event.angleDelta().y()
        if delta > 0:
            self._apply_zoom(1.15)
        elif delta < 0:
            self._apply_zoom(1 / 1.15)
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """スペースキーでパンモード移行"""
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_pressed = True
            self.update_cursor()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        """スペースキー解除"""
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_pressed = False
            self.update_cursor()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        """フォーカスを失ったら Space の押下状態を解除（キーを離すイベントを受け取れず、パンのままになるのを防ぐ）"""
        if self._space_pressed or self._is_panning:
            self._space_pressed = False
            self._is_panning = False
            self.update_cursor()
        super().focusOutEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """マウスクリック処理"""
        # 右クリックで自動検出の候補を1件削除
        if event.button() == Qt.MouseButton.RightButton and self._candidates:
            if self.remove_candidate_at(self.mapToScene(event.position().toPoint())):
                event.accept()
                return

        # 中ボタンドラッグまたはスペースキー押下時はパン開始
        if event.button() == Qt.MouseButton.MiddleButton or (event.button() == Qt.MouseButton.LeftButton and self._space_pressed):
            self._is_panning = True
            self._pan_start = event.position()
            self.update_cursor()
            event.accept()
            return

        # 自動検出の候補の直接操作（ハンドルで伸縮・回転、枠内ドラッグで移動）
        if event.button() == Qt.MouseButton.LeftButton and self._candidates:
            view_pt = event.position().toPoint()
            scene_pos = self.mapToScene(view_pt)
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)

            part = self._hit_part(view_pt)
            if part is not None and part[0] in ("resize", "rotate"):
                self._begin_candidate_drag(part, scene_pos)
                event.accept()
                return
            if not shift:  # Shift を押している間は、候補の上でも従来どおり手動の範囲選択
                if self.select_candidate_at(scene_pos):
                    self._begin_candidate_drag(("move",), scene_pos)
                    event.accept()
                    return
                if ctrl:  # 候補のない場所の Ctrl+クリックは選択解除のみ（描画は始めない）
                    event.accept()
                    return

        if event.button() == Qt.MouseButton.LeftButton:
            if self._current_qimage is None or self._current_qimage.isNull():
                return

            scene_pos = self.mapToScene(event.position().toPoint())
            img_w = self._current_qimage.width()
            img_h = self._current_qimage.height()

            # 画像範囲内かチェック
            if 0 <= scene_pos.x() <= img_w and 0 <= scene_pos.y() <= img_h:
                self._is_drawing = True

                pen_color, fill_color = get_selection_colors(self.theme_mode)

                if self.tool_mode == ToolMode.RECT:
                    self._rect_start = scene_pos
                    # 選択用ハイライト矩形アイテムを作成
                    if self._selection_rect_item:
                        self._scene.removeItem(self._selection_rect_item)
                    pen = QPen(pen_color, 1, Qt.PenStyle.DashLine)
                    brush = QBrush(fill_color)
                    self._selection_rect_item = self._scene.addRect(QRectF(scene_pos, scene_pos), pen, brush)

                elif self.tool_mode == ToolMode.BRUSH:
                    self._brush_points = [scene_pos]
                    if self._brush_path_item:
                        self._scene.removeItem(self._brush_path_item)
                    # 半透明のブラシストローク表示
                    pen = QPen(fill_color, self.brush_size, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
                    self._brush_path_item = self._scene.addPath(QPainterPath(scene_pos), pen)

                event.accept()
                return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """マウス移動処理"""
        scene_pos = self.mapToScene(event.position().toPoint())
        img_x = int(math.floor(scene_pos.x()))
        img_y = int(math.floor(scene_pos.y()))
        self.cursor_position_changed.emit(img_x, img_y)

        # 候補のドラッグ操作中（移動・伸縮・回転）
        if self._candidate_drag is not None:
            self._drag_candidate_to(scene_pos, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            event.accept()
            return

        # 候補の上にカーソルが来たら、操作できる部位に応じてカーソルを変える
        if self._candidates and not self._is_panning and not self._is_drawing:
            self._update_candidate_hover(event.position().toPoint())

        # パン移動中
        if self._is_panning:
            delta = event.position() - self._pan_start
            self._pan_start = event.position()
            self.horizontalScrollBar().setValue(int(self.horizontalScrollBar().value() - delta.x()))
            self.verticalScrollBar().setValue(int(self.verticalScrollBar().value() - delta.y()))
            event.accept()
            return

        # 描画中
        if self._is_drawing and self._current_qimage is not None:
            if self.tool_mode == ToolMode.RECT and self._selection_rect_item:
                rect = QRectF(self._rect_start, scene_pos).normalized()
                self._selection_rect_item.setRect(rect)
                event.accept()
                return

            elif self.tool_mode == ToolMode.BRUSH and self._brush_path_item:
                self._brush_points.append(scene_pos)
                path = QPainterPath()
                if self._brush_points:
                    path.moveTo(self._brush_points[0])
                    for pt in self._brush_points[1:]:
                        path.lineTo(pt)
                self._brush_path_item.setPath(path)
                event.accept()
                return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """マウスリリース処理（編集適用）"""
        if self._candidate_drag is not None and event.button() == Qt.MouseButton.LeftButton:
            self._candidate_drag = None
            self._drag_box0 = None
            self._hover_cursor = None
            self.update_cursor()
            self._update_candidate_hover(event.position().toPoint())
            event.accept()
            return

        if self._is_panning and (event.button() == Qt.MouseButton.MiddleButton or event.button() == Qt.MouseButton.LeftButton):
            self._is_panning = False
            self.update_cursor()
            event.accept()
            return

        if event.button() == Qt.MouseButton.LeftButton and self._is_drawing:
            self._is_drawing = False
            scene_pos = self.mapToScene(event.position().toPoint())

            if self.tool_mode == ToolMode.RECT:
                # 矩形オーバーレイを削除
                if self._selection_rect_item:
                    self._scene.removeItem(self._selection_rect_item)
                    self._selection_rect_item = None

                rect = QRectF(self._rect_start, scene_pos).normalized()
                self._apply_rect_edit(rect)

            elif self.tool_mode == ToolMode.BRUSH:
                # ブラシオーバーレイを削除
                if self._brush_path_item:
                    self._scene.removeItem(self._brush_path_item)
                    self._brush_path_item = None

                self._brush_points.append(scene_pos)
                self._apply_brush_edit(self._brush_points)
                self._brush_points = []

            event.accept()
            return

        super().mouseReleaseEvent(event)

    # ---------------- 編集適用ロジック ----------------

    NOOP_EFFECT_MESSAGE = "モザイクの大きさが 1px のため適用しませんでした（1px では画像が変わりません。2px 以上にしてください）"

    def effect_is_noop(self) -> bool:
        """現在の効果・大きさでは画像が変わらないか"""
        return is_noop_effect(self.effect_mode, self.intensity)

    def _reject_noop_effect(self) -> bool:
        """画像が変わらない設定なら、適用しない理由を通知して True を返します"""
        if not self.effect_is_noop():
            return False
        self.edit_rejected.emit(self.NOOP_EFFECT_MESSAGE)
        return True

    def _commit_edit(self, arr: np.ndarray, description: str, boxes: Optional[Sequence[DetectionBox]] = None) -> None:
        """編集結果を表示へ反映し、変更を通知します（解像度・カラープロファイルは元画像から引き継ぐ）"""
        new_qimage = ndarray_to_qimage(arr)
        copy_image_metadata(self._current_qimage, new_qimage)
        self.last_edit_boxes = list(boxes) if boxes else None
        self.set_image(new_qimage)
        self.image_modified.emit(new_qimage, description)

    def _apply_rect_edit(self, rect: QRectF) -> None:
        """矩形領域にモザイクまたはぼかしを適用"""
        if self._current_qimage is None or self._current_qimage.isNull():
            return

        norm_rect = rect.normalized()
        x1 = int(math.floor(norm_rect.left()))
        y1 = int(math.floor(norm_rect.top()))
        x2 = int(math.ceil(norm_rect.right()))
        y2 = int(math.ceil(norm_rect.bottom()))
        w = max(0, x2 - x1)
        h = max(0, y2 - y1)

        if w < 2 or h < 2 or self._reject_noop_effect():
            return

        arr = qimage_to_ndarray(self._current_qimage)

        if self.effect_mode == EffectMode.PIXELATE:
            edited_arr = apply_pixelate_to_rect(arr, x1, y1, w, h, self.intensity)
            desc = f"矩形モザイク (粗さ: {self.intensity})"
        else:
            edited_arr = apply_blur_to_rect(arr, x1, y1, w, h, self.intensity)
            desc = f"矩形ぼかし (半径: {self.intensity})"

        self._commit_edit(edited_arr, desc)

    def _apply_brush_edit(self, points: List[QPointF]) -> None:
        """ブラシのストローク軌跡にモザイクまたはぼかしを適用"""
        if self._current_qimage is None or self._current_qimage.isNull() or not points:
            return
        if self._reject_noop_effect():
            return

        width = self._current_qimage.width()
        height = self._current_qimage.height()

        # マスクの作成 (H, W) uint8
        mask = np.zeros((height, width), dtype=np.uint8)

        # 軌跡を描画
        pts_np = [(int(round(pt.x())), int(round(pt.y()))) for pt in points]
        radius = max(1, self.brush_size // 2)

        if len(pts_np) == 1:
            # 単一クリック点
            cv2.circle(mask, pts_np[0], radius, 255, -1)
        else:
            # 連続ストローク
            for i in range(len(pts_np) - 1):
                cv2.line(mask, pts_np[i], pts_np[i + 1], 255, thickness=self.brush_size, lineType=cv2.LINE_AA)
                cv2.circle(mask, pts_np[i], radius, 255, -1)
            cv2.circle(mask, pts_np[-1], radius, 255, -1)

        if not np.any(mask > 0):
            return

        arr = qimage_to_ndarray(self._current_qimage)

        if self.effect_mode == EffectMode.PIXELATE:
            edited_arr = apply_pixelate_to_mask(arr, mask, self.intensity)
            desc = f"ブラシモザイク (粗さ: {self.intensity}, 太さ: {self.brush_size})"
        else:
            edited_arr = apply_blur_to_mask(arr, mask, self.intensity)
            desc = f"ブラシぼかし (半径: {self.intensity}, 太さ: {self.brush_size})"

        self._commit_edit(edited_arr, desc)

    # ---------------- ドラッグ＆ドロップ ----------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """ドラッグ侵入時の受付判定"""
        if dropped_path(event.mimeData()) is not None:
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        """ドラッグ移動時の受付判定"""
        if dropped_path(event.mimeData()) is not None:
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        """ドロップ時のパス抽出とシグナル発火"""
        path = dropped_path(event.mimeData())
        if path is None:
            super().dropEvent(event)
            return
        event.acceptProposedAction()
        if os.path.isdir(path):
            self.folder_dropped.emit(path)
        else:
            self.file_dropped.emit(path)

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        """画像が未読み込みの場合、ガイドメッセージを描画"""
        super().drawForeground(painter, rect)
        self._draw_candidate_handles(painter)

        if self._current_qimage is None or self._current_qimage.isNull():
            painter.save()
            # ビューの中心に描画するための座標系調整
            painter.setWorldMatrixEnabled(False)
            view_rect = self.viewport().rect()

            is_light = self.theme_mode == ThemeMode.LIGHT
            text_color = QColor(100, 110, 120, 200) if is_light else QColor(160, 160, 160, 200)

            painter.setPen(QPen(text_color))
            font = painter.font()
            font.setPointSize(12)
            font.setBold(True)
            painter.setFont(font)

            msg = "ここに画像ファイルをドラッグ＆ドロップして開く\nまたは [ファイル] -> [開く] (Ctrl+O)"
            painter.drawText(view_rect, Qt.AlignmentFlag.AlignCenter, msg)
            painter.restore()
