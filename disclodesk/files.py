# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""添付ファイル・開示資料の保管、ハッシュ検証、パスワード付PDF、保管期限・廃棄、取込フォルダ"""
import datetime as dt
import mimetypes
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Optional

from . import config, settings
from .logic import log_event
from .models import Attachment, Case, DisposalLog, db, now
from .security import sha256_file, audit


def _safe_unlink(p: Path):
    try:
        p.unlink()
    except FileNotFoundError:
        pass


def storage_path(stored_name: str) -> Path:
    # 2階層に分散（ファイル数が増えても1フォルダに溜めない）
    return config.FILES_DIR / stored_name[:2] / stored_name


def pdf_pages(path):
    try:
        from pypdf import PdfReader
        r = PdfReader(str(path))
        if r.is_encrypted:
            return 0
        return len(r.pages)
    except Exception:  # pypdf 未導入・壊れたPDFなど
        return 0


def retention_for(kind: str, base: Optional[dt.date] = None):
    base = base or dt.date.today()
    key = {"delivered": "retention_years_delivered", "source": "retention_years_delivered",
           "identity": "retention_years_identity"}.get(kind, "retention_years_other")
    years = settings.get_int(key, 5)
    if years <= 0:
        return None
    try:
        return base.replace(year=base.year + years)
    except ValueError:  # 2/29
        return base.replace(year=base.year + years, day=28)


def store_file(src_path_or_fileobj, original_name, case, kind, user, description="",
               source="upload", parent=None, encrypted=False):
    ext = Path(original_name).suffix.lower()
    stored = uuid.uuid4().hex + ext
    dest = storage_path(stored)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if hasattr(src_path_or_fileobj, "read"):
        with open(dest, "wb") as f:
            shutil.copyfileobj(src_path_or_fileobj, f, 1024 * 1024)
    else:
        shutil.copy2(src_path_or_fileobj, dest)
    os.chmod(dest, 0o640)
    digest = sha256_file(dest)
    mime = mimetypes.guess_type(original_name)[0] or "application/octet-stream"
    att = Attachment.create(
        case=case, kind=kind, original_name=Path(original_name).name, stored_name=stored,
        mime=mime, size=dest.stat().st_size, sha256=digest,
        page_count=pdf_pages(dest) if ext == ".pdf" else 0,
        description=description, source=source, parent=parent, encrypted=encrypted,
        uploaded_by=user, retention_until=retention_for(kind),
        last_verified_at=now(), last_verify_ok=True)
    if case:
        log_event(case, user, "資料登録",
                  f"[{att.kind_label}] {att.original_name} SHA-256={digest[:16]}…")
    audit(user, "create", "attachment", att.id, f"{att.original_name} sha256={digest}")
    return att


def verify(att: Attachment, user=None):
    """保存ファイルを再計算し、登録時ハッシュと比較。(ok, 現在のハッシュ or 理由)"""
    if att.disposed_at:
        return None, "廃棄済み"
    p = storage_path(att.stored_name)
    if not p.exists():
        ok, cur = False, "ファイルが見つかりません"
    else:
        cur = sha256_file(p)
        ok = cur == att.sha256
    att.last_verified_at = now()
    att.last_verify_ok = ok
    att.save()
    audit(user, "verify", "attachment", att.id, f"ok={ok}")
    return ok, cur


def encrypt_pdf(att: Attachment, user, password: str, owner_password: Optional[str] = None):
    """パスワード付PDF（AES-256）を作成し、別添付として保存"""
    from pypdf import PdfReader, PdfWriter
    src = storage_path(att.stored_name)
    reader = PdfReader(str(src))
    if reader.is_encrypted:
        raise ValueError("すでに暗号化されたPDFです")
    writer = PdfWriter(clone_from=reader)
    hosp = settings.get("hospital_name")
    writer.add_metadata({"/Producer": f"{config.APP_NAME} {config.VERSION}",
                         "/Creator": hosp})
    try:
        writer.encrypt(user_password=password,
                       owner_password=owner_password or password + "#owner",
                       algorithm="AES-256")
    except Exception:
        # cryptography 未導入環境では AES が使えない → 弱い暗号は使わずエラーにする
        raise RuntimeError("AES-256 暗号化に必要なライブラリ（cryptography）がありません。"
                           "pip install cryptography を実行してください")
    tmp = config.DATA_DIR / f"tmp_{uuid.uuid4().hex}.pdf"
    with open(tmp, "wb") as f:
        writer.write(f)
    try:
        name = Path(att.original_name).stem + "_protected.pdf"
        new = store_file(tmp, name, att.case, "delivered", user,
                         description=f"パスワード付PDF（元: {att.original_name}）",
                         source="encrypt", parent=att, encrypted=True)
        new.page_count = att.page_count
        new.save()
    finally:
        _safe_unlink(tmp)
    if att.case:
        log_event(att.case, user, "パスワード付PDF作成", f"{new.original_name}（パスワードは記録しない）")
    return new


def _secure_delete(p: Path):
    """上書きしてから削除（SSD等では完全消去を保証しない点はREADME参照）"""
    try:
        size = p.stat().st_size
        with open(p, "r+b") as f:
            remaining = size
            while remaining > 0:
                n = min(remaining, 1024 * 1024)
                f.write(os.urandom(n))
                remaining -= n
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        pass
    _safe_unlink(p)


def dispose(att: Attachment, user, reason="保管期限満了", method="電子データ削除"):
    if att.disposed_at:
        return
    p = storage_path(att.stored_name)
    with db.atomic():
        DisposalLog.create(attachment_id=att.id,
                           case_receipt_no=att.case.receipt_no if att.case else "",
                           file_name=att.original_name, sha256=att.sha256, size=att.size,
                           retention_until=att.retention_until, disposed_by=user,
                           method=method, reason=reason)
        att.disposed_at = now()
        att.disposed_by = user
        att.dispose_reason = reason
        att.save()
        if att.case:
            log_event(att.case, user, "資料廃棄", f"{att.original_name}：{reason}")
    _secure_delete(p)
    audit(user, "dispose", "attachment", att.id, f"{att.original_name} reason={reason}")


def expired_attachments(today=None):
    today = today or dt.date.today()
    return (Attachment.select().where(Attachment.disposed_at.is_null() &
                                      Attachment.retention_until.is_null(False) &
                                      (Attachment.retention_until < today))
            .order_by(Attachment.retention_until))


# ---------------------------------------------------------------- 取込フォルダ
def import_dir() -> Path:
    return Path(settings.get("import_dir") or config.IMPORT_DIR_DEFAULT)


def inbox_files():
    d = import_dir()
    if not d.exists():
        return []
    out = []
    for p in sorted(d.iterdir()):
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in config.ALLOWED_UPLOAD_EXT:
            out.append(p)
    return out


def guess_case_for(filename: str):
    """ファイル名に含まれる受付番号で案件を探す（最長一致）"""
    stem = Path(filename).stem
    candidates = []
    for c in Case.select(Case.id, Case.receipt_no):
        if c.receipt_no and c.receipt_no in stem:
            candidates.append(c)
    if not candidates:
        # 区切り文字の違いを吸収（2026-0001 と 2026_0001 など）
        norm = re.sub(r"[^0-9A-Za-z]", "", stem)
        for c in Case.select(Case.id, Case.receipt_no):
            if c.receipt_no and re.sub(r"[^0-9A-Za-z]", "", c.receipt_no) in norm:
                candidates.append(c)
    if not candidates:
        return None
    return Case.get_by_id(max(candidates, key=lambda c: len(c.receipt_no)).id)


def _after_import(p: Path):
    mode = settings.get("import_after")
    if mode == "delete":
        _safe_unlink(p)
    elif mode == "move":
        done = p.parent / "_imported"
        done.mkdir(exist_ok=True)
        target = done / p.name
        if target.exists():
            target = done / f"{p.stem}_{uuid.uuid4().hex[:6]}{p.suffix}"
        shutil.move(str(p), target)


def import_file(p: Path, case: Case, user, kind="source"):
    try:
        p.resolve().relative_to(import_dir().resolve())
    except ValueError:
        raise ValueError("取込フォルダ外のファイルは扱えません")
    att = store_file(p, p.name, case, kind, user, description="取込フォルダから取込", source="import")
    _after_import(p)
    return att


def scan_inbox(user):
    """受付番号が判別できたファイルを自動取込。(取込件数, 未割当ファイル一覧)"""
    imported, unassigned = [], []
    for p in inbox_files():
        case = guess_case_for(p.name)
        if case:
            att = import_file(p, case, user)
            imported.append((case, att))
        else:
            unassigned.append(p)
    return imported, unassigned
