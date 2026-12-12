# BriefBot

<!-- TODO: プロジェクト概要 -->

## 開発スタイル
セットアップ手順（API キー・Discord・GitHub Secrets）は [docs/SETUP.md](docs/SETUP.md) を参照してください。

Kiro スタイルのスペック駆動開発を採用しています。詳細は [CLAUDE.md](CLAUDE.md) と `.kiro/` を参照してください。

```
.kiro/steering/   プロジェクト全体の前提（product / tech / structure）
.kiro/specs/      機能ごとのスペック（requirements → design → tasks）
.kiro/templates/  スペック文書テンプレート
.claude/commands/ Claude Code 用スラッシュコマンド（/spec-init など）
```
