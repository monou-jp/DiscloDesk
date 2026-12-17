# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""初期マスタ（サンプル）とデモデータの投入

初期マスタの数値（期限日数・料金・祝日など）はすべて「サンプル」。
導入時に院内規程・最新の法令・通知を確認して変更すること。
"""
import datetime as dt
import random

from . import config, settings, logic, files
from .default_templates import TEMPLATES
from .docs import DOC_KINDS
from .models import (db, ALL_MODELS, User, RequestType, RequesterCategory, IdentityDocType,
                     RecordType, Department, DeliveryMethod, DecisionType, ReasonType, Holiday,
                     DeadlineRule, FeeSchedule, FeeItem, ApprovalStep, DocTemplate, Case,
                     IdentityCheck, DoctorOpinion, Approval, Delivery, DeliveryItem,
                     PreDeliveryCheck, now)
from .security import hash_password, audit

SAMPLE = "【サンプル】"


def seed_masters():
    """マスタが空のときだけ投入（既存データは上書きしない）"""
    if RequestType.select().exists():
        return False
    with db.atomic():
        for i, (code, name, note) in enumerate([
            ("ID_PHOTO", "顔写真付き本人確認書類", "運転免許証・マイナンバーカード（表面）・旅券等。番号は控えない"),
            ("ID_OTHER", "その他の本人確認書類（2点）", "保険証の資格情報・年金手帳等"),
            ("POA", "委任状", "患者本人の自署・押印"),
            ("LEGAL_REP", "法定代理権を証する書類", "戸籍謄本（親権者）・登記事項証明書（成年後見人）等"),
            ("KOSEKI", "遺族関係を証する書類", "戸籍謄本等"),
            ("DEATH", "死亡の事実を確認できる書類", "院内記録で確認できれば省略可"),
            ("CONSENT", "患者本人（または遺族）の同意書", "外部照会で必要な場合"),
            ("REQ_DOC", "照会文書・嘱託書・申出書", "原本を受領"),
            ("ORG_ID", "照会機関・担当者の確認", "身分証・名刺・電話での照会元確認等"),
        ]):
            IdentityDocType.create(code=code, name=name, note=note, sort=(i + 1) * 10)

        for i, (code, name, docs, org) in enumerate([
            ("SELF", "患者本人", "ID_PHOTO", False),
            ("LEGAL", "法定代理人（親権者・成年後見人等）", "ID_PHOTO,LEGAL_REP", False),
            ("AGENT", "任意代理人（本人の委任を受けた者）", "ID_PHOTO,POA", False),
            ("BEREAVED", "遺族", "ID_PHOTO,KOSEKI,DEATH", False),
            ("BAR", "弁護士会", "REQ_DOC", True),
            ("LAWYER", "弁護士（代理人として）", "ID_PHOTO,POA", False),
            ("POLICE", "警察・検察", "REQ_DOC,ORG_ID", True),
            ("COURT", "裁判所", "REQ_DOC", True),
            ("INSURER", "保険会社・共済", "REQ_DOC,CONSENT,ORG_ID", True),
            ("GOV", "行政機関（市町村・労基署等）", "REQ_DOC,ORG_ID", True),
            ("OTHER_ORG", "その他の機関", "REQ_DOC", True),
        ]):
            RequesterCategory.create(code=code, name=name, required_docs=docs,
                                     is_organization=org, sort=(i + 1) * 10)

        for i, (code, name, cat, basis, consent, fee, route) in enumerate([
            ("DISC", "診療情報の開示請求", "disclosure", "個人情報保護法・厚労省指針（サンプル）", False, True, "standard"),
            ("DISC_BEREAVED", "遺族からの診療情報提供請求", "disclosure", "厚労省「診療情報の提供等に関する指針」（サンプル）", False, True, "standard"),
            ("CORR", "訂正・追加・削除の請求", "correction", "個人情報保護法（サンプル）", False, False, "standard"),
            ("STOP", "利用停止・消去・第三者提供停止の請求", "correction", "個人情報保護法（サンプル）", False, False, "standard"),
            ("EXT_BAR", "弁護士会照会", "external", "弁護士法第23条の2（サンプル）", False, True, "external"),
            ("EXT_POLICE", "捜査関係事項照会", "external", "刑事訴訟法第197条第2項（サンプル）", False, False, "external"),
            ("EXT_COURT", "裁判所の文書送付嘱託", "external", "民事訴訟法第226条（サンプル）", False, True, "external"),
            ("EXT_PRESERVE", "証拠保全", "external", "民事訴訟法第234条（サンプル）", False, False, "simple"),
            ("EXT_INS", "保険会社等からの照会（同意書付き）", "external", "本人同意に基づく提供", True, True, "external"),
            ("EXT_GOV", "行政機関からの照会", "external", "各法令による（サンプル）", False, False, "external"),
        ]):
            RequestType.create(code=code, name=name, category=cat, legal_basis=basis,
                               needs_patient_consent=consent, fee_applicable=fee,
                               approval_route=route, sort=(i + 1) * 10)

        for i, name in enumerate(["診療録（医師記録）", "看護記録", "検査結果", "画像（X線・CT・MRI等）",
                                  "処方・注射記録", "手術・麻酔記録", "退院時要約", "紹介状・診療情報提供書",
                                  "同意書・説明書", "リハビリテーション記録", "その他"]):
            RecordType.create(code=f"R{i + 1:02d}", name=name, sort=(i + 1) * 10)

        for i, name in enumerate(["内科", "外科", "整形外科", "小児科", "産婦人科", "眼科", "皮膚科",
                                  "泌尿器科", "救急科", "リハビリテーション科"]):
            Department.create(code=f"D{i + 1:02d}", name=name, sort=(i + 1) * 10)

        for i, (code, name, el) in enumerate([
            ("PAPER", "紙（写し）を窓口で交付", False),
            ("POST", "紙（写し）を郵送", False),
            ("MEDIA", "電子データ（CD-R/DVD）を交付", True),
            ("PDF_PW", "パスワード付PDF（媒体で交付・パスワード別送）", True),
            ("VIEW", "閲覧のみ", False),
            ("REPLY", "回答書を送付（外部照会）", False),
        ]):
            DeliveryMethod.create(code=code, name=name, is_electronic=el, sort=(i + 1) * 10)

        for i, (code, name, cats, kind, tpl, req) in enumerate([
            ("DISCLOSE", "全部開示", "disclosure", "positive", "notice_disclose", False),
            ("PARTIAL", "一部開示", "disclosure", "partial", "notice_partial", True),
            ("NONDISCLOSE", "不開示", "disclosure", "negative", "notice_nondisclose", True),
            ("NOT_EXIST", "不開示（記録が存在しない）", "disclosure", "negative", "notice_nondisclose", True),
            ("CORRECT", "訂正等を行う", "correction", "positive", "notice_correction", False),
            ("CORRECT_PART", "一部について訂正等を行う", "correction", "partial", "notice_correction", True),
            ("NO_CORRECT", "訂正等を行わない", "correction", "negative", "notice_correction", True),
            ("ANSWER", "回答する", "external", "positive", "ext_reply", False),
            ("ANSWER_PART", "一部回答する", "external", "partial", "ext_reply", True),
            ("REFUSE", "回答しない", "external", "negative", "ext_reply", True),
        ]):
            DecisionType.create(code=code, name=name, categories=cats, kind=kind,
                                notice_template=tpl, requires_reason=req, sort=(i + 1) * 10)

        for i, (code, name, basis) in enumerate([
            ("R_HARM", "本人または第三者の生命・身体・財産その他の権利利益を害するおそれがある",
             "個人情報保護法の不開示事由（条番号は最新法令で確認）"),
            ("R_MENTAL", "本人の心身の状況を著しく損なうおそれがある",
             "厚労省「診療情報の提供等に関する指針」（サンプル）"),
            ("R_BUSINESS", "当院の業務の適正な実施に著しい支障を及ぼすおそれがある",
             "個人情報保護法の不開示事由（条番号は最新法令で確認）"),
            ("R_LAW", "他の法令に違反することとなる", "個人情報保護法の不開示事由（条番号は最新法令で確認）"),
            ("R_THIRD", "第三者の個人情報が含まれる（該当部分）", "院内規程（サンプル）"),
            ("R_NOTEXIST", "対象となる記録が存在しない（保存期間経過等）", ""),
            ("R_QUALIFY", "請求者の資格（本人・代理人・遺族）が確認できない", "院内規程（サンプル）"),
            ("R_NOCONSENT", "患者本人の同意が確認できない", "院内規程（サンプル）"),
            ("R_OTHER", "その他（備考に記載）", ""),
        ]):
            ReasonType.create(code=code, name=name, basis=basis, sort=(i + 1) * 10)

        start = dt.date(2020, 1, 1)
        DeadlineRule.create(request_type=None, days=14, day_basis="calendar", warn_days=3,
                            valid_from=start, note=SAMPLE + "院内規程の例。法令で日数が定められているわけではない")
        for code, days, basis in [("EXT_PRESERVE", 0, "calendar"), ("EXT_POLICE", 10, "business"),
                                  ("CORR", 30, "calendar"), ("STOP", 30, "calendar")]:
            DeadlineRule.create(request_type=RequestType.get(RequestType.code == code), days=days,
                                day_basis=basis, warn_days=3 if days else 0, valid_from=start,
                                note=SAMPLE + "院内規程の例")

        fs = FeeSchedule.create(name=SAMPLE + "開示手数料表（院内規程に合わせて変更）", valid_from=start,
                                is_sample=True,
                                note="金額はすべて動作確認用のサンプルです。実際の料金は院内規程で定め、"
                                     "実費を勘案した合理的な額とする必要があります。")
        for i, (code, name, unit, price, auto, free) in enumerate([
            ("BASE", "開示基本手数料", "件", 1000, "fixed1", 0),
            ("COPY", "写し作成（白黒）", "枚", 10, "pages", 0),
            ("IMAGE_MEDIA", "画像・電子データ媒体作成", "枚", 500, "media", 0),
            ("FILM", "フィルム複写", "枚", 1000, "copies", 0),
            ("POST", "郵送料（実費）", "通", 600, "postage", 0),
            ("EXPLAIN", "医師による説明（30分）", "回", 3000, "none", 0),
            ("EXT_REPLY", "照会回答書作成", "件", 3000, "none", 0),
        ]):
            FeeItem.create(schedule=fs, code=code, name=name, unit=unit, unit_price=price,
                           auto_qty=auto, free_qty=free, sort=(i + 1) * 10)

        for route, steps in {
            "standard": [("診療情報管理室 確認", "approver"), ("開示審査責任者 決裁", "approver")],
            "external": [("診療情報管理室 確認", "approver"), ("事務部長 決裁", "approver")],
            "simple": [("責任者 決裁", "approver")],
        }.items():
            for n, (name, role) in enumerate(steps, start=1):
                ApprovalStep.create(route=route, step_no=n, name=name, role=role)

        # 祝日（サンプル）：内閣府の公表を確認のうえ CSV で取り込み直すこと
        for d, name in [
            ("2026-01-01", "元日"), ("2026-01-02", "年始休診"), ("2026-01-03", "年始休診"),
            ("2026-01-12", "成人の日"), ("2026-02-11", "建国記念の日"), ("2026-02-23", "天皇誕生日"),
            ("2026-03-20", "春分の日"), ("2026-04-29", "昭和の日"), ("2026-05-04", "みどりの日"),
            ("2026-05-05", "こどもの日"), ("2026-05-06", "振替休日"), ("2026-07-20", "海の日"),
            ("2026-08-11", "山の日"), ("2026-09-21", "敬老の日"), ("2026-09-22", "国民の休日"),
            ("2026-09-23", "秋分の日"), ("2026-10-12", "スポーツの日"), ("2026-11-03", "文化の日"),
            ("2026-11-23", "勤労感謝の日"), ("2026-12-29", "年末休診"), ("2026-12-30", "年末休診"),
            ("2026-12-31", "年末休診"), ("2027-01-01", "元日"), ("2027-01-02", "年始休診"),
            ("2027-01-03", "年始休診"), ("2027-01-11", "成人の日"), ("2027-02-11", "建国記念の日"),
            ("2027-02-23", "天皇誕生日"), ("2027-03-22", "振替休日（要確認）"),
            ("2027-04-29", "昭和の日"), ("2027-05-03", "憲法記念日"), ("2027-05-04", "みどりの日"),
            ("2027-05-05", "こどもの日"),
        ]:
            Holiday.create(day=dt.date.fromisoformat(d), name=name + "（サンプル）")

        seed_templates()
    return True


def seed_templates(created_by="system"):
    for kind, (name, body) in TEMPLATES.items():
        if not DocTemplate.select().where(DocTemplate.kind == kind).exists():
            DocTemplate.create(kind=kind, name=name, body=body.strip(), version=1,
                               valid_from=dt.date(2020, 1, 1), created_by=created_by,
                               change_note="初期様式（サンプル）")
    assert set(TEMPLATES) <= set(DOC_KINDS)


# ---------------------------------------------------------------- デモデータ
DEMO_PASSWORD = "Demo-1234"

DEMO_USERS = [
    ("admin", "情報 太郎", "システム管理者", "情報システム室", "admin"),
    ("jimu1", "医事 花子", "主任", "医事課 診療情報管理室", "clerk"),
    ("jimu2", "受付 次郎", "", "医事課", "clerk"),
    ("dr_naika", "内科 一郎", "内科部長", "内科", "doctor"),
    ("dr_geka", "外科 恵子", "医長", "外科", "doctor"),
    ("dr_ortho", "整形 健", "医師", "整形外科", "doctor"),
    ("kanri", "管理 和子", "診療情報管理室長", "診療情報管理室", "approver"),
    ("fukuin", "審査 正", "副院長（開示審査責任者）", "院長室", "approver"),
    ("jimucho", "事務 長雄", "事務部長", "事務部", "approver"),
    ("etsuran", "閲覧 さくら", "", "地域連携室", "viewer"),
]

PATIENTS = [
    ("P000123", "山本 一郎", "ヤマモト イチロウ", "1958-04-12"),
    ("P000456", "佐々木 美和", "ササキ ミワ", "1985-11-02"),
    ("P001789", "中村 翔太", "ナカムラ ショウタ", "2015-06-21"),
    ("P002034", "小林 トメ", "コバヤシ トメ", "1932-01-30"),
    ("P002567", "加藤 誠", "カトウ マコト", "1970-08-08"),
    ("P003111", "吉田 さおり", "ヨシダ サオリ", "1992-03-15"),
    ("P003842", "松本 勇", "マツモト イサム", "1949-12-24"),
    ("P004205", "井上 陽菜", "イノウエ ヒナ", "2008-09-09"),
    ("P004960", "木村 浩二", "キムラ コウジ", "1965-05-05"),
    ("P005318", "林 千代子", "ハヤシ チヨコ", "1940-07-17"),
    ("P005777", "清水 拓也", "シミズ タクヤ", "1988-02-28"),
    ("P006020", "森 由美子", "モリ ユミコ", "1977-10-10"),
]


def tiny_pdf(lines, pages=1):
    """依存ライブラリなしでダミーPDFを作る（ASCII テキストのみ）"""
    objs = []
    kids = []
    font_id = 3
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(None)  # pages placeholder
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for pno in range(pages):
        text = "BT /F1 14 Tf 60 780 Td 18 TL "
        for ln in lines + [f"page {pno + 1} / {pages}"]:
            safe = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            text += f"({safe}) Tj T* "
        text += "ET"
        stream = text.encode("latin-1", "replace")
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        content_id = len(objs)
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>" % (font_id, content_id))
        kids.append(len(objs))
    objs[1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def _write_tmp_pdf(name, lines, pages):
    p = config.DATA_DIR / name
    p.write_bytes(tiny_pdf(lines, pages))
    return p


def seed_demo(today=None, rnd_seed=20261020):
    """デモデータ一式。既存データを消して作り直す前提（reset_all の後に呼ぶ）"""
    rnd = random.Random(rnd_seed)
    today = today or dt.date.today()
    seed_masters()
    settings.set("hospital_name", "門王デモ総合病院")
    settings.set("hospital_address", "兵庫県デモ市サンプル町1-2-3")
    settings.set("hospital_zip", "000-0000")
    settings.set("hospital_phone", "000-000-0000")
    settings.set("hospital_director", "院長　デモ 院長")
    settings.set("setup_done", "1")

    users = {}
    for lid, name, title, dept, role in DEMO_USERS:
        users[lid] = User.create(login_id=lid, name=name, title=title, dept=dept, role=role,
                                 password_hash=hash_password(DEMO_PASSWORD))
    # 開示審査責任者の段は副院長を指名（個人指定の例）
    ApprovalStep.update(user=users["fukuin"]).where(
        (ApprovalStep.route == "standard") & (ApprovalStep.step_no == 2)).execute()
    ApprovalStep.update(user=users["jimucho"]).where(
        (ApprovalStep.route == "external") & (ApprovalStep.step_no == 2)).execute()

    rt = {r.code: r for r in RequestType.select()}
    rc = {r.code: r for r in RequesterCategory.select()}
    dm = {r.code: r for r in DeliveryMethod.select()}
    dtp = {r.code: r for r in DecisionType.select()}
    idt = {r.code: r for r in IdentityDocType.select()}
    doctors = [users["dr_naika"], users["dr_geka"], users["dr_ortho"]]
    clerks = [users["jimu1"], users["jimu2"]]

    scenarios = []
    # (日数前, 種別, 請求者区分, 関係, 最終段階, 決定, 交付方法, 請求者名, 所属)
    base = [
        (400, "DISC", "SELF", "本人", "closed", "DISCLOSE", "PAPER", None, ""),
        (380, "DISC", "AGENT", "長男", "closed", "DISCLOSE", "POST", "山本 健太", ""),
        (360, "EXT_BAR", "BAR", "", "closed", "ANSWER", "REPLY", "○○弁護士会 会長", "○○弁護士会"),
        (340, "DISC_BEREAVED", "BEREAVED", "長女", "closed", "PARTIAL", "PAPER", "小林 久美", ""),
        (320, "EXT_POLICE", "POLICE", "", "closed", "ANSWER", "REPLY", "捜査第一課 課長", "○○警察署"),
        (300, "DISC", "SELF", "本人", "closed", "DISCLOSE", "MEDIA", None, ""),
        (280, "EXT_INS", "INSURER", "", "closed", "ANSWER", "REPLY", "損害調査部 担当者", "デモ損害保険株式会社"),
        (260, "CORR", "SELF", "本人", "closed", "NO_CORRECT", "REPLY", None, ""),
        (240, "DISC", "LEGAL", "母（親権者）", "closed", "DISCLOSE", "PAPER", "中村 恵", ""),
        (220, "EXT_COURT", "COURT", "", "closed", "ANSWER", "REPLY", "民事部 裁判所書記官", "○○地方裁判所"),
        (200, "DISC", "SELF", "本人", "withdrawn", None, "PAPER", None, ""),
        (180, "DISC", "AGENT", "妻", "closed", "NONDISCLOSE", "PAPER", "松本 和代", ""),
        (150, "EXT_BAR", "BAR", "", "closed", "ANSWER_PART", "REPLY", "△△弁護士会 会長", "△△弁護士会"),
        (120, "DISC", "SELF", "本人", "closed", "DISCLOSE", "PDF_PW", None, ""),
        (95, "EXT_PRESERVE", "COURT", "", "closed", "ANSWER", "MEDIA", "裁判官", "○○地方裁判所"),
        (70, "DISC", "SELF", "本人", "delivered", "DISCLOSE", "MEDIA", None, ""),
        (45, "EXT_INS", "INSURER", "", "delivered", "ANSWER", "REPLY", "保険金部", "デモ生命保険相互会社"),
        (30, "DISC_BEREAVED", "BEREAVED", "妻", "decided", "PARTIAL", "PAPER", "林 正男", ""),
        (25, "DISC", "SELF", "本人", "approving", "DISCLOSE", "PDF_PW", None, ""),
        (21, "EXT_BAR", "BAR", "", "reviewing", None, "REPLY", "□□弁護士会 会長", "□□弁護士会"),
        (18, "DISC", "AGENT", "夫", "reviewing", None, "PAPER", "森 隆", ""),
        (16, "STOP", "SELF", "本人", "reviewing", None, "REPLY", None, ""),
        (12, "EXT_POLICE", "POLICE", "", "approving", "ANSWER", "REPLY", "生活安全課 課長", "○○警察署"),
        (9, "DISC", "SELF", "本人", "pending_docs", None, "PAPER", None, ""),
        (6, "DISC", "LEGAL", "成年後見人", "received", None, "POST", "後見 太一", ""),
        (4, "EXT_COURT", "COURT", "", "received", None, "REPLY", "民事部 裁判所書記官", "○○地方裁判所"),
        (2, "DISC", "SELF", "本人", "received", None, "MEDIA", None, ""),
        (1, "EXT_INS", "INSURER", "", "received", None, "REPLY", "医療調査室", "デモ共済連合会"),
        (0, "DISC", "AGENT", "長女", "received", None, "PAPER", "佐々木 彩", ""),
    ]
    scenarios = base

    for idx, (ago, rtc, rcc, rel, stage, dec, dmc, rname, org) in enumerate(scenarios):
        received = today - dt.timedelta(days=ago)
        p = PATIENTS[idx % len(PATIENTS)]
        r_type = rt[rtc]
        clerk = clerks[idx % 2]
        doctor = doctors[idx % 3]
        c = Case(
            receipt_no=logic.next_receipt_no(received, r_type), request_type=r_type,
            received_at=received, received_via=("窓口" if r_type.category != "external" else rnd.choice(["郵送", "郵送", "FAX"])),
            received_by=clerk, assigned_to=clerk, doctor=doctor,
            patient_id=p[0], patient_name=p[1], patient_kana=p[2],
            patient_birth=dt.date.fromisoformat(p[3]), patient_deceased=(rcc == "BEREAVED"),
            requester_category=rc[rcc], requester_name=rname or p[1], requester_org=org,
            requester_relation=rel, requester_zip="000-0000",
            requester_address="兵庫県デモ市サンプル町" + str(rnd.randint(1, 9)) + "-" + str(rnd.randint(1, 30)),
            requester_phone="000-0000-" + f"{rnd.randint(0, 9999):04d}",
            purpose=rnd.choice(["自身の治療経過を確認するため", "他院受診の参考とするため",
                                "保険金請求のため", "経過について説明を受けたい", "訴訟準備のため", ""]),
            scope_from=received - dt.timedelta(days=rnd.randint(200, 900)), scope_to=received - dt.timedelta(days=rnd.randint(1, 60)),
            scope_departments=rnd.choice(["D01", "D02", "D03", "D01,D09"]),
            scope_records=rnd.choice(["R01,R02,R03", "R01", "R01,R04", "R01,R02,R03,R04,R07"]),
            delivery_method=dm[dmc],
        )
        if r_type.category == "external":
            c.ext_doc_no = f"第{rnd.randint(100, 999)}号"
            c.ext_doc_date = received - dt.timedelta(days=rnd.randint(2, 6))
            c.ext_due_date = received + dt.timedelta(days=rnd.choice([0, 10, 14, 21]) if rtc != "EXT_PRESERVE" else 0)
            c.purpose = ""
            if r_type.needs_patient_consent:
                c.patient_consent = "患者本人署名の同意書（写し）添付"
        if r_type.category == "correction":
            c.scope_note = "既往歴欄の記載内容（喫煙歴）について訂正を求めるもの" if rtc == "CORR" else \
                "当院から第三者への提供の停止を求めるもの"
        due, rule = logic.compute_due(c)
        c.due_date, c.deadline_rule = due, rule
        c.save()
        logic.log_event(c, clerk, "受付", f"{r_type.name}を受付（{c.received_via}）")
        audit(clerk, "create", "case", c.id, c.receipt_no)

        # 本人確認
        req_docs = rc[rcc].required_doc_codes()
        for code in req_docs:
            ic = IdentityCheck.create(case=c, doc_type=idt[code])
            if stage == "pending_docs" and code != "ID_PHOTO":
                ic.status = "ng"
                ic.note = "委任状に患者本人の署名なし。再提出を依頼"
            else:
                ic.status = "ok"
                ic.method = "原本確認" if code in ("ID_PHOTO", "ORG_ID") else "原本受領"
            ic.checked_by = clerk
            ic.checked_at = dt.datetime.combine(received, dt.time(10, rnd.randint(0, 59)))
            ic.save()
        if stage == "pending_docs":
            c.status = "pending_docs"
            c.save()
            logic.log_event(c, clerk, "補正依頼", "委任状の不備のため再提出を依頼（電話・文書）")
            continue
        if stage == "received":
            continue

        # 主治医意見照会
        c.status = "reviewing"
        if r_type.category != "correction" or True:
            op = DoctorOpinion.create(case=c, doctor=doctor, requested_by=clerk,
                                      requested_at=dt.datetime.combine(received + dt.timedelta(days=1), dt.time(9, 30)),
                                      question="開示可否および開示を控えるべき箇所の有無についてご意見をお願いします",
                                      reply_due=received + dt.timedelta(days=5))
            logic.log_event(c, clerk, "主治医意見照会", f"{doctor.name} 医師へ照会")
            if stage != "reviewing" or idx % 2 == 0:
                if dec in ("PARTIAL", "ANSWER_PART"):
                    op.opinion, op.excluded_parts = "partial", "看護記録中の家族（第三者）に関する記載部分"
                    op.comment = "第三者情報を含む箇所はマスキングのうえ開示が望ましい"
                elif dec in ("NONDISCLOSE",):
                    op.opinion = "ng"
                    op.comment = "精神状態に関する記載について、開示により本人の心身に重大な影響が懸念される"
                else:
                    op.opinion, op.comment = "ok", "特に支障なし"
                op.answered_at = dt.datetime.combine(received + dt.timedelta(days=3), dt.time(17, 10))
                op.save()
                logic.log_event(c, doctor, "主治医回答", OPINION_LABEL.get(op.opinion, ""))
        if stage == "reviewing":
            c.save()
            continue
        if stage == "withdrawn":
            c.status = "withdrawn"
            c.closed_at = received + dt.timedelta(days=4)
            c.notes = "請求者から電話にて取下げの申出（理由：主治医から直接説明を受けたため）"
            c.save()
            logic.log_event(c, clerk, "取下げ", c.notes)
            continue

        # 決定案と承認
        c.proposed_decision = dtp[dec]
        if dec in ("PARTIAL", "ANSWER_PART"):
            c.decision_reasons = "R_THIRD"
            c.decision_note = "看護記録のうち、ご家族（第三者）に関する記載部分"
        elif dec == "NONDISCLOSE":
            c.decision_reasons = "R_MENTAL"
            c.decision_note = "主治医意見および開示審査の結果による。口頭での説明の機会を設けることを申し添える"
        elif dec == "NO_CORRECT":
            c.decision_reasons = "R_OTHER"
            c.decision_note = "記載は診療時の患者申告に基づく事実の記録であり、訂正の必要は認められない。請求者の意見を追記した"
        elif r_type.category == "external":
            c.decision_note = "診療録の写し（該当期間）を添付して回答"
        c.page_count = rnd.choice([12, 24, 38, 56, 80]) if r_type.category != "correction" else 0
        c.media_count = 1 if dmc in ("MEDIA", "PDF_PW") else 0
        c.postage_count = 1 if dmc in ("POST", "REPLY") else 0
        c.save()
        logic.submit_for_approval(c, clerk)
        _backdate_last_event(c, received + dt.timedelta(days=5))
        steps = list(Approval.select().where(Approval.case == c).order_by(Approval.step_no))
        for s in steps:
            if stage == "approving" and s.step_no >= 2:
                break
            approver = s.user_required or users["kanri"]
            logic.act_approval(c, approver, "approved", "")
            s = Approval.get_by_id(s.id)
            s.acted_at = dt.datetime.combine(received + dt.timedelta(days=5 + s.step_no), dt.time(14, 0))
            s.save()
        c = Case.get_by_id(c.id)
        if stage == "approving":
            continue
        c.decided_at = received + dt.timedelta(days=7)
        c.save()

        # 手数料（不開示・訂正しない等は手数料なし）
        charge = r_type.fee_applicable and dtp[dec].kind != "negative"
        if charge:
            sch = logic.find_fee_schedule(received)
            overrides = {"EXT_REPLY": 1, "BASE": 0} if r_type.category == "external" else {}
            lines, total = logic.calc_fee(c, sch, overrides)
            logic.save_fee(c, sch, lines, clerk)
            c = Case.get_by_id(c.id)
            c.invoice_no = f"INV-{c.receipt_no}"
            c.invoiced_at = c.decided_at
        if stage == "decided":
            c.save()
            continue
        if charge:
            c.paid_at = c.decided_at + dt.timedelta(days=rnd.randint(1, 5))
            c.paid_amount = c.fee_total
            c.pay_method = "現金" if r_type.category != "external" else "銀行振込"
            c.receipt_doc_no = f"RC-{c.receipt_no}"
            logic.log_event(c, clerk, "入金", f"{c.paid_amount:,}円（{c.pay_method}）")
        c.save()

        # 開示資料・交付
        deliv_at = dt.datetime.combine(c.decided_at + dt.timedelta(days=rnd.randint(2, 6)), dt.time(15, 0))
        items = []
        if c.page_count and dec not in ("NONDISCLOSE", "NO_CORRECT"):
            tmp = _write_tmp_pdf(f"tmp_demo_{c.id}.pdf",
                                 ["DEMO DATA - not a real medical record",
                                  f"Receipt No: {c.receipt_no}", f"Patient ID: {c.patient_id}",
                                  "Exported by EHR disclosure tool (dummy)"], min(c.page_count, 4))
            att = files.store_file(tmp, f"{c.receipt_no}_開示資料.pdf", c, "source", clerk,
                                   description="電子カルテから出力（デモ）", source="import")
            try:
                tmp.unlink()
            except FileNotFoundError:
                pass
            if dmc == "PDF_PW":
                att = files.encrypt_pdf(att, clerk, "Demo-Pass-01")
            else:
                att.kind = "delivered"
                att.save()
            items.append(att)
        checker = users["kanri"] if clerk.id != users["kanri"].id else users["jimu2"]
        PreDeliveryCheck.create(case=c, checked_by=checker,
                                checked_at=deliv_at - dt.timedelta(hours=2),
                                items='{"patient": true, "scope": true, "masking": true, "pages": true, "recipient": true}',
                                all_ok=True, note="")
        dv = Delivery.create(case=c, delivered_at=deliv_at, method=c.delivery_method,
                             recipient_name=c.requester_name, recipient_relation=c.requester_relation or "照会元",
                             recipient_verified="運転免許証で確認" if not c.requester_category.is_organization else "郵送（簡易書留）",
                             items_text=("診療録写し" if items else "回答書（文書）"),
                             page_count=c.page_count, delivered_by=clerk,
                             tracking_no=(f"DEMO{rnd.randint(10**9, 10**10 - 1)}" if dmc in ("POST", "REPLY") else ""),
                             password_channel=("パスワードは後日電話で本人に伝達" if dmc == "PDF_PW" else ""))
        for att in items:
            DeliveryItem.create(delivery=dv, attachment=att, file_name=att.original_name,
                                sha256=att.sha256, size=att.size)
        c.status = "delivered"
        logic.log_event(c, clerk, "交付", f"{c.delivery_method.name}／受取人 {dv.recipient_name}")
        if stage == "closed":
            c.status = "closed"
            c.closed_at = deliv_at.date()
            logic.log_event(c, clerk, "完了", "")
        c.save()

    _retime_demo(today)

    # 保管期限切れのデモ（廃棄画面の確認用）
    old = (files.Attachment.select().where(files.Attachment.kind == "delivered")
           .order_by(files.Attachment.id).limit(2))
    for a in old:
        a.retention_until = today - dt.timedelta(days=10)
        a.save()

    # 取込フォルダのデモファイル
    inbox = files.import_dir()
    inbox.mkdir(parents=True, exist_ok=True)
    target = Case.select().where(Case.status == "reviewing").order_by(Case.id).first()
    if target:
        (inbox / f"{target.receipt_no}_karte_export.pdf").write_bytes(
            tiny_pdf(["DEMO EHR export", f"for {target.receipt_no}"], 3))
    (inbox / "export_20261020_unknown.pdf").write_bytes(tiny_pdf(["DEMO EHR export (unassigned)"], 2))
    audit(None, "demo", "system", "", "デモデータ投入")


OPINION_LABEL = {"ok": "開示して差し支えない", "partial": "一部について開示を控えるべき",
                 "ng": "開示を控えるべき", "other": "その他"}


def _retime_demo(today):
    """デモ用：経過記録・添付の日時を受付日基準に並べ直す"""
    from .models import Event, Attachment
    for c in Case.select():
        evs = list(Event.select().where(Event.case == c).order_by(Event.id))
        last_deliv = max((d.delivered_at for d in c.deliveries), default=None)
        for i, ev in enumerate(evs):
            if ev.action in ("交付", "完了") and last_deliv:
                at = last_deliv
            else:
                day = min(c.received_at + dt.timedelta(days=i), today)
                at = dt.datetime.combine(day, dt.time(9 + min(i, 8), (i * 7) % 60))
            ev.at = at
            ev.save()
        for a in Attachment.select().where(Attachment.case == c):
            base = (last_deliv.date() if last_deliv else c.received_at)
            a.uploaded_at = dt.datetime.combine(base, dt.time(11, 0))
            a.retention_until = files.retention_for(a.kind, base)
            a.save()


def _backdate_last_event(case, day):
    from .models import Event
    ev = Event.select().where(Event.case == case).order_by(Event.id.desc()).first()
    if ev:
        ev.at = dt.datetime.combine(day, dt.time(16, 0))
        ev.save()


def reset_all():
    """全データ削除（デモリセット用）"""
    import shutil
    db.drop_tables(list(reversed(ALL_MODELS)), safe=True)
    db.create_tables(ALL_MODELS, safe=True)
    if config.FILES_DIR.exists():
        shutil.rmtree(config.FILES_DIR)
    config.FILES_DIR.mkdir(parents=True, exist_ok=True)
    # 取込フォルダは既定の場所（data/import_inbox）の場合のみ空にする。
    # 電子カルテ側の実フォルダを誤って消さないため
    inbox = config.IMPORT_DIR_DEFAULT
    if inbox.exists():
        shutil.rmtree(inbox)
    inbox.mkdir(parents=True, exist_ok=True)


def demo_reset():
    reset_all()
    seed_demo()
    settings.set("demo_last_reset", now().isoformat(sep=" "))
