"""
テーマ管理モジュール (Theme Module)
ライトモードおよびダークモードのスタイルシート、配色、キャンバス背景色を定義・提供します。
"""

from typing import Tuple
from PySide6.QtGui import QColor


class ThemeMode:
    """利用可能なテーマモードの定数"""
    DARK = "dark"
    LIGHT = "light"


def get_canvas_bg_color(theme_mode: str) -> QColor:
    """キャンバスの背景色を取得"""
    if theme_mode == ThemeMode.LIGHT:
        return QColor(220, 224, 230)
    return QColor(40, 40, 40)


def get_selection_colors(theme_mode: str) -> Tuple[QColor, QColor]:
    """
    矩形選択やブラシストローク用のカラー（ペン色、塗りつぶし色）を取得
    Returns:
        (pen_color, brush_fill_color)
    """
    if theme_mode == ThemeMode.LIGHT:
        # 明るい背景で見やすい少し濃いめのブルー
        pen_color = QColor(9, 105, 218, 240)
        fill_color = QColor(9, 105, 218, 50)
    else:
        # 暗い背景で見やすい鮮やかなシアンブルー
        pen_color = QColor(56, 160, 255, 240)
        fill_color = QColor(56, 160, 255, 60)
    return pen_color, fill_color


def get_app_style_sheet(theme_mode: str) -> str:
    """
    メインウィンドウおよび全ウィジェットに適用する統合スタイルシート（QSS）を取得
    """
    if theme_mode == ThemeMode.LIGHT:
        return """
        /* ================= ライトモード ================= */
        QMainWindow, QWidget {
            background-color: #f6f8fa;
            color: #24292f;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Helvetica Neue", Meiryo, sans-serif;
        }

        /* メニューバー */
        QMenuBar {
            background-color: #ffffff;
            color: #24292f;
            border-bottom: 1px solid #d0d7de;
            padding: 2px 4px;
        }
        QMenuBar::item:selected {
            background-color: #eaeef2;
            border-radius: 4px;
        }
        QMenu {
            background-color: #ffffff;
            color: #24292f;
            border: 1px solid #d0d7de;
            padding: 4px;
        }
        QMenu::item:selected {
            background-color: #0969da;
            color: #ffffff;
            border-radius: 4px;
        }
        QMenu::separator {
            height: 1px;
            background-color: #d0d7de;
            margin: 4px 8px;
        }

        /* ツールバー */
        QToolBar {
            background-color: #ffffff;
            border-bottom: 1px solid #d0d7de;
            spacing: 6px;
            padding: 3px 8px;
        }
        QToolButton {
            background: transparent;
            color: #24292f;
            border: 1px solid transparent;
            border-radius: 4px;
            padding: 4px 8px;
            font-weight: 500;
        }
        QToolButton:hover {
            background-color: #eaeef2;
            border-color: #d0d7de;
        }
        QToolButton:pressed {
            background-color: #afb8c1;
        }
        QToolButton:disabled {
            color: #8c959f;
        }

        /* ステータスバー */
        QStatusBar {
            background-color: #ffffff;
            color: #57606a;
            border-top: 1px solid #d0d7de;
            font-size: 11px;
        }
        QStatusBar QLabel {
            color: #57606a;
            padding: 0 8px;
        }

        /* サイドパネル */
        #file_list_panel {
            background-color: #ffffff;
            color: #24292f;
            border-right: 1px solid #d0d7de;
        }
        #side_panel {
            background-color: #ffffff;
            color: #24292f;
            border-right: 1px solid #d0d7de;
        }

        /* グループボックス */
        QGroupBox {
            font-weight: bold;
            border: 1px solid #d0d7de;
            border-radius: 6px;
            margin-top: 12px;
            padding-top: 10px;
            background-color: #ffffff;
        }
        QGroupBox::title {
            subcontrol-origin: margin;
            subcontrol-position: top left;
            padding: 0 6px;
            color: #0969da;
        }

        /* ラベル & ラジオボタン */
        QLabel {
            color: #24292f;
        }
        QRadioButton {
            color: #24292f;
            padding: 3px;
        }
        QRadioButton::indicator {
            width: 14px;
            height: 14px;
        }

        /* スライダー */
        QSlider::groove:horizontal {
            height: 6px;
            background: #e1e4e8;
            border-radius: 3px;
        }
        QSlider::sub-page:horizontal {
            background: #0969da;
            border-radius: 3px;
        }
        QSlider::handle:horizontal {
            background: #ffffff;
            border: 2px solid #0969da;
            width: 14px;
            margin-top: -5px;
            margin-bottom: -5px;
            border-radius: 8px;
        }
        QSlider::handle:horizontal:hover {
            background: #0969da;
        }

        /* スピンボックス */
        QSpinBox {
            background: #ffffff;
            color: #24292f;
            border: 1px solid #d0d7de;
            border-radius: 4px;
            padding: 2px 4px;
        }
        QSpinBox:focus {
            border-color: #0969da;
        }

        /* ボタン */
        QPushButton {
            background-color: #f6f8fa;
            color: #24292f;
            border: 1px solid #d0d7de;
            border-radius: 4px;
            padding: 6px 12px;
            font-weight: bold;
        }
        QPushButton:hover {
            background-color: #f3f4f6;
            border-color: #0969da;
            color: #0969da;
        }
        QPushButton:pressed {
            background-color: #ebecf0;
        }
        QPushButton:disabled {
            background-color: #f6f8fa;
            color: #8c959f;
            border-color: #e1e4e8;
        }
        """

    # デフォルト：ダークモード
    return """
    /* ================= ダークモード ================= */
    QMainWindow, QWidget {
        background-color: #1e1e1e;
        color: #e0e0e0;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Helvetica Neue", Meiryo, sans-serif;
    }

    /* メニューバー */
    QMenuBar {
        background-color: #252525;
        color: #e0e0e0;
        border-bottom: 1px solid #383838;
        padding: 2px 4px;
    }
    QMenuBar::item:selected {
        background-color: #383838;
        border-radius: 4px;
    }
    QMenu {
        background-color: #252525;
        color: #e0e0e0;
        border: 1px solid #3f3f3f;
        padding: 4px;
    }
    QMenu::item:selected {
        background-color: #1f6feb;
        color: #ffffff;
        border-radius: 4px;
    }
    QMenu::separator {
        height: 1px;
        background-color: #383838;
        margin: 4px 8px;
    }

    /* ツールバー */
    QToolBar {
        background-color: #252525;
        border-bottom: 1px solid #383838;
        spacing: 6px;
        padding: 3px 8px;
    }
    QToolButton {
        background: transparent;
        color: #e0e0e0;
        border: 1px solid transparent;
        border-radius: 4px;
        padding: 4px 8px;
        font-weight: 500;
    }
    QToolButton:hover {
        background-color: #383838;
        border-color: #505050;
    }
    QToolButton:pressed {
        background-color: #1f6feb;
    }
    QToolButton:disabled {
        color: #6e7681;
    }

    /* ステータスバー */
    QStatusBar {
        background-color: #252525;
        color: #8b949e;
        border-top: 1px solid #383838;
        font-size: 11px;
    }
    QStatusBar QLabel {
        color: #8b949e;
        padding: 0 8px;
    }

    /* サイドパネル */
    #file_list_panel {
        background-color: #2b2b2b;
        color: #e0e0e0;
        border-right: 1px solid #3e3e3e;
    }
    #side_panel {
        background-color: #2b2b2b;
        color: #e0e0e0;
        border-right: 1px solid #3e3e3e;
    }

    /* グループボックス */
    QGroupBox {
        font-weight: bold;
        border: 1px solid #4a4a4a;
        border-radius: 6px;
        margin-top: 12px;
        padding-top: 10px;
        background-color: #2b2b2b;
    }
    QGroupBox::title {
        subcontrol-origin: margin;
        subcontrol-position: top left;
        padding: 0 6px;
        color: #58a6ff;
    }

    /* ラベル & ラジオボタン */
    QLabel {
        color: #cfcfcf;
    }
    QRadioButton {
        color: #e0e0e0;
        padding: 3px;
    }
    QRadioButton::indicator {
        width: 14px;
        height: 14px;
    }

    /* スライダー */
    QSlider::groove:horizontal {
        height: 6px;
        background: #3e3e3e;
        border-radius: 3px;
    }
    QSlider::sub-page:horizontal {
        background: #1f6feb;
        border-radius: 3px;
    }
    QSlider::handle:horizontal {
        background: #e0e0e0;
        width: 14px;
        margin-top: -4px;
        margin-bottom: -4px;
        border-radius: 7px;
    }
    QSlider::handle:horizontal:hover {
        background: #58a6ff;
    }

    /* スピンボックス */
    QSpinBox {
        background: #1e1e1e;
        color: #fff;
        border: 1px solid #4a4a4a;
        border-radius: 4px;
        padding: 2px 4px;
    }
    QSpinBox:focus {
        border-color: #58a6ff;
    }

    /* ボタン */
    QPushButton {
        background-color: #383838;
        color: #f0f0f0;
        border: 1px solid #505050;
        border-radius: 4px;
        padding: 6px 12px;
        font-weight: bold;
    }
    QPushButton:hover {
        background-color: #484848;
        border-color: #58a6ff;
        color: #58a6ff;
    }
    QPushButton:pressed {
        background-color: #1f6feb;
    }
    QPushButton:disabled {
        background-color: #252525;
        color: #777;
        border-color: #353535;
    }
    """
