# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 門王 (monou.jp)
"""病院ごとの設定（DB の Setting テーブル）"""
from .models import Setting
from . import config

# key: (既定値, 表示名, 説明, 種類)
DEFAULTS = {
    "hospital_name": ("サンプル病院", "医療機関名", "帳票のヘッダー等に表示", "text"),
    "hospital_zip": ("000-0000", "郵便番号", "", "text"),
    "hospital_address": ("○○県○○市○○町1-2-3", "所在地", "", "text"),
    "hospital_phone": ("000-000-0000", "電話番号", "", "text"),
    "hospital_director": ("院長　○○ ○○", "開設者・管理者名", "通知書の差出人欄", "text"),
    "window_dept": ("医事課 診療情報管理室", "窓口部署", "受付票・通知書の担当窓口", "text"),
    "receipt_format": ("{fy}-{seq:04d}", "受付番号の形式",
                       "{fy}=年度, {year}=暦年, {month}=月, {prefix}=種別カテゴリ記号, {seq}=連番", "text"),
    "receipt_reset": ("fiscal", "連番のリセット単位", "fiscal=年度 / year=暦年 / never=リセットしない", "select:fiscal,year,never"),
    "fiscal_start_month": ("4", "年度開始月", "統計・採番の年度区切り", "int"),
    "due_warn_days": ("3", "期限接近の警告日数（既定）", "期限ルールに個別指定が無い場合に使用", "int"),
    "retention_years_delivered": ("5", "交付資料の保管年数（サンプル）",
                                  "院内規程で定めた年数を設定。法定年限は各自確認のこと", "int"),
    "retention_years_identity": ("1", "本人確認書類画像の保管年数（サンプル）",
                                 "必要最小限の保管を推奨。院内規程に合わせて設定", "int"),
    "retention_years_other": ("5", "その他添付の保管年数（サンプル）", "", "int"),
    "import_dir": (str(config.IMPORT_DIR_DEFAULT), "取込フォルダ",
                   "電子カルテの開示PDF出力先。ファイル名に受付番号を含めると自動でひもづけ", "text"),
    "import_after": ("move", "取込後の元ファイル", "move=取込済フォルダへ移動 / delete=削除 / keep=残す", "select:move,delete,keep"),
    "session_timeout_min": ("30", "無操作ログアウト（分）", "", "int"),
    "pw_min_length": ("10", "パスワード最小文字数", "", "int"),
    "login_lock_count": ("5", "ログイン失敗でロックする回数", "", "int"),
    "login_lock_min": ("15", "ロック時間（分）", "", "int"),
    "mask_list_names": ("0", "一覧で患者氏名を一部マスク", "1=マスクする（のぞき見対策）", "select:0,1"),
    "double_check_required": ("1", "交付前ダブルチェックを必須にする", "1=必須 / 0=任意", "select:0,1"),
    "pdf_password_length": ("12", "パスワード付PDFの自動生成パスワード長", "", "int"),
    "setup_done": ("0", "初期設定完了", "", "hidden"),
}


def get(key, default=None):
    row = Setting.get_or_none(Setting.key == key)
    if row is not None:
        return row.value
    if key in DEFAULTS:
        return DEFAULTS[key][0]
    return default


def get_int(key, default=0):
    try:
        return int(get(key, default))
    except (TypeError, ValueError):
        return default


def set(key, value):  # noqa: A001
    Setting.insert(key=key, value=str(value)).on_conflict_replace().execute()


def all_settings():
    out = {}
    for k, (dflt, label, desc, kind) in DEFAULTS.items():
        out[k] = {"value": get(k), "label": label, "desc": desc, "kind": kind}
    return out


def hospital():
    return {k.replace("hospital_", ""): get(k) for k in DEFAULTS if k.startswith("hospital_")} | {
        "window_dept": get("window_dept")}
