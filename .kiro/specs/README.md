# Specs

機能ごとに `<feature-name>/` ディレクトリを作成し、以下 3 ファイルを順に作成・承認します。

1. `requirements.md` — ユーザーストーリーと EARS 形式の受け入れ基準
2. `design.md` — アーキテクチャ・コンポーネント・データモデル
3. `tasks.md` — 実装タスクのチェックリスト

各フェーズはレビュー・承認を得てから次へ進みます。作成には Kiro のスキル（`/kiro-spec-init` → `/kiro-spec-requirements` → `/kiro-spec-design` → `/kiro-spec-tasks`）を使います。テンプレートは Kiro の環境構築で生成された `.kiro/settings/templates/specs/` を参照。
