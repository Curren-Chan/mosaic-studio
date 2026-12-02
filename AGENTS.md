# Mosaic Studio

- PySide6の画像編集アプリ。既存画像と保存操作、Undo／Redoの整合を維持する。
- モジュールの役割分担は [docs/development.md](docs/development.md) の「構成」を先に読む。検出・加工の処理は画面に依存しない `pipeline.py` / `batch.py` に置き、画面側（`window_*.py`）へ書き戻さない。
- 履歴変更では `mosaic_editor/history.py`、矩形・ブラシ操作では `canvas.py`、候補の枠では `canvas_candidates.py` と対応テストを確認する。
- 画像の読み書きは `image_io.py` を通す（`QImage(path)` の直接読み込みはEXIFの向きを無視する）。
- GUIテストのQSettings隔離とダイアログのモックは `tests/conftest.py` の共通fixtureを維持する。
- 検証入口は `scripts/verify.ps1`。依存関係の追加や本番設定の変更は行わない。
- 操作方法は [README.md](README.md) を参照する。
