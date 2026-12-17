# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""帳票（様式は DB に版管理。本文は Jinja2 サンドボックスで描画）"""
import datetime as dt

from jinja2.sandbox import ImmutableSandboxedEnvironment
from markupsafe import Markup
from peewee import Model, Query

from . import settings
from .logic import category_label
from .models import (DocTemplate, Department, RecordType, ReasonType, FeeLine, OPINION,
                     User, Session, Setting, AuditLog)

DOC_KINDS = {
    "receipt_slip": "受付票（院内用）",
    "receipt_copy": "受付控え（請求者交付用）",
    "opinion_request": "主治医意見照会票",
    "invoice": "手数料請求書",
    "receipt": "領収書",
    "notice_disclose": "開示決定通知書",
    "notice_partial": "一部開示決定通知書",
    "notice_nondisclose": "不開示決定通知書",
    "notice_correction": "訂正等請求に対する決定通知書",
    "ext_reply": "照会回答書（送付状）",
    "delivery_receipt": "受領書（交付時に受取人が署名）",
}


def wareki(d):
    """令和表記（令和以降のみ対応。それ以前は西暦）"""
    if not d:
        return ""
    if isinstance(d, dt.datetime):
        d = d.date()
    if d >= dt.date(2019, 5, 1):
        y = d.year - 2018
        return f"令和{'元' if y == 1 else y}年{d.month}月{d.day}日"
    return f"{d.year}年{d.month}月{d.day}日"


def jdate(d):
    if not d:
        return ""
    if isinstance(d, dt.datetime):
        d = d.date()
    return f"{d.year}年{d.month}月{d.day}日"


def yen(v):
    try:
        return f"{int(v):,}"
    except (TypeError, ValueError):
        return ""


# 帳票テンプレートから参照してよいモデルのメソッド・プロパティ（フィールドは別途許可）
_SAFE_MODEL_ATTRS = {"status_label", "is_open", "effective_due", "kind_label", "role_label",
                     "required_doc_codes", "item_dict"}
# 職員（User）は帳票に必要な表示項目だけ
_USER_ATTRS = {"id", "name", "kana", "dept", "title", "role", "role_label"}
# 帳票から一切参照させないモデル
_DENY_MODELS = (Session, Setting, AuditLog)


class DocSandbox(ImmutableSandboxedEnvironment):
    """帳票用サンドボックス。

    Jinja2 標準のサンドボックスは「アンダースコアで始まる属性」等しか防がないため、
    peewee のモデルを渡すと save() / delete_instance() / raw() などの DB 操作や
    password_hash の参照がテンプレートから可能になってしまう。
    ここではモデルは「フィールドと許可したプロパティの読み取り」だけを許し、
    クエリオブジェクトは反復（for ループ）のみ許可する。
    """

    def is_safe_attribute(self, obj, attr, value):
        if not super().is_safe_attribute(obj, attr, value):
            return False
        if isinstance(obj, Model):
            if isinstance(obj, _DENY_MODELS):
                return False
            if isinstance(obj, User):
                return attr in _USER_ATTRS
            meta = obj._meta
            backrefs = {f.backref for f in meta.backrefs if f.backref and f.backref != "+"}
            # backref（例: delivery.items）はクエリを返すが、クエリは for で回すことしかできない
            return attr in meta.fields or attr in backrefs or attr in _SAFE_MODEL_ATTRS
        if isinstance(obj, Query):
            return False
        if isinstance(obj, type) and issubclass(obj, Model):
            return False
        return True


_env = DocSandbox(autoescape=True)
_env.filters["wareki"] = wareki
_env.filters["jdate"] = jdate
_env.filters["yen"] = yen


def active_template(kind, on=None):
    on = on or dt.date.today()
    q = (DocTemplate.select()
         .where((DocTemplate.kind == kind) & (DocTemplate.active == True) &  # noqa: E712
                (DocTemplate.valid_from <= on) &
                ((DocTemplate.valid_to.is_null()) | (DocTemplate.valid_to >= on)))
         .order_by(DocTemplate.valid_from.desc(), DocTemplate.version.desc()))
    return q.first()


def _names(model, codes_csv):
    codes = [c for c in (codes_csv or "").split(",") if c]
    if not codes:
        return ""
    m = {r.code: r.name for r in model.select().where(model.code.in_(codes))}
    return "、".join(m.get(c, c) for c in codes)


def build_context(case, extra=None):
    """帳票で使える変数。テンプレート編集画面にも一覧表示する"""
    reasons = [r for r in ReasonType.select().where(
        ReasonType.code.in_([c for c in (case.decision_reasons or "").split(",") if c]))]
    opinions = list(case.opinions)
    ctx = {
        "hospital": settings.hospital(),
        "today": dt.date.today(),
        "case": case,
        "category": category_label(case.request_type.category),
        "request_type": case.request_type.name,
        "requester_category": case.requester_category.name,
        "departments": _names(Department, case.scope_departments),
        "records": _names(RecordType, case.scope_records),
        "delivery_method": case.delivery_method.name if case.delivery_method else "",
        "decision": case.decision.name if case.decision else (
            case.proposed_decision.name if case.proposed_decision else ""),
        "reasons": reasons,
        "fee_lines": list(case.fee_lines.order_by(FeeLine.sort)),
        "fee_total": case.fee_total,
        "opinions": opinions,
        "opinion_labels": OPINION,
        "deliveries": list(case.deliveries),
    }
    if extra:
        ctx.update(extra)
    return ctx


def render(tpl: DocTemplate, case, extra=None):
    t = _env.from_string(tpl.body)
    return Markup(t.render(**build_context(case, extra)))


def render_preview(body, case):
    t = _env.from_string(body)
    return Markup(t.render(**build_context(case)))


VARIABLES_HELP = [
    ("hospital.name / address / zip / phone / director / window_dept", "医療機関情報（初期設定）"),
    ("case.receipt_no", "受付番号"),
    ("case.received_at|wareki", "受付日（和暦）。|jdate で西暦"),
    ("case.patient_name / patient_id / patient_birth", "患者情報"),
    ("case.requester_name / requester_org / requester_relation / requester_address", "請求者情報"),
    ("request_type / category / requester_category", "請求種別・カテゴリ・請求者区分"),
    ("case.scope_from / scope_to / departments / records / case.scope_note", "開示範囲"),
    ("delivery_method", "交付方法"),
    ("decision / reasons（ループ: r.name, r.basis） / case.decision_note", "決定内容と理由"),
    ("fee_lines（ループ: l.name, l.unit_price, l.qty, l.amount） / fee_total|yen", "手数料"),
    ("case.invoice_no / case.receipt_doc_no / case.paid_at", "請求書番号・領収書番号・入金日"),
    ("case.ext_doc_no / case.ext_doc_date / case.ext_due_date", "外部照会の文書番号・日付・回答期限"),
    ("case.due_date", "院内対応期限"),
    ("opinions（ループ: o.doctor.name, o.question, o.reply_due）", "主治医意見照会"),
    ("today|wareki", "発行日"),
]
