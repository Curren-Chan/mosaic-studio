"""
ワーカーモジュール (Worker Module)
時間のかかる処理（検出など）を別スレッドで実行し、その間も画面の再描画を止めないための補助。
"""

import threading
from typing import Callable, TypeVar

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer

T = TypeVar("T")

_FAST_PATH_SECONDS = 0.02  # これ以内に終わる処理は、イベントループを回さずにそのまま返す
_POLL_INTERVAL_MS = 15


def run_in_thread(fn: Callable[[], T], block_input: bool = False) -> T:
    """
    fn を別スレッドで実行し、終わるまで待って結果を返します（例外は呼び出し元へそのまま送出）。

    待っている間は Qt のイベントループを回すので、ウィンドウは固まりません。
    block_input=True のときは、待っている間のマウス・キー入力を処理しません（処理中の二重操作を防ぐ。
    モーダルな進捗ダイアログを出しているときは False にして「中止」ボタンを効かせます）。

    fn の中では Qt のウィジェットに触れないでください。
    """
    outcome: dict = {}

    def target() -> None:
        try:
            outcome["value"] = fn()
        except BaseException as exc:  # 呼び出し元のスレッドで送出し直す
            outcome["error"] = exc

    thread = threading.Thread(target=target, name="mosaic-worker", daemon=True)
    thread.start()
    thread.join(_FAST_PATH_SECONDS)

    if thread.is_alive() and QCoreApplication.instance() is not None:
        loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(_POLL_INTERVAL_MS)
        timer.timeout.connect(lambda: None if thread.is_alive() else loop.quit())
        timer.start()
        flags = QEventLoop.ProcessEventsFlag.AllEvents
        if block_input:
            flags |= QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
        loop.exec(flags)
        timer.stop()
    thread.join()

    if "error" in outcome:
        raise outcome["error"]
    return outcome["value"]
