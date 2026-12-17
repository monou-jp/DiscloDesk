# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""データモデル（peewee / SQLite）

設計方針
- 制度・院内規程に依存する値（期限日数、料金、様式、請求種別、不開示理由など）はすべてマスタ。
- 「版」を持つもの（期限ルール・料金表・帳票様式）は valid_from / valid_to を持ち、
  過去の版は削除せず履歴として残す。案件には「適用した版」を記録する。
- 案件は物理削除しない（取下げ・誤登録も履歴として残す）。
"""
import datetime as dt
import json

from peewee import (SqliteDatabase, Model, AutoField, CharField, TextField, IntegerField,
                    BooleanField, DateField, DateTimeField, ForeignKeyField, FloatField)

from . import config

db = SqliteDatabase(None, pragmas={
    "journal_mode": "wal",
    "foreign_keys": 1,
    "busy_timeout": 5000,
    "synchronous": "normal",
})


def now():
    return dt.datetime.now().replace(microsecond=0)


class BaseModel(Model):
    class Meta:
        database = db


# ---------------------------------------------------------------- 設定・ユーザー
class Setting(BaseModel):
    key = CharField(primary_key=True)
    value = TextField(default="")


ROLES = {
    "viewer": "閲覧者",
    "doctor": "医師（主治医）",
    "clerk": "受付担当",
    "approver": "審査承認者",
    "admin": "システム管理者",
}

# 役割 → 権限。画面・処理はこの権限名でチェックする
PERMS = {
    "viewer":   {"case.view"},
    "doctor":   {"case.view_own", "opinion.answer"},
    "clerk":    {"case.view", "case.edit", "case.create", "fee.edit", "delivery.edit",
                 "file.upload", "file.download", "opinion.request", "review.submit",
                 "doc.print", "csv.export", "import.scan", "stats.view"},
    "approver": {"case.view", "file.download", "approval.act", "doc.print", "stats.view",
                 "csv.export", "retention.dispose"},
    "admin":    {"*"},
}


class User(BaseModel):
    id = AutoField()
    login_id = CharField(unique=True)
    name = CharField()
    kana = CharField(default="")
    dept = CharField(default="")
    title = CharField(default="")          # 役職（帳票の署名欄などで使用）
    role = CharField(default="viewer")
    password_hash = CharField(default="")
    active = BooleanField(default=True)
    must_change_pw = BooleanField(default=False)
    failed_count = IntegerField(default=0)
    locked_until = DateTimeField(null=True)
    last_login = DateTimeField(null=True)
    created_at = DateTimeField(default=now)

    def can(self, perm):
        p = PERMS.get(self.role, set())
        return "*" in p or perm in p

    @property
    def role_label(self):
        return ROLES.get(self.role, self.role)


class Session(BaseModel):
    token = CharField(primary_key=True)
    user = ForeignKeyField(User, on_delete="CASCADE")
    csrf = CharField()
    created_at = DateTimeField(default=now)
    last_seen = DateTimeField(default=now)
    ip = CharField(default="")
    flash = TextField(default="")


# ---------------------------------------------------------------- マスタ
CATEGORY = {
    "disclosure": "開示請求",
    "correction": "訂正・利用停止等",
    "external": "外部照会",
}


class RequestType(BaseModel):
    """請求・照会の種別（設定で追加・変更可）"""
    id = AutoField()
    code = CharField(unique=True)
    name = CharField()
    category = CharField(default="disclosure")   # CATEGORY
    legal_basis = CharField(default="")           # 根拠（表示用・サンプル）
    needs_patient_consent = BooleanField(default=False)
    fee_applicable = BooleanField(default=True)
    approval_route = CharField(default="standard")  # ApprovalStep.route
    description = TextField(default="")
    sort = IntegerField(default=100)
    active = BooleanField(default=True)


class RequesterCategory(BaseModel):
    """請求者区分（本人・法定代理人・遺族・弁護士会…）と必要書類"""
    id = AutoField()
    code = CharField(unique=True)
    name = CharField()
    required_docs = TextField(default="")   # IdentityDocType.code をカンマ区切り
    is_organization = BooleanField(default=False)
    sort = IntegerField(default=100)
    active = BooleanField(default=True)

    def required_doc_codes(self):
        return [c.strip() for c in (self.required_docs or "").split(",") if c.strip()]


class IdentityDocType(BaseModel):
    """本人確認・資格確認書類の種類"""
    id = AutoField()
    code = CharField(unique=True)
    name = CharField()
    note = CharField(default="")
    sort = IntegerField(default=100)
    active = BooleanField(default=True)


class RecordType(BaseModel):
    """開示対象となる記録の種類（診療録・看護記録・検査結果・画像…）"""
    id = AutoField()
    code = CharField(unique=True)
    name = CharField()
    sort = IntegerField(default=100)
    active = BooleanField(default=True)


class Department(BaseModel):
    id = AutoField()
    code = CharField(unique=True)
    name = CharField()
    sort = IntegerField(default=100)
    active = BooleanField(default=True)


class DeliveryMethod(BaseModel):
    """交付方法（紙・電子媒体・パスワード付PDF・閲覧のみ・郵送…）"""
    id = AutoField()
    code = CharField(unique=True)
    name = CharField()
    is_electronic = BooleanField(default=False)
    sort = IntegerField(default=100)
    active = BooleanField(default=True)


DECISION_KIND = {"positive": "開示・応諾", "partial": "一部", "negative": "不開示・拒否",
                 "withdrawn": "取下げ", "other": "その他"}


class DecisionType(BaseModel):
    """決定区分。カテゴリごとに選択肢を出し分ける"""
    id = AutoField()
    code = CharField(unique=True)
    name = CharField()
    categories = CharField(default="disclosure")  # カンマ区切り CATEGORY
    kind = CharField(default="positive")           # DECISION_KIND（統計用）
    notice_template = CharField(default="")        # 既定の通知書様式 kind
    requires_reason = BooleanField(default=False)
    sort = IntegerField(default=100)
    active = BooleanField(default=True)


class ReasonType(BaseModel):
    """不開示・一部開示・拒否の理由（根拠）マスタ"""
    id = AutoField()
    code = CharField(unique=True)
    name = CharField()
    basis = CharField(default="")
    sort = IntegerField(default=100)
    active = BooleanField(default=True)


class Holiday(BaseModel):
    """休診日（営業日計算用）。祝日・年末年始は病院側で登録"""
    day = DateField(primary_key=True)
    name = CharField(default="")


class DeadlineRule(BaseModel):
    """対応期限ルール（版つき）"""
    id = AutoField()
    request_type = ForeignKeyField(RequestType, null=True, on_delete="SET NULL")  # null=全種別の既定
    days = IntegerField(default=14)
    day_basis = CharField(default="calendar")   # calendar / business
    warn_days = IntegerField(default=3)
    valid_from = DateField()
    valid_to = DateField(null=True)
    note = CharField(default="")
    created_at = DateTimeField(default=now)


class FeeSchedule(BaseModel):
    """料金表（版）"""
    id = AutoField()
    name = CharField()
    valid_from = DateField()
    valid_to = DateField(null=True)
    tax_note = CharField(default="税込")
    note = TextField(default="")
    is_sample = BooleanField(default=False)
    created_at = DateTimeField(default=now)


class FeeItem(BaseModel):
    id = AutoField()
    schedule = ForeignKeyField(FeeSchedule, backref="items", on_delete="CASCADE")
    code = CharField()
    name = CharField()
    unit = CharField(default="件")
    unit_price = IntegerField(default=0)
    # 自動数量の決め方: none / fixed1 / pages / copies / media / postage
    auto_qty = CharField(default="none")
    free_qty = IntegerField(default=0)      # 例：○枚まで基本料に含む
    sort = IntegerField(default=100)


class ApprovalStep(BaseModel):
    """承認フロー定義。route 単位で段階を並べる"""
    id = AutoField()
    route = CharField(default="standard")
    step_no = IntegerField()
    name = CharField()
    role = CharField(default="approver")
    user = ForeignKeyField(User, null=True, on_delete="SET NULL")  # 指定時はこの人のみ


class DocTemplate(BaseModel):
    """帳票様式（版つき）。本文は Jinja2（サンドボックス）"""
    id = AutoField()
    kind = CharField()
    name = CharField()
    version = IntegerField(default=1)
    body = TextField()
    valid_from = DateField()
    valid_to = DateField(null=True)
    active = BooleanField(default=True)
    created_by = CharField(default="")
    created_at = DateTimeField(default=now)
    change_note = CharField(default="")


# ---------------------------------------------------------------- 案件
STATUS = {
    "received": "受付",
    "pending_docs": "補正待ち",
    "reviewing": "審査中",
    "approving": "承認待ち",
    "decided": "決定済",
    "delivered": "交付済",
    "closed": "完了",
    "withdrawn": "取下げ",
}
OPEN_STATUSES = ("received", "pending_docs", "reviewing", "approving", "decided")


class Case(BaseModel):
    id = AutoField()
    receipt_no = CharField(unique=True)
    request_type = ForeignKeyField(RequestType)
    status = CharField(default="received")
    received_at = DateField(default=dt.date.today)
    received_via = CharField(default="窓口")   # 窓口 / 郵送 / FAX / その他
    received_by = ForeignKeyField(User, null=True, on_delete="SET NULL", backref="+")
    assigned_to = ForeignKeyField(User, null=True, on_delete="SET NULL", backref="+")
    doctor = ForeignKeyField(User, null=True, on_delete="SET NULL", backref="+")

    # 患者
    patient_id = CharField(default="")
    patient_name = CharField(default="")
    patient_kana = CharField(default="")
    patient_birth = DateField(null=True)
    patient_deceased = BooleanField(default=False)

    # 請求者
    requester_category = ForeignKeyField(RequesterCategory)
    requester_name = CharField(default="")
    requester_kana = CharField(default="")
    requester_org = CharField(default="")
    requester_relation = CharField(default="")
    requester_zip = CharField(default="")
    requester_address = CharField(default="")
    requester_phone = CharField(default="")
    requester_email = CharField(default="")
    purpose = TextField(default="")

    # 外部照会の情報
    ext_doc_no = CharField(default="")          # 照会文書番号
    ext_doc_date = DateField(null=True)
    ext_due_date = DateField(null=True)         # 先方指定の回答期限
    patient_consent = CharField(default="")     # 同意書の有無・内容

    # 開示範囲
    scope_from = DateField(null=True)
    scope_to = DateField(null=True)
    scope_departments = TextField(default="")   # Department.code カンマ区切り
    scope_records = TextField(default="")       # RecordType.code カンマ区切り
    scope_note = TextField(default="")
    delivery_method = ForeignKeyField(DeliveryMethod, null=True, on_delete="SET NULL")

    # 期限
    due_date = DateField(null=True)
    deadline_rule = ForeignKeyField(DeadlineRule, null=True, on_delete="SET NULL")
    due_note = TextField(default="")            # 延長・停止の記録（履歴は Event に）

    # 決定
    proposed_decision = ForeignKeyField(DecisionType, null=True, on_delete="SET NULL", backref="+")
    decision = ForeignKeyField(DecisionType, null=True, on_delete="SET NULL", backref="+")
    decision_reasons = TextField(default="")    # ReasonType.code カンマ区切り
    decision_note = TextField(default="")       # 決定理由・判断根拠（自由記述）
    decided_at = DateField(null=True)
    approval_route = CharField(default="")

    # 手数料
    fee_schedule = ForeignKeyField(FeeSchedule, null=True, on_delete="SET NULL")
    page_count = IntegerField(default=0)
    copy_count = IntegerField(default=0)        # 画像フィルム等
    media_count = IntegerField(default=0)
    postage_count = IntegerField(default=0)
    fee_total = IntegerField(default=0)
    fee_exempt = BooleanField(default=False)
    fee_exempt_reason = CharField(default="")
    invoice_no = CharField(default="")
    invoiced_at = DateField(null=True)
    paid_at = DateField(null=True)
    paid_amount = IntegerField(default=0)
    pay_method = CharField(default="")
    receipt_doc_no = CharField(default="")      # 領収書番号

    closed_at = DateField(null=True)
    notes = TextField(default="")
    created_at = DateTimeField(default=now)
    updated_at = DateTimeField(default=now)

    @property
    def status_label(self):
        return STATUS.get(self.status, self.status)

    @property
    def is_open(self):
        return self.status in OPEN_STATUSES

    def effective_due(self):
        """ダッシュボード用：院内期限と先方期限の早いほう"""
        ds = [d for d in (self.due_date, self.ext_due_date) if d]
        return min(ds) if ds else None


class IdentityCheck(BaseModel):
    id = AutoField()
    case = ForeignKeyField(Case, backref="identity_checks", on_delete="CASCADE")
    doc_type = ForeignKeyField(IdentityDocType)
    status = CharField(default="pending")      # pending / ok / ng / na
    method = CharField(default="")             # 原本確認 / 写し受領 / 原本預かり
    doc_detail = CharField(default="")         # 書類の記号等（番号そのものは控えない運用を推奨）
    checked_by = ForeignKeyField(User, null=True, on_delete="SET NULL")
    checked_at = DateTimeField(null=True)
    note = CharField(default="")


FILE_KIND = {
    "identity": "本人確認・資格書類",
    "request": "請求書・照会文書",
    "source": "開示資料（原本）",
    "delivered": "交付資料",
    "internal": "院内資料",
    "notice": "通知・回答文書",
}


class Attachment(BaseModel):
    id = AutoField()
    case = ForeignKeyField(Case, null=True, backref="attachments", on_delete="CASCADE")
    kind = CharField(default="internal")
    original_name = CharField()
    stored_name = CharField(default="")
    mime = CharField(default="application/octet-stream")
    size = IntegerField(default=0)
    sha256 = CharField(default="")
    page_count = IntegerField(default=0)
    description = CharField(default="")
    source = CharField(default="upload")       # upload / import / encrypt
    parent = ForeignKeyField("self", null=True, on_delete="SET NULL", backref="derived")
    encrypted = BooleanField(default=False)
    uploaded_by = ForeignKeyField(User, null=True, on_delete="SET NULL")
    uploaded_at = DateTimeField(default=now)
    retention_until = DateField(null=True)
    disposed_at = DateTimeField(null=True)
    disposed_by = ForeignKeyField(User, null=True, on_delete="SET NULL", backref="+")
    dispose_reason = CharField(default="")
    last_verified_at = DateTimeField(null=True)
    last_verify_ok = BooleanField(null=True)

    @property
    def kind_label(self):
        return FILE_KIND.get(self.kind, self.kind)


class DoctorOpinion(BaseModel):
    id = AutoField()
    case = ForeignKeyField(Case, backref="opinions", on_delete="CASCADE")
    doctor = ForeignKeyField(User, on_delete="CASCADE")
    requested_by = ForeignKeyField(User, null=True, on_delete="SET NULL", backref="+")
    requested_at = DateTimeField(default=now)
    question = TextField(default="")
    reply_due = DateField(null=True)
    opinion = CharField(default="")            # ok / partial / ng / other
    comment = TextField(default="")
    excluded_parts = TextField(default="")     # 開示を控えるべき箇所
    answered_at = DateTimeField(null=True)


OPINION = {"ok": "開示して差し支えない", "partial": "一部について開示を控えるべき",
           "ng": "開示を控えるべき", "other": "その他（コメント参照）"}


class Approval(BaseModel):
    id = AutoField()
    case = ForeignKeyField(Case, backref="approvals", on_delete="CASCADE")
    round = IntegerField(default=1)            # 差戻し後の再申請で増える
    step_no = IntegerField()
    step_name = CharField()
    role = CharField(default="approver")
    user_required = ForeignKeyField(User, null=True, on_delete="SET NULL", backref="+")
    result = CharField(default="pending")      # pending / approved / returned
    acted_by = ForeignKeyField(User, null=True, on_delete="SET NULL", backref="+")
    acted_at = DateTimeField(null=True)
    comment = TextField(default="")
    snapshot = TextField(default="")           # 申請時点の決定案（JSON）


class FeeLine(BaseModel):
    id = AutoField()
    case = ForeignKeyField(Case, backref="fee_lines", on_delete="CASCADE")
    item_code = CharField()
    name = CharField()
    unit = CharField(default="")
    unit_price = IntegerField(default=0)
    qty = IntegerField(default=0)
    amount = IntegerField(default=0)
    sort = IntegerField(default=100)


class Delivery(BaseModel):
    id = AutoField()
    case = ForeignKeyField(Case, backref="deliveries", on_delete="CASCADE")
    delivered_at = DateTimeField()
    method = ForeignKeyField(DeliveryMethod, null=True, on_delete="SET NULL")
    recipient_name = CharField(default="")
    recipient_relation = CharField(default="")
    recipient_verified = CharField(default="")   # 受取時の本人確認方法
    items_text = TextField(default="")            # 交付資料の内訳（紙の場合など）
    page_count = IntegerField(default=0)
    tracking_no = CharField(default="")           # 郵送時の追跡番号
    password_channel = CharField(default="")      # パスワードの伝達方法
    delivered_by = ForeignKeyField(User, null=True, on_delete="SET NULL")
    note = TextField(default="")
    created_at = DateTimeField(default=now)


class DeliveryItem(BaseModel):
    """交付した電子ファイルと、交付時点のハッシュ値のスナップショット"""
    id = AutoField()
    delivery = ForeignKeyField(Delivery, backref="items", on_delete="CASCADE")
    attachment = ForeignKeyField(Attachment, null=True, on_delete="SET NULL")
    file_name = CharField()
    sha256 = CharField()
    size = IntegerField(default=0)


class PreDeliveryCheck(BaseModel):
    """交付前ダブルチェック（作成者と別の職員が確認）"""
    id = AutoField()
    case = ForeignKeyField(Case, backref="checks", on_delete="CASCADE")
    checked_by = ForeignKeyField(User, on_delete="CASCADE")
    checked_at = DateTimeField(default=now)
    items = TextField(default="")   # JSON: {項目: true/false}
    all_ok = BooleanField(default=False)
    note = TextField(default="")

    def item_dict(self):
        try:
            return json.loads(self.items or "{}")
        except ValueError:
            return {}


class Event(BaseModel):
    """案件の経過記録（タイムライン）"""
    id = AutoField()
    case = ForeignKeyField(Case, backref="events", on_delete="CASCADE")
    at = DateTimeField(default=now)
    user = ForeignKeyField(User, null=True, on_delete="SET NULL")
    action = CharField()
    detail = TextField(default="")


class DisposalLog(BaseModel):
    """保管期限後の削除・廃棄記録。ファイル実体を消しても記録は残す"""
    id = AutoField()
    attachment_id = IntegerField()
    case_receipt_no = CharField(default="")
    file_name = CharField()
    sha256 = CharField(default="")
    size = IntegerField(default=0)
    retention_until = DateField(null=True)
    disposed_at = DateTimeField(default=now)
    disposed_by = ForeignKeyField(User, null=True, on_delete="SET NULL")
    method = CharField(default="電子データ削除")
    reason = CharField(default="")


class AuditLog(BaseModel):
    """監査ログ。前レコードのハッシュを連結したハッシュチェーンで改ざんを検知できる"""
    id = AutoField()
    at = DateTimeField(default=now)
    user_id = IntegerField(null=True)
    user_name = CharField(default="")
    ip = CharField(default="")
    action = CharField()         # view / create / update / delete / login / export / download …
    target = CharField(default="")
    target_id = CharField(default="")
    detail = TextField(default="")
    prev_hash = CharField(default="")
    hash = CharField(default="")


ALL_MODELS = [Setting, User, Session, RequestType, RequesterCategory, IdentityDocType,
              RecordType, Department, DeliveryMethod, DecisionType, ReasonType, Holiday,
              DeadlineRule, FeeSchedule, FeeItem, ApprovalStep, DocTemplate, Case,
              IdentityCheck, Attachment, DoctorOpinion, Approval, FeeLine, Delivery,
              DeliveryItem, PreDeliveryCheck, Event, DisposalLog, AuditLog]


def init_db(path=None):
    config.ensure_dirs()
    db.init(str(path or config.DB_PATH))
    db.connect(reuse_if_open=True)
    db.create_tables(ALL_MODELS, safe=True)
    return db
