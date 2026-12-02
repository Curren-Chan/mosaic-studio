#!python3.11
"""
エントリーポイントスクリプト (main.py)
アプリケーションの起動および初期設定を行います。
ダブルクリック起動や別バージョンのPythonからの実行でも自動で適切な環境を検出します。
"""

import json
import os
import subprocess
import sys
import tempfile
import traceback

# アプリケーションの基準ディレクトリと、カレントディレクトリ変更前の引数パスを確定
if getattr(sys, "frozen", False):
    SCRIPT_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
INITIAL_TARGET_PATH = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else None
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
os.chdir(SCRIPT_DIR)


def ensure_dependencies():
    """
    現在の Python 環境に必要なライブラリ (PySide6 / OpenCV / NumPy) がない場合、
    インストールされている他の Python (Python 3.11 等) を探索して自動再起動します。
    """
    try:
        import PySide6  # noqa: F401
        import cv2  # noqa: F401
        import numpy  # noqa: F401
        return
    except ImportError:
        pass

    # 必要なライブラリが見つからない場合、対応する Python を探索
    candidates = [
        ["py", "-3.11"],
        [os.path.expandvars(r"%LOCALAPPDATA%\Programs\Python\Python311\python.exe")],
        [os.path.expandvars(r"%LOCALAPPDATA%\Programs\Python\Python311\pythonw.exe")],
        ["python"],
    ]

    for candidate in candidates:
        exe = candidate[0]
        if exe.endswith(".exe") and not os.path.exists(exe):
            continue
        try:
            check = subprocess.run(
                candidate + ["-c", "import PySide6, cv2, numpy; print('OK')"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if check.returncode == 0 and "OK" in check.stdout:
                # 動作する Python で自身を起動し、完了を待機
                script_path = os.path.abspath(__file__)
                args = candidate + [script_path] + sys.argv[1:]
                res = subprocess.run(args)
                sys.exit(res.returncode)
        except Exception:
            continue

    # どこにも見つからない場合はエラーダイアログを表示
    msg = (
        "必要なライブラリ (PySide6 / OpenCV / NumPy) がインストールされている Python 環境が見つかりませんでした。\n\n"
        "コマンドプロンプトで以下のコマンドを実行してライブラリをインストールしてください:\n"
        "pip install -r requirements.txt"
    )
    show_critical_error(msg)
    sys.exit(1)


def show_critical_error(msg: str):
    """GUI起動前に致命的エラーが発生した場合、Windowsダイアログで表示"""
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, "起動エラー - Mosaic Studio", 0x10)
    except Exception:
        print(msg, file=sys.stderr)


# 依存関係チェックと自動切り替え（配布用 exe では不要）
if not getattr(sys, "frozen", False):
    ensure_dependencies()


def _run_smoke_test(report_path: str) -> int:
    """配布用 exe ビルド後に基本機能・画像I/O・両検出モデルの動作を検証して JSON に記録します"""
    import numpy as np
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtWidgets import QApplication
    from mosaic_editor import image_io
    from mosaic_editor.auto_detect import AnimeCensorDetector, NudeNetDetector, default_model_path
    from mosaic_editor.main_window import MainWindow

    report = {
        "ok": False,
        "frozen": bool(getattr(sys, "frozen", False)),
        "anime_model_path": str(default_model_path()),
        "formats": {},
        "anime_detect": False,
        "nudenet_detect": False,
        "error": None,
    }
    try:
        app = QApplication.instance() or QApplication(sys.argv)
        app.setStyle("Fusion")
        window = MainWindow()
        dummy_bgr = np.zeros((64, 64, 3), dtype=np.uint8)

        with tempfile.TemporaryDirectory() as tmpdir:
            sample = QImage(32, 32, QImage.Format.Format_RGBA8888)
            sample.fill(QColor(120, 180, 220, 255))
            for ext in ("png", "jpg", "webp"):
                out_path = os.path.join(tmpdir, f"smoke.{ext}")
                saved = image_io.save_image(sample, out_path)
                loaded = image_io.load_image(out_path) if saved else QImage()
                report["formats"][ext] = bool(saved and not loaded.isNull())
                if not report["formats"][ext]:
                    raise RuntimeError(f"画像保存/読込に失敗しました: .{ext}")

        anime = AnimeCensorDetector()
        anime(dummy_bgr)
        report["anime_detect"] = True

        nudenet = NudeNetDetector()
        nudenet(dummy_bgr)
        report["nudenet_detect"] = True

        window.close()
        report["ok"] = True
        return 0
    except Exception:
        report["error"] = traceback.format_exc()
        return 1
    finally:
        os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)


def main():
    """アプリケーションのエントリーポイント"""
    smoke_report = os.environ.get("MOSAIC_STUDIO_SMOKE_TEST")
    if smoke_report:
        return _run_smoke_test(smoke_report)

    from PySide6.QtWidgets import QApplication
    from mosaic_editor.main_window import MainWindow

    try:
        app = QApplication(sys.argv)
        app.setStyle("Fusion")

        # アプリケーション全体フォント設定（標準フォント）
        font = app.font()
        font.setPointSize(10)
        app.setFont(font)

        window = MainWindow()

        # コマンドライン引数に画像またはフォルダのパスが指定されていれば開く
        if INITIAL_TARGET_PATH and os.path.exists(INITIAL_TARGET_PATH):
            window.open_path(INITIAL_TARGET_PATH)

        window.show()
        return app.exec()
    except Exception:
        err = f"アプリケーション実行中にエラーが発生しました:\n{traceback.format_exc()}"
        show_critical_error(err)
        return 1


if __name__ == "__main__":
    sys.exit(main())
