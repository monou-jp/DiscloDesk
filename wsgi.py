# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""WSGI エントリポイント（Apache mod_wsgi / IIS + wfastcgi / gunicorn 等で使う場合）

  例) waitress-serve --listen=0.0.0.0:8080 wsgi:application
"""
from disclodesk.app import create_app

application = create_app()
