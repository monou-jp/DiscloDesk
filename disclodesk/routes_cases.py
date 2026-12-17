# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""案件（受付〜審査〜手数料〜交付）"""
import datetime as dt
import json

from bottle import request, redirect, abort
from peewee import fn, JOIN

from . import logic, files, settings, csvio, config
from .docs import DOC_KINDS, active_template, render as render_doc
from .models import (db, Case, RequestType, RequesterCategory, IdentityDocType, IdentityCheck,
                     RecordType, Department, DeliveryMethod, DecisionType, ReasonType, User,
                     DoctorOpinion, Approval, FeeLine, Delivery, DeliveryItem, PreDeliveryCheck,
                     Attachment, Event, STATUS, OPEN_STATUSES, OPINION, FILE_KIND, CATEGORY, now)
from .web import (app, render, current_user, require, require_any, form, form_list, form_date,
                  form_int, flash, log, send_bytes)
from markupsafe import escape


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


# 状態遷移：操作 → 実行できる元の状態
STATUS_ACTIONS = {
    "pending_docs": ("received", "reviewing"),
    "resume": ("pending_docs",),
    "review": ("received",),
    "withdraw": ("received", "pending_docs", "reviewing", "approving", "decided"),
    "close": ("decided", "delivered"),
    "reopen": ("closed", "withdrawn"),
}

ID_STATUS = {"pending": "未確認", "ok": "確認済", "ng": "不備", "na": "対象外"}

CHECK_ITEMS = [
    ("patient", "患者の取り違えがない（氏名・生年月日・患者IDを資料の全ページで照合）"),
    ("scope", "請求範囲（期間・診療科・記録の種類）と資料が一致している"),
    ("masking", "不開示部分・第三者情報のマスキングを確認した（一部開示でない場合は「該当なし」として確認）"),
    ("pages", "枚数・ファイル数が手数料計算と一致している"),
    ("recipient", "受取人と交付方法が決定内容と一致している"),
]


# ---------------------------------------------------------------- 共通
def can_view_case(u, c):
    if u.can("case.view"):
        return True
    if u.can("case.view_own"):
        if c.doctor_id == u.id:
            return True
        return DoctorOpinion.select().where((DoctorOpinion.case == c) &
                                            (DoctorOpinion.doctor == u)).exists()
    return False


def get_case(cid, perm=None, log_view=False):
    u = current_user()
    c = Case.get_or_none(Case.id == cid)
    if c is None:
        abort(404, "案件が見つかりません")
    if not can_view_case(u, c):
        abort(403, "この案件を閲覧する権限がありません")
    if perm and not u.can(perm):
        abort(403, "この操作を行う権限がありません")
    if log_view:
        log("view", "case", c.id, c.receipt_no)
    return c


def masters():
    return dict(
        request_types=list(RequestType.select().where(RequestType.active == True).order_by(RequestType.sort)),  # noqa
        requester_categories=list(RequesterCategory.select().where(RequesterCategory.active == True).order_by(RequesterCategory.sort)),  # noqa
        id_doc_types=list(IdentityDocType.select().order_by(IdentityDocType.sort)),
        record_types=list(RecordType.select().where(RecordType.active == True).order_by(RecordType.sort)),  # noqa
        departments=list(Department.select().where(Department.active == True).order_by(Department.sort)),  # noqa
        delivery_methods=list(DeliveryMethod.select().where(DeliveryMethod.active == True).order_by(DeliveryMethod.sort)),  # noqa
        doctors=list(User.select().where((User.role == "doctor") & (User.active == True)).order_by(User.dept, User.name)),  # noqa
        docnames_json=json.dumps({d.code: d.name for d in IdentityDocType.select()}, ensure_ascii=False),
        staff=list(User.select().where(User.role.in_(["clerk", "admin", "approver"]) & (User.active == True)).order_by(User.name)),  # noqa
    )


def save_changes(c, user, before: dict, label="案件情報更新"):
    after = c.__data__
    diff = []
    for k, v in after.items():
        if k in ("updated_at",):
            continue
        if str(before.get(k)) != str(v):
            diff.append(k)
    logic.touch(c)
    c.save()
    if diff:
        logic.log_event(c, user, label, "変更項目: " + ", ".join(diff))
        log("update", "case", c.id, {"receipt_no": c.receipt_no, "fields": diff})


# ---------------------------------------------------------------- ダッシュボード
@app.get("/")
def dashboard():
    u = current_user()
    today = dt.date.today()
    if u.role == "doctor":
        redirect("/my/opinions")
    ctx = {}
    if u.can("case.view"):
        open_cases = list(Case.select().where(Case.status.in_(OPEN_STATUSES)))
        over, warn = [], []
        for c in open_cases:
            st = logic.due_state(c, today)
            if st == "over":
                over.append(c)
            elif st == "warn":
                warn.append(c)
        over.sort(key=lambda c: c.effective_due())
        warn.sort(key=lambda c: c.effective_due())
        counts = dict(Case.select(Case.status, fn.COUNT(Case.id)).where(
            Case.status.in_(OPEN_STATUSES)).group_by(Case.status).tuples())
        waiting_opinion = (DoctorOpinion.select().where(DoctorOpinion.answered_at.is_null())
                           .join(Case).where(Case.status.in_(OPEN_STATUSES)).order_by(DoctorOpinion.reply_due))
        unpaid = list(Case.select().where(Case.fee_total > 0, Case.paid_at.is_null(),
                                          Case.status.in_(OPEN_STATUSES + ("delivered",))))
        ctx.update(over=over, warn=warn, counts=counts, open_total=len(open_cases),
                   waiting_opinion=list(waiting_opinion), unpaid=unpaid,
                   inbox=len(files.inbox_files()) if u.can("import.scan") else 0,
                   expired=files.expired_attachments().count() if u.can("retention.dispose") else 0,
                   recent=list(Case.select().order_by(Case.id.desc()).limit(8)))
    my_approvals = [c for c in Case.select().where(Case.status == "approving")
                    if logic.can_act_on(logic.pending_step(c), u)]
    ctx["my_approvals"] = my_approvals
    ctx["fee_sample"] = bool(logic.find_fee_schedule(today) and logic.find_fee_schedule(today).is_sample)
    log("view", "dashboard", "", "")
    return render("dashboard.html", **ctx)


# ---------------------------------------------------------------- 一覧
def filtered_cases():
    q = Case.select().join(RequestType).switch(Case)
    p = request.query
    if p.get("q"):
        kw = p.getunicode("q").strip()
        like = f"%{kw}%"
        q = q.where(Case.receipt_no.contains(kw) | Case.patient_name ** like | Case.patient_kana ** like |
                    (Case.patient_id == kw) | Case.requester_name ** like | Case.requester_org ** like)
    if p.get("status"):
        if p.status == "open":
            q = q.where(Case.status.in_(OPEN_STATUSES))
        else:
            q = q.where(Case.status == p.status)
    if p.get("category"):
        q = q.where(RequestType.category == p.category)
    if p.get("type") and _int(p.type):
        q = q.where(Case.request_type == _int(p.type))
    if p.get("from"):
        q = q.where(Case.received_at >= p.get("from"))
    if p.get("to"):
        q = q.where(Case.received_at <= p.get("to"))
    if p.get("assigned") == "me":
        q = q.where(Case.assigned_to == current_user())
    return q.order_by(Case.received_at.desc(), Case.id.desc())


@app.get("/cases")
def case_list():
    u = current_user()
    if not u.can("case.view"):
        if u.can("case.view_own"):
            redirect("/my/opinions")
        abort(403)
    q = filtered_cases()
    rows = list(q)
    if request.query.get("due") in ("over", "warn"):
        rows = [c for c in rows if logic.due_state(c) == request.query.due]
    page = max(1, _int(request.query.get("page"), 1))
    per = 50
    total = len(rows)
    rows = rows[(page - 1) * per: page * per]
    log("view", "case_list", "", request.query_string[:300])
    return render("cases/list.html", rows=rows, total=total, page=page, per=per,
                  types=list(RequestType.select().order_by(RequestType.sort)))


@app.get("/cases/export.csv")
def case_export():
    u = require("csv.export")
    enc = "cp932" if request.query.get("enc") == "sjis" else "utf-8-sig"
    rows = list(filtered_cases())
    header, data = csvio.export_cases(rows)
    log("export", "case", "", f"{len(rows)}件 {request.query_string[:200]}")
    return send_bytes(csvio.to_bytes(data, header, enc),
                      f"受付台帳_{dt.date.today():%Y%m%d}.csv", "text/csv")


# ---------------------------------------------------------------- 新規・編集
def apply_case_form(c: Case):
    c.request_type = RequestType.get_by_id(form_int("request_type"))
    c.received_at = form_date("received_at") or dt.date.today()
    c.received_via = form("received_via") or "窓口"
    c.patient_id = form("patient_id")
    c.patient_name = form("patient_name")
    c.patient_kana = form("patient_kana")
    c.patient_birth = form_date("patient_birth")
    c.patient_deceased = bool(form("patient_deceased"))
    c.requester_category = RequesterCategory.get_by_id(form_int("requester_category"))
    c.requester_name = form("requester_name")
    c.requester_kana = form("requester_kana")
    c.requester_org = form("requester_org")
    c.requester_relation = form("requester_relation")
    c.requester_zip = form("requester_zip")
    c.requester_address = form("requester_address")
    c.requester_phone = form("requester_phone")
    c.requester_email = form("requester_email")
    c.purpose = form("purpose")
    c.ext_doc_no = form("ext_doc_no")
    c.ext_doc_date = form_date("ext_doc_date")
    c.ext_due_date = form_date("ext_due_date")
    c.patient_consent = form("patient_consent")
    c.scope_from = form_date("scope_from")
    c.scope_to = form_date("scope_to")
    c.scope_departments = ",".join(form_list("scope_departments"))
    c.scope_records = ",".join(form_list("scope_records"))
    c.scope_note = form("scope_note")
    dmid = form_int("delivery_method")
    c.delivery_method = DeliveryMethod.get_by_id(dmid) if dmid else None
    did = form_int("doctor")
    c.doctor = User.get_by_id(did) if did else None
    aid = form_int("assigned_to")
    c.assigned_to = User.get_by_id(aid) if aid else None
    c.notes = form("notes")


def validate_case(c):
    errs = []
    if not c.patient_name and not c.patient_id:
        errs.append("患者氏名または患者IDを入力してください")
    if not c.requester_name and not c.requester_org:
        errs.append("請求者の氏名または機関名を入力してください")
    if c.scope_from and c.scope_to and c.scope_from > c.scope_to:
        errs.append("開示範囲の開始日が終了日より後になっています")
    return errs


@app.route("/cases/new", method=["GET", "POST"])
def case_new():
    u = require("case.create")
    c = Case(received_at=dt.date.today(), received_by=u, assigned_to=u)
    errors = []
    if request.method == "POST":
        apply_case_form(c)
        errors = validate_case(c)
        if not errors:
            with db.atomic():
                c.receipt_no = logic.next_receipt_no(c.received_at, c.request_type)
                c.due_date, c.deadline_rule = logic.compute_due(c)
                c.save()
                for code in c.requester_category.required_doc_codes():
                    dtp = IdentityDocType.get_or_none(IdentityDocType.code == code)
                    if dtp:
                        IdentityCheck.create(case=c, doc_type=dtp)
                if c.request_type.needs_patient_consent and "CONSENT" not in c.requester_category.required_doc_codes():
                    dtp = IdentityDocType.get_or_none(IdentityDocType.code == "CONSENT")
                    if dtp:
                        IdentityCheck.create(case=c, doc_type=dtp)
                logic.log_event(c, u, "受付", f"{c.request_type.name}を受付（{c.received_via}）"
                                + (f" 院内期限 {c.due_date}" if c.due_date else ""))
            log("create", "case", c.id, c.receipt_no)
            flash(f"受付番号 {c.receipt_no} で登録しました。続けて確認書類をチェックしてください")
            redirect(f"/cases/{c.id}#identity")
    rc_docs = {r.id: r.required_doc_codes() for r in RequesterCategory.select()}
    return render("cases/form.html", c=c, errors=errors, is_new=True, rc_docs=json.dumps(rc_docs),
                  rt_info=json.dumps({r.id: {"category": r.category, "consent": r.needs_patient_consent,
                                             "basis": r.legal_basis} for r in RequestType.select()}),
                  **masters())


@app.route("/cases/<cid:int>/edit", method=["GET", "POST"])
def case_edit(cid):
    u = require("case.edit")
    c = get_case(cid)
    errors = []
    if request.method == "POST":
        before = dict(c.__data__)
        old_rt, old_recv = c.request_type_id, c.received_at
        apply_case_form(c)
        errors = validate_case(c)
        if not errors:
            if c.request_type_id != old_rt or c.received_at != old_recv:
                due, rule = logic.compute_due(c)
                if due:
                    c.due_date, c.deadline_rule = due, rule
            save_changes(c, u, before)
            flash("保存しました")
            redirect(f"/cases/{c.id}")
    rc_docs = {r.id: r.required_doc_codes() for r in RequesterCategory.select()}
    return render("cases/form.html", c=c, errors=errors, is_new=False, rc_docs=json.dumps(rc_docs),
                  rt_info=json.dumps({r.id: {"category": r.category, "consent": r.needs_patient_consent,
                                             "basis": r.legal_basis} for r in RequestType.select()}),
                  **masters())


# ---------------------------------------------------------------- 詳細
@app.get("/cases/<cid:int>")
def case_detail(cid):
    u = current_user()
    c = get_case(cid, log_view=True)
    cat = c.request_type.category
    decisions = [d for d in DecisionType.select().where(DecisionType.active == True).order_by(DecisionType.sort)  # noqa
                 if cat in d.categories.split(",")]
    rnd = logic.current_round(c)
    approvals = list(Approval.select().where(Approval.case == c).order_by(Approval.round, Approval.step_no))
    step = logic.pending_step(c) if c.status == "approving" else None
    atts = list(Attachment.select().where(Attachment.case == c).order_by(Attachment.uploaded_at, Attachment.id))
    checks = list(c.checks.order_by(PreDeliveryCheck.id.desc()))
    reason_codes = [x for x in (c.decision_reasons or "").split(",") if x]
    missing_ids = [ic for ic in c.identity_checks if ic.status in ("pending", "ng")]
    tmpls = {k: active_template(k) for k in DOC_KINDS}
    return render("cases/detail.html", c=c, cat=cat, decisions=decisions, approvals=approvals,
                  step=step, can_act=logic.can_act_on(step, u), rnd=rnd, atts=atts, checks=checks,
                  check_items=CHECK_ITEMS, reasons=list(ReasonType.select().where(ReasonType.active == True).order_by(ReasonType.sort)),  # noqa
                  reason_codes=reason_codes, missing_ids=missing_ids, ID_STATUS=ID_STATUS,
                  OPINION=OPINION, FILE_KIND=FILE_KIND, DOC_KINDS=DOC_KINDS, tmpls=tmpls,
                  events=list(c.events.order_by(Event.at.desc(), Event.id.desc())),
                  due=logic.due_state(c), elapsed=logic.elapsed_days(c),
                  dept_names={d.code: d.name for d in Department.select()},
                  rec_names={r.code: r.name for r in RecordType.select()},
                  reason_names={r.code: r.name for r in ReasonType.select()},
                  dbl_required=settings.get("double_check_required") == "1",
                  **masters())


# ---------------------------------------------------------------- 本人確認
@app.post("/cases/<cid:int>/identity")
def case_identity(cid):
    u = require("case.edit")
    c = get_case(cid)
    changed = []
    for ic in c.identity_checks:
        st = form(f"st_{ic.id}")
        method = form(f"method_{ic.id}")
        note = form(f"note_{ic.id}")
        detail = form(f"detail_{ic.id}")
        if st and (st != ic.status or method != ic.method or note != ic.note or detail != ic.doc_detail):
            ic.status, ic.method, ic.note, ic.doc_detail = st, method, note, detail
            ic.checked_by, ic.checked_at = u, now()
            ic.save()
            changed.append(f"{ic.doc_type.name}={ID_STATUS.get(st)}")
    add = form_int("add_doc")
    if add:
        dt_ = IdentityDocType.get_by_id(add)
        IdentityCheck.create(case=c, doc_type=dt_)
        changed.append(f"{dt_.name}を追加")
    if changed:
        logic.log_event(c, u, "確認書類", "、".join(changed))
        log("update", "identity_check", c.id, changed)
        flash("確認書類の記録を保存しました")
    redirect(f"/cases/{c.id}#identity")


# ---------------------------------------------------------------- 状態変更・期限
@app.post("/cases/<cid:int>/status")
def case_status(cid):
    u = require("case.edit")
    c = get_case(cid)
    act = form("action")
    note = form("note")
    old = c.status
    if act not in STATUS_ACTIONS:
        abort(400)
    if old not in STATUS_ACTIONS[act]:
        flash(f"現在の状態（{c.status_label}）ではこの操作はできません", "error")
        redirect(f"/cases/{c.id}")
    if act == "close" and c.fee_total and not c.paid_at and not c.fee_exempt:
        flash("手数料の入金が記録されていないため完了にできません（減免の場合は手数料画面で減免を記録）", "error")
        redirect(f"/cases/{c.id}#fee")
    if act == "pending_docs":
        c.status = "pending_docs"
        logic.log_event(c, u, "補正依頼", note)
    elif act == "resume":
        c.status = "reviewing" if (c.opinions.count() or c.proposed_decision_id) else "received"
        logic.log_event(c, u, "補正完了・再開", note)
    elif act == "review":
        c.status = "reviewing"
        logic.log_event(c, u, "審査開始", note)
    elif act == "withdraw":
        if not note:
            flash("取下げの理由・経緯を入力してください", "error")
            redirect(f"/cases/{c.id}")
        if old == "approving":
            # 進行中の承認は取り消し扱いにする（承認待ち一覧に残さない）
            Approval.update(result="cancelled", comment="取下げにより取消").where(
                (Approval.case == c) & (Approval.result == "pending")).execute()
        c.status = "withdrawn"
        c.closed_at = dt.date.today()
        logic.log_event(c, u, "取下げ", note)
    elif act == "close":
        c.status = "closed"
        c.closed_at = dt.date.today()
        logic.log_event(c, u, "完了", note)
    elif act == "reopen":
        if not u.can("*"):
            abort(403, "完了・取下げ案件の再開は管理者のみ可能です")
        if not note:
            flash("再開の理由を入力してください", "error")
            redirect(f"/cases/{c.id}")
        c.status = "reviewing"
        c.closed_at = None
        logic.log_event(c, u, "再開", note)
    logic.touch(c)
    c.save()
    log("update", "case_status", c.id, f"{old}->{c.status} {note}")
    flash(f"状態を「{c.status_label}」にしました")
    redirect(f"/cases/{c.id}")


@app.post("/cases/<cid:int>/due")
def case_due(cid):
    u = require("case.edit")
    c = get_case(cid)
    new = form_date("due_date")
    reason = form("reason")
    if not new or not reason:
        flash("新しい期限と変更理由を入力してください", "error")
        redirect(f"/cases/{c.id}")
    old = c.due_date
    c.due_date = new
    c.due_note = (c.due_note + "\n" if c.due_note else "") + f"{dt.date.today()} {old}→{new}：{reason}（{u.name}）"
    logic.touch(c)
    c.save()
    logic.log_event(c, u, "期限変更", f"{old} → {new}：{reason}")
    log("update", "case_due", c.id, f"{old}->{new} {reason}")
    flash("院内期限を変更しました（変更履歴を記録）")
    redirect(f"/cases/{c.id}")


# ---------------------------------------------------------------- 主治医意見照会
@app.post("/cases/<cid:int>/opinion")
def opinion_request(cid):
    u = require("opinion.request")
    c = get_case(cid)
    did = form_int("doctor")
    if not did:
        flash("照会先の医師を選択してください", "error")
        redirect(f"/cases/{c.id}#review")
    doc = User.get_or_none((User.id == did) & (User.active == True))  # noqa: E712
    if not doc or not doc.can("opinion.answer"):
        flash("照会先には有効な医師アカウントを選択してください", "error")
        redirect(f"/cases/{c.id}#review")
    op = DoctorOpinion.create(case=c, doctor=doc, requested_by=u, question=form("question"),
                              reply_due=form_date("reply_due"))
    if c.status in ("received",):
        c.status = "reviewing"
    if not c.doctor_id:
        c.doctor = doc
    logic.touch(c)
    c.save()
    logic.log_event(c, u, "主治医意見照会", f"{doc.name} 医師へ照会（回答期限 {op.reply_due or '-'}）")
    log("create", "opinion", op.id, c.receipt_no)
    flash(f"{doc.name} 医師へ意見照会を登録しました。照会票を印刷するか、医師に画面から回答してもらってください")
    redirect(f"/cases/{c.id}#review")


@app.get("/my/opinions")
def my_opinions():
    u = current_user()
    q = DoctorOpinion.select().where(DoctorOpinion.doctor == u)
    pending = list(q.where(DoctorOpinion.answered_at.is_null()).order_by(DoctorOpinion.reply_due))
    done = list(q.where(DoctorOpinion.answered_at.is_null(False)).order_by(DoctorOpinion.answered_at.desc()).limit(30))
    log("view", "my_opinions", "", "")
    return render("opinions.html", pending=pending, done=done, OPINION=OPINION)


@app.route("/opinions/<oid:int>", method=["GET", "POST"])
def opinion_answer(oid):
    u = current_user()
    op = DoctorOpinion.get_or_none(DoctorOpinion.id == oid)
    if not op:
        abort(404)
    c = op.case
    if op.doctor_id != u.id and not (u.can("opinion.request") or u.can("*")):
        abort(403)
    if request.method == "POST":
        if op.doctor_id != u.id and not u.can("*"):
            # 代行入力（紙で回答を受けた場合）は受付担当が「代行」として記録
            if not u.can("opinion.request"):
                abort(403)
        if form("opinion") not in OPINION:
            flash("意見を選択してください", "error")
            redirect(f"/opinions/{op.id}")
        if c.status not in OPEN_STATUSES:
            flash("この案件は既に決定・完了しているため回答を登録できません", "error")
            redirect(f"/opinions/{op.id}")
        op.opinion = form("opinion")
        op.comment = form("comment")
        op.excluded_parts = form("excluded_parts")
        op.answered_at = now()
        op.save()
        proxy = "" if op.doctor_id == u.id else f"（{u.name} が紙の回答を代行入力）"
        logic.log_event(c, u, "主治医回答", f"{op.doctor.name}：{OPINION.get(op.opinion, '')}{proxy}")
        log("update", "opinion", op.id, f"{op.opinion}{proxy}")
        flash("回答を登録しました")
        redirect("/my/opinions" if u.id == op.doctor_id else f"/cases/{c.id}#review")
    log("view", "case", c.id, f"{c.receipt_no}（意見照会）")
    return render("opinion_form.html", op=op, c=c, OPINION=OPINION,
                  dept_names={d.code: d.name for d in Department.select()},
                  rec_names={r.code: r.name for r in RecordType.select()})


# ---------------------------------------------------------------- 決定案・承認
@app.post("/cases/<cid:int>/proposal")
def case_proposal(cid):
    u = require("review.submit")
    c = get_case(cid)
    if c.status in ("approving", "decided", "delivered", "closed", "withdrawn"):
        flash("承認申請中または決定後は決定案を変更できません（差戻し後に変更してください）", "error")
        redirect(f"/cases/{c.id}#review")
    did = form_int("proposed_decision")
    dec = DecisionType.get_by_id(did) if did else None
    reasons = form_list("reasons")
    note = form("decision_note")
    if dec and dec.requires_reason and not (reasons or note):
        flash(f"「{dec.name}」の場合は理由の記録が必要です", "error")
        redirect(f"/cases/{c.id}#review")
    before = dict(c.__data__)
    c.proposed_decision = dec
    c.decision_reasons = ",".join(reasons)
    c.decision_note = note
    if c.status == "received":
        c.status = "reviewing"
    save_changes(c, u, before, "決定案作成")
    if form("submit") == "1":
        missing = [ic for ic in c.identity_checks if ic.status in ("pending", "ng")]
        if missing:
            flash("未確認・不備の確認書類があるため承認申請できません：" +
                  "、".join(ic.doc_type.name for ic in missing), "error")
            redirect(f"/cases/{c.id}#identity")
        if not dec:
            flash("決定案を選択してください", "error")
            redirect(f"/cases/{c.id}#review")
        try:
            logic.submit_for_approval(c, u)
        except ValueError as e:
            flash(str(e), "error")
            redirect(f"/cases/{c.id}#review")
        log("update", "approval_submit", c.id, c.receipt_no)
        flash("承認申請しました")
    else:
        flash("決定案を保存しました")
    redirect(f"/cases/{c.id}#review")


@app.post("/cases/<cid:int>/approve")
def case_approve(cid):
    u = current_user()
    c = get_case(cid)
    if c.status != "approving":
        abort(400, "承認待ちの案件ではありません")
    result = "returned" if form("result") == "returned" else "approved"
    comment = form("comment")
    if result == "returned" and not comment:
        flash("差戻しの理由を入力してください", "error")
        redirect(f"/cases/{c.id}#review")
    try:
        logic.act_approval(c, u, result, comment)
    except PermissionError as e:
        abort(403, str(e))
    log("update", "approval", c.id, f"{result} {comment}")
    flash("差し戻しました" if result == "returned" else "承認しました")
    redirect(f"/cases/{c.id}#review")


@app.get("/approvals")
def approvals():
    u = current_user()
    rows = [c for c in Case.select().where(Case.status == "approving").order_by(Case.received_at)
            if logic.can_act_on(logic.pending_step(c), u)]
    others = [c for c in Case.select().where(Case.status == "approving").order_by(Case.received_at)
              if c not in rows] if u.can("case.view") else []
    log("view", "approvals", "", "")
    return render("approvals.html", rows=rows, others=others, pending_step=logic.pending_step)


# ---------------------------------------------------------------- 手数料
@app.route("/cases/<cid:int>/fee", method=["GET", "POST"])
def case_fee(cid):
    u = require("fee.edit")
    c = get_case(cid)
    schedules = list(logic.FeeSchedule.select().order_by(logic.FeeSchedule.valid_from.desc()))
    sid = form_int("schedule") if request.method == "POST" else _int(request.query.get("schedule"))
    sch = (logic.FeeSchedule.get_or_none(logic.FeeSchedule.id == sid) if sid else None) or \
        c.fee_schedule or logic.find_fee_schedule(c.received_at)
    if not sch:
        flash("適用できる料金表がありません（マスタ管理 → 料金表）", "error")
        redirect(f"/cases/{c.id}")
    existing = {l.item_code: l.qty for l in c.fee_lines}
    if request.method == "POST":
        act = form("action")
        before = dict(c.__data__)
        c.page_count = form_int("page_count")
        c.copy_count = form_int("copy_count")
        c.media_count = form_int("media_count")
        c.postage_count = form_int("postage_count")
        c.fee_exempt = bool(form("fee_exempt"))
        c.fee_exempt_reason = form("fee_exempt_reason")
        if c.fee_exempt and not c.fee_exempt_reason:
            flash("減免の理由を入力してください", "error")
            redirect(f"/cases/{c.id}/fee")
        overrides = {}
        for it in sch.items:
            v = form(f"qty_{it.code}")
            if v != "" and form(f"manual_{it.code}"):
                overrides[it.code] = max(0, _int(v))
            elif it.auto_qty == "none" and v != "":
                overrides[it.code] = max(0, _int(v))
        lines, total = logic.calc_fee(c, sch, overrides)
        if act == "save":
            logic.save_fee(c, sch, lines, u)
            c = Case.get_by_id(c.id)
            c.invoice_no = form("invoice_no") or c.invoice_no or f"INV-{c.receipt_no}"
            c.invoiced_at = form_date("invoiced_at") or c.invoiced_at or dt.date.today()
            save_changes(c, u, before, "手数料・請求情報")
            flash(f"手数料 {c.fee_total:,}円 を確定しました")
            redirect(f"/cases/{c.id}#fee")
        if act == "pay":
            c = Case.get_by_id(c.id)
            c.paid_at = form_date("paid_at") or dt.date.today()
            c.paid_amount = form_int("paid_amount")
            c.pay_method = form("pay_method")
            c.receipt_doc_no = form("receipt_doc_no") or c.receipt_doc_no or f"RC-{c.receipt_no}"
            save_changes(c, u, before, "入金記録")
            if c.paid_amount != c.fee_total:
                flash(f"入金額（{c.paid_amount:,}円）が請求額（{c.fee_total:,}円）と一致しません。確認してください", "warn")
            else:
                flash("入金を記録しました")
            redirect(f"/cases/{c.id}#fee")
        # 再計算（プレビュー）
        manual = {it.code for it in sch.items if form(f"manual_{it.code}")}
        return render("cases/fee.html", c=c, sch=sch, schedules=schedules, lines=lines, total=total,
                      manual_codes=manual)
    overrides, manual = {}, set()
    has_saved = bool(existing)
    for it in sch.items:
        if has_saved and it.code not in existing and it.auto_qty != "none" and logic.auto_qty(it, c) > 0:
            overrides[it.code] = 0
            manual.add(it.code)
        elif it.code in existing:
            if it.auto_qty == "none":
                overrides[it.code] = existing[it.code]
            elif existing[it.code] != logic.auto_qty(it, c):
                overrides[it.code] = existing[it.code]
                manual.add(it.code)
    lines, total = logic.calc_fee(c, sch, overrides)
    return render("cases/fee.html", c=c, sch=sch, schedules=schedules, lines=lines, total=total,
                  manual_codes=manual)


# ---------------------------------------------------------------- 交付前チェック・交付
@app.post("/cases/<cid:int>/check")
def case_check(cid):
    u = require("delivery.edit")
    c = get_case(cid)
    preparer_ids = {a.uploaded_by_id for a in c.attachments if a.kind in ("delivered", "source")}
    if settings.get("double_check_required") == "1" and u.id in preparer_ids and len(preparer_ids) == 1:
        flash("交付資料を準備した職員とは別の職員がダブルチェックしてください", "error")
        redirect(f"/cases/{c.id}#deliver")
    items = {k: bool(form(f"chk_{k}")) for k, _ in CHECK_ITEMS}
    ok = all(items.values())
    PreDeliveryCheck.create(case=c, checked_by=u, items=json.dumps(items), all_ok=ok, note=form("note"))
    logic.log_event(c, u, "交付前チェック", "全項目OK" if ok else "未確認項目あり：" +
                    "、".join(k for k, v in items.items() if not v))
    log("create", "predelivery_check", c.id, items)
    flash("交付前チェックを記録しました" if ok else "未確認の項目があります", "ok" if ok else "warn")
    redirect(f"/cases/{c.id}#deliver")


def _do_deliver(c, u, atts, selected, delivered_at):
    with db.atomic():
        mid = form_int("method")
        dv = Delivery.create(case=c, delivered_at=delivered_at,
                             method=DeliveryMethod.get_by_id(mid) if mid else c.delivery_method,
                             recipient_name=form("recipient_name"),
                             recipient_relation=form("recipient_relation"),
                             recipient_verified=form("recipient_verified"),
                             items_text=form("items_text"), page_count=form_int("page_count"),
                             tracking_no=form("tracking_no"),
                             password_channel=form("password_channel"),
                             delivered_by=u, note=form("note"))
        names = []
        for a in atts:
            if a.id in selected:
                ok, cur = files.verify(a, u)
                if not ok:
                    raise RuntimeError(f"{a.original_name} のハッシュ値が登録時と一致しません。交付を中止しました")
                DeliveryItem.create(delivery=dv, attachment=a, file_name=a.original_name,
                                    sha256=a.sha256, size=a.size)
                if a.kind == "source":
                    a.kind = "delivered"
                    a.retention_until = files.retention_for("delivered", delivered_at.date())
                    a.save()
                names.append(a.original_name)
        c.status = "delivered"
        if form("close") == "1" and (c.fee_total == 0 or c.paid_at):
            c.status = "closed"
            c.closed_at = delivered_at.date()
        logic.touch(c)
        c.save()
        logic.log_event(c, u, "交付", f"{dv.method.name if dv.method else ''}／受取人 {dv.recipient_name}"
                        + (f"／電子 {len(names)}件" if names else ""))
        if c.status == "closed":
            logic.log_event(c, u, "完了", "")
    return dv, names


@app.route("/cases/<cid:int>/deliver", method=["GET", "POST"])
def case_deliver(cid):
    u = require("delivery.edit")
    c = get_case(cid)
    if c.status not in ("decided", "delivered"):
        flash("決定（承認完了）後に交付を記録できます", "error")
        redirect(f"/cases/{c.id}#deliver")
    atts = [a for a in c.attachments if not a.disposed_at and a.kind in ("delivered", "source", "notice")]
    errors = []
    if request.method == "POST":
        if settings.get("double_check_required") == "1" and c.decision and c.decision.kind != "negative":
            if not c.checks.where(PreDeliveryCheck.all_ok == True).exists():  # noqa
                errors.append("交付前ダブルチェック（全項目OK）が記録されていません")
        when = form("delivered_at")
        try:
            delivered_at = dt.datetime.fromisoformat(when) if when else now()
        except ValueError:
            errors.append("交付日時の形式が不正です")
            delivered_at = now()
        if not form("recipient_name"):
            errors.append("受取人を入力してください")
        selected = [_int(x) for x in form_list("att")]
        if not errors:
            try:
                dv, names = _do_deliver(c, u, atts, selected, delivered_at)
            except RuntimeError as e:
                errors.append(str(e))
            else:
                log("create", "delivery", dv.id, {"receipt_no": c.receipt_no, "files": names})
                flash("交付を記録しました")
                redirect(f"/cases/{c.id}#deliver")
    return render("cases/deliver.html", c=c, atts=atts, errors=errors, **masters())


# ---------------------------------------------------------------- 帳票
@app.get("/cases/<cid:int>/doc/<kind>")
def case_doc(cid, kind):
    u = require_any("doc.print", "case.edit")
    c = get_case(cid)
    if kind not in DOC_KINDS:
        abort(404)
    tpl = active_template(kind)
    if not tpl:
        abort(404, "有効な様式がありません（帳票様式の管理で作成してください）")
    try:
        body = render_doc(tpl, c)
    except Exception as e:
        body = escape("様式の描画でエラーが発生しました：") + escape(str(e))
    logic.log_event(c, u, "帳票出力", f"{DOC_KINDS[kind]}（様式 第{tpl.version}版）")
    log("print", "case", c.id, f"{c.receipt_no} {kind} v{tpl.version}")
    return render("print.html", body=body, title=f"{DOC_KINDS[kind]}_{c.receipt_no}", tpl=tpl, c=c)
