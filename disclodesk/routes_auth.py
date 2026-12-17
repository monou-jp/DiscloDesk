# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""ログイン・ログアウト・パスワード変更・初回セットアップ"""
import datetime as dt

from bottle import request, response, redirect

from . import config, settings, seed
from .models import User, Session, now
from .security import (hash_password, verify_password, password_problems, new_token, audit)
from .web import app, render, current_user, form, flash, client_ip, log, safe_next

# 存在しないログインIDでも同じ時間をかける（応答時間からの ID 推測対策）
_DUMMY_HASH = hash_password("dummy-password-for-timing")


def _purge_sessions():
    """期限切れセッションを掃除する（ログイン時にまとめて実行）"""
    limit = now() - dt.timedelta(minutes=settings.get_int("session_timeout_min", 30))
    Session.delete().where(Session.last_seen < limit).execute()


def _start_session(u):
    old = request.environ.get("dd.session")
    if old is not None:  # セッション固定化対策：ログイン前のセッションは破棄
        old.delete_instance()
    _purge_sessions()
    tok = new_token()
    Session.create(token=tok, user=u, csrf=new_token(24), ip=client_ip())
    response.set_cookie("dd_session", tok, path="/", httponly=True, samesite="Lax",
                        secure=config.COOKIE_SECURE)


@app.get("/login")
def login_form():
    if current_user():
        redirect("/")
    return render("login.html", next=safe_next(request.query.get("next", "/")), error="",
                  demo_users=seed.DEMO_USERS if config.DEMO_MODE else None,
                  demo_pw=seed.DEMO_PASSWORD)


@app.post("/login")
def login():
    lid = form("login_id")
    pw = request.forms.getunicode("password") or ""
    nxt = safe_next(form("next"))
    u = User.get_or_none(User.login_id == lid) if lid else None
    err = "ログインIDまたはパスワードが違います"
    if u and u.locked_until and u.locked_until > now():
        err = "ログイン失敗が続いたためロック中です。しばらくしてから再度お試しください"
        audit(u, "login_locked", "user", u.id, "", ip=client_ip())
    elif u and u.active and verify_password(pw, u.password_hash):
        u.failed_count = 0
        u.locked_until = None
        u.last_login = now()
        u.save()
        _start_session(u)
        audit(u, "login", "user", u.id, "", ip=client_ip())
        redirect(nxt)
    elif u:
        u.failed_count += 1
        if u.failed_count >= settings.get_int("login_lock_count", 5):
            u.locked_until = now() + dt.timedelta(minutes=settings.get_int("login_lock_min", 15))
            u.failed_count = 0
        u.save()
        audit(None, "login_failed", "user", u.id, lid, ip=client_ip())
    else:
        verify_password(pw, _DUMMY_HASH)
        audit(None, "login_failed", "user", "", lid[:100], ip=client_ip())
    return render("login.html", next=nxt, error=err,
                  demo_users=seed.DEMO_USERS if config.DEMO_MODE else None, demo_pw=seed.DEMO_PASSWORD)


@app.post("/logout")
def logout():
    s = request.environ.get("dd.session")
    if s:
        log("logout", "user", s.user.id)
        s.delete_instance()
    response.delete_cookie("dd_session", path="/")
    redirect("/login")


@app.route("/password", method=["GET", "POST"])
def password():
    u = current_user()
    errors = []
    if request.method == "POST":
        if config.DEMO_MODE:
            flash("デモモードではパスワードを変更できません", "warn")
            redirect("/")
        cur = request.forms.getunicode("current") or ""
        new = request.forms.getunicode("new") or ""
        new2 = request.forms.getunicode("new2") or ""
        if not verify_password(cur, u.password_hash):
            errors.append("現在のパスワードが違います")
        if new != new2:
            errors.append("新しいパスワード（確認）が一致しません")
        if new == cur:
            errors.append("現在と異なるパスワードにしてください")
        errors += password_problems(new, settings.get_int("pw_min_length", 10))
        if not errors:
            u.password_hash = hash_password(new)
            u.must_change_pw = False
            u.save()
            # 他の端末のセッションを無効化
            s = request.environ["dd.session"]
            Session.delete().where((Session.user == u) & (Session.token != s.token)).execute()
            log("password_change", "user", u.id)
            flash("パスワードを変更しました")
            redirect("/")
    return render("password.html", errors=errors)


@app.route("/setup", method=["GET", "POST"])
def setup():
    """ユーザーが1人もいないときだけ使える初回セットアップ"""
    if User.select().exists():
        redirect("/login")
    errors = []
    if request.method == "POST":
        lid = form("login_id")
        name = form("name")
        pw = request.forms.getunicode("password") or ""
        if not lid or not name:
            errors.append("ログインIDと氏名は必須です")
        if pw != (request.forms.getunicode("password2") or ""):
            errors.append("パスワード（確認）が一致しません")
        errors += password_problems(pw, settings.get_int("pw_min_length", 10))
        if not errors:
            for k in ("hospital_name", "hospital_address", "hospital_zip", "hospital_phone",
                      "hospital_director", "window_dept"):
                if form(k):
                    settings.set(k, form(k))
            seed.seed_masters()
            seed.seed_templates()
            u = User.create(login_id=lid, name=name, role="admin", password_hash=hash_password(pw),
                            dept=form("dept"), title=form("title"))
            audit(u, "setup", "system", "", "初回セットアップ", ip=client_ip())
            _start_session(u)
            settings.set("setup_done", "1")
            redirect("/admin/settings?welcome=1")
    return render("setup.html", errors=errors, s=settings.all_settings(), user=None, csrf="")
