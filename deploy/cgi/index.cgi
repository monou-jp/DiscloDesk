#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""CGI エントリポイント（Apache + CGI のレンタルサーバで「公開デモ」を動かす用）

使い方は docs/deploy.md の「レンタルサーバ（CGI）でデモを公開する」を参照。
このファイルと同じディレクトリの .htaccess を、アプリのルート（manage.py と同じ場所）に
コピーして使う。

注意：CGI はリクエストごとにプロセスが起動するため遅く、本番運用には向かない。
     本番は `python manage.py run` または WSGI サーバを使うこと。
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# アプリのルート：DD_APP_DIR > このファイルの場所 > リポジトリ内に置いたまま（deploy/cgi）の場合
for cand in (os.environ.get("DD_APP_DIR"), HERE, HERE.parent.parent):
    if cand and (Path(cand) / "disclodesk" / "__init__.py").exists():
        BASE_DIR = Path(cand).resolve()
        break
else:
    print("Status: 500 Internal Server Error\r\nContent-Type: text/plain\r\n\r\nDiscloDesk not found")
    sys.exit(0)

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# このエントリポイントは公開デモ専用。デモモードを有効にする
# （本番データを置くサーバでは使わないこと。デモモードは定期的に全データを消去する）
os.environ.setdefault("DD_DEMO", "1")

import bottle  # noqa: E402
from disclodesk.app import create_app  # noqa: E402

application = create_app(start_threads=False)

if __name__ == "__main__":
    bottle.run(app=application, server="cgi")
