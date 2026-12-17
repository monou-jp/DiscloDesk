# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""添付・開示資料（アップロード／ダウンロード／ハッシュ検証／パスワードPDF／廃棄）と取込フォルダ"""
import datetime as dt
import hashlib
from pathlib import Path

from bottle import request, redirect, abort

from . import files, settings, config
from .models import Attachment, Case, DeliveryItem, DisposalLog, FILE_KIND
from .routes_cases import get_case, can_view_case
from .security import random_password
from .web import (app, render, current_user, require, require_any, form, form_int, form_date,
                  flash, log, send_file_stream)


def get_att(aid):
    a = Attachment.get_or_none(Attachment.id == aid)
    if not a:
        abort(404)
    u = current_user()
    if a.case and not can_view_case(u, a.case):
        abort(403)
    if not a.case and not u.can("*"):
        abort(403)
    return a


@app.post("/cases/<cid:int>/files")
def upload(cid):
    u = require("file.upload")
    c = get_case(cid)
    kind = form("kind") or "internal"
    if kind not in FILE_KIND:
        abort(400)
    ups = request.files.getall("file")
    n = 0
    for up in ups:
        if not up or not up.raw_filename:
            continue
        name = up.raw_filename.replace("\\", "/").split("/")[-1]
        ext = Path(name).suffix.lower()
        if ext not in config.ALLOWED_UPLOAD_EXT:
            flash(f"{name}：この形式のファイルは登録できません", "error")
            continue
        files.store_file(up.file, name, c, kind, u, description=form("description"))
        n += 1
    if n:
        flash(f"{n}件のファイルを登録しました（SHA-256 を記録）")
    redirect(f"/cases/{c.id}#files")


@app.get("/files/<aid:int>")
def download(aid):
    u = require_any("file.download", "case.view_own")
    a = get_att(aid)
    if a.disposed_at:
        abort(410, "このファイルは廃棄済みです")
    p = files.storage_path(a.stored_name)
    if not p.exists():
        abort(404, "ファイル実体がありません")
    inline = request.query.get("inline") == "1" and a.mime in ("application/pdf", "image/png", "image/jpeg", "image/gif")
    log("download", "attachment", a.id, f"{a.case.receipt_no if a.case else ''} {a.original_name}")
    return send_file_stream(p, a.original_name, a.mime, inline=inline)


@app.post("/files/<aid:int>/verify")
def verify(aid):
    u = require_any("file.download", "case.edit")
    a = get_att(aid)
    ok, cur = files.verify(a, u)
    if ok:
        flash(f"{a.original_name}：登録時のハッシュ値と一致しました（改ざんなし）")
    elif ok is None:
        flash(f"{a.original_name}：{cur}", "warn")
    else:
        flash(f"{a.original_name}：ハッシュ値が一致しません！ 登録時 {a.sha256[:16]}… / 現在 {str(cur)[:16]}…", "error")
    if a.case:
        from .logic import log_event
        log_event(a.case, u, "ハッシュ検証", f"{a.original_name}：{'一致' if ok else '不一致・異常'}")
    redirect(f"/cases/{a.case_id}#files" if a.case else "/")


@app.post("/cases/<cid:int>/verify-all")
def verify_all(cid):
    u = require_any("file.download", "case.edit")
    c = get_case(cid)
    bad = []
    n = 0
    for a in c.attachments:
        if a.disposed_at:
            continue
        ok, _ = files.verify(a, u)
        n += 1
        if not ok:
            bad.append(a.original_name)
    from .logic import log_event
    log_event(c, u, "ハッシュ一括検証", f"{n}件中 異常 {len(bad)}件")
    if bad:
        flash("ハッシュ値が一致しないファイルがあります：" + "、".join(bad), "error")
    else:
        flash(f"{n}件すべて登録時のハッシュ値と一致しました")
    redirect(f"/cases/{c.id}#files")


@app.post("/files/<aid:int>/encrypt")
def encrypt(aid):
    u = require("file.upload")
    a = get_att(aid)
    if not a.original_name.lower().endswith(".pdf"):
        abort(400, "PDF のみ対応しています")
    pw = form("password") or random_password(settings.get_int("pdf_password_length", 12))
    if len(pw) < 8:
        flash("パスワードは8文字以上にしてください", "error")
        redirect(f"/cases/{a.case_id}#files")
    try:
        new = files.encrypt_pdf(a, u, pw)
    except Exception as e:
        flash(f"パスワード付PDFを作成できませんでした：{e}", "error")
        redirect(f"/cases/{a.case_id}#files")
    log("create", "encrypted_pdf", new.id, f"from {a.id}")
    # パスワードは DB に保存しない。この画面で一度だけ表示する
    return render("encrypted.html", a=a, new=new, password=pw, c=a.case)


@app.post("/files/<aid:int>/dispose")
def dispose_one(aid):
    u = require("retention.dispose")
    a = get_att(aid)
    reason = form("reason")
    today = dt.date.today()
    if not reason:
        flash("廃棄理由を入力してください", "error")
        return redirect(f"/cases/{a.case_id}#files")
    if a.retention_until and a.retention_until >= today and not u.can("*"):
        flash("保管期限内のファイルは管理者のみ廃棄できます", "error")
        return redirect(f"/cases/{a.case_id}#files")
    files.dispose(a, u, reason=reason)
    flash(f"{a.original_name} を廃棄し、記録を残しました")
    redirect(f"/cases/{a.case_id}#files")


@app.post("/files/<aid:int>/retention")
def change_retention(aid):
    u = require("retention.dispose")
    a = get_att(aid)
    v = form("retention_until")
    old = a.retention_until
    if v and not form_date("retention_until"):
        flash("日付の形式が不正です", "error")
        redirect(f"/cases/{a.case_id}#files")
    a.retention_until = form_date("retention_until")
    a.save()
    from .logic import log_event
    if a.case:
        log_event(a.case, u, "保管期限変更", f"{a.original_name}：{old} → {a.retention_until}（{form('reason')}）")
    log("update", "attachment_retention", a.id, f"{old}->{a.retention_until}")
    flash("保管期限を変更しました")
    redirect(f"/cases/{a.case_id}#files")


# ---------------------------------------------------------------- 保管期限管理
@app.route("/retention", method=["GET", "POST"])
def retention():
    u = require("retention.dispose")
    if request.method == "POST":
        ids = {int(x) for x in request.forms.getall("aid") if str(x).isdigit()}
        reason = form("reason") or "保管期限満了"
        n = 0
        for a in files.expired_attachments():
            if a.id in ids:
                files.dispose(a, u, reason=reason)
                n += 1
        flash(f"{n}件を廃棄し、廃棄記録を残しました")
        redirect("/retention")
    rows = list(files.expired_attachments())
    upcoming = list(Attachment.select().where(
        Attachment.disposed_at.is_null() & Attachment.retention_until.between(
            dt.date.today(), dt.date.today() + dt.timedelta(days=90))).order_by(Attachment.retention_until))
    logs = list(DisposalLog.select().order_by(DisposalLog.id.desc()).limit(100))
    log("view", "retention", "", "")
    return render("retention.html", rows=rows, upcoming=upcoming, logs=logs)


# ---------------------------------------------------------------- 受領者側ファイルの照合
@app.route("/verify-tool", method=["GET", "POST"])
def verify_tool():
    u = require_any("file.download", "case.edit")
    result = None
    if request.method == "POST":
        up = request.files.get("file")
        digest = form("sha256").lower()
        if digest and (len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest)):
            flash("SHA-256 は16進数64文字で入力してください", "error")
            digest = ""
        name = ""
        if up and up.raw_filename:
            h = hashlib.sha256()
            for chunk in iter(lambda: up.file.read(1 << 20), b""):
                h.update(chunk)
            digest = h.hexdigest()
            name = up.raw_filename
        if digest:
            items = list(DeliveryItem.select().where(DeliveryItem.sha256 == digest))
            atts = list(Attachment.select().where(Attachment.sha256 == digest))
            result = {"digest": digest, "name": name, "deliveries": items, "atts": atts}
            log("verify", "external_file", "", f"{name} {digest} match={len(items) + len(atts)}")
    return render("verify_tool.html", result=result)


# ---------------------------------------------------------------- 取込フォルダ
@app.route("/import", method=["GET", "POST"])
def import_inbox():
    u = require("import.scan")
    if request.method == "POST":
        act = form("action")
        if act == "scan":
            imported, unassigned = files.scan_inbox(u)
            log("import", "inbox", "", f"取込 {len(imported)} 未割当 {len(unassigned)}")
            flash(f"{len(imported)}件を受付番号にひもづけて取り込みました。未割当 {len(unassigned)}件")
        elif act == "assign":
            name = form("name")
            p = files.import_dir() / name
            if (not name or "/" in name or "\\" in name or name.startswith(".") or not p.is_file()
                    or p.suffix.lower() not in config.ALLOWED_UPLOAD_EXT):
                abort(400)
            c = Case.get_or_none(Case.receipt_no == form("receipt_no"))
            if not c:
                flash(f"受付番号 {form('receipt_no')} が見つかりません", "error")
            else:
                files.import_file(p, c, u, kind=form("kind") or "source")
                log("import", "inbox", c.id, name)
                flash(f"{name} を {c.receipt_no} に取り込みました")
        redirect("/import")
    items = []
    for p in files.inbox_files():
        c = files.guess_case_for(p.name)
        items.append({"name": p.name, "size": p.stat().st_size,
                      "mtime": dt.datetime.fromtimestamp(p.stat().st_mtime), "case": c})
    recent = list(Attachment.select().where(Attachment.source == "import")
                  .order_by(Attachment.id.desc()).limit(20))
    return render("import.html", items=items, dir=files.import_dir(), recent=recent,
                  dir_exists=files.import_dir().exists())
