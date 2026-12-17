# 本番運用のための設置

`deploy/` フォルダに設定例があります。

## 共通の注意

- **インターネットに直接公開しないでください。** 院内 LAN（または VPN）からのみアクセスできるようにします。
- `DD_DEMO` は設定しないでください（デモモードは全データを定期的に消去します）。
- `data`（`DD_DATA_DIR`）はプログラムと別の場所（例：`D:\disclodesk-data`、`/var/lib/disclodesk`）にすると、更新・バックアップが楽になります。
- サーバの実行ユーザーは専用のユーザーにし、`data` フォルダの権限をそのユーザーと管理者に限定します。

## Windows

### タスクスケジューラで常時起動

1. `deploy\windows\start.bat` を必要に応じて編集（`DD_DATA_DIR` など）
2. タスクスケジューラ →「タスクの作成」
   - 全般：「ユーザーがログオンしているかどうかにかかわらず実行する」
   - トリガー：「スタートアップ時」
   - 操作：プログラム `C:\DiscloDesk\deploy\windows\start.bat`
   - 設定：「タスクが失敗した場合の再起動の間隔」を設定
3. 同様に `deploy\windows\backup.bat` を「毎日」実行するタスクを作成

### サービスとして登録（NSSM を使う場合）

```bat
nssm install DiscloDesk "C:\DiscloDesk\.venv\Scripts\python.exe" manage.py run --host 0.0.0.0 --port 8080
nssm set DiscloDesk AppDirectory C:\DiscloDesk
nssm set DiscloDesk AppEnvironmentExtra DD_DATA_DIR=D:\disclodesk-data
nssm start DiscloDesk
```

## Linux（systemd）

```bash
sudo useradd --system --home /opt/disclodesk disclodesk
sudo mkdir -p /opt/disclodesk /var/lib/disclodesk
# /opt/disclodesk にソースを配置し、仮想環境を作成
sudo python3 -m venv /opt/disclodesk/.venv
sudo /opt/disclodesk/.venv/bin/pip install -r /opt/disclodesk/requirements.txt
sudo chown -R disclodesk: /var/lib/disclodesk
sudo chmod 750 /var/lib/disclodesk

sudo cp deploy/systemd/disclodesk*.service deploy/systemd/disclodesk-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now disclodesk disclodesk-backup.timer
```

管理コマンドは実行ユーザーと環境変数を合わせて実行します。

```bash
sudo -u disclodesk env DD_DATA_DIR=/var/lib/disclodesk /opt/disclodesk/.venv/bin/python /opt/disclodesk/manage.py verify-audit
```

## HTTPS 化（リバースプロキシ）

院内でも、パスワードと個人情報を平文で流さないよう HTTPS 化を推奨します。

1. DiscloDesk は `127.0.0.1` で待ち受け、nginx / IIS / Apache で HTTPS を終端します（nginx の例：`deploy/nginx-disclodesk.conf`）。
2. DiscloDesk の起動時に次を設定します。
   - `DD_HOST=127.0.0.1`
   - `DD_COOKIE_SECURE=1`（Cookie の Secure 属性と HSTS ヘッダ）
   - `DD_TRUST_PROXY=1`（監査ログに端末の IP を記録するため。**プロキシ経由でしか到達できない場合にのみ**設定）
3. プロキシのアップロード上限（nginx の `client_max_body_size` 等）を `DD_MAX_UPLOAD_MB` に合わせます。

IIS の場合は「URL 書き換え」と「Application Request Routing」でリバースプロキシを構成し、`X-Forwarded-For` を付与します。

## WSGI サーバで動かす

`wsgi.py` の `application` を使います。

```bash
waitress-serve --listen=127.0.0.1:8080 wsgi:application
# Linux で gunicorn を使う場合（SQLite のためワーカーは 1、スレッドで並列化）
gunicorn -w 1 --threads 8 -b 127.0.0.1:8080 wsgi:application
```

> SQLite を使うため、複数プロセス（ワーカー）での起動は推奨しません。

## レンタルサーバ（CGI）で公開デモを動かす

`deploy/cgi/` は、Apache + CGI が使えるレンタルサーバで**公開デモ**を動かすためのものです（本番データを置く用途には使わないでください）。

1. サーバに DiscloDesk 一式を配置し、`pip install --user -r requirements.txt` で依存ライブラリを入れます
2. `deploy/cgi/index.cgi` と `deploy/cgi/.htaccess` を、`manage.py` と同じフォルダにコピーします
3. `index.cgi` の1行目（`#!/usr/bin/env python3`）をサーバの Python のパスに合わせ、`chmod 755 index.cgi` します
4. 改行コードが LF であることを確認します（CRLF だと CGI が起動しません）
5. ブラウザで開き、デモデータが表示されることを確認します
6. `https://サイト/data/`、`/disclodesk/`、`/.git/` 等にアクセスして **403 になること**を必ず確認してください

`index.cgi` はデモモード（`DD_DEMO=1`）を有効にします。CGI はリクエストごとにプロセスを起動するため、
自動リセットはリクエスト時に間隔を判定して実行されます。
