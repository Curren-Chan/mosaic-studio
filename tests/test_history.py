"""
履歴管理モジュールの単体テスト (test_history.py)
"""

from PySide6.QtGui import QImage, QColor

from mosaic_editor.history import HistoryManager


def make_dummy_image(color: QColor, width=20, height=20) -> QImage:
    """指定色で塗りつぶしたテスト用 QImage を生成"""
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    img.fill(color)
    return img


def test_history_basic_undo_redo():
    """アンドゥ・リドゥの基本操作テスト"""
    history = HistoryManager(max_depth=5)

    img0 = make_dummy_image(QColor("red"))
    history.reset(img0)

    assert not history.can_undo()
    assert not history.can_redo()
    assert not history.is_modified()

    # 1回目の編集
    img1 = make_dummy_image(QColor("green"))
    history.push(img1, "編集1")
    assert history.can_undo()
    assert not history.can_redo()
    assert history.is_modified()

    # 2回目の編集
    img2 = make_dummy_image(QColor("blue"))
    history.push(img2, "編集2")
    assert history.can_undo()

    # アンドゥ (img2 -> img1)
    undone1 = history.undo()
    assert undone1 is not None
    assert undone1.pixelColor(0, 0) == QColor("green")
    assert history.can_undo()
    assert history.can_redo()

    # アンドゥ (img1 -> img0)
    undone2 = history.undo()
    assert undone2 is not None
    assert undone2.pixelColor(0, 0) == QColor("red")
    assert not history.can_undo()
    assert history.can_redo()
    assert not history.is_modified()  # 初期状態に戻ったので未変更判定

    # リドゥ (img0 -> img1)
    redone1 = history.redo()
    assert redone1 is not None
    assert redone1.pixelColor(0, 0) == QColor("green")
    assert history.can_undo()
    assert history.can_redo()
    assert history.is_modified()


def test_history_branching_clears_redo():
    """アンドゥ後に新しい編集を行った場合、リドゥ履歴がクリアされるテスト"""
    history = HistoryManager(max_depth=5)
    img0 = make_dummy_image(QColor("red"))
    history.reset(img0)

    img1 = make_dummy_image(QColor("green"))
    history.push(img1, "編集1")

    history.undo()
    assert history.can_redo()

    # 別編集をプッシュ
    img2 = make_dummy_image(QColor("yellow"))
    history.push(img2, "編集2_分岐")

    # リドゥはできなくなる
    assert not history.can_redo()
    assert history.current_image().pixelColor(0, 0) == QColor("yellow")


def test_history_max_depth_overflow():
    """最大履歴数を超えた場合の動作テスト"""
    history = HistoryManager(max_depth=3)
    history.reset(make_dummy_image(QColor("black")))

    for i in range(10):
        history.push(make_dummy_image(QColor(i, i, i)), f"編集{i}")

    # 最大3件しか残らない
    assert len(history._undo_stack) <= 3


def test_history_undo_branch_is_modified():
    """[P1指摘1検証] 編集A→保存→アンドゥ→編集B で is_modified() が True になるテスト"""
    history = HistoryManager(max_depth=5)
    history.reset(make_dummy_image(QColor("black")))
    assert not history.is_modified()

    # 編集A
    history.push(make_dummy_image(QColor("red")), "編集A")
    assert history.is_modified()

    # 保存
    history.mark_saved()
    assert not history.is_modified()

    # アンドゥ (初期画像に戻る)
    history.undo()
    assert history.is_modified()

    # 編集B (アンドゥ後に新しい編集を追加)
    history.push(make_dummy_image(QColor("blue")), "編集B")

    # 編集Bは未保存なので is_modified() は True であるべき
    assert history.is_modified()


def test_history_overflow_saved_state():
    """[P1指摘2検証] 履歴上限超過時、保存位置と異なるステップへのアンドゥで is_modified() が正しく判定されるテスト"""
    history = HistoryManager(max_depth=5)
    history.reset(make_dummy_image(QColor("black")))

    # 4回編集
    for i in range(1, 5):
        history.push(make_dummy_image(QColor(i * 10, 0, 0)), f"編集{i}")

    # この時点（編集4）で保存
    history.mark_saved()
    assert not history.is_modified()

    # 5回目の編集を追加 (初期画像が上限超過で破棄される)
    history.push(make_dummy_image(QColor("white")), "編集5")
    assert history.is_modified()

    # 1回アンドゥ -> 編集4（保存した状態）に戻る
    history.undo()
    assert not history.is_modified()

    # さらにアンドゥ -> 編集3（保存していない状態）に戻る
    history.undo()
    assert history.is_modified()


def test_history_overflow_discard_saved_item():
    """保存されたアイテム自体が履歴上限超過で破棄された場合、常に is_modified() が True となるテスト"""
    history = HistoryManager(max_depth=3)
    history.reset(make_dummy_image(QColor("black")))

    # 編集1で保存
    history.push(make_dummy_image(QColor("red")), "編集1")
    history.mark_saved()
    assert not history.is_modified()

    # さらに5回編集して編集1がスタックから完全に押し出される
    for i in range(2, 7):
        history.push(make_dummy_image(QColor(0, i * 10, 0)), f"編集{i}")

    # 保存した編集1は既に存在しないため、現在も、限界までアンドゥしても未保存扱いとなる
    assert history.is_modified()
    while history.can_undo():
        history.undo()
        assert history.is_modified()



# ---------------- 付随情報（payload）・メモリ上限 ----------------


def _solid(size=100):
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(QColor(1, 2, 3, 255))
    return img


def test_payload_is_available_after_undo_and_redo():
    history = HistoryManager(max_depth=5)
    history.reset(_solid())
    history.push(_solid(), "手動")
    history.push(_solid(), "候補を適用", payload=["box"])
    assert history.current_payload() == ["box"]

    history.undo()
    assert history.undone_payload() == ["box"] and history.current_payload() is None
    history.undo()
    assert history.undone_payload() is None  # 手動の編集には付随情報がない
    history.redo()
    history.redo()
    assert history.current_payload() == ["box"] and history.undone_payload() is None


def test_memory_limit_drops_oldest_steps_but_keeps_current():
    one = _solid().sizeInBytes()
    history = HistoryManager(max_depth=30, max_bytes=one * 3)
    history.reset(_solid())
    for i in range(10):
        history.push(_solid(), f"edit {i}")

    assert history.memory_bytes() <= one * 3
    assert history.can_undo() and history.current_image() is not None
    undone = 0
    while history.undo() is not None:
        undone += 1
    assert undone == 2  # 3枚分の上限 = 現在 + 2手前まで
    assert history.is_modified()  # 開いた時点の状態は破棄済みなので、戻しきっても「変更あり」


def test_single_step_larger_than_limit_is_still_kept():
    history = HistoryManager(max_bytes=1)
    history.reset(_solid())
    history.push(_solid(), "edit")
    assert history.current_image() is not None and not history.can_undo()


def test_non_positive_depth_does_not_hang():
    history = HistoryManager(max_depth=0)
    history.reset(_solid())
    history.push(_solid(), "edit")
    assert history.current_image() is not None
