# SPDX-License-Identifier: AGPL-3.0-or-later
"""主要な画面・業務フロー・セキュリティ対策のテスト"""
import datetime as dt
import hashlib
import re

import pytest

from disclodesk import backup, config, csvio, docs, security
from disclodesk.models import (Case, DocTemplate, RequestType, RequesterCategory, User,
                               AuditLog, Session)
from conftest import ADMIN_PW, Client


# ---------------------------------------------------------------- 基本
def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert '"status": "ok"' in r.text


def test_demo_mode_is_off_by_default():
    assert config.DEMO_MODE is False


def test_requires_login(admin_client, client):
    r = client.get("/cases")
    assert r.status_code in (302, 303) and r.location.startswith("/login")


def test_setup_closed_after_first_admin(admin_client, client):
    r = client.post("/setup", {"login_id": "evil", "name": "x", "password": "Evil-Pass-123",
                               "password2": "Evil-Pass-123"})
    assert r.location.startswith("/login")
    assert not User.select().where(User.login_id == "evil").exists()


def test_security_headers(admin_client):
    r = admin_client.get("/")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["Cache-Control"] == "no-store"


def test_footer_has_source_link(admin_client):
    r = admin_client.get("/")
    assert config.SOURCE_URL in r.text


# ---------------------------------------------------------------- 認証
def test_login_wrong_password(client, admin_client):
    r = client.post("/login", {"login_id": "admin", "password": "wrong", "next": "/"})
    assert r.status_code == 200
    assert "ログインIDまたはパスワードが違います" in r.text


@pytest.mark.parametrize("nxt", ["//evil.example", "/\\evil.example", "https://evil.example", "/\r\nx"])
def test_login_open_redirect_blocked(app, admin_client, nxt):
    c = Client(app)
    r = c.post("/login", {"login_id": "admin", "password": ADMIN_PW, "next": nxt})
    assert r.status_code in (302, 303)
    assert r.headers["Location"].endswith("/") and "evil" not in r.headers["Location"]


def test_csrf_required(admin_client):
    r = admin_client.post("/admin/settings", {"hospital_name": "CSRF"})
    assert r.status_code == 403


def test_password_hash_roundtrip():
    h = security.hash_password("Abcdef-12345")
    assert security.verify_password("Abcdef-12345", h)
    assert not security.verify_password("abcdef-12345", h)
    assert security.password_problems("short", 10)


def test_audit_chain_detects_tampering(admin_client):
    ok, n, _ = security.verify_audit_chain()
    assert ok and n > 0
    row = AuditLog.select().order_by(AuditLog.id).first()
    original = row.detail
    AuditLog.update(detail="tampered").where(AuditLog.id == row.id).execute()
    try:
        ok, _, bad_id = security.verify_audit_chain()
        assert not ok and bad_id == row.id
    finally:
        AuditLog.update(detail=original).where(AuditLog.id == row.id).execute()


def test_x_forwarded_for_not_trusted_by_default(app, admin_client):
    c = Client(app)
    c.request("POST", "/login", data={"login_id": "nobody", "password": "x", "next": "/"},
              headers={"X-Forwarded-For": "6.6.6.6"})
    last = AuditLog.select().order_by(AuditLog.id.desc()).first()
    assert last.action == "login_failed" and last.ip == "127.0.0.1"


# ---------------------------------------------------------------- 業務フロー
def _new_case(c, **extra):
    token = c.csrf("/cases/new")
    rt = RequestType.get(RequestType.code == "DISC")
    rc = RequesterCategory.get(RequesterCategory.code == "SELF")
    data = {"_csrf": token, "request_type": rt.id, "requester_category": rc.id,
            "received_at": dt.date.today().isoformat(), "patient_id": "P1",
            "patient_name": "試験 花子", "requester_name": "試験 花子"}
    data.update(extra)
    r = c.post("/cases/new", data)
    assert r.status_code in (302, 303), r.text[:800]
    cid = int(re.search(r"/cases/(\d+)", r.location).group(1))
    return Case.get_by_id(cid), token


def test_case_create_and_view(admin_client):
    case, _ = _new_case(admin_client)
    assert case.receipt_no
    assert case.due_date is not None
    r = admin_client.get(f"/cases/{case.id}")
    assert r.status_code == 200 and case.receipt_no in r.text


def test_case_list_bad_params_do_not_500(admin_client):
    for q in ("type=abc", "page=xyz", "status=open&type=0"):
        assert admin_client.get(f"/cases?{q}").status_code == 200


def test_invalid_status_transition_rejected(admin_client):
    case, token = _new_case(admin_client)
    r = admin_client.post(f"/cases/{case.id}/status", {"_csrf": token, "action": "close", "note": ""})
    assert r.status_code in (302, 303)
    assert Case.get_by_id(case.id).status == "received"
    r = admin_client.post(f"/cases/{case.id}/status", {"_csrf": token, "action": "bogus"})
    assert r.status_code == 400


def test_withdraw_requires_note(admin_client):
    case, token = _new_case(admin_client)
    admin_client.post(f"/cases/{case.id}/status", {"_csrf": token, "action": "withdraw", "note": ""})
    assert Case.get_by_id(case.id).status == "received"
    admin_client.post(f"/cases/{case.id}/status", {"_csrf": token, "action": "withdraw", "note": "本人申出"})
    assert Case.get_by_id(case.id).status == "withdrawn"


def test_print_document(admin_client):
    case, _ = _new_case(admin_client)
    r = admin_client.get(f"/cases/{case.id}/doc/receipt_copy")
    assert r.status_code == 200 and case.receipt_no in r.text


def test_upload_and_download_with_hash(admin_client):
    case, token = _new_case(admin_client)
    r = admin_client.request("POST", f"/cases/{case.id}/files",
                             data={"_csrf": token, "kind": "internal"},
                             files={"file": ("memo.txt", b"hello disclodesk")})
    assert r.status_code in (302, 303)
    att = case.attachments.get()
    assert att.sha256 == hashlib.sha256(b"hello disclodesk").hexdigest()
    r = admin_client.get(f"/files/{att.id}")
    assert r.status_code == 200 and r.body == b"hello disclodesk"


def test_upload_rejects_disallowed_extension(admin_client):
    case, token = _new_case(admin_client)
    admin_client.request("POST", f"/cases/{case.id}/files", data={"_csrf": token, "kind": "internal"},
                         files={"file": ("evil.html", b"<script>alert(1)</script>")})
    assert case.attachments.count() == 0


# ---------------------------------------------------------------- 権限
def test_viewer_cannot_edit_or_admin(app, admin_client):
    User.create(login_id="viewer1", name="閲覧 者", role="viewer",
                password_hash=security.hash_password("Viewer-Pass-1"))
    c = Client(app)
    c.login("viewer1", "Viewer-Pass-1")
    assert c.get("/admin/settings").status_code == 403
    assert c.get("/cases/new").status_code == 403
    assert c.get("/cases").status_code == 200


def test_doctor_sees_only_own_cases(app, admin_client):
    case, _ = _new_case(admin_client)
    User.create(login_id="dr1", name="医師 一", role="doctor",
                password_hash=security.hash_password("Doctor-Pass-1"))
    c = Client(app)
    c.login("dr1", "Doctor-Pass-1")
    assert c.get(f"/cases/{case.id}").status_code == 403


# ---------------------------------------------------------------- 帳票サンドボックス
@pytest.mark.parametrize("body", [
    "{{ case.save() }}",
    "{{ case.delete_instance() }}",
    "{{ case.raw('select 1') }}",
    "{{ case.received_by.password_hash }}",
    "{{ case.request_type.select() }}",
    "{{ case.__class__ }}",
    "{% for e in case.events %}{{ e.delete_instance() }}{% endfor %}",
])
def test_doc_sandbox_blocks_dangerous_access(admin_client, body):
    case, _ = _new_case(admin_client)
    before = Case.select().count()
    try:
        out = docs.render_preview(body, case)
    except Exception:
        out = ""
    assert "pbkdf2" not in str(out)
    assert Case.select().count() == before
    assert Case.get_or_none(Case.id == case.id) is not None


def test_doc_sandbox_allows_normal_fields(admin_client):
    case, _ = _new_case(admin_client)
    out = docs.render_preview("{{ case.receipt_no }} {{ case.status_label }} {{ case.received_by.name }}"
                              "{% for d in deliveries %}{% for it in d.items %}{{ it.file_name }}{% endfor %}{% endfor %}",
                              case)
    assert case.receipt_no in out and "管理 太郎" in out


def test_doc_template_output_is_escaped(admin_client):
    case, _ = _new_case(admin_client, patient_name="<script>x</script>")
    out = docs.render_preview("{{ case.patient_name }}", case)
    assert "<script>" not in out


# ---------------------------------------------------------------- CSV・バックアップ
def test_csv_formula_injection_neutralised():
    data = csvio.to_bytes([["=HYPERLINK(\"http://x\")", "+1", "normal", 5]], ["a", "b", "c", "d"])
    text = data.decode("utf-8-sig")
    assert "'=HYPERLINK" in text and "'+1" in text and "normal" in text


def test_backup_and_verify(admin_client):
    out = backup.create_backup(label="test")
    manifest, bad = backup.verify_backup(out)
    assert not bad and "db/disclodesk.sqlite3" in manifest["files"]
    assert backup.find_backup(out.name) == out
    assert backup.find_backup("..\\..\\secret") is None


def test_zip_slip_paths_rejected(tmp_path):
    root = tmp_path / "files"
    root.mkdir()
    for bad in ("../x", "/etc/passwd", "C:/Windows/x", "a/../../x", "..\\x"):
        assert backup._safe_target(root, bad) is None
    assert backup._safe_target(root, "ab/abcdef.pdf") is not None


def test_admin_pages_render(admin_client):
    for path in ("/admin/users", "/admin/settings", "/admin/masters/request_types", "/admin/holidays",
                 "/admin/deadlines", "/admin/fees", "/admin/routes", "/admin/templates",
                 "/admin/templates/invoice", "/admin/audit", "/admin/audit?from=bad&to=bad",
                 "/admin/backup", "/admin/import-cases", "/stats", "/stats?fy=abc", "/retention",
                 "/verify-tool", "/import", "/approvals"):
        r = admin_client.get(path)
        assert r.status_code == 200, (path, r.status)


def test_session_removed_on_logout(app, admin_client):
    c = Client(app)
    c.login("admin", ADMIN_PW)
    tok = c.cookies["dd_session"]
    assert Session.get_or_none(Session.token == tok)
    c.post("/logout", {"_csrf": c.csrf("/")})
    assert Session.get_or_none(Session.token == tok) is None
