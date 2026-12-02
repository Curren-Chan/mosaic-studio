"""
フルオートのGUIテスト (test_full_auto.py)
検出 → 適用 → 保存 の単体処理と、フォルダ一括処理（保存先・上書き確認・中止・終了報告）を検証します。
設定の隔離とダイアログのモック、検出テスト用の win は conftest.py にあります。
"""

import os

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QMessageBox

from mosaic_editor import main_window as main_window_module
from mosaic_editor import window_auto as window_auto_module
from mosaic_editor.auto_detect import DetectorUnavailableError
from mosaic_editor.image_processor import qimage_to_ndarray
from mosaic_editor.main_window import MainWindow
from tests.gui_helpers import FakeDetector, RaisingDetector, _gradient_image, _raw

_REAL_SHOW_FULL_AUTO_REPORT = MainWindow._show_full_auto_report  # fixture で差し替える前の実物


def _load_from_file(win, tmp_path, name="photo.png"):
    path = tmp_path / name
    assert _gradient_image().save(str(path))
    assert win._load_image_file(str(path))
    return path


def test_full_auto_detects_applies_and_saves_to_mosaic_file(win, tmp_path):
    src = _load_from_file(win, tmp_path)
    src_bytes = src.read_bytes()
    before = qimage_to_ndarray(win.canvas.get_current_image())
    win._detector = FakeDetector([_raw("FEMALE_GENITALIA_EXPOSED", 0.9, (50, 60, 40, 30))])

    assert win.full_auto() is True

    out = tmp_path / "photo_mosaic.png"
    assert out.exists()
    assert src.read_bytes() == src_bytes  # 元画像は上書きしない
    after = qimage_to_ndarray(win.canvas.get_current_image())
    assert np.any(before != after)
    # 保存した内容は適用後の画像と一致する
    saved = qimage_to_ndarray(QImage(str(out)))
    assert np.array_equal(saved, after)
    # 保存済み扱い・保存先が現在のファイルになり、Undo も1ステップで戻せる
    assert win.current_file_path == str(out)
    assert not win.history.is_modified()
    assert win.canvas.candidate_count() == 0
    assert win.lbl_status_msg.text().startswith("フルオート完了: 1 件")
    win.undo()
    assert np.array_equal(qimage_to_ndarray(win.canvas.get_current_image()), before)
    assert win.history.is_modified()


def test_full_auto_button_triggers_pipeline(win, tmp_path, qtbot):
    _load_from_file(win, tmp_path)
    win._detector = FakeDetector([_raw("ANUS_EXPOSED", 0.8, (100, 100, 40, 40))])
    assert win.btn_full_auto.isEnabled()

    qtbot.mouseClick(win.btn_full_auto, Qt.MouseButton.LeftButton)

    assert (tmp_path / "photo_mosaic.png").exists()


def test_full_auto_without_candidates_does_not_modify_or_save(win, tmp_path):
    _load_from_file(win, tmp_path)
    original = win.canvas.get_current_image()
    win._detector = FakeDetector([])

    assert win.full_auto() is False

    assert win.canvas.get_current_image() == original
    assert not win.history.can_undo()
    assert not (tmp_path / "photo_mosaic.png").exists()
    assert "保存は行いませんでした" in win.lbl_status_msg.text()


def test_full_auto_stops_when_detector_unavailable(win, tmp_path, dialog_calls):
    _load_from_file(win, tmp_path)
    win._detector = RaisingDetector(DetectorUnavailableError("モデルがありません"))

    assert win.full_auto() is False

    assert len(dialog_calls["information"]) == 1
    assert not win.history.can_undo()
    assert not (tmp_path / "photo_mosaic.png").exists()


def test_full_auto_without_file_path_asks_save_location(win, tmp_path, monkeypatch):
    # win は _load_qimage（ファイルなし = クリップボード相当）で読み込み済み
    target = tmp_path / "pasted.png"
    asked = []
    monkeypatch.setattr(
        main_window_module.QFileDialog,
        "getSaveFileName",
        lambda *a, **k: asked.append(a) or (str(target), ""),
    )
    win._detector = FakeDetector([_raw("ANUS_EXPOSED", 0.8, (100, 100, 40, 40))])

    assert win.full_auto() is True

    assert len(asked) == 1
    assert target.exists()
    assert win.current_file_path == str(target)
    assert not win.history.is_modified()


def test_full_auto_save_cancel_keeps_applied_image_unsaved(win, monkeypatch):
    monkeypatch.setattr(main_window_module.QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    win._detector = FakeDetector([_raw("ANUS_EXPOSED", 0.8, (100, 100, 40, 40))])

    assert win.full_auto() is False

    assert win.history.can_undo()
    assert win.history.is_modified()
    assert "保存していません" in win.lbl_status_msg.text()


def test_full_auto_output_path_does_not_stack_suffix():
    assert MainWindow._auto_output_path(r"C:\img\a.jpg") == r"C:\img\a_mosaic.jpg"
    assert MainWindow._auto_output_path(r"C:\img\a_mosaic.jpg") == r"C:\img\a_mosaic.jpg"


def test_full_auto_disabled_without_image(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    assert not window.btn_full_auto.isEnabled()
    assert not window.act_full_auto.isEnabled()
    assert window.full_auto() is False


def test_full_auto_button_is_visible_at_default_window_size(win, qtbot):
    """ツールバーが幅に収まらなくても、フルオートは「»」へ隠れず表示される"""
    win.resize(1100, 750)
    win.show()
    qtbot.waitExposed(win)

    assert win.btn_full_auto.isVisible()


def test_long_status_message_does_not_widen_window(win, tmp_path, qtbot):
    """保存先の長いパス等をステータスに出しても、ウィンドウの最小幅が広がらない"""
    win.show()
    qtbot.waitExposed(win)
    before = win.minimumSizeHint().width()

    win.lbl_status_msg.setText("保存しました: " + "C:\\very_long_folder_name" * 20 + "\\photo_mosaic.png")

    assert win.minimumSizeHint().width() == before


# ---------------- フルオートの一括処理（フォルダの画像一覧） ----------------


class SequenceDetector:
    """呼び出しごとに用意した結果を順に返す（例外インスタンスなら送出する）偽の検出器"""

    def __init__(self, results):
        self.results = list(results)
        self.calls = 0

    def __call__(self, bgr):
        result = self.results[self.calls]
        self.calls += 1
        if isinstance(result, Exception):
            raise result
        return list(result)


HIT = [_raw("FEMALE_GENITALIA_EXPOSED", 0.9, (50, 60, 40, 30))]
NAMES = ["img1.png", "img2.png", "img10.png"]  # 一覧は自然順 img1 → img2 → img10


@pytest.fixture
def image_folder(tmp_path):
    d = tmp_path / "pics"
    d.mkdir()
    for name in NAMES:
        assert _gradient_image().save(str(d / name))
    return d


def _output_dir(folder):
    return folder / f"{folder.name}_mosaic"


def test_full_auto_output_dir_is_named_after_folder(tmp_path):
    folder = tmp_path / "画像集"
    assert MainWindow._auto_output_dir(str(folder)) == str(folder / "画像集_mosaic")
    assert MainWindow._auto_output_dir(str(folder) + os.sep) == os.path.join(str(folder) + os.sep, "画像集_mosaic")


def test_full_auto_saves_every_image_into_folder_named_mosaic_dir(win, image_folder, dialog_calls):
    originals = {name: (image_folder / name).read_bytes() for name in NAMES}
    win.open_folder(str(image_folder))
    win._detector = FakeDetector(HIT)

    assert win.full_auto() is True

    out = _output_dir(image_folder)
    assert win._detector.calls == 3
    assert sorted(p.name for p in out.iterdir()) == sorted(NAMES)  # ファイル名は元のまま
    for name in NAMES:
        assert (image_folder / name).read_bytes() == originals[name]  # 元画像は変更しない
        saved = qimage_to_ndarray(QImage(str(out / name)))
        original = qimage_to_ndarray(QImage(str(image_folder / name)))
        assert np.any(saved != original)  # モザイク処理済み
    assert not list(image_folder.glob("*_mosaic.png"))  # 元フォルダ直下には出力しない
    # 最後にまとめて1回だけ報告し、保存済み状態で終わる
    assert dialog_calls["information"] == []
    assert len(dialog_calls["report"]) == 1
    title, summary, details = dialog_calls["report"][0]
    assert title == "フルオート完了"
    assert "モザイク処理して保存: 3 枚" in summary
    assert "候補なし（元のままコピー。見逃しがないか確認してください）: 0 枚" in summary
    assert str(out) in summary
    assert details == ""  # 一覧に載せるファイルがなければ詳細欄なし
    assert not win.history.is_modified()
    assert win.lbl_status_msg.text().startswith("フルオート完了: 3 / 3 枚")


def test_full_auto_copies_images_without_candidates_unchanged(win, image_folder, dialog_calls):
    win.open_folder(str(image_folder))
    win._detector = SequenceDetector([HIT, [], []])

    assert win.full_auto() is True

    out = _output_dir(image_folder)
    assert sorted(p.name for p in out.iterdir()) == sorted(NAMES)  # 漏れなく全ファイルがそろう
    for name in ["img2.png", "img10.png"]:
        assert (out / name).read_bytes() == (image_folder / name).read_bytes()  # 元ファイルそのまま
    assert (out / "img1.png").read_bytes() != (image_folder / "img1.png").read_bytes()
    _title, summary, details = dialog_calls["report"][0]
    # 候補なしのファイル名を一覧で報告する（本文と詳細欄の両方）
    assert "候補なし（元のままコピー。見逃しがないか確認してください）: 2 枚\n  ・img2.png\n  ・img10.png" in summary
    assert details.splitlines()[1:] == ["img2.png", "img10.png"]
    assert "img1.png" not in summary  # モザイク処理した画像は一覧に載せない


def test_full_auto_report_lists_first_ten_inline_and_all_in_details(win, tmp_path, dialog_calls):
    folder = tmp_path / "many"
    folder.mkdir()
    names = [f"p{i:02d}.png" for i in range(12)]
    for name in names:
        assert _gradient_image(20).save(str(folder / name))
    win.open_folder(str(folder))
    win._detector = FakeDetector([])

    win.full_auto()

    _title, summary, details = dialog_calls["report"][0]
    for name in names[:10]:
        assert f"  ・{name}" in summary
    assert "p10.png" not in summary
    assert "  ・ほか 2 枚" in summary
    assert "全件は「詳細の表示」で確認できます" in summary
    assert details.splitlines() == ["候補なし（元のままコピー。見逃しがないか確認してください）: 12 枚"] + names


def test_full_auto_report_dialog_puts_list_in_detailed_text(win, monkeypatch):
    """終了報告の実物（fixture で差し替える前のメソッド）を、exec だけ差し替えて確認する"""
    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: shown.append((box.windowTitle(), box.text(), box.detailedText())))

    _REAL_SHOW_FULL_AUTO_REPORT(win, "フルオート完了", "本文", "候補なし: 1 枚\na.png")
    _REAL_SHOW_FULL_AUTO_REPORT(win, "フルオート完了", "本文", "")

    assert shown == [("フルオート完了", "本文", "候補なし: 1 枚\na.png"), ("フルオート完了", "本文", "")]


def test_full_auto_folder_rerun_overwrites_outputs_and_ignores_subfolder(win, image_folder):
    win.open_folder(str(image_folder))
    win._detector = FakeDetector(HIT)
    win.full_auto()

    win.open_folder(str(image_folder))  # 出力フォルダはサブフォルダなので一覧に入らない
    assert win.file_list.count() == 3
    win._detector = FakeDetector(HIT)
    assert win.full_auto() is True

    assert win._detector.calls == 3
    assert sorted(p.name for p in _output_dir(image_folder).iterdir()) == sorted(NAMES)


def test_full_auto_folder_reports_failures_and_continues(win, image_folder, dialog_calls):
    win.open_folder(str(image_folder))
    win._detector = SequenceDetector([HIT, RuntimeError("壊れた画像"), []])

    assert win.full_auto() is True

    out = _output_dir(image_folder)
    assert (out / "img1.png").exists()
    assert not (out / "img2.png").exists()  # 失敗した画像は保存しない（未処理のまま紛れ込ませない）
    assert (out / "img10.png").exists()
    assert dialog_calls["critical"] == []  # 画像ごとのエラーダイアログは出さない
    _title, summary, details = dialog_calls["report"][0]
    assert "モザイク処理して保存: 1 枚" in summary
    assert "候補なし（元のままコピー。見逃しがないか確認してください）: 1 枚\n  ・img10.png" in summary
    assert "失敗（保存していません）: 1 枚\n  ・img2.png: 壊れた画像" in summary
    assert details.splitlines() == [
        "候補なし（元のままコピー。見逃しがないか確認してください）: 1 枚",
        "img10.png",
        "",
        "失敗（保存していません）: 1 枚",
        "img2.png: 壊れた画像",
    ]


def test_full_auto_folder_stops_when_detector_unavailable(win, image_folder, dialog_calls):
    win.open_folder(str(image_folder))
    win._detector = SequenceDetector([DetectorUnavailableError("モデルがありません")] * 3)

    assert win.full_auto() is False

    assert win._detector.calls == 1
    assert [call[1] for call in dialog_calls["information"]] == ["自動検出を利用できません"]
    assert not list(_output_dir(image_folder).iterdir())


def test_full_auto_folder_can_be_cancelled_from_progress_dialog(win, image_folder, dialog_calls, monkeypatch):
    win.open_folder(str(image_folder))
    win._detector = FakeDetector(HIT)
    checks = []

    def was_canceled(self):
        checks.append(1)
        return len(checks) > 1  # 1枚目の処理後に「中止」が押された

    monkeypatch.setattr(window_auto_module.QProgressDialog, "wasCanceled", was_canceled)

    assert win.full_auto() is True

    assert win._detector.calls == 1
    assert [p.name for p in _output_dir(image_folder).iterdir()] == ["img1.png"]
    title, summary, _details = dialog_calls["report"][0]
    assert title == "フルオートを中止しました"
    assert "未処理: 2 枚" in summary


def test_full_auto_folder_respects_unsaved_changes_cancel(win, image_folder, monkeypatch):
    win.open_folder(str(image_folder))
    win._detector = FakeDetector(HIT)
    monkeypatch.setattr(win, "_confirm_discard_changes", lambda: False)

    assert win.full_auto() is False

    assert win._detector.calls == 0
    assert not _output_dir(image_folder).exists()


def test_full_auto_folder_switches_list_and_view_to_outputs(win, image_folder):
    win.open_folder(str(image_folder))
    win.file_list.setCurrentRow(2)
    win._detector = FakeDetector(HIT)

    assert win.full_auto() is True

    out = _output_dir(image_folder)
    assert win.current_folder == str(out)
    listed = [win.file_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(win.file_list.count())]
    assert listed == [str(out / name) for name in NAMES]  # 処理後のファイルが自然順で並ぶ
    assert win.current_file_path == str(out / "img1.png")  # 先頭の処理後画像を表示
    assert win.file_list.currentRow() == 0
    shown = qimage_to_ndarray(win.canvas.get_current_image())
    assert np.array_equal(shown, qimage_to_ndarray(QImage(str(out / "img1.png"))))
    assert not win.history.is_modified()
    assert win.lbl_status_msg.text().startswith("フルオート完了")


def test_full_auto_folder_keeps_list_when_nothing_saved(win, image_folder):
    win.open_folder(str(image_folder))
    win._detector = SequenceDetector([RuntimeError("x")] * 3)

    assert win.full_auto() is False

    assert win.current_folder == str(image_folder)  # 出力フォルダが空なら切り替えない
    assert win.file_list.count() == 3


def test_is_auto_output_dir(tmp_path):
    assert MainWindow._is_auto_output_dir(str(tmp_path / "pics" / "pics_mosaic"))
    assert MainWindow._is_auto_output_dir(str(tmp_path / "pics" / "pics_mosaic") + os.sep)
    assert not MainWindow._is_auto_output_dir(str(tmp_path / "pics"))
    assert not MainWindow._is_auto_output_dir(str(tmp_path / "other" / "pics_mosaic"))


def test_full_auto_in_output_folder_overwrites_in_place_after_confirm(win, image_folder, dialog_calls, monkeypatch):
    win.open_folder(str(image_folder))
    win._detector = FakeDetector(HIT)
    win.full_auto()  # 出力フォルダが表示された状態になる
    out = _output_dir(image_folder)
    originals = {name: (image_folder / name).read_bytes() for name in NAMES}
    first_pass = {name: (out / name).read_bytes() for name in NAMES}
    asked = []
    monkeypatch.setattr(win, "_confirm_overwrite_outputs", lambda folder, count: asked.append((folder, count)) or True)
    other_hit = [_raw("FEMALE_GENITALIA_EXPOSED", 0.9, (120, 120, 40, 30))]  # 1回目とは別の位置
    win._detector = SequenceDetector([other_hit, [], []])

    assert win.full_auto() is True

    assert asked == [(str(out), 3)]
    assert not (out / f"{out.name}_mosaic").exists()  # _mosaic_mosaic は作らない
    assert sorted(p.name for p in out.iterdir()) == sorted(NAMES)
    assert (out / "img1.png").read_bytes() != first_pass["img1.png"]  # 処理結果で上書き
    assert (out / "img2.png").read_bytes() == first_pass["img2.png"]  # 候補なしはそのまま残す
    assert {name: (image_folder / name).read_bytes() for name in NAMES} == originals  # 元フォルダは不変
    assert win.current_folder == str(out)
    assert "このフォルダの画像を上書きしました" in dialog_calls["report"][-1][1]


def test_full_auto_in_output_folder_cancel_does_nothing(win, image_folder, monkeypatch):
    win.open_folder(str(image_folder))
    win._detector = FakeDetector(HIT)
    win.full_auto()
    out = _output_dir(image_folder)
    before = {name: (out / name).read_bytes() for name in NAMES}
    monkeypatch.setattr(win, "_confirm_overwrite_outputs", lambda folder, count: False)
    win._detector = FakeDetector(HIT)

    assert win.full_auto() is False

    assert win._detector.calls == 0
    assert {name: (out / name).read_bytes() for name in NAMES} == before


def test_confirm_overwrite_outputs_defaults_to_cancel(win, monkeypatch):
    seen = {}

    def fake_warning(parent, title, text, buttons, default):
        seen.update(title=title, default=default)
        return default

    monkeypatch.setattr(QMessageBox, "warning", fake_warning)
    assert win._confirm_overwrite_outputs("C:/x/x_mosaic", 3) is False
    assert seen == {"title": "上書きの確認", "default": QMessageBox.StandardButton.Cancel}


# ---------------- 上書き確認・モザイクの大きさ・書き出せない形式 ----------------


def test_full_auto_refuses_one_pixel_mosaic(win, tmp_path):
    _load_from_file(win, tmp_path)
    win._detector = FakeDetector(HIT)
    win.spin_intensity.setValue(1)

    assert not win.full_auto()
    assert not (tmp_path / "photo_mosaic.png").exists()
    assert not win.history.is_modified() and "1px" in win.lbl_status_msg.text()


def test_full_auto_changes_small_images(win, tmp_path):
    """長辺100px以下の画像も（以前は 1px = 無加工のまま「完了」になっていた）必ず加工して保存する"""
    path = tmp_path / "small.png"
    assert _gradient_image(80).save(str(path))
    assert win._load_image_file(str(path))
    win._detector = FakeDetector([_raw("penis", 0.9, (10, 10, 40, 40))])

    assert win.full_auto()
    before = qimage_to_ndarray(QImage(str(path)))
    after = qimage_to_ndarray(QImage(str(tmp_path / "small_mosaic.png")))
    assert not np.array_equal(before, after)


def test_full_auto_single_asks_before_overwriting_another_file(win, tmp_path, monkeypatch):
    _load_from_file(win, tmp_path)
    existing = tmp_path / "photo_mosaic.png"
    existing.write_bytes(b"previous result")
    win._detector = FakeDetector(HIT)

    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    assert not win.full_auto()
    assert existing.read_bytes() == b"previous result"
    assert win.history.is_modified()  # 適用済み・未保存

    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Yes)
    assert win.full_auto()
    assert existing.read_bytes() != b"previous result"


def test_full_auto_folder_asks_before_overwriting_previous_results(win, image_folder, dialog_calls, monkeypatch):
    win._detector = FakeDetector(HIT)
    win.open_folder(str(image_folder))
    assert win.full_auto()
    assert dialog_calls["warning"] == []  # 初回は上書きがないので確認しない

    out = _output_dir(image_folder)
    (out / "img1.png").write_bytes(b"edited by hand")
    win.open_folder(str(image_folder))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    assert not win.full_auto()
    assert (out / "img1.png").read_bytes() == b"edited by hand"


def test_full_auto_folder_uses_one_percent_block_per_image(win, tmp_path):
    folder = tmp_path / "mixed"
    folder.mkdir()
    assert _gradient_image(400).save(str(folder / "big.png"))
    assert _gradient_image(80).save(str(folder / "small.png"))
    win._detector = FakeDetector([_raw("penis", 0.9, (8, 8, 40, 40))])
    win.open_folder(str(folder))
    win.spin_intensity.setValue(60)  # 一括処理では使わない（画像ごとに長辺の1%）

    assert win.full_auto()
    out = folder / "mixed_mosaic"
    big = qimage_to_ndarray(QImage(str(out / "big.png")))
    small = qimage_to_ndarray(QImage(str(out / "small.png")))
    assert len(np.unique(big[8:12, 8:12].reshape(-1, 4), axis=0)) == 1  # 400px → 4px のブロック
    assert len(np.unique(big[8:16, 8:16].reshape(-1, 4), axis=0)) > 1
    assert len(np.unique(small[8:10, 8:10].reshape(-1, 4), axis=0)) == 1  # 80px → 2px のブロック
    assert not np.array_equal(small, qimage_to_ndarray(QImage(str(folder / "small.png"))))


def test_full_auto_folder_saves_gif_as_png_and_reports_it(win, tmp_path, dialog_calls):
    from PIL import Image  # GIF のテスト画像を作るために使用（Qt は GIF を書き出せない）

    folder = tmp_path / "gifs"
    folder.mkdir()
    Image.fromarray(qimage_to_ndarray(_gradient_image())[:, :, :3]).save(str(folder / "anim.gif"))
    win._detector = FakeDetector(HIT)
    win.open_folder(str(folder))

    assert win.full_auto()
    out = folder / "gifs_mosaic"
    assert (out / "anim.png").exists() and not (out / "anim.gif").exists()
    _title, text, _details = dialog_calls["report"][-1]
    assert "anim.gif → anim.png" in text and "失敗（保存していません）: 0 枚" in text


def test_full_auto_folder_leaves_current_image_alone_when_detector_unavailable(win, image_folder):
    win.open_folder(str(image_folder))
    shown = win.current_file_path
    win._detector = RaisingDetector(DetectorUnavailableError("モデルがありません"))
    assert not win.full_auto()
    assert win.current_file_path == shown and not win._busy
