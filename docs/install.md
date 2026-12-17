# インストールガイド

## 1. 動作環境

| 項目 | 内容 |
|---|---|
| OS | Windows 10/11、Windows Server 2016 以降、Linux、macOS |
| Python | 3.10 以上（[python.org](https://www.python.org/) からインストール。Windows ではインストール時に「Add python.exe to PATH」にチェック） |
| ディスク | プログラム 数十MB ＋ 保管する開示資料の容量（PDF の量に応じて） |
| メモリ | 512MB 以上の空き |
| ブラウザ | Edge / Chrome / Safari / Firefox の最新版 |

サーバ専用機は不要です。院内 LAN の常時起動している PC または仮想マシン 1 台で動きます。

## 2. ソースコードの取得

Git を使う場合：

```bash
git clone https://github.com/monou-jp/DiscloDesk.git
cd DiscloDesk
```

Git を使わない場合は、GitHub の [Releases](https://github.com/monou-jp/DiscloDesk/releases) またはリポジトリの「Code → Download ZIP」からダウンロードして展開します。
以下、展開したフォルダ（`manage.py` があるフォルダ）で作業します。

## 3. 依存ライブラリのインストール

```bash
python -m venv .venv
```

仮想環境を有効にします。

| OS | コマンド |
|---|---|
| Windows（PowerShell） | `.venv\Scripts\Activate.ps1`（実行ポリシーのエラーが出る場合は `.venv\Scripts\activate.bat` をコマンドプロンプトで） |
| Linux / macOS | `source .venv/bin/activate` |

```bash
pip install -r requirements.txt
```

### インターネットに接続できない（閉域網の）サーバへのインストール

1. インターネットに接続できる PC（サーバと同じ OS・同じ Python バージョン）で：
   ```bash
   pip download -r requirements.txt -d wheels
   ```
2. DiscloDesk のフォルダと `wheels` フォルダを USB メモリ等でサーバへ持ち込みます。
3. サーバで：
   ```bash
   python -m venv .venv
   # 仮想環境を有効化してから
   pip install --no-index --find-links wheels -r requirements.txt
   ```

## 4. 起動

```bash
python manage.py run --host 0.0.0.0 --port 8080
```

- `--host 0.0.0.0` で院内の他の端末からアクセスできます。サーバ自身からのみ使う場合は省略（`127.0.0.1`）。
- 院内の他端末からは `http://サーバのIPアドレス:8080/` を開きます。
- Windows ではファイアウォールの許可を求められることがあります。**「プライベートネットワーク」のみ**許可してください。

停止は `Ctrl + C` です。常時起動の設定は [本番運用のための設置](deploy.md) を参照してください。

## 5. 初回セットアップ

1. ブラウザでアクセスすると、**初回セットアップ画面**が表示されます。
2. 医療機関名・所在地等と、最初の**システム管理者**のログイン ID・パスワードを登録します。
   初期マスタ（請求種別・必要書類・決定区分等）と帳票様式のサンプルが同時に投入されます。
3. 登録後、「管理 → 初期設定」画面に移動します。チェックリストに沿って、[設定ガイド](configuration.md) を参考に院内規程に合わせて設定してください。

> [!CAUTION]
> 初回セットアップ画面は、ユーザーが1人もいない間は**誰でも開けます**。
> サーバを起動したら、ほかの人がアクセスする前にすぐにセットアップを完了してください。

コマンドラインで初期化する場合：

```bash
python manage.py init
python manage.py create-admin admin "情報システム 太郎"   # パスワードは対話入力
```

## 6. デモデータで試す

架空の患者・請求データ（約30件・過去14か月分）を投入した状態で試せます。

```bash
# Linux / macOS
DD_DEMO=1 python manage.py run
# Windows（PowerShell）
$env:DD_DEMO="1"; python manage.py run
# Windows（コマンドプロンプト）
set DD_DEMO=1
python manage.py run
```

ログイン画面にデモ用アカウントが表示されます（パスワードはすべて `Demo-1234`）。

| ID | 役割 | 用途 |
|---|---|---|
| admin | システム管理者 | 全機能 |
| jimu1 / jimu2 | 受付担当 | 受付〜交付（ダブルチェックは2人で） |
| dr_naika / dr_geka / dr_ortho | 医師 | 意見照会への回答（担当案件のみ閲覧） |
| kanri | 審査承認者 | 承認フロー第1段階 |
| fukuin | 審査承認者 | 開示請求の最終決裁（個人指定の例） |
| jimucho | 審査承認者 | 外部照会の最終決裁 |
| etsuran | 閲覧者 | 閲覧のみ |

- デモモードは起動時と一定時間ごと（既定 6 時間、`DD_DEMO_RESET_HOURS`）に**全データを消去**して再投入します。
- 手動リセット：`python manage.py demo-reset` または 管理 → バックアップ画面のボタン
- デモモードではパスワード変更・取込フォルダの変更を無効化し、アップロード上限を 10MB にしています。

> [!WARNING]
> デモで使った `data` フォルダを本番に流用しないでください。本番では `data` フォルダを削除（または `DD_DATA_DIR` で別の場所を指定）してから起動します。

## 7. Docker で動かす

```bash
docker build -t disclodesk .
# 本番相当（データは名前付きボリュームに保存）
docker run -d --name disclodesk -p 8080:8080 -v disclodesk-data:/data --restart unless-stopped disclodesk
# デモ
docker run --rm -p 8080:8080 -e DD_DEMO=1 disclodesk
```

管理コマンドは `docker exec -it disclodesk python manage.py <コマンド>` で実行できます。

## 8. 更新（バージョンアップ）

1. [バックアップ](operations.md#バックアップと復元)を取得します：`python manage.py backup`
2. サーバを停止します。
3. 新しいバージョンのファイルで上書きします（`data` フォルダは残します）。Git の場合は `git pull`。
4. `pip install -r requirements.txt` を再実行します。
5. 起動します。テーブルの追加は起動時に自動で行われます。

変更点は [CHANGELOG.md](../CHANGELOG.md) を確認してください。

## 9. アンインストール

サーバを停止し、フォルダを削除します。`data` フォルダ（または `DD_DATA_DIR`）には患者の個人情報が含まれるため、
院内の情報機器廃棄手順に従って消去してください。
