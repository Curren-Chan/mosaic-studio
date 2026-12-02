"""
GUIテスト共通の fixture (conftest.py)
本番の設定（QSettings）を一時INIへ隔離し、モーダルダイアログで自動テストが止まらないようモックします。
"""

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox

from mosaic_editor.main_window import MainWindow
from tests.gui_helpers import _gradient_image


@pytest.fixture(autouse=True)
def dialog_calls(monkeypatch, tmp_path):
    """
    設定を一時INIへ隔離し、ダイアログ呼び出しを記録するモックに差し替えます。

    既定の応答: 未保存確認 = 破棄 / 上書き確認（warning）= はい / その他 = OK
    Returns:
        dict: ダイアログの種類ごとの呼び出し引数のリスト
    """
    test_ini = str(tmp_path / "test_settings.ini")
    monkeypatch.setattr(
        MainWindow,
        "_get_settings",
        lambda self: QSettings(test_ini, QSettings.Format.IniFormat),
    )
    calls = {"question": [], "information": [], "critical": [], "warning": [], "about": [], "report": []}
    # 一括フルオートの終了報告（QMessageBox を exec する）も記録だけにする: (タイトル, 本文, 詳細)
    monkeypatch.setattr(MainWindow, "_show_full_auto_report", lambda self, *a: calls["report"].append(a))

    def recorder(kind, reply):
        return lambda *args, **kwargs: calls[kind].append(args) or reply

    monkeypatch.setattr(QMessageBox, "question", recorder("question", QMessageBox.StandardButton.Discard))
    monkeypatch.setattr(QMessageBox, "information", recorder("information", QMessageBox.StandardButton.Ok))
    monkeypatch.setattr(QMessageBox, "critical", recorder("critical", QMessageBox.StandardButton.Ok))
    monkeypatch.setattr(QMessageBox, "warning", recorder("warning", QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(QMessageBox, "about", recorder("about", None))
    return calls


@pytest.fixture
def win(qtbot):
    """検出テスト用のウィンドウ（200x200 のグラデーション画像を読み込み、検出矩形をそのまま確認できる設定）"""
    window = MainWindow()
    qtbot.addWidget(window)
    window._load_qimage(_gradient_image())
    window.spin_detect_margin.setValue(0)  # 余白なし
    window.combo_orient.setCurrentIndex(window.combo_orient.findData("none"))  # 既定は輪郭抽出。四角にする
    return window
