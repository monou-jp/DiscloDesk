# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""アプリ組み立て・起動"""
import datetime as dt
import threading
import time

from . import config, models, settings, seed
from .web import app
from . import routes_auth, routes_cases, routes_files, routes_admin  # noqa: F401  ルート登録


def create_app(start_threads=True):
    models.init_db()
    if config.DEMO_MODE:
        if not models.User.select().exists():
            seed.demo_reset()
        else:
            _demo_reset_if_due()  # CGI のように毎回プロセスが起動する環境でも定期リセットされるように
        if start_threads:
            _start_demo_reset_thread()
    return app


def _demo_reset_if_due():
    interval = config.DEMO_RESET_HOURS * 3600
    if interval <= 0:
        return
    last = settings.get("demo_last_reset", "")
    try:
        last_dt = dt.datetime.fromisoformat(last) if last else dt.datetime.min
    except ValueError:
        last_dt = dt.datetime.min
    if (dt.datetime.now() - last_dt).total_seconds() >= interval:
        seed.demo_reset()


def _start_demo_reset_thread():
    if config.DEMO_RESET_HOURS <= 0:
        return

    def loop():
        while True:
            time.sleep(60)
            try:
                models.db.connect(reuse_if_open=True)
                _demo_reset_if_due()
                models.db.close()
            except Exception as e:  # デモのリセット失敗でサーバを落とさない
                print("demo reset failed:", e)

    threading.Thread(target=loop, daemon=True, name="demo-reset").start()


def serve(host=None, port=None):
    application = create_app()
    host = host or config.HOST
    port = port or config.PORT
    print(f"{config.APP_NAME} {config.VERSION} を起動します: http://{host}:{port}/"
          + ("（デモモード：データは定期的に全消去されます）" if config.DEMO_MODE else ""))
    try:
        from waitress import serve as wserve
        wserve(application, host=host, port=port, threads=8, max_request_body_size=config.MAX_UPLOAD_MB * 1024 * 1024)
    except ImportError:
        from wsgiref.simple_server import make_server, WSGIServer
        from socketserver import ThreadingMixIn

        class TServer(ThreadingMixIn, WSGIServer):
            daemon_threads = True
        print("waitress が無いため標準ライブラリのサーバで起動します（小規模利用向け）")
        make_server(host, port, application, server_class=TServer).serve_forever()
