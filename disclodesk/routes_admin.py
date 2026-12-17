# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""管理：ユーザー、設定、マスタ、期限ルール、料金表、承認フロー、帳票様式、監査ログ、
バックアップ、CSV取込、デモ、統計"""
import datetime as dt
import json

from bottle import request, redirect, abort

from . import config, settings, csvio, backup, seed, logic, stats as stats_mod
from .docs import DOC_KINDS, VARIABLES_HELP, render_preview, active_template
from .models import (db, User, Session, ROLES, PERMS, DeadlineRule, RequestType, FeeSchedule,
                     FeeItem, ApprovalStep, DocTemplate, AuditLog, Holiday, Case, CATEGORY,
                     DECISION_KIND, now)
from .security import hash_password, random_password, verify_audit_chain
from .web import (app, render, current_user, require, form, form_int, form_date, flash, log,
                  send_bytes, send_file_stream)


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _date(v):
    try:
        return dt.date.fromisoformat(v) if v else None
    except ValueError:
        return None


def _csv_text(up):
    """アップロードされた CSV を文字列に。ファイル無し・文字コード不明は元の画面へ戻す"""
    if not up or not getattr(up, "file", None):
        flash("CSVファイルを選択してください", "error")
        back_to = request.path.replace("/csv", "")
        redirect(back_to)
    try:
        return csvio.decode_upload(up.file.read())
    except ValueError as e:
        flash(str(e), "error")
        redirect(request.path.replace("/csv", ""))


# デモモードで変更させない設定（公開デモでサーバ上の任意フォルダを読ませないため）
DEMO_LOCKED_SETTINGS = {"import_dir", "import_after"}


def admin():
    return require("*")


# ---------------------------------------------------------------- ユーザー
@app.get("/admin/users")
def users():
    admin()
    return render("admin/users.html", rows=list(User.select().order_by(User.active.desc(), User.id)),
                  PERMS=PERMS)


@app.route("/admin/users/<uid>", method=["GET", "POST"])
def user_edit(uid):
    a = admin()
    u = User() if uid == "new" else User.get_or_none(User.id == _int(uid))
    if u is None:
        abort(404)
    issued = None
    if request.method == "POST":
        act = form("action")
        if act == "reset_pw":
            if config.DEMO_MODE:
                flash("デモモードでは変更できません", "warn")
                redirect(f"/admin/users/{u.id}")
            pw = random_password(12)
            u.password_hash = hash_password(pw)
            u.must_change_pw = True
            u.failed_count = 0
            u.locked_until = None
            u.save()
            Session.delete().where(Session.user == u).execute()
            log("update", "user_reset_pw", u.id, u.login_id)
            issued = pw
        elif act == "unlock":
            u.failed_count = 0
            u.locked_until = None
            u.save()
            log("update", "user_unlock", u.id, u.login_id)
            flash("ロックを解除しました")
            redirect("/admin/users")
        else:
            lid = form("login_id")
            if not lid or not form("name"):
                flash("ログインIDと氏名は必須です", "error")
                redirect(f"/admin/users/{uid}")
            dup = User.get_or_none(User.login_id == lid)
            if dup and dup.id != u.id:
                flash("そのログインIDは使われています", "error")
                redirect(f"/admin/users/{uid}")
            if u.id == a.id and form("role") != "admin":
                flash("自分自身の管理者権限は外せません", "error")
                redirect(f"/admin/users/{uid}")
            is_new = u.id is None
            u.login_id = lid
            u.name = form("name")
            u.kana = form("kana")
            u.dept = form("dept")
            u.title = form("title")
            u.role = form("role") if form("role") in ROLES else "viewer"
            u.active = bool(form("active")) or u.id == a.id
            if is_new:
                issued = random_password(12)
                u.password_hash = hash_password(issued)
                u.must_change_pw = True
            u.save()
            if not u.active:
                Session.delete().where(Session.user == u).execute()
            log("create" if is_new else "update", "user", u.id,
                {"login_id": u.login_id, "role": u.role, "active": u.active})
            if not issued:
                flash("保存しました")
                redirect("/admin/users")
    return render("admin/user_form.html", u=u, issued=issued)


@app.route("/admin/users/csv", method=["GET", "POST"])
def users_csv():
    admin()
    if request.method == "GET":
        h, rows = csvio.export_users()
        log("export", "user", "", f"{len(rows)}件")
        return send_bytes(csvio.to_bytes(rows, h), "users.csv", "text/csv")
    up = request.files.get("file")
    if not up:
        redirect("/admin/users")
    text = _csv_text(up)
    dry = form("dry_run") == "1"
    ok, errors, issued = csvio.import_users(text, dry_run=dry)
    log("import", "user", "", f"ok={ok} err={len(errors)} dry={dry}")
    return render("admin/import_result.html", title="ユーザーCSV取込", ok=ok, errors=errors,
                  dry=dry, issued=issued, back="/admin/users")


# ---------------------------------------------------------------- 設定
@app.route("/admin/settings", method=["GET", "POST"])
def settings_page():
    admin()
    if request.method == "POST":
        changed = []
        for k, meta in settings.all_settings().items():
            if meta["kind"] == "hidden":
                continue
            if config.DEMO_MODE and k in DEMO_LOCKED_SETTINGS:
                continue
            v = form(k, None)
            if v is None:
                continue
            if meta["kind"] == "int":
                try:
                    int(v)
                except ValueError:
                    flash(f"{meta['label']} は数値で入力してください", "error")
                    continue
            if k == "receipt_format":
                try:
                    v.format(fy=2026, year=2026, month=4, prefix="K", seq=1)
                except (KeyError, ValueError, IndexError) as e:
                    flash(f"受付番号の形式が不正です：{e}", "error")
                    continue
            if meta["kind"].startswith("select:") and v not in meta["kind"][7:].split(","):
                flash(f"{meta['label']} の値が不正です", "error")
                continue
            if v != meta["value"]:
                settings.set(k, v)
                changed.append(k)
        if changed:
            log("update", "settings", "", changed)
            flash("設定を保存しました")
        redirect("/admin/settings")
    sample_no = settings.get("receipt_format")
    try:
        sample_no = sample_no.format(fy=logic.fiscal_year(dt.date.today()), year=dt.date.today().year,
                                     month=dt.date.today().month, prefix="K", seq=1)
    except Exception:
        pass
    return render("admin/settings.html", s=settings.all_settings(), sample_no=sample_no,
                  welcome=request.query.get("welcome"))


# ---------------------------------------------------------------- 汎用マスタ
@app.route("/admin/masters/<key>", method=["GET", "POST"])
def master(key):
    admin()
    if key not in csvio.MASTER_SPECS:
        abort(404)
    model, title, spec = csvio.MASTER_SPECS[key]
    if request.method == "POST":
        rid = form_int("id")
        obj = model.get_or_none(model.id == rid) if rid else model()
        if obj is None:
            abort(404)
        before = dict(obj.__data__) if rid else {}
        for f, h, t in spec:
            if t == "bool":
                setattr(obj, f, bool(form(f)))
            elif t == "int":
                setattr(obj, f, form_int(f, 100))
            else:
                setattr(obj, f, form(f))
        if not obj.code or not obj.name:
            flash("コードと名称は必須です", "error")
            redirect(f"/admin/masters/{key}")
        dup = model.get_or_none(model.code == obj.code)
        if dup and dup.id != obj.id:
            flash("同じコードが既にあります", "error")
            redirect(f"/admin/masters/{key}")
        obj.save()
        log("update" if rid else "create", f"master:{key}", obj.id, {"before": before, "after": obj.__data__})
        flash("保存しました")
        redirect(f"/admin/masters/{key}")
    rows = list(model.select().order_by(model.sort, model.id))
    edit = model.get_or_none(model.id == _int(request.query.get("edit"))) if request.query.get("edit") else None
    return render("admin/master.html", key=key, title=title, spec=spec, rows=rows, edit=edit,
                  specs=csvio.MASTER_SPECS, CATEGORY=CATEGORY, DECISION_KIND=DECISION_KIND,
                  DOC_KINDS=DOC_KINDS, routes=logic.all_routes())


@app.route("/admin/masters/<key>/csv", method=["GET", "POST"])
def master_csv(key):
    admin()
    if key not in csvio.MASTER_SPECS:
        abort(404)
    if request.method == "GET":
        h, rows = csvio.export_master(key)
        log("export", f"master:{key}", "", "")
        return send_bytes(csvio.to_bytes(rows, h), f"{key}.csv", "text/csv")
    up = request.files.get("file")
    if not up:
        flash("CSVファイルを選択してください", "error")
        redirect(f"/admin/masters/{key}")
    text = _csv_text(up)
    dry = form("dry_run") == "1"
    ok, errors = csvio.import_master(key, text, dry_run=dry)
    log("import", f"master:{key}", "", f"ok={ok} err={len(errors)} dry={dry}")
    return render("admin/import_result.html", title=f"{csvio.MASTER_SPECS[key][1]} CSV取込", ok=ok,
                  errors=errors, dry=dry, back=f"/admin/masters/{key}")


# ---------------------------------------------------------------- 休診日
@app.route("/admin/holidays", method=["GET", "POST"])
def holidays():
    admin()
    if request.method == "POST":
        act = form("action")
        if act == "add":
            d = form_date("day")
            if d:
                Holiday.insert(day=d, name=form("name")).on_conflict_replace().execute()
                log("create", "holiday", str(d), form("name"))
        elif act == "delete":
            d = form_date("day")
            Holiday.delete().where(Holiday.day == d).execute()
            log("delete", "holiday", str(d), "")
        elif act == "csv":
            up = request.files.get("file")
            text = _csv_text(up)
            dry = form("dry_run") == "1"
            ok, errors = csvio.import_holidays(text, dry_run=dry)
            log("import", "holiday", "", f"ok={ok}")
            return render("admin/import_result.html", title="休診日CSV取込", ok=ok, errors=errors,
                          dry=dry, back="/admin/holidays")
        redirect("/admin/holidays")
    if request.query.get("csv"):
        h, rows = csvio.export_holidays()
        return send_bytes(csvio.to_bytes(rows, h), "holidays.csv", "text/csv")
    return render("admin/holidays.html", rows=list(Holiday.select().order_by(Holiday.day.desc())))


# ---------------------------------------------------------------- 期限ルール（版管理）
@app.route("/admin/deadlines", method=["GET", "POST"])
def deadlines():
    admin()
    if request.method == "POST":
        rtid = form_int("request_type")
        rt = RequestType.get_by_id(rtid) if rtid else None
        vf = form_date("valid_from") or dt.date.today()
        with db.atomic():
            # 同じ対象の現行版を新版の前日で締める（過去の版は消さない）
            prev = (DeadlineRule.select().where(
                (DeadlineRule.request_type == rt) if rt else DeadlineRule.request_type.is_null())
                .where(DeadlineRule.valid_to.is_null() & (DeadlineRule.valid_from < vf)))
            for p in prev:
                p.valid_to = vf - dt.timedelta(days=1)
                p.save()
            r = DeadlineRule.create(request_type=rt, days=form_int("days", 14),
                                    day_basis=form("day_basis") or "calendar",
                                    warn_days=form_int("warn_days", 3), valid_from=vf,
                                    note=form("note"))
        log("create", "deadline_rule", r.id, r.__data__)
        flash("期限ルールの新しい版を登録しました（受付済み案件の期限は変わりません）")
        redirect("/admin/deadlines")
    rows = list(DeadlineRule.select().order_by(DeadlineRule.request_type, DeadlineRule.valid_from.desc()))
    return render("admin/deadlines.html", rows=rows,
                  types=list(RequestType.select().order_by(RequestType.sort)))


# ---------------------------------------------------------------- 料金表（版管理）
@app.get("/admin/fees")
def fees():
    admin()
    return render("admin/fees.html", rows=list(FeeSchedule.select().order_by(FeeSchedule.valid_from.desc())),
                  current=logic.find_fee_schedule(dt.date.today()))


@app.post("/admin/fees/new")
def fee_new():
    admin()
    src = FeeSchedule.get_or_none(FeeSchedule.id == form_int("copy_from"))
    vf = form_date("valid_from") or dt.date.today()
    with db.atomic():
        for p in FeeSchedule.select().where(FeeSchedule.valid_to.is_null() & (FeeSchedule.valid_from < vf)):
            p.valid_to = vf - dt.timedelta(days=1)
            p.save()
        s = FeeSchedule.create(name=form("name") or f"料金表（{vf}〜）", valid_from=vf, note=form("note"),
                               tax_note=form("tax_note") or "税込")
        if src:
            for it in src.items:
                FeeItem.create(schedule=s, code=it.code, name=it.name, unit=it.unit,
                               unit_price=it.unit_price, auto_qty=it.auto_qty, free_qty=it.free_qty,
                               sort=it.sort)
    log("create", "fee_schedule", s.id, s.name)
    flash("新しい料金表の版を作成しました。項目と単価を確認してください")
    redirect(f"/admin/fees/{s.id}")


@app.route("/admin/fees/<sid:int>", method=["GET", "POST"])
def fee_edit(sid):
    admin()
    s = FeeSchedule.get_or_none(FeeSchedule.id == sid)
    if not s:
        abort(404)
    used = Case.select().where(Case.fee_schedule == s).count()
    if request.method == "POST":
        act = form("action")
        if act == "meta":
            s.name, s.note, s.tax_note = form("name"), form("note"), form("tax_note")
            s.valid_from = form_date("valid_from") or s.valid_from
            s.valid_to = form_date("valid_to")
            s.is_sample = bool(form("is_sample"))
            s.save()
        elif act == "item":
            iid = form_int("item_id")
            it = FeeItem.get_or_none(FeeItem.id == iid) if iid else FeeItem(schedule=s)
            it.code, it.name, it.unit = form("code"), form("name"), form("unit") or "件"
            it.unit_price, it.auto_qty = form_int("unit_price"), form("auto_qty") or "none"
            it.free_qty, it.sort = form_int("free_qty"), form_int("sort", 100)
            if not it.code:
                flash("コードは必須です", "error")
            else:
                it.save()
        elif act == "delete_item":
            FeeItem.delete().where((FeeItem.id == form_int("item_id")) & (FeeItem.schedule == s)).execute()
        elif act == "csv":
            up = request.files.get("file")
            text = _csv_text(up)
            dry = form("dry_run") == "1"
            ok, errors = csvio.import_fee_items(s, text, dry_run=dry)
            log("import", "fee_item", s.id, f"ok={ok}")
            return render("admin/import_result.html", title="料金項目CSV取込", ok=ok, errors=errors,
                          dry=dry, back=f"/admin/fees/{s.id}")
        log("update", "fee_schedule", s.id, act)
        if used and act != "meta":
            flash(f"この料金表は {used} 件の案件で使用済みです。確定済みの手数料明細は変わりませんが、"
                  "改定の場合は新しい版を作ることを推奨します", "warn")
        else:
            flash("保存しました")
        redirect(f"/admin/fees/{s.id}")
    if request.query.get("csv"):
        h, rows = csvio.export_fee_items(s)
        return send_bytes(csvio.to_bytes(rows, h), f"fee_items_{s.id}.csv", "text/csv")
    edit = FeeItem.get_or_none((FeeItem.id == _int(request.query.get("edit"))) & (FeeItem.schedule == s))
    return render("admin/fee_edit.html", s=s, items=list(s.items.order_by(FeeItem.sort)), used=used, edit=edit)


# ---------------------------------------------------------------- 承認フロー
@app.route("/admin/routes", method=["GET", "POST"])
def routes():
    admin()
    if request.method == "POST":
        act = form("action")
        if act == "add":
            route = form("route") or "standard"
            no = (ApprovalStep.select().where(ApprovalStep.route == route).count()) + 1
            uid = form_int("user")
            ApprovalStep.create(route=route, step_no=no, name=form("name") or f"第{no}段階",
                                role=form("role") or "approver", user=User.get_by_id(uid) if uid else None)
        elif act == "delete":
            st = ApprovalStep.get_or_none(ApprovalStep.id == form_int("id"))
            if st:
                route = st.route
                st.delete_instance()
                for i, s in enumerate(ApprovalStep.select().where(ApprovalStep.route == route)
                                      .order_by(ApprovalStep.step_no), start=1):
                    s.step_no = i
                    s.save()
        elif act == "update":
            st = ApprovalStep.get_or_none(ApprovalStep.id == form_int("id"))
            if st is None:
                abort(404)
            uid = form_int("user")
            st.name, st.role = form("name"), form("role") or "approver"
            st.user = User.get_by_id(uid) if uid else None
            st.save()
        log("update", "approval_route", "", act)
        flash("承認フローを更新しました（承認申請済みの案件には影響しません）")
        redirect("/admin/routes")
    steps = list(ApprovalStep.select().order_by(ApprovalStep.route, ApprovalStep.step_no))
    by_route = {}
    for s in steps:
        by_route.setdefault(s.route, []).append(s)
    usage = {}
    for rt in RequestType.select():
        usage.setdefault(rt.approval_route, []).append(rt.name)
    return render("admin/routes.html", by_route=by_route, usage=usage,
                  users=list(User.select().where(User.active == True).order_by(User.name)))  # noqa


# ---------------------------------------------------------------- 帳票様式（版管理）
@app.get("/admin/templates")
def templates():
    admin()
    rows = []
    for k, label in DOC_KINDS.items():
        rows.append((k, label, active_template(k),
                     DocTemplate.select().where(DocTemplate.kind == k).count()))
    return render("admin/templates.html", rows=rows)


@app.route("/admin/templates/<kind>", method=["GET", "POST"])
def template_edit(kind):
    a = admin()
    if kind not in DOC_KINDS:
        abort(404)
    cur = active_template(kind)
    versions = list(DocTemplate.select().where(DocTemplate.kind == kind).order_by(DocTemplate.version.desc()))
    sample_case = Case.select().order_by(Case.id.desc()).first()
    body = cur.body if cur else ""
    preview = None
    error = None
    if request.method == "POST":
        body = request.forms.getunicode("body") or ""
        act = form("action")
        try:
            if sample_case:
                preview = render_preview(body, sample_case)
        except Exception as e:
            error = str(e)
        if act == "save" and not error:
            vf = form_date("valid_from") or dt.date.today()
            ver = (versions[0].version + 1) if versions else 1
            with db.atomic():
                for p in DocTemplate.select().where((DocTemplate.kind == kind) & DocTemplate.valid_to.is_null()
                                                     & (DocTemplate.valid_from < vf)):
                    p.valid_to = vf - dt.timedelta(days=1)
                    p.save()
                t = DocTemplate.create(kind=kind, name=DOC_KINDS[kind], version=ver, body=body,
                                       valid_from=vf, created_by=a.name, change_note=form("change_note"))
            log("create", "doc_template", t.id, f"{kind} v{ver}")
            flash(f"第{ver}版として保存しました（{vf} から適用）")
            redirect(f"/admin/templates/{kind}")
    if request.query.get("v"):
        old = DocTemplate.get_or_none((DocTemplate.kind == kind) & (DocTemplate.version == _int(request.query.v)))
        if old:
            body = old.body
    return render("admin/template_edit.html", kind=kind, label=DOC_KINDS[kind], cur=cur, versions=versions,
                  body=body, preview=preview, error=error, help=VARIABLES_HELP, sample_case=sample_case)


# ---------------------------------------------------------------- 監査ログ
@app.get("/admin/audit")
def audit_page():
    admin()
    q = AuditLog.select()
    p = request.query
    if p.get("user"):
        q = q.where(AuditLog.user_name.contains(p.getunicode("user")))
    if p.get("action"):
        q = q.where(AuditLog.action == p.action)
    if p.get("target"):
        q = q.where(AuditLog.target.contains(p.target))
    if p.get("target_id"):
        q = q.where(AuditLog.target_id == p.target_id)
    if _date(p.get("from")):
        q = q.where(AuditLog.at >= _date(p.get("from")))
    if _date(p.get("to")):
        q = q.where(AuditLog.at < (_date(p.get("to")) + dt.timedelta(days=1)))
    if p.get("receipt"):
        c = Case.get_or_none(Case.receipt_no == p.getunicode("receipt"))
        q = q.where(((AuditLog.target == "case") & (AuditLog.target_id == str(c.id if c else -1))) |
                    AuditLog.detail.contains(p.getunicode("receipt")))
    q = q.order_by(AuditLog.id.desc())
    if p.get("csv"):
        rows = [[r.id, r.at, r.user_name, r.ip, r.action, r.target, r.target_id, r.detail, r.hash] for r in q]
        log("export", "audit_log", "", f"{len(rows)}件")
        return send_bytes(csvio.to_bytes(rows, ["ID", "日時", "利用者", "IP", "操作", "対象", "対象ID", "詳細", "ハッシュ"]),
                          f"audit_{dt.date.today():%Y%m%d}.csv", "text/csv")
    verify = None
    if p.get("verify"):
        verify = verify_audit_chain()
        log("verify", "audit_log", "", str(verify))
    page = max(1, _int(p.get("page"), 1))
    total = q.count()
    rows = list(q.paginate(page, 100))
    actions = [r.action for r in AuditLog.select(AuditLog.action).distinct()]
    return render("admin/audit.html", rows=rows, total=total, page=page, verify=verify, actions=actions)


# ---------------------------------------------------------------- バックアップ
@app.route("/admin/backup", method=["GET", "POST"])
def backup_page():
    admin()
    if request.method == "POST":
        out = backup.create_backup(label="manual")
        log("backup", "system", "", out.name)
        flash(f"バックアップを作成しました：{out.name}")
        redirect("/admin/backup")
    if request.query.get("dl"):
        name = request.query.dl
        p = backup.find_backup(name)
        if p is None:
            abort(404)
        log("download", "backup", "", name)
        return send_file_stream(p, name, "application/zip")
    rows = [(p.name, p.stat().st_size, dt.datetime.fromtimestamp(p.stat().st_mtime)) for p in backup.list_backups()]
    return render("admin/backup.html", rows=rows, dir=config.BACKUP_DIR)


# ---------------------------------------------------------------- 案件CSV取込（台帳移行）
@app.route("/admin/import-cases", method=["GET", "POST"])
def import_cases():
    u = admin()
    if request.method == "POST":
        up = request.files.get("file")
        if not up:
            redirect("/admin/import-cases")
        text = _csv_text(up)
        dry = form("dry_run") == "1"
        ok, errors = csvio.import_cases(text, u, dry_run=dry)
        log("import", "case", "", f"ok={ok} err={len(errors)} dry={dry}")
        return render("admin/import_result.html", title="受付台帳CSV取込", ok=ok, errors=errors,
                      dry=dry, back="/admin/import-cases")
    return render("admin/import_cases.html", header=csvio.CASE_HEADER)


@app.get("/admin/import-cases/template.csv")
def import_template():
    admin()
    sample = [["", "2025-06-01", "診療情報の開示請求", "完了", "窓口", "P009999", "見本 太郎", "ミホン タロウ",
               "1960-01-01", "", "患者本人", "見本 太郎", "", "", "本人", "000-0000", "○○市○○町1-1",
               "000-0000-0000", "", "", "", "", "2024-01-01", "2025-05-31", "内科", "診療録（医師記録）、検査結果",
               "", "紙（写し）を窓口で交付", "", "全部開示", "2025-06-10", "", "", "20", "1200", "2025-06-12",
               "1200", "2025-06-12", "旧台帳から移行"]]
    return send_bytes(csvio.to_bytes(sample, csvio.CASE_HEADER), "受付台帳_取込テンプレート.csv", "text/csv")


# ---------------------------------------------------------------- デモ
@app.post("/admin/demo-reset")
def demo_reset():
    admin()
    if not config.DEMO_MODE:
        abort(403, "デモモードでのみ実行できます")
    seed.demo_reset()
    redirect("/login")


# ---------------------------------------------------------------- 統計
@app.get("/stats")
def stats():
    require("stats.view")
    today = dt.date.today()
    fy = _int(request.query.get("fy")) or logic.fiscal_year(today)
    if not 1900 <= fy <= 2999:
        abort(400)
    cases = stats_mod.year_cases(fy)
    s = stats_mod.summarize(cases)
    first = Case.select().order_by(Case.received_at).first()
    years = list(range(logic.fiscal_year(first.received_at) if first else fy, logic.fiscal_year(today) + 1))
    start, end = logic.fiscal_range(fy)
    log("view", "stats", "", f"fy={fy}")
    if request.query.get("csv"):
        rows = []
        for sec, data in [("請求種別", s["by_type"]), ("カテゴリ", s["by_cat"]), ("請求者区分", s["by_requester"]),
                          ("結果", s["by_result"]), ("結果区分", s["by_result_kind"]), ("月別", s["by_month"])]:
            for k, v in data:
                rows.append([sec, k, v])
        for t, d in s["days_by_type"].items():
            rows.append(["対応日数（平均）", t, d["avg"]])
            rows.append(["対応日数（中央値）", t, d["median"]])
            rows.append(["対応日数（最大）", t, d["max"]])
        rows.append(["合計", "受付件数", s["total"]])
        rows.append(["合計", "未完了", s["open"]])
        rows.append(["合計", "期限超過で完了", s["overdue_done"]])
        rows.append(["合計", "手数料収入", s["fee_sum"]])
        log("export", "stats", "", f"fy={fy}")
        return send_bytes(csvio.to_bytes(rows, ["区分", "項目", "値"]), f"統計_{fy}年度.csv", "text/csv")
    tpl = "stats_print.html" if request.query.get("print") else "stats.html"
    return render(tpl, s=s, fy=fy, years=years, start=start, end=end)
