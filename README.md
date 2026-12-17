# DiscloDesk（ディスクロデスク）

**診療情報開示請求・外部照会 受付管理システム**

[![CI](https://github.com/monou-jp/DiscloDesk/actions/workflows/ci.yml/badge.svg)](https://github.com/monou-jp/DiscloDesk/actions/workflows/ci.yml)
[![License: AGPL v3+](https://img.shields.io/badge/License-AGPL_v3%2B-blue.svg)](LICENSING.md)

カルテ開示請求や、弁護士会・警察・裁判所・保険会社などからの外部照会について、
**受付 → 本人確認 → 主治医意見照会 → 院内審査・承認 → 手数料 → 交付 → 資料保管・廃棄** までを一元管理する、
院内 LAN で完結する軽量な Web システムです。

「**いつ・誰が・何を根拠に・何を渡したか**」を後から確実に説明できることを最優先に設計しています。

門王（[monou.jp](https://monou.jp)）が公開する医療機関向け OSS シリーズの1つです。

> [!IMPORTANT]
> 初期投入される料金・期限日数・祝日・法令の条番号・帳票の文言は**すべてサンプル**です。
> 導入時に院内規程と最新の法令・ガイドライン・通知を確認して設定してください。本ソフトウェアは法的判断を代行するものではなく、無保証です。

---

## 特徴

- **院内完結**：外部クラウド・外部 API・CDN を一切使いません。閉域網で動きます。
- **軽量**：Python ＋ Bottle ＋ peewee ＋ SQLite ＋ Jinja2。DB サーバ不要、事務用 PC 1台でも動きます。
- **PC・タブレット・スマホ対応**：主治医はスマホから意見照会に回答できます。
- **制度・規程はマスタ管理**：請求種別、必要書類、期限、料金、決定区分、不開示理由、帳票様式、承認フローを画面で変更できます。
- **版管理**：期限ルール・料金表・帳票様式は適用期間つきの版で管理し、案件には受付日時点の版を適用します。
- **改ざん検知**：開示資料は SHA-256 で記録し交付時に再検証。監査ログはハッシュチェーンで改変・削除を検出します。

主な機能：受付・必要書類チェック／主治医意見照会／決定案と多段階承認（差戻し履歴つき）／期限管理（営業日・休診日、外部照会の先方期限）／
手数料計算・請求書・領収書／交付前ダブルチェック／交付記録／パスワード付 PDF（AES-256）／保管期限と廃棄記録／
電子カルテ出力フォルダからの自動取込／統計・年次報告／CSV 入出力（既存 Excel 台帳の移行）／監査ログ／バックアップ・復元。
詳しくは [機能一覧](docs/features.md) を参照してください。

## すぐに試す（デモデータ）

Python 3.10 以上が必要です。

```bash
git clone https://github.com/monou-jp/DiscloDesk.git
cd DiscloDesk
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# デモモードで起動（架空のデータを自動投入）
# Linux/macOS:
DD_DEMO=1 python manage.py run
# Windows (PowerShell):
#   $env:DD_DEMO="1"; python manage.py run
```

ブラウザで <http://127.0.0.1:8080/> を開き、ログイン画面に表示されるデモ用アカウント（例：`admin` / `Demo-1234`）でログインします。

Docker の場合：

```bash
docker build -t disclodesk .
docker run --rm -p 8080:8080 -e DD_DEMO=1 disclodesk
```

> [!WARNING]
> デモモードは**定期的に全データを消去**します。本番運用では `DD_DEMO` を設定しないでください。

## 本番導入

```bash
pip install -r requirements.txt
python manage.py run --host 0.0.0.0 --port 8080
```

初回アクセス時に**初回セットアップ画面**が表示され、医療機関情報と最初の管理者を登録します。
その後「管理」メニューで料金表・期限ルール・帳票様式などを院内規程に合わせて設定します。

| ドキュメント | 内容 |
|---|---|
| [インストールガイド](docs/install.md) | 動作環境、インストール（閉域網・Docker を含む）、初回セットアップ |
| [設定ガイド](docs/configuration.md) | 環境変数、初期設定、マスタ・料金表・承認フロー・帳票様式、既存台帳の移行 |
| [運用ガイド](docs/operations.md) | 日々の業務の流れ、電子カルテ連携、バックアップと復元、管理コマンド |
| [本番運用のための設置](docs/deploy.md) | 常時起動（Windows/Linux）、HTTPS リバースプロキシ、公開デモ（CGI） |
| [セキュリティ](docs/security.md) | セキュリティ機能と、設置・運用のチェックリスト |
| [機能一覧・設計方針](docs/features.md) | 機能の詳細、追加・見送った機能と理由、データ構造 |
| [変更履歴](CHANGELOG.md) | バージョンごとの変更点 |

## 動作環境

| 項目 | 内容 |
|---|---|
| OS | Windows 10/11、Windows Server、Linux、macOS |
| Python | 3.10 以上 |
| 依存 | bottle, peewee, jinja2, pypdf, cryptography, waitress（`requirements.txt`） |
| ブラウザ | Edge / Chrome / Safari / Firefox の最新版（スマホ・タブレット可） |
| 規模の目安 | 同時利用 数名〜十数名、年間 数百〜数千件 |

## ファイル構成

```
DiscloDesk/
├── manage.py            管理コマンド（起動・初期化・バックアップ・復元・検証）
├── wsgi.py              WSGI エントリ（waitress / gunicorn / mod_wsgi 等）
├── disclodesk/          アプリ本体（Python）
├── templates/           画面テンプレート（Jinja2）
├── static/              CSS / JS（同梱、外部 CDN なし）
├── sample_data/         CSV のサンプル（台帳移行テンプレート等。すべて架空のデータ）
├── deploy/              設置用の設定例（systemd、Windows、nginx、CGI デモ）
├── docs/                ドキュメント
├── tests/               自動テスト（pytest）
└── data/                ※実行時に作成（DB・添付・バックアップ）。Git 管理外
```

## ライセンス

DiscloDesk は **デュアルライセンス** です。詳しくは [LICENSING.md](LICENSING.md) を参照してください。

- **GNU Affero General Public License v3.0 以降（AGPL-3.0-or-later）**：どなたでも無償で利用・改変・再配布できます。
  改変版をネットワーク経由で利用させる場合は、利用者に改変後のソースコードを提供する必要があります。
- **商用ライセンス（有償）**：ソースコードの公開を条件としない独自ライセンスを、門王（[monou.jp](https://monou.jp)）が提供しています。

Copyright (C) 2026 門王 (monou.jp)

## コントリビューション

不具合報告・改善提案・プルリクエストを歓迎します。[CONTRIBUTING.md](CONTRIBUTING.md) をお読みください。
プルリクエストには [コントリビューター・ライセンス契約（CLA）](CLA.md) への同意が必要です。
脆弱性は [SECURITY.md](SECURITY.md) の方法で非公開でご報告ください。

導入支援・カスタマイズ・商用ライセンスのご相談は 門王（[monou.jp](https://monou.jp)）まで。
