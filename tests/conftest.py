# SPDX-License-Identifier: AGPL-3.0-or-later
"""テスト共通：一時データディレクトリで DiscloDesk を起動し、WSGI を直接呼ぶ簡易クライアントを提供"""
import io
import os
import re
import shutil
import sys
import tempfile
import urllib.parse
from http.cookies import SimpleCookie
from pathlib import Path

import pytest

# disclodesk.config は import 時に環境変数を読むため、先に設定する
_TMP = Path(tempfile.mkdtemp(prefix="disclodesk-test-"))
os.environ["DD_DATA_DIR"] = str(_TMP)
os.environ["DD_DEMO"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from disclodesk import models  # noqa: E402
from disclodesk.app import create_app  # noqa: E402

ADMIN_PW = "Admin-Pass-123"


class Response:
    def __init__(self, status, headers, body):
        self.status = status
        self.status_code = int(status.split()[0])
        self.headers = dict(headers)
        self.header_list = headers
        self.body = body
        self.text = body.decode("utf-8", errors="replace")

    @property
    def location(self):
        loc = self.headers.get("Location", "")
        return urllib.parse.urlparse(loc).path + (("?" + urllib.parse.urlparse(loc).query)
                                                  if urllib.parse.urlparse(loc).query else "")


class Client:
    def __init__(self, app):
        self.app = app
        self.cookies = {}

    def request(self, method, path, data=None, files=None, headers=None):
        path, _, qs = path.partition("?")
        body = b""
        ctype = ""
        if files:
            boundary = "----ddtestboundary"
            parts = []
            for k, v in (data or {}).items():
                for item in (v if isinstance(v, list) else [v]):
                    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{item}\r\n'.encode())
            for k, (fname, content) in files.items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{fname}"\r\n'
                             f'Content-Type: application/octet-stream\r\n\r\n'.encode() + content + b"\r\n")
            parts.append(f"--{boundary}--\r\n".encode())
            body = b"".join(parts)
            ctype = f"multipart/form-data; boundary={boundary}"
        elif data is not None:
            pairs = []
            for k, v in data.items():
                for item in (v if isinstance(v, list) else [v]):
                    pairs.append((k, item))
            body = urllib.parse.urlencode(pairs).encode()
            ctype = "application/x-www-form-urlencoded"
        environ = {
            "REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": qs,
            "SERVER_NAME": "testserver", "SERVER_PORT": "80", "SERVER_PROTOCOL": "HTTP/1.1",
            "REMOTE_ADDR": "127.0.0.1", "wsgi.url_scheme": "http", "wsgi.input": io.BytesIO(body),
            "wsgi.errors": sys.stderr, "wsgi.version": (1, 0), "wsgi.multithread": False,
            "wsgi.multiprocess": False, "wsgi.run_once": False,
            "CONTENT_LENGTH": str(len(body)), "CONTENT_TYPE": ctype,
        }
        if self.cookies:
            environ["HTTP_COOKIE"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        for k, v in (headers or {}).items():
            environ["HTTP_" + k.upper().replace("-", "_")] = v
        captured = {}

        def start_response(status, hdrs, exc_info=None):
            captured["status"], captured["headers"] = status, hdrs

        chunks = self.app(environ, start_response)
        out = b"".join(chunks)
        if hasattr(chunks, "close"):
            chunks.close()
        for k, v in captured["headers"]:
            if k.lower() == "set-cookie":
                c = SimpleCookie()
                c.load(v)
                for name, morsel in c.items():
                    if morsel.value and morsel["expires"] != "Thu, 01 Jan 1970 00:00:00 GMT" and morsel["max-age"] != "0":
                        self.cookies[name] = morsel.value
                    else:
                        self.cookies.pop(name, None)
        return Response(captured["status"], captured["headers"], out)

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, data=None, **kw):
        return self.request("POST", path, data=data or {}, **kw)

    def csrf(self, path="/"):
        r = self.get(path)
        m = re.search(r'name="_csrf" value="([^"]+)"', r.text)
        assert m, f"CSRF token not found on {path}: {r.status}"
        return m.group(1)

    def login(self, login_id, pw):
        r = self.post("/login", {"login_id": login_id, "password": pw, "next": "/"})
        assert r.status_code in (302, 303), r.text[:500]
        return r


@pytest.fixture(scope="session")
def app():
    application = create_app(start_threads=False)
    yield application
    models.db.close()
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(scope="session")
def admin_client(app):
    c = Client(app)
    r = c.get("/")
    assert r.status_code in (302, 303) and r.location.startswith("/setup")
    r = c.post("/setup", {"login_id": "admin", "name": "管理 太郎", "password": ADMIN_PW,
                          "password2": ADMIN_PW, "hospital_name": "テスト病院"})
    assert r.status_code in (302, 303), r.text[:500]
    return c


@pytest.fixture()
def client(app):
    return Client(app)
