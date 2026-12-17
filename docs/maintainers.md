# メンテナー向け：GitHub 公開時の設定

1. リポジトリ作成後、CLA 署名保存用ブランチを作成：`git switch --orphan cla-signatures && git commit --allow-empty -m "CLA signatures" && git push origin cla-signatures && git switch main`
2. Settings → Code security → **Private vulnerability reporting** を有効化
3. Settings → Branches → `main` のブランチ保護：CI（test）と **CLA Assistant** のチェック成功を必須に
4. Settings → Actions → Workflow permissions：「Read and write」を許可（CLA ワークフローが署名を書き込むため）
5. CLA.md・LICENSING.md の内容は公開前に弁護士等の専門家に確認することを推奨
