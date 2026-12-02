# Mosaic Studioの開発と検証

変更対象に関係する節だけ読む。操作説明は [README](../README.md) を参照する。

## 構成

`mosaic_editor/` は、画面に依存しない処理と、画面（Qtウィジェット）に分かれている。

| 層 | モジュール | 役割 |
| :--- | :--- | :--- |
| 処理（Qtウィジェット非依存） | `geometry.py` | 検出矩形 `DetectionBox`（回転可）とマスク生成 |
| | `image_processor.py` | モザイク・ぼかし、QImage ⇔ ndarray 変換、メタデータの引き継ぎ |
| | `auto_detect.py` | 検出器（アニメ／NudeNet）、検出対象ラベル、検出結果の絞り込み |
| | `orient.py` / `box_edit.py` | 回転矩形の推定 / 枠の伸縮・回転の幾何計算 |
| | `pipeline.py` | 検出 → 回転推定 → 適用。モザイクの大きさの自動設定（長辺の1%・下限2px） |
| | `image_io.py` | 対応形式、フォルダの列挙、読み込み（EXIFの向き）、保存（品質） |
| | `batch.py` | フルオートの保存先、1ファイルの処理、結果の集計と報告文 |
| | `history.py` | Undo／Redo、保存状態、履歴のメモリ上限 |
| | `cli.py` | 画面なしの一括処理（`python -m mosaic_editor.cli`） |
| 画面 | `canvas.py` / `canvas_candidates.py` | 表示・ズーム・手動の矩形／ブラシ / 候補の枠の表示と直接操作 |
| | `main_window.py` | 状態（現在のファイル・履歴・設定）とファイル操作 |
| | `window_ui.py` | ウィジェット・アクション・メニュー・ツールバーの生成 |
| | `window_auto.py` | 自動検出とフルオートの画面側（進捗・確認ダイアログ） |
| | `window_folder.py` | フォルダ読込と画像一覧 |
| | `worker.py` | 重い処理を別スレッドで実行しつつ画面を止めない補助 |

`window_*.py` と `canvas_candidates.py` は Mixin で、`MainWindow` / `EditorCanvas` に合成される（属性名はテストからも参照される）。

守ること:

- 検出・加工の処理は `pipeline.py` / `batch.py` に置く。画面・一括処理・CLIの3か所が同じ関数を使う。
- 別スレッドで動かす関数（`run_in_thread` に渡すもの）の中でウィジェットに触れない。
- 画像の読み書きは `image_io.load_image` / `save_image` を使う。
- 編集結果を表示へ反映するときは `EditorCanvas._commit_edit` を通す（メタデータの引き継ぎと変更通知をまとめている）。

## 自動テスト

プロジェクト直下で実行する。特定テストだけの実行にも対応する。

```powershell
.\scripts\verify.ps1
.\scripts\verify.ps1 -TestPath tests/test_history.py
.\scripts\verify.ps1 -Python 'C:\path\to\python.exe'
```

既存の仮想環境、Python 3.11、PATHのPythonから必要な依存関係を持つ実行環境を選ぶ。`-Python` 指定時は指定した環境だけを使う。自動インストールはしない。

スクリプトはプロジェクト直下でpytestを実行し、`QT_QPA_PLATFORM=offscreen` をプロセス内で設定する。作業ディレクトリと変更した環境変数は終了時に戻し、pytestキャッシュ・pycの新規作成を抑える。

`tests/conftest.py` の共通fixture（自動適用）が、QSettingsを一時INIへ隔離し、モーダルダイアログを記録用のモックに差し替える。実画像と通常ユーザー設定を保護したテストを維持する。新しいモーダルダイアログ（`QMessageBox.exec`、`QInputDialog` など）を足したら、テストが止まらないようモックも足す。オフスクリーンの結果は、実画面の見た目やOSのダイアログ操作まで証明するものではない。

Pillow はアプリ本体では使わず、テスト用の画像（EXIF付きJPEG、GIF）を作るためだけに使う。

## 保存・履歴を変更するとき

保存位置と現在位置の単純な比較だけでは、Undo後の分岐や履歴上限到達で変更有無を誤判定しうる。保存後の分岐、履歴切り詰め（件数・メモリ上限）、連続保存を関連テストで確認する。

保存は形式で挙動が変わる。GIFは書き出せず（PNGへ誘導）、JPEG／WebPは品質設定を使う。

## UIを変更するとき

変更したマウス・キーボード操作と保存への影響を確認する。外観が依頼範囲なら実画面で確認し、オフスクリーンテストと区別する。

設定（検出モデル・枠の形・信頼度・余白・検出対象・効果・保存品質・テーマ）はQSettingsへ保存している。項目を足すときは `MainWindow._restore_settings` / `_save_settings` の両方へ足す。

## 変更の取り消し

このフォルダはGit管理下にある。作業前に `git status` で未コミットの変更を確認し、取り消すときは今回の変更だけを戻す。機能に伴うUI・資料・テストの残存を確認し、関連テストを実行する。
