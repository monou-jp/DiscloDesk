# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""帳票の初期様式（サンプル）。管理画面で編集すると新しい版として保存される。

本文は Jinja2。使える変数は 帳票様式の編集画面に一覧表示される。
"""

HEAD = """<div class="doc-meta">{{ hospital.name }} 受付番号 {{ case.receipt_no }}</div>"""

ADDRESSEE = """<div class="doc-to">
{% if case.requester_org %}{{ case.requester_org }}<br>{% endif %}
{{ case.requester_name }} 様
</div>"""

SENDER = """<div class="doc-from">
{{ today|wareki }}<br>
{{ hospital.name }}<br>
{{ hospital.director }}<br>
<span class="small">（担当）{{ hospital.window_dept }}　TEL {{ hospital.phone }}</span>
</div>"""

SCOPE_TABLE = """<table class="doc-table">
<tr><th>受付番号</th><td>{{ case.receipt_no }}</td><th>受付日</th><td>{{ case.received_at|wareki }}</td></tr>
<tr><th>請求の種類</th><td colspan="3">{{ request_type }}</td></tr>
<tr><th>患者氏名</th><td>{{ case.patient_name }}</td><th>患者ID</th><td>{{ case.patient_id }}</td></tr>
<tr><th>対象期間</th><td colspan="3">{% if case.scope_from %}{{ case.scope_from|wareki }}{% endif %} 〜 {% if case.scope_to %}{{ case.scope_to|wareki }}{% endif %}</td></tr>
<tr><th>診療科</th><td colspan="3">{{ departments or "指定なし" }}</td></tr>
<tr><th>記録の種類</th><td colspan="3">{{ records or "指定なし" }}{% if case.scope_note %}<br>{{ case.scope_note }}{% endif %}</td></tr>
</table>"""

TEMPLATES = {
"receipt_slip": ("受付票（院内用）", HEAD + """
<h1 class="doc-title">診療情報開示等 受付票（院内用）</h1>
<table class="doc-table">
<tr><th>受付番号</th><td>{{ case.receipt_no }}</td><th>受付日</th><td>{{ case.received_at|jdate }}（{{ case.received_via }}）</td></tr>
<tr><th>区分</th><td>{{ category }}</td><th>種別</th><td>{{ request_type }}</td></tr>
<tr><th>院内期限</th><td>{{ case.due_date|jdate }}</td><th>先方回答期限</th><td>{{ case.ext_due_date|jdate }}</td></tr>
<tr><th>患者</th><td colspan="3">{{ case.patient_name }}（{{ case.patient_kana }}）ID {{ case.patient_id }}　生年月日 {{ case.patient_birth|jdate }}{% if case.patient_deceased %}　【死亡】{% endif %}</td></tr>
<tr><th>請求者区分</th><td>{{ requester_category }}</td><th>患者との関係</th><td>{{ case.requester_relation }}</td></tr>
<tr><th>請求者</th><td colspan="3">{{ case.requester_org }} {{ case.requester_name }}<br>〒{{ case.requester_zip }} {{ case.requester_address }}　TEL {{ case.requester_phone }}</td></tr>
{% if case.ext_doc_no %}<tr><th>照会文書</th><td colspan="3">{{ case.ext_doc_no }}（{{ case.ext_doc_date|jdate }}付）</td></tr>{% endif %}
<tr><th>対象期間</th><td colspan="3">{{ case.scope_from|jdate }} 〜 {{ case.scope_to|jdate }}</td></tr>
<tr><th>診療科／記録</th><td colspan="3">{{ departments }}／{{ records }}<br>{{ case.scope_note }}</td></tr>
<tr><th>希望交付方法</th><td colspan="3">{{ delivery_method }}</td></tr>
<tr><th>請求目的</th><td colspan="3">{{ case.purpose }}</td></tr>
</table>
<h2>確認書類</h2>
<table class="doc-table">
<tr><th>書類</th><th>確認</th><th>方法</th><th>確認者・日時</th></tr>
{% for ic in case.identity_checks %}<tr><td>{{ ic.doc_type.name }}</td><td>{{ {"ok":"確認済","ng":"不備","pending":"未確認","na":"対象外"}[ic.status] }}</td><td>{{ ic.method }}</td><td>{{ ic.checked_by.name if ic.checked_by else "" }} {{ ic.checked_at or "" }}</td></tr>{% endfor %}
</table>
<table class="sign-box"><tr><th>受付者</th><th>確認者</th><th>室長</th><th>責任者</th></tr><tr><td>{{ case.received_by.name if case.received_by else "" }}</td><td></td><td></td><td></td></tr></table>
"""),

"receipt_copy": ("受付控え（請求者交付用）", HEAD + ADDRESSEE + """
<h1 class="doc-title">受付控え</h1>
<p>下記のとおり、ご請求を受け付けました。決定の内容は、後日ご連絡いたします。<br>
お問い合わせの際は、受付番号をお知らせください。</p>
""" + SCOPE_TABLE + """
<table class="doc-table">
<tr><th>希望された交付方法</th><td>{{ delivery_method }}</td></tr>
<tr><th>ご回答の目安</th><td>{% if case.due_date %}{{ case.due_date|wareki }}ごろまで{% else %}追ってご連絡します{% endif %}</td></tr>
</table>
<p class="small">※ 手数料は、開示する資料の枚数等が確定した後にご案内します。<br>
※ 受け取りの際は、本人確認書類をお持ちください。</p>
""" + SENDER),

"opinion_request": ("主治医意見照会票", HEAD + """
<h1 class="doc-title">診療情報開示に関する意見照会</h1>
<p>{% for o in opinions %}{% if loop.last %}{{ o.doctor.name }} 先生{% endif %}{% endfor %}</p>
<p>下記の請求について、開示の可否に関するご意見をお願いします。</p>
""" + SCOPE_TABLE + """
<table class="doc-table">
<tr><th>請求者</th><td>{{ requester_category }}　{{ case.requester_name }}（{{ case.requester_relation }}）</td></tr>
<tr><th>照会事項</th><td>{% for o in opinions %}{% if loop.last %}{{ o.question }}{% endif %}{% endfor %}</td></tr>
<tr><th>回答期限</th><td>{% for o in opinions %}{% if loop.last %}{{ o.reply_due|jdate }}{% endif %}{% endfor %}</td></tr>
</table>
<h2>ご意見（該当に○）</h2>
<table class="doc-table">
<tr><td>1. 開示して差し支えない</td></tr>
<tr><td>2. 一部について開示を控えるべき（該当箇所：　　　　　　　　　　　　　）</td></tr>
<tr><td>3. 開示を控えるべき</td></tr>
<tr><td style="height:6em">理由・コメント：</td></tr>
</table>
<p class="right">回答日　　　年　　月　　日　　医師署名</p>
"""),

"invoice": ("手数料請求書", HEAD + ADDRESSEE + """
<h1 class="doc-title">請求書</h1>
<p>請求書番号 {{ case.invoice_no }}</p>
<p>下記のとおりご請求申し上げます。</p>
<p class="amount">ご請求金額　{{ fee_total|yen }} 円</p>
<table class="doc-table">
<tr><th>項目</th><th>単価</th><th>数量</th><th>金額</th></tr>
{% for l in fee_lines %}<tr><td>{{ l.name }}</td><td class="num">{{ l.unit_price|yen }}円</td><td class="num">{{ l.qty }}{{ l.unit }}</td><td class="num">{{ l.amount|yen }}円</td></tr>{% endfor %}
<tr><th colspan="3">合計</th><td class="num">{{ fee_total|yen }}円</td></tr>
</table>
{% if case.fee_exempt %}<p>※ 手数料を減免しました（{{ case.fee_exempt_reason }}）</p>{% endif %}
<p class="small">件名：{{ request_type }}（受付番号 {{ case.receipt_no }}）</p>
""" + SENDER),

"receipt": ("領収書", HEAD + ADDRESSEE + """
<h1 class="doc-title">領収書</h1>
<p>領収書番号 {{ case.receipt_doc_no }}</p>
<p class="amount">金額　{{ case.paid_amount|yen }} 円</p>
<p>但し、{{ request_type }}に係る手数料として（受付番号 {{ case.receipt_no }}）<br>
上記正に領収いたしました。</p>
<table class="doc-table">
{% for l in fee_lines %}<tr><td>{{ l.name }}</td><td class="num">{{ l.qty }}{{ l.unit }}</td><td class="num">{{ l.amount|yen }}円</td></tr>{% endfor %}
</table>
<p>領収日　{{ case.paid_at|wareki }}　（{{ case.pay_method }}）</p>
""" + SENDER),

"notice_disclose": ("開示決定通知書", HEAD + ADDRESSEE + """
<h1 class="doc-title">診療情報の開示決定通知書</h1>
<p>{{ case.received_at|wareki }}付けで請求のありました診療情報の開示について、下記のとおり開示することに決定しましたので通知します。</p>
""" + SCOPE_TABLE + """
<table class="doc-table">
<tr><th>開示の方法</th><td>{{ delivery_method }}</td></tr>
<tr><th>手数料</th><td>{{ fee_total|yen }} 円</td></tr>
<tr><th>受け取りについて</th><td>{{ hospital.window_dept }}までお越しください。ご来院の際は本人確認書類をお持ちください。</td></tr>
</table>
""" + SENDER),

"notice_partial": ("一部開示決定通知書", HEAD + ADDRESSEE + """
<h1 class="doc-title">診療情報の一部開示決定通知書</h1>
<p>{{ case.received_at|wareki }}付けで請求のありました診療情報の開示について、下記のとおり一部を開示することに決定しましたので通知します。</p>
""" + SCOPE_TABLE + """
<table class="doc-table">
<tr><th>開示しない部分</th><td>{{ case.decision_note }}</td></tr>
<tr><th>開示しない理由</th><td>{% for r in reasons %}・{{ r.name }}<br>{% endfor %}</td></tr>
<tr><th>開示の方法</th><td>{{ delivery_method }}</td></tr>
<tr><th>手数料</th><td>{{ fee_total|yen }} 円</td></tr>
</table>
<p class="small">この決定についてご不明な点がある場合は、{{ hospital.window_dept }}までお問い合わせください。</p>
""" + SENDER),

"notice_nondisclose": ("不開示決定通知書", HEAD + ADDRESSEE + """
<h1 class="doc-title">診療情報の不開示決定通知書</h1>
<p>{{ case.received_at|wareki }}付けで請求のありました診療情報の開示について、下記の理由により開示しないことに決定しましたので通知します。</p>
""" + SCOPE_TABLE + """
<table class="doc-table">
<tr><th>開示しない理由</th><td>{% for r in reasons %}・{{ r.name }}<br>{% endfor %}{{ case.decision_note }}</td></tr>
</table>
<p class="small">この決定についてご不明な点がある場合は、{{ hospital.window_dept }}までお問い合わせください。</p>
""" + SENDER),

"notice_correction": ("訂正等請求に対する決定通知書", HEAD + ADDRESSEE + """
<h1 class="doc-title">{{ request_type }}に対する決定通知書</h1>
<p>{{ case.received_at|wareki }}付けで請求のありました件について、下記のとおり決定しましたので通知します。</p>
<table class="doc-table">
<tr><th>受付番号</th><td>{{ case.receipt_no }}</td></tr>
<tr><th>患者氏名</th><td>{{ case.patient_name }}</td></tr>
<tr><th>請求の内容</th><td>{{ case.scope_note }}</td></tr>
<tr><th>決定</th><td>{{ decision }}</td></tr>
<tr><th>理由・内容</th><td>{% for r in reasons %}・{{ r.name }}<br>{% endfor %}{{ case.decision_note }}</td></tr>
</table>
""" + SENDER),

"ext_reply": ("照会回答書（送付状）", HEAD + ADDRESSEE + """
<h1 class="doc-title">照会に対する回答書</h1>
<p>{% if case.ext_doc_date %}{{ case.ext_doc_date|wareki }}付け{% endif %}{% if case.ext_doc_no %}{{ case.ext_doc_no }}{% endif %}にてご照会のありました件について、下記のとおり回答します。</p>
<table class="doc-table">
<tr><th>照会の種類</th><td>{{ request_type }}</td></tr>
<tr><th>対象者</th><td>{{ case.patient_name }}（生年月日 {{ case.patient_birth|wareki }}）</td></tr>
<tr><th>回答</th><td>{{ decision }}</td></tr>
<tr><th>回答内容・添付資料</th><td>{{ case.decision_note }}</td></tr>
{% if reasons %}<tr><th>回答できない事項の理由</th><td>{% for r in reasons %}・{{ r.name }}<br>{% endfor %}</td></tr>{% endif %}
{% if fee_total %}<tr><th>回答手数料</th><td>{{ fee_total|yen }} 円（別添請求書のとおり）</td></tr>{% endif %}
</table>
""" + SENDER),

"delivery_receipt": ("受領書", HEAD + """
<div class="doc-to">{{ hospital.name }} 御中</div>
<h1 class="doc-title">受領書</h1>
<p>下記の資料を受領しました。</p>
<table class="doc-table">
<tr><th>受付番号</th><td>{{ case.receipt_no }}</td></tr>
<tr><th>患者氏名</th><td>{{ case.patient_name }}</td></tr>
<tr><th>受領した資料</th><td>{% for d in deliveries %}{% if loop.last %}{{ d.items_text|replace("\\n", ", ") }}{% for it in d.items %}<br>{{ it.file_name }}{% endfor %}（計{{ d.page_count }}枚）{% endif %}{% endfor %}</td></tr>
<tr><th>交付方法</th><td>{{ delivery_method }}</td></tr>
</table>
<p class="small">電子データで受領した場合、ファイルのハッシュ値（SHA-256）は病院側で記録されています。</p>
<p class="right" style="margin-top:3em">受領日　　　　年　　月　　日</p>
<p class="right">氏名（自署）　＿＿＿＿＿＿＿＿＿＿＿＿＿＿</p>
<p class="right">患者との関係　＿＿＿＿＿＿＿＿＿＿＿＿＿＿</p>
"""),
}
