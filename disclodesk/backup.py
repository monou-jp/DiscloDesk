# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""バックアップと復元

バックアップ = DB（SQLite オンラインバックアップ API で整合性のとれたコピー）
            + 添付ファイル一式 + manifest.json（各ファイルの SHA-256）を1つの zip に。
復元は CLI（manage.py restore）で行う。稼働中の上書きを避けるため画面からは行わない。
"""
import datetime as dt
import hashlib
import json
import shutil
import sqlite3
import zipfile
from pathlib import Path
from typing import Optional

from . import config


def _safe_unlink(p: Path):
    try:
        p.unlink()
    except FileNotFoundError:
        pass


def _safe_target(root: Path, rel: str) -> Optional[Path]:
    """zip 内のパスを root 配下の実パスに変換。root の外を指すもの（Zip Slip）は None"""
    rel = rel.replace("\\", "/")
    if not rel or rel.startswith("/") or ":" in rel or ".." in rel.split("/"):
        return None
    target = (root / rel).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        return None
    return target


def find_backup(name: str) -> Optional[Path]:
    """画面からのダウンロード用。一覧にある名前と完全一致するものだけ返す"""
    for p in list_backups():
        if p.name == name:
            return p
    return None


def create_backup(dest_dir: Optional[Path] = None, label: str = "") -> Path:
    dest_dir = Path(dest_dir or config.BACKUP_DIR)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    name = f"disclodesk_backup_{stamp}{('_' + label) if label else ''}.zip"
    out = dest_dir / name
    tmp_db = dest_dir / f".tmp_{stamp}.sqlite3"
    src = sqlite3.connect(str(config.DB_PATH))
    dst = sqlite3.connect(str(tmp_db))
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    manifest = {"created_at": dt.datetime.now().isoformat(timespec="seconds"),
                "app": config.APP_NAME, "version": config.VERSION, "files": {}}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(tmp_db, "db/disclodesk.sqlite3")
        manifest["files"]["db/disclodesk.sqlite3"] = _sha(tmp_db)
        if config.FILES_DIR.exists():
            for p in sorted(config.FILES_DIR.rglob("*")):
                if p.is_file():
                    arc = "files/" + p.relative_to(config.FILES_DIR).as_posix()
                    z.write(p, arc)
                    manifest["files"][arc] = _sha(p)
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    _safe_unlink(tmp_db)
    return out


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def verify_backup(zip_path: Path):
    """zip 内のファイルが manifest のハッシュと一致するか"""
    bad = []
    with zipfile.ZipFile(zip_path) as z:
        manifest = json.loads(z.read("manifest.json"))
        for arc, digest in manifest["files"].items():
            h = hashlib.sha256(z.read(arc)).hexdigest()
            if h != digest:
                bad.append(arc)
    return manifest, bad


def restore_backup(zip_path: Path):
    """現在のデータを退避してから復元する（退避先を返す）"""
    zip_path = Path(zip_path)
    manifest, bad = verify_backup(zip_path)
    if bad:
        raise ValueError(f"バックアップが破損しています: {bad[:5]}")
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    saved = config.DATA_DIR / f"before_restore_{stamp}"
    saved.mkdir(parents=True)
    if config.DB_PATH.exists():
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(config.DB_PATH) + suffix)
            if p.exists():
                shutil.move(str(p), saved / p.name)
    if config.FILES_DIR.exists():
        shutil.move(str(config.FILES_DIR), saved / "files")
    config.FILES_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        for arc in manifest["files"]:
            if arc == "db/disclodesk.sqlite3":
                with z.open(arc) as s, open(config.DB_PATH, "wb") as d:
                    shutil.copyfileobj(s, d)
            elif arc.startswith("files/"):
                target = _safe_target(config.FILES_DIR, arc[len("files/"):])
                if target is None:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(arc) as s, open(target, "wb") as d:
                    shutil.copyfileobj(s, d)
    return saved


def list_backups():
    if not config.BACKUP_DIR.exists():
        return []
    return sorted(config.BACKUP_DIR.glob("disclodesk_backup_*.zip"), reverse=True)


def prune(keep: int):
    for p in list_backups()[keep:]:
        _safe_unlink(p)
