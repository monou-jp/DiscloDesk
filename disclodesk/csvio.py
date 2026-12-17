# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""CSV インポート／エクスポート

- 出力は既定で UTF-8（BOM付き：Excel でそのまま開ける）。cp932 も選択可
- 取込は UTF-8 / UTF-8 BOM / cp932（Excel の「CSV（コンマ区切り）」）を自動判別
- 列見出しは日本語。既存の Excel 台帳の列名を合わせれば移行できる
"""
import csv
import datetime as dt
import io

from . import logic
from .models import (db, Case, RequestType, RequesterCategory, IdentityDocType, RecordType,
                     Department, DeliveryMethod, DecisionType, ReasonType, Holiday, FeeItem,
                     User, STATUS, ROLES, CATEGORY)
from .security import hash_password, random_password


def decode_upload(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("文字コードを判別できません（UTF-8 または Shift_JIS で保存してください）")


_FORMULA_CHARS = ("=", "+", "-", "@", "\t", "\r")


def _cell(v):
    """CSV インジェクション対策：Excel で数式として解釈される文字列の先頭に ' を付ける"""
    if v is None:
        return ""
    if isinstance(v, str) and v.startswith(_FORMULA_CHARS):
        return "'" + v
    return v


def to_bytes(rows, header, encoding="utf-8-sig"):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(header)
    for r in rows:
        w.writerow([_cell(v) for v in r])
    return buf.getvalue().encode(encoding, errors="replace")


def parse_date(s):
    s = (s or "").strip()
    if not s:
        return None
    s = s.replace("/", "-").replace(".", "-").replace("年", "-").replace("月", "-").replace("日", "")
    try:
        return dt.date.fromisoformat("-".join(p.zfill(2) for p in s.split("-")))
    except ValueError:
        raise ValueError(f"日付の形式が不正です: {s}")


def parse_bool(s):
    return (s or "").strip().lower() in ("1", "true", "yes", "y", "○", "〇", "有", "あり", "はい", "済")


def _lookup(model, val, label):
    val = (val or "").strip()
    if not val:
        return None
    r = model.get_or_none((model.code == val) | (model.name == val))
    if r is None:
        raise ValueError(f"{label}「{val}」がマスタにありません")
    return r


def _codes(model, val, label):
    out = []
    for part in (val or "").replace("、", ",").split(","):
        part = part.strip()
        if part:
            out.append(_lookup(model, part, label).code)
    return ",".join(out)


def _names(model, codes_csv):
    codes = [c for c in (codes_csv or "").split(",") if c]
    m = {r.code: r.name for r in model.select()}
    return "、".join(m.get(c, c) for c in codes)


# ---------------------------------------------------------------- 案件（受付台帳）
CASE_HEADER = ["受付番号", "受付日", "請求種別", "状態", "受付方法", "患者ID", "患者氏名", "患者カナ",
               "患者生年月日", "患者死亡", "請求者区分", "請求者氏名", "請求者カナ", "請求者所属",
               "患者との関係", "請求者郵便番号", "請求者住所", "請求者電話", "請求目的",
               "照会文書番号", "照会文書日付", "回答期限（先方）", "範囲開始", "範囲終了", "診療科",
               "記録の種類", "範囲備考", "交付方法", "院内期限", "決定", "決定日", "決定理由",
               "決定理由備考", "枚数", "手数料合計", "入金日", "入金額", "完了日", "備考"]


def export_cases(cases):
    rows = []
    for c in cases:
        rows.append([
            c.receipt_no, c.received_at, c.request_type.name, c.status_label, c.received_via,
            c.patient_id, c.patient_name, c.patient_kana, c.patient_birth,
            "1" if c.patient_deceased else "", c.requester_category.name, c.requester_name,
            c.requester_kana, c.requester_org, c.requester_relation, c.requester_zip,
            c.requester_address, c.requester_phone, c.purpose, c.ext_doc_no, c.ext_doc_date,
            c.ext_due_date, c.scope_from, c.scope_to, _names(Department, c.scope_departments),
            _names(RecordType, c.scope_records), c.scope_note,
            c.delivery_method.name if c.delivery_method else "", c.due_date,
            c.decision.name if c.decision else "", c.decided_at,
            _names(ReasonType, c.decision_reasons), c.decision_note, c.page_count,
            c.fee_total, c.paid_at, c.paid_amount or "", c.closed_at, c.notes])
    return CASE_HEADER, rows


STATUS_BY_LABEL = {v: k for k, v in STATUS.items()}


def import_cases(text, user, dry_run=True):
    """戻り値: (成功件数, エラー一覧[(行番号, メッセージ)])"""
    reader = csv.DictReader(io.StringIO(text))
    missing = [h for h in ("受付日", "請求種別", "請求者区分") if h not in (reader.fieldnames or [])]
    if missing:
        return 0, [(1, f"必須列がありません: {', '.join(missing)}")]
    ok, errors = 0, []
    with db.atomic() as tx:
        for i, row in enumerate(reader, start=2):
            g = lambda k: (row.get(k) or "").strip()  # noqa: E731
            try:
                rt = _lookup(RequestType, g("請求種別"), "請求種別")
                rc = _lookup(RequesterCategory, g("請求者区分"), "請求者区分")
                if not rt or not rc:
                    raise ValueError("請求種別・請求者区分は必須です")
                received = parse_date(g("受付日"))
                if not received:
                    raise ValueError("受付日は必須です")
                no = g("受付番号")
                if no and Case.select().where(Case.receipt_no == no).exists():
                    raise ValueError(f"受付番号 {no} は登録済みです（重複取込を防ぐためスキップ）")
                status = STATUS_BY_LABEL.get(g("状態"), g("状態") if g("状態") in STATUS else "")
                c = Case(
                    receipt_no=no or logic.next_receipt_no(received, rt),
                    request_type=rt, received_at=received, received_via=g("受付方法") or "窓口",
                    received_by=user, patient_id=g("患者ID"), patient_name=g("患者氏名"),
                    patient_kana=g("患者カナ"), patient_birth=parse_date(g("患者生年月日")),
                    patient_deceased=parse_bool(g("患者死亡")), requester_category=rc,
                    requester_name=g("請求者氏名"), requester_kana=g("請求者カナ"),
                    requester_org=g("請求者所属"), requester_relation=g("患者との関係"),
                    requester_zip=g("請求者郵便番号"), requester_address=g("請求者住所"),
                    requester_phone=g("請求者電話"), purpose=g("請求目的"),
                    ext_doc_no=g("照会文書番号"), ext_doc_date=parse_date(g("照会文書日付")),
                    ext_due_date=parse_date(g("回答期限（先方）")),
                    scope_from=parse_date(g("範囲開始")), scope_to=parse_date(g("範囲終了")),
                    scope_departments=_codes(Department, g("診療科"), "診療科"),
                    scope_records=_codes(RecordType, g("記録の種類"), "記録の種類"),
                    scope_note=g("範囲備考"),
                    delivery_method=_lookup(DeliveryMethod, g("交付方法"), "交付方法"),
                    decision=_lookup(DecisionType, g("決定"), "決定"),
                    decided_at=parse_date(g("決定日")),
                    decision_reasons=_codes(ReasonType, g("決定理由"), "決定理由"),
                    decision_note=g("決定理由備考"),
                    page_count=int(g("枚数") or 0), fee_total=int(g("手数料合計") or 0),
                    paid_at=parse_date(g("入金日")), paid_amount=int(g("入金額") or 0),
                    closed_at=parse_date(g("完了日")), notes=g("備考"))
                c.proposed_decision = c.decision
                due, rule = logic.compute_due(c)
                c.due_date = parse_date(g("院内期限")) or due
                c.deadline_rule = rule
                c.status = status or ("closed" if c.closed_at else ("decided" if c.decision else "received"))
                c.save()
                logic.log_event(c, user, "CSV取込", "既存台帳から移行")
                ok += 1
            except Exception as e:  # 行単位で継続
                errors.append((i, str(e)))
        if dry_run or errors:
            tx.rollback()
            if not dry_run and errors:
                ok = 0
    return ok, errors


# ---------------------------------------------------------------- マスタ
# (field, 見出し, 型)  型: str / int / bool / date / fk:<label>
MASTER_SPECS = {
    "request_types": (RequestType, "請求種別", [
        ("code", "コード", "str"), ("name", "名称", "str"), ("category", "カテゴリ", "str"),
        ("legal_basis", "根拠", "str"), ("needs_patient_consent", "患者同意要", "bool"),
        ("fee_applicable", "手数料対象", "bool"), ("approval_route", "承認フロー", "str"),
        ("description", "説明", "str"), ("sort", "並び順", "int"), ("active", "有効", "bool")]),
    "requester_categories": (RequesterCategory, "請求者区分", [
        ("code", "コード", "str"), ("name", "名称", "str"), ("required_docs", "必要書類コード", "str"),
        ("is_organization", "機関", "bool"), ("sort", "並び順", "int"), ("active", "有効", "bool")]),
    "identity_doc_types": (IdentityDocType, "確認書類", [
        ("code", "コード", "str"), ("name", "名称", "str"), ("note", "備考", "str"),
        ("sort", "並び順", "int"), ("active", "有効", "bool")]),
    "record_types": (RecordType, "記録の種類", [
        ("code", "コード", "str"), ("name", "名称", "str"), ("sort", "並び順", "int"),
        ("active", "有効", "bool")]),
    "departments": (Department, "診療科", [
        ("code", "コード", "str"), ("name", "名称", "str"), ("sort", "並び順", "int"),
        ("active", "有効", "bool")]),
    "delivery_methods": (DeliveryMethod, "交付方法", [
        ("code", "コード", "str"), ("name", "名称", "str"), ("is_electronic", "電子交付", "bool"),
        ("sort", "並び順", "int"), ("active", "有効", "bool")]),
    "decision_types": (DecisionType, "決定区分", [
        ("code", "コード", "str"), ("name", "名称", "str"), ("categories", "対象カテゴリ", "str"),
        ("kind", "統計区分", "str"), ("notice_template", "通知書様式", "str"),
        ("requires_reason", "理由必須", "bool"), ("sort", "並び順", "int"), ("active", "有効", "bool")]),
    "reason_types": (ReasonType, "不開示等の理由", [
        ("code", "コード", "str"), ("name", "名称", "str"), ("basis", "根拠", "str"),
        ("sort", "並び順", "int"), ("active", "有効", "bool")]),
}


def _conv(v, typ):
    v = (v or "").strip()
    if typ == "int":
        return int(v or 0)
    if typ == "bool":
        return parse_bool(v)
    if typ == "date":
        return parse_date(v)
    return v


def export_master(key):
    model, _, spec = MASTER_SPECS[key]
    header = [h for _, h, _ in spec]
    rows = []
    for r in model.select().order_by(model.sort, model.id):
        row = []
        for f, _, t in spec:
            v = getattr(r, f)
            row.append(("1" if v else "0") if t == "bool" else v)
        rows.append(row)
    return header, rows


def import_master(key, text, dry_run=True):
    """コード一致で更新、無ければ追加。削除はしない（無効化は「有効=0」で）"""
    model, _, spec = MASTER_SPECS[key]
    reader = csv.DictReader(io.StringIO(text))
    ok, errors = 0, []
    with db.atomic() as tx:
        for i, row in enumerate(reader, start=2):
            try:
                data = {}
                for f, h, t in spec:
                    if h in row:
                        data[f] = _conv(row[h], t)
                if not data.get("code") or not data.get("name"):
                    raise ValueError("コードと名称は必須です")
                if key == "request_types" and data.get("category") and data["category"] not in CATEGORY:
                    raise ValueError(f"カテゴリは {', '.join(CATEGORY)} のいずれか")
                obj = model.get_or_none(model.code == data["code"])
                if obj:
                    for k, v in data.items():
                        setattr(obj, k, v)
                    obj.save()
                else:
                    model.create(**data)
                ok += 1
            except Exception as e:
                errors.append((i, str(e)))
        if dry_run or errors:
            tx.rollback()
            if errors and not dry_run:
                ok = 0
    return ok, errors


def export_holidays():
    return ["日付", "名称"], [[h.day, h.name] for h in Holiday.select().order_by(Holiday.day)]


def import_holidays(text, dry_run=True):
    reader = csv.DictReader(io.StringIO(text))
    ok, errors = 0, []
    with db.atomic() as tx:
        for i, row in enumerate(reader, start=2):
            try:
                d = parse_date(row.get("日付"))
                if not d:
                    raise ValueError("日付は必須です")
                Holiday.insert(day=d, name=(row.get("名称") or "").strip()).on_conflict_replace().execute()
                ok += 1
            except Exception as e:
                errors.append((i, str(e)))
        if dry_run or errors:
            tx.rollback()
            if errors and not dry_run:
                ok = 0
    return ok, errors


def export_fee_items(schedule):
    header = ["コード", "名称", "単位", "単価", "自動数量", "無料数量", "並び順"]
    rows = [[i.code, i.name, i.unit, i.unit_price, i.auto_qty, i.free_qty, i.sort]
            for i in schedule.items.order_by(FeeItem.sort)]
    return header, rows


def import_fee_items(schedule, text, dry_run=True):
    reader = csv.DictReader(io.StringIO(text))
    ok, errors = 0, []
    with db.atomic() as tx:
        for i, row in enumerate(reader, start=2):
            try:
                code = (row.get("コード") or "").strip()
                if not code:
                    raise ValueError("コードは必須です")
                auto = (row.get("自動数量") or "none").strip()
                if auto not in ("none", "fixed1", "pages", "copies", "media", "postage"):
                    raise ValueError("自動数量は none/fixed1/pages/copies/media/postage")
                data = dict(name=(row.get("名称") or code).strip(), unit=(row.get("単位") or "件").strip(),
                            unit_price=int(row.get("単価") or 0), auto_qty=auto,
                            free_qty=int(row.get("無料数量") or 0), sort=int(row.get("並び順") or 100))
                it = FeeItem.get_or_none((FeeItem.schedule == schedule) & (FeeItem.code == code))
                if it:
                    for k, v in data.items():
                        setattr(it, k, v)
                    it.save()
                else:
                    FeeItem.create(schedule=schedule, code=code, **data)
                ok += 1
            except Exception as e:
                errors.append((i, str(e)))
        if dry_run or errors:
            tx.rollback()
            if errors and not dry_run:
                ok = 0
    return ok, errors


# ---------------------------------------------------------------- ユーザー
USER_HEADER = ["ログインID", "氏名", "カナ", "部署", "役職", "役割", "有効"]


def export_users():
    return USER_HEADER, [[u.login_id, u.name, u.kana, u.dept, u.title, u.role, "1" if u.active else "0"]
                         for u in User.select().order_by(User.id)]


def import_users(text, dry_run=True):
    """新規ユーザーには初期パスワードを発行（初回ログインで変更必須）。戻り値に初期PWを含む"""
    reader = csv.DictReader(io.StringIO(text))
    ok, errors, issued = 0, [], []
    role_by_label = {v: k for k, v in ROLES.items()}
    with db.atomic() as tx:
        for i, row in enumerate(reader, start=2):
            try:
                lid = (row.get("ログインID") or "").strip()
                name = (row.get("氏名") or "").strip()
                if not lid or not name:
                    raise ValueError("ログインIDと氏名は必須です")
                role = (row.get("役割") or "viewer").strip()
                role = role_by_label.get(role, role)
                if role not in ROLES:
                    raise ValueError(f"役割は {', '.join(ROLES)} のいずれか")
                data = dict(name=name, kana=(row.get("カナ") or "").strip(),
                            dept=(row.get("部署") or "").strip(), title=(row.get("役職") or "").strip(),
                            role=role, active=parse_bool(row.get("有効") or "1"))
                u = User.get_or_none(User.login_id == lid)
                if u:
                    for k, v in data.items():
                        setattr(u, k, v)
                    u.save()
                else:
                    pw = random_password(12)
                    User.create(login_id=lid, password_hash=hash_password(pw), must_change_pw=True, **data)
                    issued.append((lid, name, pw))
                ok += 1
            except Exception as e:
                errors.append((i, str(e)))
        if dry_run or errors:
            tx.rollback()
            issued = []
            if errors and not dry_run:
                ok = 0
    return ok, errors, issued
