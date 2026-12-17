# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""Web 基盤：Bottle アプリ、Jinja2、セッション、CSRF、権限、フラッシュメッセージ"""
import datetime as dt
import json
import secrets
import urllib.parse
from typing import Optional

import bottle
from bottle import request, response, redirect, abort, HTTPResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import config, settings
from .docs import wareki, jdate, yen
from .logic import due_state, category_label
from .models import db, Session, User, STATUS, ROLES, CATEGORY, now
from .security import audit

app = bottle.Bottle()
# MEMFILE_MAX は「メモリ上に保持する本文・フォーム値の上限」。これを超えるアップロードは
# 一時ファイルに逃がされる。アップロード全体の上限は _before() で Content-Length を見て判定する。
bottle.BaseRequest.MEMFILE_MAX = 2 * 1024 * 1024
MAX_BODY = config.MAX_UPLOAD_MB * 1024 * 1024

env = Environment(loader=FileSystemLoader(str(config.BASE_DIR / "templates")),
                  autoescape=select_autoescape(["html"]), trim_blocks=True, lstrip_blocks=True)
env.filters.update(wareki=wareki, jdate=jdate, yen=yen)


def _dtfmt(v, fmt="%Y-%m-%d %H:%M"):
    if not v:
        return ""
    if isinstance(v, str):
        return v
    return v.strftime(fmt)


def _mask(name):
    if not name or settings.get("mask_list_names") != "1":
        return name
    parts = name.split()
    return parts[0] + " ＊＊" if len(parts) > 1 else name[:1] + "＊＊"


def _filesize(n):
    n = n or 0
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


env.filters["dt"] = _dtfmt
env.filters["mask"] = _mask
env.filters["filesize"] = _filesize
env.globals.update(STATUS=STATUS, ROLES=ROLES, CATEGORY=CATEGORY, config=config,
                   due_state=due_state, category_label=category_label,
                   today=dt.date.today, setting=settings.get, now=now)

PUBLIC_PATHS = ("/login", "/static/", "/setup", "/health")


# ---------------------------------------------------------------- リクエスト前後
@app.hook("before_request")
def _before():
    try:
        clen = int(request.environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        clen = 0
    if clen > MAX_BODY:
        abort(413, f"送信サイズが上限（{config.MAX_UPLOAD_MB}MB）を超えています")
    db.connect(reuse_if_open=True)
    request.environ["dd.user"] = None
    request.environ["dd.session"] = None
    token = request.get_cookie("dd_session")
    if token:
        s = Session.get_or_none(Session.token == token)
        if s:
            timeout = settings.get_int("session_timeout_min", 30)
            if now() - s.last_seen > dt.timedelta(minutes=timeout):
                s.delete_instance()
            elif not s.user.active:
                s.delete_instance()
            else:
                if (now() - s.last_seen).total_seconds() > 30:
                    s.last_seen = now()
                    s.save()
                request.environ["dd.user"] = s.user
                request.environ["dd.session"] = s
    path = request.path
    if any(path.startswith(p) for p in PUBLIC_PATHS):
        return
    if not User.select().exists():
        redirect("/setup")
    if request.environ["dd.user"] is None:
        nxt = urllib.parse.quote(request.fullpath + (("?" + request.query_string) if request.query_string else ""))
        redirect(f"/login?next={nxt}")
    u = request.environ["dd.user"]
    if u.must_change_pw and path not in ("/password", "/logout"):
        redirect("/password")
    if request.method == "POST":
        sent = request.forms.get("_csrf") or request.headers.get("X-CSRF-Token")
        if not sent or not secrets.compare_digest(sent, request.environ["dd.session"].csrf):
            abort(403, "セッションの有効期限が切れたか、不正なリクエストです。画面を再読み込みしてください。")


@app.hook("after_request")
def _after():
    h = response.headers
    h["X-Frame-Options"] = "DENY"
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "no-referrer"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if config.COOKIE_SECURE:
        h["Strict-Transport-Security"] = "max-age=31536000"
    h["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data: blob:; "
                                    "style-src 'self' 'unsafe-inline'; script-src 'self'; "
                                    "frame-ancestors 'none'; form-action 'self'; object-src 'self'")
    if not request.path.startswith("/static/"):
        h["Cache-Control"] = "no-store"
    if not db.is_closed():
        db.close()


# ---------------------------------------------------------------- ヘルパー
def current_user() -> Optional[User]:
    return request.environ.get("dd.user")


def client_ip():
    if config.TRUST_PROXY:
        fwd = request.environ.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
        if fwd:
            return fwd
    return request.environ.get("REMOTE_ADDR", "") or ""


def safe_next(nxt, default="/"):
    """ログイン後の遷移先。自サイト内の相対パスだけを許可（オープンリダイレクト対策）"""
    if not nxt or not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt:
        return default
    if any(ord(ch) < 32 for ch in nxt):
        return default
    return nxt


def log(action, target="", target_id="", detail=""):
    audit(current_user(), action, target, target_id, detail, ip=client_ip())


def flash(msg, kind="ok"):
    s = request.environ.get("dd.session")
    if not s:
        return
    items = json.loads(s.flash or "[]")
    items.append([kind, msg])
    s.flash = json.dumps(items, ensure_ascii=False)
    s.save()


def pop_flash():
    s = request.environ.get("dd.session")
    if not s or not s.flash:
        return []
    items = json.loads(s.flash)
    s.flash = ""
    s.save()
    return items


def render(name, **ctx):
    u = current_user()
    s = request.environ.get("dd.session")
    ctx.setdefault("user", u)
    ctx.setdefault("csrf", s.csrf if s else "")
    ctx.setdefault("flashes", pop_flash() if s else [])
    ctx.setdefault("hospital_name", settings.get("hospital_name"))
    ctx.setdefault("demo", config.DEMO_MODE)
    ctx.setdefault("path", request.path)
    ctx.setdefault("query", request.query.decode())
    ctx.setdefault("qs_nopage", "".join(
        f"{urllib.parse.quote(k)}={urllib.parse.quote(v)}&" for k, v in request.query.decode().allitems()
        if k != "page" and v))
    return env.get_template(name).render(**ctx)


def require(perm):
    u = current_user()
    if not u or not u.can(perm):
        abort(403, "この操作を行う権限がありません")
    return u


def require_any(*perms):
    u = current_user()
    if not u or not any(u.can(p) for p in perms):
        abort(403, "この操作を行う権限がありません")
    return u


def form(name, default=""):
    v = request.forms.getunicode(name)
    return v.strip() if v is not None else default


def form_list(name):
    return [v for v in request.forms.getall(name) if v is not None]


def form_date(name):
    v = form(name)
    if not v:
        return None
    try:
        return dt.date.fromisoformat(v)
    except ValueError:
        return None


def form_int(name, default=0):
    try:
        return int(form(name) or default)
    except ValueError:
        return default


def back(default="/"):
    ref = request.headers.get("Referer", "")
    if ref:
        p = urllib.parse.urlparse(ref)
        if p.path.startswith("/"):
            return redirect(p.path + (("?" + p.query) if p.query else ""))
    return redirect(default)


def send_bytes(data: bytes, filename: str, mime="application/octet-stream", inline=False):
    disp = "inline" if inline else "attachment"
    quoted = urllib.parse.quote(filename)
    return HTTPResponse(body=data, status=200, headers={
        "Content-Type": mime,
        "Content-Disposition": f"{disp}; filename=\"download\"; filename*=UTF-8''{quoted}",
        "Cache-Control": "no-store",
    })


def send_file_stream(path, filename: str, mime="application/octet-stream", inline=False):
    """大きなファイルをメモリに読み込まずに返す"""
    disp = "inline" if inline else "attachment"
    quoted = urllib.parse.quote(filename)
    f = open(path, "rb")
    return HTTPResponse(body=f, status=200, headers={
        "Content-Type": mime,
        "Content-Length": str(path.stat().st_size),
        "Content-Disposition": f"{disp}; filename=\"download\"; filename*=UTF-8''{quoted}",
        "Cache-Control": "no-store",
    })


@app.error(400)
@app.error(403)
@app.error(404)
@app.error(410)
@app.error(413)
@app.error(500)
def _error(err):
    try:
        return render("error.html", err=err)
    except Exception:
        return f"<h1>{err.status}</h1><p>{err.body}</p>"


@app.route("/static/<path:path>")
def static(path):
    return bottle.static_file(path, root=str(config.BASE_DIR / "static"))


@app.route("/health")
def health():
    return {"status": "ok", "app": config.APP_NAME, "version": config.VERSION}
