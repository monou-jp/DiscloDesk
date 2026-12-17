# コントリビューションガイド

DiscloDesk への関心をお寄せいただきありがとうございます。不具合報告・改善提案・プルリクエストを歓迎します。

## はじめに必ずお読みください

- **脆弱性**は公開の Issue に書かず、[SECURITY.md](SECURITY.md) の方法で非公開で報告してください。
- Issue・プルリクエスト・スクリーンショット・テストデータに、**実在の患者情報・個人情報・院内の情報を含めないでください**。
  デモデータ（`DD_DEMO=1`）や架空のデータを使ってください。
- DiscloDesk はデュアルライセンス（AGPL-3.0-or-later ＋ 有償の商用ライセンス）です。
  プルリクエストをマージするには、**[コントリビューター・ライセンス契約（CLA）](CLA.md) への同意が必要**です（下記）。

## CLA（コントリビューター・ライセンス契約）

DiscloDesk は、AGPL で公開しつつ、ソースコードの公開を条件としない有償ライセンスも提供しています（[LICENSING.md](LICENSING.md)）。
このため、あなたの貢献を AGPL 以外の条件でも利用・再許諾できるよう、CLA への同意をお願いしています。
著作権の譲渡ではなく、あなたは自分の貢献を引き続き自由に利用できます。

1. プルリクエストを作成すると、CLA Assistant ボットがコメントで案内します。
2. [CLA.md](CLA.md) を読み、同意する場合はプルリクエストに次の文をそのままコメントしてください。
   ```
   I have read the CLA Document and I hereby sign the CLA
   ```
3. 署名は一度だけで、以降のプルリクエストにも適用されます。勤務先の業務として貢献する場合は、事前に勤務先の許可を得てください。

プルリクエストのテンプレートにも同意のチェック欄があります。チェックが無い、または CLA の署名が無いプルリクエストはマージできません。

## 開発環境

```bash
git clone https://github.com/monou-jp/DiscloDesk.git
cd DiscloDesk
python -m venv .venv
# Windows: .venv\Scripts\activate   Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt

# デモデータで起動（データは data/ に作られ、Git 管理外）
DD_DEMO=1 python manage.py run          # Windows (PowerShell): $env:DD_DEMO="1"; python manage.py run
# テスト
python -m pytest
```

## 方針

- **院内完結**：外部サービス・CDN・外部 API に依存する機能は追加しません。CSS/JS も同梱します。
- **軽量**：依存ライブラリを増やす場合は理由を説明してください。
- **制度値をコードに書かない**：期限日数・料金・法令の条番号・帳票の文言などはマスタまたは設定で持ちます。
- **記録を消さない**：案件・版・監査ログは削除せず、無効化や新しい版で対応します。
- **セキュリティ**：新しい画面では権限チェック（`require()`）、POST の CSRF、監査ログ（`log()`）を忘れずに。
  帳票テンプレートから参照できる値を増やす場合は `disclodesk/docs.py` のサンドボックス設定を確認してください。

## プルリクエストの流れ

1. 大きな変更は、先に Issue で方針を相談してください。
2. `main` から作業ブランチを作成します。
3. 変更にはテスト（`tests/`）を追加し、`python -m pytest` が通ることを確認します。
4. 新しいソースファイルの先頭には次のヘッダーを付けてください。
   ```python
   # SPDX-License-Identifier: AGPL-3.0-or-later
   # Copyright (C) 2026 門王 (monou.jp) and contributors
   ```
5. プルリクエストのテンプレートに沿って説明を書き、CLA に署名します。

## コーディング規約

- Python 3.10 以上で動くこと。PEP 8 に準拠（1行 120 文字程度まで可）
- 画面の文言・コメントは日本語
- 依存を増やさない範囲で、標準ライブラリを優先
