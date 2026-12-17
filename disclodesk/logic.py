# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""業務ロジック：採番・期限・料金計算・承認フロー・経過記録"""
import datetime as dt
import json
import threading

from peewee import fn

from . import settings
from .models import (db, Case, Event, DeadlineRule, Holiday, FeeSchedule, FeeItem, FeeLine,
                     ApprovalStep, Approval, RequestType, CATEGORY, now)

CATEGORY_PREFIX = {"disclosure": "K", "correction": "T", "external": "G"}


# ---------------------------------------------------------------- 年度
def fiscal_year(d: dt.date) -> int:
    start = settings.get_int("fiscal_start_month", 4)
    return d.year if d.month >= start else d.year - 1


def fiscal_range(fy: int):
    start = settings.get_int("fiscal_start_month", 4)
    s = dt.date(fy, start, 1)
    e = dt.date(fy + 1, start, 1) - dt.timedelta(days=1) if start != 1 else dt.date(fy, 12, 31)
    return s, e


# ---------------------------------------------------------------- 採番
_num_lock = threading.Lock()


def next_receipt_no(received: dt.date, request_type: RequestType) -> str:
    fmt = settings.get("receipt_format")
    reset = settings.get("receipt_reset")
    fy = fiscal_year(received)
    prefix = CATEGORY_PREFIX.get(request_type.category, "X")
    with _num_lock:
        key = {"fiscal": f"seq_fy_{fy}", "year": f"seq_y_{received.year}"}.get(reset, "seq_all")
        if "{prefix}" in fmt:
            key += f"_{prefix}"
        seq = settings.get_int(key, 0)
        while True:
            seq += 1
            no = fmt.format(fy=fy, year=received.year, month=received.month,
                            prefix=prefix, seq=seq)
            if not Case.select().where(Case.receipt_no == no).exists():
                break
        settings.set(key, seq)
    return no


# ---------------------------------------------------------------- 期限
def find_deadline_rule(request_type, on: dt.date):
    q = (DeadlineRule.select()
         .where((DeadlineRule.valid_from <= on) &
                ((DeadlineRule.valid_to.is_null()) | (DeadlineRule.valid_to >= on))))
    specific = q.where(DeadlineRule.request_type == request_type).order_by(
        DeadlineRule.valid_from.desc()).first()
    if specific:
        return specific
    return q.where(DeadlineRule.request_type.is_null()).order_by(
        DeadlineRule.valid_from.desc()).first()


def holidays_set(start, end):
    return {h.day for h in Holiday.select().where(Holiday.day.between(start, end))}


def add_days(start: dt.date, days: int, basis: str) -> dt.date:
    if basis != "business":
        return start + dt.timedelta(days=days)
    hol = holidays_set(start, start + dt.timedelta(days=days * 2 + 30))
    d = start
    added = 0
    while added < days:
        d += dt.timedelta(days=1)
        if d.weekday() >= 5 or d in hol:
            continue
        added += 1
    return d


def compute_due(case: Case):
    rule = find_deadline_rule(case.request_type, case.received_at)
    if not rule:
        return None, None
    return add_days(case.received_at, rule.days, rule.day_basis), rule


def due_state(case: Case, today=None):
    """ok / warn / over / none"""
    today = today or dt.date.today()
    d = case.effective_due()
    if not d or not case.is_open:
        return "none"
    if d < today:
        return "over"
    warn = case.deadline_rule.warn_days if case.deadline_rule else settings.get_int("due_warn_days", 3)
    if (d - today).days <= warn:
        return "warn"
    return "ok"


def elapsed_days(case: Case):
    end = case.closed_at or case.decided_at or dt.date.today()
    if case.deliveries:
        last = max(d.delivered_at for d in case.deliveries).date()
        end = last
    return (end - case.received_at).days


# ---------------------------------------------------------------- 経過記録
def log_event(case, user, action, detail=""):
    if isinstance(detail, (dict, list)):
        detail = json.dumps(detail, ensure_ascii=False, default=str)
    Event.create(case=case, user=user, action=action, detail=detail)


def touch(case):
    case.updated_at = now()


# ---------------------------------------------------------------- 料金
def find_fee_schedule(on: dt.date):
    return (FeeSchedule.select()
            .where((FeeSchedule.valid_from <= on) &
                   ((FeeSchedule.valid_to.is_null()) | (FeeSchedule.valid_to >= on)))
            .order_by(FeeSchedule.valid_from.desc()).first())


def auto_qty(item: FeeItem, case: Case):
    m = item.auto_qty
    if m == "fixed1":
        return 1
    src = {"pages": case.page_count, "copies": case.copy_count,
           "media": case.media_count, "postage": case.postage_count}.get(m)
    if src is None:
        return 0
    return max(0, (src or 0) - (item.free_qty or 0))


def calc_fee(case: Case, schedule: FeeSchedule, overrides=None):
    """料金表から明細を作る。overrides={item_code: qty} で数量の手修正を反映"""
    overrides = overrides or {}
    lines = []
    for it in schedule.items.order_by(FeeItem.sort, FeeItem.id):
        qty = overrides.get(it.code)
        if qty is None:
            qty = auto_qty(it, case)
        qty = max(0, int(qty or 0))
        lines.append({"item_code": it.code, "name": it.name, "unit": it.unit,
                      "unit_price": it.unit_price, "qty": qty, "amount": it.unit_price * qty,
                      "sort": it.sort, "auto": it.auto_qty, "free_qty": it.free_qty})
    total = sum(l["amount"] for l in lines)
    return lines, total


def save_fee(case: Case, schedule: FeeSchedule, lines, user):
    with db.atomic():
        FeeLine.delete().where(FeeLine.case == case).execute()
        for l in lines:
            if l["qty"] <= 0 and l["amount"] == 0:
                continue
            FeeLine.create(case=case, item_code=l["item_code"], name=l["name"], unit=l["unit"],
                           unit_price=l["unit_price"], qty=l["qty"], amount=l["amount"],
                           sort=l.get("sort", 100))
        case.fee_schedule = schedule
        case.fee_total = 0 if case.fee_exempt else sum(l["amount"] for l in lines)
        touch(case)
        case.save()
        log_event(case, user, "手数料計算",
                  f"料金表「{schedule.name}」適用 合計 {case.fee_total:,}円"
                  + ("（減免）" if case.fee_exempt else ""))


# ---------------------------------------------------------------- 承認フロー
def route_steps(route):
    return list(ApprovalStep.select().where(ApprovalStep.route == route).order_by(ApprovalStep.step_no))


def all_routes():
    return sorted({s.route for s in ApprovalStep.select(ApprovalStep.route)})


def current_round(case):
    r = Approval.select(fn.MAX(Approval.round)).where(Approval.case == case).scalar()
    return r or 0


def submit_for_approval(case, user):
    route = case.request_type.approval_route or "standard"
    steps = route_steps(route)
    if not steps:
        raise ValueError(f"承認フロー「{route}」が未設定です（マスタ管理 → 承認フロー）")
    rnd = current_round(case) + 1
    snap = json.dumps({
        "decision": case.proposed_decision.name if case.proposed_decision else "",
        "reasons": case.decision_reasons, "note": case.decision_note,
    }, ensure_ascii=False)
    with db.atomic():
        for s in steps:
            Approval.create(case=case, round=rnd, step_no=s.step_no, step_name=s.name,
                            role=s.role, user_required=s.user, snapshot=snap)
        case.approval_route = route
        case.status = "approving"
        touch(case)
        case.save()
        log_event(case, user, "承認申請", f"第{rnd}回 決定案：{case.proposed_decision.name if case.proposed_decision else '-'}")


def pending_step(case):
    rnd = current_round(case)
    return (Approval.select().where((Approval.case == case) & (Approval.round == rnd) &
                                    (Approval.result == "pending"))
            .order_by(Approval.step_no).first())


def can_act_on(step: Approval, user) -> bool:
    if step is None:
        return False
    if step.user_required_id:
        return step.user_required_id == user.id or user.role == "admin"
    return user.role == step.role or user.role == "admin"


def act_approval(case, user, result, comment=""):
    step = pending_step(case)
    if not can_act_on(step, user):
        raise PermissionError("この段階を承認する権限がありません")
    with db.atomic():
        step.result = result
        step.acted_by = user
        step.acted_at = now()
        step.comment = comment
        step.save()
        if result == "returned":
            case.status = "reviewing"
            log_event(case, user, "差戻し", f"{step.step_name}：{comment}")
        else:
            log_event(case, user, "承認", f"{step.step_name}" + (f"：{comment}" if comment else ""))
            if pending_step(case) is None:
                case.decision = case.proposed_decision
                case.decided_at = dt.date.today()
                case.status = "decided"
                log_event(case, user, "決定確定", case.decision.name if case.decision else "")
        touch(case)
        case.save()


def category_label(code):
    return CATEGORY.get(code, code)
