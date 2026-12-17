# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""統計・年次報告"""
import statistics
from collections import Counter, defaultdict

from .logic import fiscal_range, elapsed_days, category_label
from .models import Case, DECISION_KIND


def year_cases(fy):
    s, e = fiscal_range(fy)
    return list(Case.select().where(Case.received_at.between(s, e)).order_by(Case.received_at))


def summarize(cases):
    by_type = Counter()
    by_cat = Counter()
    by_requester = Counter()
    by_result = Counter()
    by_result_kind = Counter()
    by_month = Counter()
    by_type_result = defaultdict(Counter)
    days_done = []
    days_by_type = defaultdict(list)
    overdue_done = 0
    open_count = 0
    fee_sum = 0
    for c in cases:
        t = c.request_type.name
        by_type[t] += 1
        by_cat[category_label(c.request_type.category)] += 1
        by_requester[c.requester_category.name] += 1
        by_month[c.received_at.strftime("%Y-%m")] += 1
        if c.status == "withdrawn":
            res = "取下げ"
            by_result_kind["取下げ"] += 1
        elif c.decision:
            res = c.decision.name
            by_result_kind[DECISION_KIND.get(c.decision.kind, c.decision.kind)] += 1
        else:
            res = "未決定"
        by_result[res] += 1
        by_type_result[t][res] += 1
        if c.is_open:
            open_count += 1
        elif c.status != "withdrawn":
            d = elapsed_days(c)
            days_done.append(d)
            days_by_type[t].append(d)
            due = c.effective_due()
            last = c.received_at
            if c.deliveries:
                last = max(x.delivered_at for x in c.deliveries).date()
            elif c.decided_at:
                last = c.decided_at
            if due and last > due:
                overdue_done += 1
        fee_sum += c.paid_amount or 0

    def dstats(lst):
        if not lst:
            return {"n": 0, "avg": "-", "median": "-", "max": "-"}
        return {"n": len(lst), "avg": round(sum(lst) / len(lst), 1),
                "median": statistics.median(lst), "max": max(lst)}

    return {
        "total": len(cases), "open": open_count, "fee_sum": fee_sum,
        "overdue_done": overdue_done,
        "by_type": by_type.most_common(), "by_cat": by_cat.most_common(),
        "by_requester": by_requester.most_common(), "by_result": by_result.most_common(),
        "by_result_kind": by_result_kind.most_common(),
        "by_month": sorted(by_month.items()),
        "by_type_result": {k: dict(v) for k, v in by_type_result.items()},
        "days": dstats(days_done),
        "days_by_type": {k: dstats(v) for k, v in days_by_type.items()},
        "results_cols": [r for r, _ in by_result.most_common()],
    }
