#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""DiscloDesk 管理コマンド

  python manage.py run [--host 0.0.0.0] [--port 8080]   サーバ起動
  python manage.py init                                  DB作成＋初期マスタ投入
  python manage.py create-admin LOGIN_ID 氏名            管理者を作成（パスワードは対話入力）
  python manage.py reset-password LOGIN_ID               パスワード再設定（対話入力。ロックも解除）
  python manage.py unlock LOGIN_ID                       ログインロックの解除
  python manage.py demo-reset                            全データを消してデモデータを投入
  python manage.py backup [--keep 30] [--dest DIR]       バックアップ作成（古いものを削除）
  python manage.py restore BACKUP.zip                    バックアップから復元（サーバ停止中に実行）
  python manage.py verify-backup BACKUP.zip              バックアップの整合性確認
  python manage.py scan-import                           取込フォルダを走査して受付番号にひもづけ
  python manage.py verify-files                          全保管ファイルのハッシュ検証
  python manage.py verify-audit                          監査ログのハッシュチェーン検証
  python manage.py retention-report                      保管期限切れファイルの一覧
"""
import argparse
import getpass
import sys

from disclodesk import config, models, seed, settings, backup, files
from disclodesk.security import hash_password, password_problems, verify_audit_chain, audit


def main():
    ap = argparse.ArgumentParser(description="DiscloDesk 管理コマンド")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--host")
    r.add_argument("--port", type=int)
    sub.add_parser("init")
    ca = sub.add_parser("create-admin")
    ca.add_argument("login_id")
    ca.add_argument("name")
    rp = sub.add_parser("reset-password")
    rp.add_argument("login_id")
    ul = sub.add_parser("unlock")
    ul.add_argument("login_id")
    sub.add_parser("demo-reset")
    b = sub.add_parser("backup")
    b.add_argument("--keep", type=int, default=30)
    b.add_argument("--dest")
    rs = sub.add_parser("restore")
    rs.add_argument("zip")
    rs.add_argument("--yes", action="store_true")
    vb = sub.add_parser("verify-backup")
    vb.add_argument("zip")
    sub.add_parser("scan-import")
    sub.add_parser("verify-files")
    sub.add_parser("verify-audit")
    sub.add_parser("retention-report")
    a = ap.parse_args()

    if a.cmd == "run":
        from disclodesk.app import serve
        serve(a.host, a.port)
        return
    if a.cmd == "restore":
        if not a.yes:
            ans = input("現在のデータを退避して復元します。サーバは停止していますか？ (yes/no): ")
            if ans.strip().lower() != "yes":
                print("中止しました")
                return
        saved = backup.restore_backup(a.zip)
        print(f"復元しました。復元前のデータは {saved} に退避しています")
        models.init_db()
        audit(None, "restore", "system", "", f"{a.zip}")
        return
    if a.cmd == "verify-backup":
        manifest, bad = backup.verify_backup(a.zip)
        print(f"作成日時 {manifest['created_at']} / ファイル {len(manifest['files'])} 件")
        print("OK: 破損なし" if not bad else f"NG: {bad}")
        sys.exit(1 if bad else 0)

    models.init_db()
    if a.cmd == "init":
        done = seed.seed_masters()
        seed.seed_templates()
        print("初期マスタを投入しました" if done else "マスタは投入済みです（変更なし）")
        print("続けて `python manage.py create-admin ID 氏名` で管理者を作成するか、"
              "起動後にブラウザで /setup を開いてください")
    elif a.cmd == "create-admin":
        pw = getpass.getpass("パスワード: ")
        if pw != getpass.getpass("パスワード（確認）: "):
            sys.exit("パスワードが一致しません")
        errs = password_problems(pw, settings.get_int("pw_min_length", 10))
        if errs:
            sys.exit("\n".join(errs))
        seed.seed_masters()
        seed.seed_templates()
        if models.User.get_or_none(models.User.login_id == a.login_id):
            sys.exit(f"ログインID {a.login_id} は既に使われています（reset-password を使ってください）")
        u = models.User.create(login_id=a.login_id, name=a.name, role="admin", password_hash=hash_password(pw))
        audit(None, "create", "user", u.id, f"CLI create-admin {a.login_id}")
        print(f"管理者 {a.login_id} を作成しました")
    elif a.cmd in ("reset-password", "unlock"):
        u = models.User.get_or_none(models.User.login_id == a.login_id)
        if not u:
            sys.exit(f"ログインID {a.login_id} が見つかりません")
        u.failed_count = 0
        u.locked_until = None
        if a.cmd == "reset-password":
            pw = getpass.getpass("新しいパスワード: ")
            if pw != getpass.getpass("新しいパスワード（確認）: "):
                sys.exit("パスワードが一致しません")
            errs = password_problems(pw, settings.get_int("pw_min_length", 10))
            if errs:
                sys.exit("
".join(errs))
            u.password_hash = hash_password(pw)
            u.active = True
            models.Session.delete().where(models.Session.user == u).execute()
        u.save()
        audit(None, "update", "user", u.id, f"CLI {a.cmd} {a.login_id}")
        print(f"{a.login_id}：{'パスワードを再設定しました' if a.cmd == 'reset-password' else 'ロックを解除しました'}")
    elif a.cmd == "demo-reset":
        if not config.DEMO_MODE and input("全データを削除してデモデータを投入します。よろしいですか？ (yes/no): ").strip() != "yes":
            print("中止しました")
            return
        seed.demo_reset()
        print(f"デモデータを投入しました（全ユーザーのパスワード: {seed.DEMO_PASSWORD}）")
        for lid, name, title, dept, role in seed.DEMO_USERS:
            print(f"  {lid:10s} {name}（{models.ROLES[role]}）")
    elif a.cmd == "backup":
        from pathlib import Path
        out = backup.create_backup(Path(a.dest) if a.dest else None, label="auto")
        if not a.dest:
            backup.prune(a.keep)
        audit(None, "backup", "system", "", out.name)
        print(out)
    elif a.cmd == "scan-import":
        imported, unassigned = files.scan_inbox(None)
        for c, att in imported:
            print(f"取込: {att.original_name} -> {c.receipt_no}")
        for p in unassigned:
            print(f"未割当: {p.name}（画面の「取込フォルダ」から手動でひもづけてください）")
    elif a.cmd == "verify-files":
        bad = 0
        n = 0
        for att in models.Attachment.select().where(models.Attachment.disposed_at.is_null()):
            ok, cur = files.verify(att)
            n += 1
            if not ok:
                bad += 1
                print(f"NG: id={att.id} {att.original_name} ({att.case.receipt_no if att.case else '-'})")
        print(f"{n}件検証、異常 {bad}件")
        sys.exit(1 if bad else 0)
    elif a.cmd == "verify-audit":
        ok, n, bad_id = verify_audit_chain()
        print(f"{n}件検証：" + ("OK（改ざんなし）" if ok else f"NG（ID {bad_id} 付近で不整合）"))
        sys.exit(0 if ok else 1)
    elif a.cmd == "retention-report":
        for att in files.expired_attachments():
            print(f"{att.retention_until} {att.case.receipt_no if att.case else '-'} {att.original_name}")


if __name__ == "__main__":
    main()
