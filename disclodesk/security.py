# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""パスワード・トークン・監査ログ（ハッシュチェーン）"""
import hashlib
import hmac
import json
import secrets
import string
import threading

from .models import AuditLog, db, now

PBKDF2_ITER = 260_000


def hash_password(pw: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), PBKDF2_ITER)
    return f"pbkdf2_sha256${PBKDF2_ITER}${salt}${dk.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        algo, it, salt, h = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), int(it))
        return hmac.compare_digest(dk.hex(), h)
    except (ValueError, AttributeError):
        return False


def password_problems(pw: str, min_len: int) -> list:
    errs = []
    if len(pw) < min_len:
        errs.append(f"{min_len}文字以上にしてください")
    kinds = sum([any(c.islower() for c in pw), any(c.isupper() for c in pw),
                 any(c.isdigit() for c in pw), any(not c.isalnum() for c in pw)])
    if kinds < 2:
        errs.append("英大文字・英小文字・数字・記号のうち2種類以上を含めてください")
    return errs


def new_token(n=32):
    return secrets.token_urlsafe(n)


def random_password(length=12):
    # 紛らわしい文字（0/O, 1/l/I）を除く
    alphabet = "".join(c for c in string.ascii_letters + string.digits if c not in "0O1lI")
    symbols = "#%+-=?@"
    while True:
        pw = "".join(secrets.choice(alphabet + symbols) for _ in range(length))
        if (any(c.isdigit() for c in pw) and any(c.isupper() for c in pw)
                and any(c.islower() for c in pw)):
            return pw


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- 監査ログ
_audit_lock = threading.Lock()


def _row_digest(prev_hash, at, user_id, user_name, ip, action, target, target_id, detail):
    payload = json.dumps([prev_hash, str(at), user_id, user_name, ip, action, target,
                          str(target_id), detail], ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def audit(user, action, target="", target_id="", detail="", ip=""):
    """監査ログを1件追記する。user は User または None"""
    uid = user.id if user else None
    uname = user.name if user else ""
    if isinstance(detail, (dict, list)):
        detail = json.dumps(detail, ensure_ascii=False, default=str)
    with _audit_lock, db.atomic():
        last = AuditLog.select(AuditLog.hash).order_by(AuditLog.id.desc()).first()
        prev = last.hash if last else "GENESIS"
        at = now()
        h = _row_digest(prev, at, uid, uname, ip, action, target, target_id, detail)
        AuditLog.create(at=at, user_id=uid, user_name=uname, ip=ip, action=action,
                        target=target, target_id=str(target_id), detail=detail,
                        prev_hash=prev, hash=h)


def verify_audit_chain():
    """(ok, 検査件数, 最初に不整合が見つかったID or None)"""
    prev = "GENESIS"
    n = 0
    for row in AuditLog.select().order_by(AuditLog.id).iterator():
        n += 1
        expect = _row_digest(prev, row.at, row.user_id, row.user_name, row.ip, row.action,
                             row.target, row.target_id, row.detail)
        if row.prev_hash != prev or row.hash != expect:
            return False, n, row.id
        prev = row.hash
    return True, n, None
