# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""起動時設定（環境変数で上書き可能）。

病院ごとの運用差（病院名・期限・料金・様式など）は DB の設定/マスタで持つ。
ここには「サーバをどこに置くか」レベルの設定だけを置く。
"""
import os
from pathlib import Path


def _env_bool(name, default="0"):
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DD_DATA_DIR", BASE_DIR / "data")).resolve()
DB_PATH = Path(os.environ.get("DD_DB_PATH", DATA_DIR / "disclodesk.sqlite3"))
FILES_DIR = Path(os.environ.get("DD_FILES_DIR", DATA_DIR / "files"))
BACKUP_DIR = Path(os.environ.get("DD_BACKUP_DIR", DATA_DIR / "backups"))
# 電子カルテの開示用PDF出力ツールが書き出すフォルダ（画面の初期設定で上書き可）
IMPORT_DIR_DEFAULT = Path(os.environ.get("DD_IMPORT_DIR", DATA_DIR / "import_inbox"))

HOST = os.environ.get("DD_HOST", "127.0.0.1")
PORT = int(os.environ.get("DD_PORT", "8080"))

# デモモード：公開デモサイト用。ダミーデータの定期リセットを行う。
# 本番で有効にすると全データが消えるため、既定は必ず無効（0）にしておくこと。
DEMO_MODE = _env_bool("DD_DEMO", "0")
DEMO_RESET_HOURS = float(os.environ.get("DD_DEMO_RESET_HOURS", "6"))

# Cookie に Secure 属性を付ける（院内でも HTTPS 化している場合は 1 に）
COOKIE_SECURE = _env_bool("DD_COOKIE_SECURE", "0")

# リバースプロキシ配下で X-Forwarded-For を信頼するか。
# 直接公開している場合に 1 にすると、監査ログの IP を偽装できてしまう。
TRUST_PROXY = _env_bool("DD_TRUST_PROXY", "0")

# アップロード上限（MB）。デモモードでは既定を小さくする（公開デモの悪用防止）
MAX_UPLOAD_MB = int(os.environ.get("DD_MAX_UPLOAD_MB", "10" if DEMO_MODE else "200"))

ALLOWED_UPLOAD_EXT = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".gif",
                      ".docx", ".xlsx", ".csv", ".txt", ".zip", ".dcm"}

APP_NAME = "DiscloDesk"
APP_NAME_JA = "診療情報開示・外部照会 受付管理"
VERSION = "0.2.0"

# AGPL 第13条：ネットワーク経由の利用者に対応するソースコードの入手先を示す。
# 改変版を運用する場合は、改変後のソースコードの URL に変更すること。
SOURCE_URL = os.environ.get("DD_SOURCE_URL", "https://github.com/monou-jp/DiscloDesk")


def ensure_dirs():
    for d in (DATA_DIR, FILES_DIR, BACKUP_DIR, IMPORT_DIR_DEFAULT):
        d.mkdir(parents=True, exist_ok=True)
