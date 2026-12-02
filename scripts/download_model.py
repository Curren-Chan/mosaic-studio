"""
アニメ・イラスト用の検出モデルを取得するスクリプト（1回だけ実行）

使い方（プロジェクト直下で）:
    python scripts\\download_model.py

取得するもの:
    deepghs/anime_censor_detection の censor_detect_v1.0_s（MIT ライセンス, 約45MB）
    https://huggingface.co/deepghs/anime_censor_detection
保存先:
    models\\censor_detect_v1.0_s.onnx
ネットワークに接続するのはこのスクリプトを実行したときだけです（アプリ本体は自動でダウンロードしません）。
ダウンロード後に、サイズと SHA-256 を検証します。
"""

import hashlib
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mosaic_editor.auto_detect import (  # noqa: E402
    ANIME_MODEL_SHA256,
    ANIME_MODEL_SIZE,
    ANIME_MODEL_URL,
    default_model_path,
)

CHUNK = 1024 * 256


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def main(argv) -> int:
    verify = "--no-verify" not in argv
    dest = default_model_path()

    if dest.is_file() and verify:
        if dest.stat().st_size == ANIME_MODEL_SIZE and sha256_of(dest) == ANIME_MODEL_SHA256:
            print(f"取得済みです（検証OK）: {dest}")
            return 0
        print(f"既存のファイルが期待と一致しないため、取得し直します: {dest}")

    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")

    print(f"ダウンロード元: {ANIME_MODEL_URL}")
    print(f"保存先        : {dest}")

    digest = hashlib.sha256()
    received = 0
    request = urllib.request.Request(ANIME_MODEL_URL, headers={"User-Agent": "mosaic-studio-model-downloader"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, open(part, "wb") as out:
            total = int(response.headers.get("Content-Length") or ANIME_MODEL_SIZE)
            while True:
                block = response.read(CHUNK)
                if not block:
                    break
                out.write(block)
                digest.update(block)
                received += len(block)
                print(f"\r  {received / 1_000_000:6.1f} / {total / 1_000_000:.1f} MB", end="", flush=True)
        print()
    except Exception as exc:
        print(f"\nダウンロードに失敗しました: {type(exc).__name__}: {exc}")
        print("ネットワーク接続を確認して、もう一度実行してください。")
        return 1

    if verify:
        actual = digest.hexdigest()
        if received != ANIME_MODEL_SIZE or actual != ANIME_MODEL_SHA256:
            print("検証に失敗しました（ダウンロードの破損、またはモデルが更新された可能性があります）。")
            print(f"  サイズ  : {received} (期待 {ANIME_MODEL_SIZE})")
            print(f"  SHA-256 : {actual}")
            print(f"          期待 {ANIME_MODEL_SHA256}")
            print(f"取得したファイルは {part} に残しています。内容を確認のうえ、")
            print("問題なければ --no-verify を付けて実行すると、検証なしで配置できます。")
            return 2

    os.replace(part, dest)
    print(f"完了しました: {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
