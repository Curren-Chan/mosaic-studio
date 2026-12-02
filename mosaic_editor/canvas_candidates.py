"""
キャンバスの候補枠 (Canvas Candidates Module)
自動検出の候補枠の表示・選択・直接操作（移動／伸縮／回転）と、候補への効果の適用を担当します。
"""

from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QGraphicsPolygonItem

from mosaic_editor.box_edit import (
    CORNER_HANDLES,
    EDGE_HANDLES,
    cursor_bucket,
    handle_point,
    resize_box,
    rotate_box,
    rotate_handle_point,
)
from mosaic_editor.geometry import DetectionBox
from mosaic_editor.image_processor import qimage_to_ndarray
from mosaic_editor.pipeline import apply_boxes, describe_boxes_edit


class CandidateMixin:
    """EditorCanvas の候補枠（状態は EditorCanvas.__init__ で初期化）"""

    @staticmethod
    def _candidate_polygon(box: DetectionBox) -> QPolygonF:
        return QPolygonF([QPointF(px, py) for px, py in box.corners()])

    @staticmethod
    def _style_candidate_item(item: QGraphicsPolygonItem, selected: bool) -> None:
        """通常は橙の破線、選択中は水色の実線で表示"""
        color = QColor(0, 200, 255) if selected else QColor(255, 140, 0)
        pen = QPen(color, 3 if selected else 2, Qt.PenStyle.SolidLine if selected else Qt.PenStyle.DashLine)
        pen.setCosmetic(True)  # ズームしても線幅を一定に保つ
        fill = QColor(color)
        fill.setAlpha(70 if selected else 50)
        item.setPen(pen)
        item.setBrush(QBrush(fill))

    def _make_candidate_item(self, box: DetectionBox) -> QGraphicsPolygonItem:
        item = self._scene.addPolygon(self._candidate_polygon(box))
        item.setZValue(10)
        item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)  # 手動の矩形・ブラシ操作を妨げない
        self._style_candidate_item(item, selected=False)
        return item

    def set_candidates(self, boxes: List[DetectionBox]) -> None:
        """自動検出した候補矩形（回転していてもよい）を、マウス操作を透過するオーバーレイとして表示します"""
        self.clear_candidates(notify=False)
        for box in boxes:
            self._candidates.append((box, self._make_candidate_item(box)))
        self.candidates_changed.emit(len(self._candidates))

    def clear_candidates(self, notify: bool = True) -> None:
        """表示中の候補をすべて破棄します"""
        had_candidates = bool(self._candidates)
        had_selection = self._selected_candidate is not None
        for _box, item in self._candidates:
            self._scene.removeItem(item)
        self._candidates = []
        self._selected_candidate = None
        self._candidate_drag = None
        self._drag_box0 = None
        if self._hover_cursor is not None:
            self._hover_cursor = None
            self.update_cursor()
        if had_selection:
            self.selected_candidate_changed.emit()
        if notify and had_candidates:
            self.candidates_changed.emit(0)

    def candidate_count(self) -> int:
        """表示中の候補数"""
        return len(self._candidates)

    def candidate_boxes(self) -> List[DetectionBox]:
        """表示中の候補矩形（コピー）"""
        return [box for box, _item in self._candidates]

    def _hit_candidate(self, scene_pos: QPointF) -> Optional[int]:
        """指定位置にある候補のインデックス（重なる場合は最も小さい候補）。なければ None"""
        hits = [
            (box.w * box.h, index)
            for index, (box, _item) in enumerate(self._candidates)
            if box.contains(scene_pos.x(), scene_pos.y())
        ]
        return min(hits)[1] if hits else None

    def remove_candidate_at(self, scene_pos: QPointF) -> bool:
        """指定位置にある候補を1件削除します。削除したら True"""
        index = self._hit_candidate(scene_pos)
        if index is None:
            return False

        _box, item = self._candidates.pop(index)
        self._scene.removeItem(item)
        if self._selected_candidate == index:
            self._selected_candidate = None
            self._candidate_drag = None
            self._drag_box0 = None
            self.selected_candidate_changed.emit()
        elif self._selected_candidate is not None and self._selected_candidate > index:
            self._selected_candidate -= 1
        self.candidates_changed.emit(len(self._candidates))
        return True

    # ---- 候補の選択・編集（回転・伸縮・移動） ----

    def selected_candidate(self) -> Optional[DetectionBox]:
        """選択中の候補（なければ None）"""
        if self._selected_candidate is None:
            return None
        return self._candidates[self._selected_candidate][0]

    def select_candidate(self, index: Optional[int]) -> None:
        """候補を選択します（None で選択解除）"""
        if index is not None and not (0 <= index < len(self._candidates)):
            index = None
        if index == self._selected_candidate:
            return
        if self._selected_candidate is not None:
            self._style_candidate_item(self._candidates[self._selected_candidate][1], selected=False)
        self._selected_candidate = index
        if index is not None:
            self._style_candidate_item(self._candidates[index][1], selected=True)
        self.viewport().update()  # ハンドルの表示を更新
        self.selected_candidate_changed.emit()

    def select_candidate_at(self, scene_pos: QPointF) -> bool:
        """指定位置の候補を選択します（何もなければ選択解除）。候補があれば True"""
        index = self._hit_candidate(scene_pos)
        self.select_candidate(index)
        return index is not None

    def edit_selected_candidate(
        self,
        *,
        cx: Optional[float] = None,
        cy: Optional[float] = None,
        w: Optional[float] = None,
        h: Optional[float] = None,
        angle: Optional[float] = None,
    ) -> bool:
        """選択中の候補の中心・幅・高さ・角度のうち、指定したものだけを変更します"""
        index = self._selected_candidate
        if index is None:
            return False
        box, item = self._candidates[index]
        old_cx, old_cy = box.center
        updated = DetectionBox.from_center(
            old_cx if cx is None else cx,
            old_cy if cy is None else cy,
            box.w if w is None else max(2.0, float(w)),
            box.h if h is None else max(2.0, float(h)),
            box.angle if angle is None else float(angle),
            box.label,
            box.score,
        )
        self._candidates[index] = (updated, item)
        item.setPolygon(self._candidate_polygon(updated))
        self.viewport().update()  # ハンドルは枠の外にもはみ出すので、ビュー全体を再描画
        self.selected_candidate_changed.emit()
        return True

    def rotate_selected_candidate(self, delta_deg: float) -> bool:
        """選択中の候補を delta_deg 度（時計回りが正）回します"""
        box = self.selected_candidate()
        if box is None:
            return False
        return self.edit_selected_candidate(angle=(box.angle + delta_deg + 180.0) % 360.0 - 180.0)

    def move_selected_candidate(self, dx: float, dy: float) -> bool:
        """選択中の候補を平行移動します"""
        box = self.selected_candidate()
        if box is None:
            return False
        cx, cy = box.center
        return self.edit_selected_candidate(cx=cx + dx, cy=cy + dy)

    # ---- 候補の直接操作（ハンドル） ----

    HANDLE_SIZE = 8            # ハンドルの描画サイズ (px)
    HANDLE_HIT = 8             # ハンドルの当たり判定の半径 (px)
    ROTATE_OFFSET = 26         # 回転ハンドルが上辺から離れる距離 (px)
    EDGE_HANDLE_MIN_SIDE = 28  # 辺のハンドルを出す最小の辺の長さ (px)。短いときは角のハンドルだけにする
    ROTATE_SNAP_DEG = 15.0     # Shift を押しながら回転すると、この刻みになる

    def _view_point(self, x: float, y: float) -> Tuple[float, float]:
        p = self.mapFromScene(QPointF(x, y))
        return p.x(), p.y()

    def _visible_resize_handles(self, box: DetectionBox) -> List[Tuple[int, int]]:
        """表示する伸縮ハンドル。辺が画面上で短いときは辺のハンドルを省く"""
        zoom = self._current_zoom or 1.0
        handles = list(CORNER_HANDLES)
        for sx, sy in EDGE_HANDLES:
            side = box.w if sy else box.h  # このハンドルが乗っている辺の長さ
            if side * zoom >= self.EDGE_HANDLE_MIN_SIDE:
                handles.append((sx, sy))
        return handles

    def _handle_view_points(self, box: DetectionBox):
        """選択中の枠のハンドル位置（ビュー座標）。[(("resize", (sx, sy)) | ("rotate",), (x, y)), ...]"""
        zoom = self._current_zoom or 1.0
        out = [(("rotate",), self._view_point(*rotate_handle_point(box, self.ROTATE_OFFSET / zoom)))]
        for handle in self._visible_resize_handles(box):
            out.append((("resize", handle), self._view_point(*handle_point(box, *handle))))
        return out

    def _hit_part(self, view_pt) -> Optional[tuple]:
        """
        選択中の候補のうち、ビュー座標 view_pt にある部位:
        ("rotate",) / ("resize", (sx, sy)) / ("body",)。なければ None
        """
        box = self.selected_candidate()
        if box is None:
            return None
        px, py = view_pt.x(), view_pt.y()
        best = None
        for part, (hx, hy) in self._handle_view_points(box):
            dist = max(abs(hx - px), abs(hy - py))
            if dist <= self.HANDLE_HIT and (best is None or dist < best[0]):
                best = (dist, part)
        if best is not None:
            return best[1]
        scene_pos = self.mapToScene(view_pt)
        if box.contains(scene_pos.x(), scene_pos.y()) and self._hit_candidate(scene_pos) == self._selected_candidate:
            return ("body",)
        return None

    def _begin_candidate_drag(self, part: tuple, scene_pos: QPointF) -> None:
        """候補のドラッグ操作を開始（部位に応じて 移動 / 伸縮 / 回転）"""
        self._candidate_drag = part[0]
        self._drag_handle = part[1] if part[0] == "resize" else (0, 0)
        self._drag_box0 = self.selected_candidate()
        self._drag_start = scene_pos
        self._move_last = scene_pos
        if part[0] == "rotate":
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def _drag_candidate_to(self, scene_pos: QPointF, shift: bool) -> None:
        """ドラッグ中の候補を、マウス位置 scene_pos に合わせて更新（Shift: 角は縦横比固定／回転は15°刻み）"""
        box0 = self._drag_box0
        if box0 is None or self._selected_candidate is None:
            return
        if self._candidate_drag == "move":
            delta = scene_pos - self._move_last
            self._move_last = scene_pos
            self.move_selected_candidate(delta.x(), delta.y())
        elif self._candidate_drag == "resize":
            new = resize_box(box0, self._drag_handle, scene_pos.x(), scene_pos.y(), keep_aspect=shift)
            cx, cy = new.center
            self.edit_selected_candidate(cx=cx, cy=cy, w=new.w, h=new.h)
        elif self._candidate_drag == "rotate":
            new = rotate_box(
                box0,
                (self._drag_start.x(), self._drag_start.y()),
                (scene_pos.x(), scene_pos.y()),
                snap=self.ROTATE_SNAP_DEG if shift else 0.0,
            )
            self.edit_selected_candidate(angle=new.angle)

    def _update_candidate_hover(self, view_pt) -> None:
        """候補の上にいるとき、操作できる部位に応じたカーソルにする"""
        part = self._hit_part(view_pt)
        shape = None
        if part is not None:
            if part[0] == "resize":
                bucket = cursor_bucket(self.selected_candidate(), part[1])
                shape = (
                    Qt.CursorShape.SizeHorCursor,
                    Qt.CursorShape.SizeFDiagCursor,
                    Qt.CursorShape.SizeVerCursor,
                    Qt.CursorShape.SizeBDiagCursor,
                )[bucket]
            elif part[0] == "rotate":
                shape = Qt.CursorShape.PointingHandCursor
            else:
                shape = Qt.CursorShape.SizeAllCursor
        if shape == self._hover_cursor:
            return
        self._hover_cursor = shape
        if shape is None:
            self.update_cursor()
        else:
            self.setCursor(shape)

    def _draw_candidate_handles(self, painter: QPainter) -> None:
        """選択中の候補にハンドル（角と辺の四角、上の丸い回転ハンドル）を描く"""
        box = self.selected_candidate()
        if box is None:
            return
        painter.save()
        painter.setWorldMatrixEnabled(False)  # ビュー座標（px）で描く = ズームしても大きさが変わらない
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        outline = QPen(QColor(255, 255, 255), 1)
        stem = QPen(QColor(0, 200, 255), 1)
        fill = QBrush(QColor(0, 200, 255))
        half = self.HANDLE_SIZE / 2.0
        points = self._handle_view_points(box)

        top_x, top_y = self._view_point(*handle_point(box, 0, -1))
        for part, (hx, hy) in points:
            if part[0] == "rotate":
                painter.setPen(stem)
                painter.drawLine(QPointF(top_x, top_y), QPointF(hx, hy))
        for part, (hx, hy) in points:
            painter.setPen(outline)
            painter.setBrush(fill)
            if part[0] == "rotate":
                painter.drawEllipse(QPointF(hx, hy), half + 1, half + 1)
            else:
                painter.drawRect(QRectF(hx - half, hy - half, self.HANDLE_SIZE, self.HANDLE_SIZE))
        painter.restore()

    def reset_selected_candidate_rotation(self) -> bool:
        """選択中の候補の回転を解除し、回転した枠を囲む軸に平行な矩形に戻します"""
        box = self.selected_candidate()
        if box is None or not box.is_rotated:
            return False
        x1, y1, x2, y2 = box.bounds()
        return self.edit_selected_candidate(cx=(x1 + x2) / 2.0, cy=(y1 + y2) / 2.0, w=x2 - x1, h=y2 - y1, angle=0.0)

    def apply_candidates(self) -> int:
        """
        表示中の候補すべてに、現在の効果・強度でモザイク／ぼかしを適用します。
        回転した候補は、その形のマスクで適用します。履歴には1ステップとして記録されます。

        Returns:
            int: 適用した候補数（候補がない・画像が変わらない設定のときは 0）
        """
        if not self.has_image() or not self._candidates or self._reject_noop_effect():
            return 0

        boxes = self.candidate_boxes()
        arr = apply_boxes(qimage_to_ndarray(self._current_qimage), boxes, self.effect_mode, self.intensity)
        desc = describe_boxes_edit(boxes, self.effect_mode, self.intensity)

        self.clear_candidates()
        self._commit_edit(arr, desc, boxes)
        return len(boxes)
