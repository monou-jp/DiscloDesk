# 運用ガイド

## 日々の業務の流れ

1. **受付**（受付担当）：＋受付 → 種別・請求者区分・範囲を入力 → 受付番号採番 → 受付控えを渡す
2. **確認書類**：必要書類のチェックリストで確認結果を記録。不備は「補正待ち」に
3. **主治医意見照会**：照会を登録 → 医師が「意見照会」画面で回答（または照会票を紙で回し代行入力）
4. **決定案と承認申請**：決定区分・理由を入力して承認申請 → 承認者が承認／差戻し
5. **手数料**：枚数等を入力して自動計算 → 確定 → 請求書 → 入金記録 → 領収書
6. **資料準備**：電子カルテから出力した PDF を取込（または添付）→ 必要ならパスワード付PDF化
7. **交付前ダブルチェック**（別の職員）→ **交付記録**（受領書に署名をもらう）→ 完了
8. **保管期限**：期限切れの資料を「保管期限」画面から廃棄（記録は残る）
9. **年度末**：「統計」から年次報告を出力

## 電子カルテの開示 PDF 出力ツールとの連携

電子カルテから開示用 PDF を出力する既存ツールの**出力先フォルダ**を「取込フォルダ」（管理 → 初期設定）に設定します。

- ファイル名に**受付番号**を含めて出力すると、自動で案件にひもづきます（例：`2026-0012_開示資料.pdf`。`2026_0012` のような区切りの違いも吸収）
- 「取込」画面の「受付番号で自動ひもづけ」、または `python manage.py scan-import` の定期実行で取り込みます
- 判別できないファイルは一覧に残り、受付番号を入力して手動で取り込めます
- 取込時に SHA-256・ページ数を記録。元ファイルは設定により `_imported` へ移動／削除／保持
- ネットワーク共有フォルダ（`\\ehr-server\kaiji_out` など）も指定できます。サーバの実行ユーザーに読み書き権限が必要です

> [!CAUTION]
> 取込フォルダには、開示資料の出力専用のフォルダを指定してください。「取込後の元ファイル」を「削除」にしている場合、
> フォルダ内の対象ファイル（PDF・画像等）は取込後に削除されます。

## バックアップと復元

```bash
# バックアップ（DB＋添付ファイル＋SHA-256一覧を1つのzipに。30世代保持）
python manage.py backup --keep 30
# 別ドライブ・NASへ直接
python manage.py backup --dest \\nas\backup\disclodesk

# 整合性確認
python manage.py verify-backup data/backups/disclodesk_backup_YYYYMMDD_HHMMSS_auto.zip

# 復元（サーバを停止してから。現在のデータは data/before_restore_日時 に自動退避）
python manage.py restore data/backups/disclodesk_backup_....zip
```

- 毎日の定期実行をタスクスケジューラ／cron／systemd timer に登録してください（例：`deploy/windows/backup.bat`、`deploy/systemd/disclodesk-backup.timer`）。
- 画面（管理 → バックアップ）からも作成・ダウンロードできます。復元は稼働中の上書き事故を避けるため CLI のみです。
- DB は SQLite のオンラインバックアップ API で取得するため、稼働中でも整合性のとれたコピーになります。
- **zip には個人情報が含まれ、暗号化されていません。** 保管媒体の暗号化（BitLocker 等）・持ち出し管理は院内規程に従ってください。
- バックアップは同じディスクだけでなく、別の媒体・別の場所にも保管してください（ランサムウェア対策としてオフライン保管も推奨）。
- 定期的に、別の PC で復元できることを確認してください。

## 管理コマンド一覧

| コマンド | 内容 |
|---|---|
| `python manage.py run [--host H] [--port P]` | サーバ起動 |
| `python manage.py init` | DB 作成＋初期マスタ投入 |
| `python manage.py create-admin LOGIN_ID 氏名` | 管理者を作成（パスワードは対話入力） |
| `python manage.py reset-password LOGIN_ID` | パスワードを再設定（対話入力）。ロック解除・有効化も行う |
| `python manage.py unlock LOGIN_ID` | ログイン失敗によるロックを解除 |
| `python manage.py backup [--keep N] [--dest DIR]` | バックアップ作成（古いものを削除） |
| `python manage.py verify-backup ZIP` | バックアップの整合性確認 |
| `python manage.py restore ZIP [--yes]` | バックアップから復元（サーバ停止中に実行） |
| `python manage.py scan-import` | 取込フォルダを走査して受付番号にひもづけ（定期実行用） |
| `python manage.py verify-files` | 全保管ファイルのハッシュ検証（改ざん・破損の検出） |
| `python manage.py verify-audit` | 監査ログのハッシュチェーン検証 |
| `python manage.py retention-report` | 保管期限切れ資料の一覧 |
| `python manage.py demo-reset` | 全データを消してデモデータを投入（デモ用） |

`verify-files`・`verify-audit` は異常があると終了コード 1 を返すので、定期実行して監視に使えます。

## 管理者がログインできなくなったとき

サーバ上で次を実行します（パスワードを対話入力で再設定し、ロックも解除されます）。

```bash
python manage.py reset-password admin
```

## 定期点検の例

| 頻度 | 作業 |
|---|---|
| 毎日 | バックアップ（自動）、`scan-import`（自動・任意） |
| 毎週 | ダッシュボードで期限超過・入金待ちを確認 |
| 毎月 | `verify-files`、`verify-audit`、バックアップの復元テスト、不要になったユーザーの無効化 |
| 毎年 | 保管期限切れ資料の廃棄、年次統計の出力、料金表・期限ルール・様式の見直し、依存ライブラリの更新 |
