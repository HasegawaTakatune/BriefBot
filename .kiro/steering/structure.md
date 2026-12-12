---
inclusion: always
---

# Project Structure

> ディレクトリ構成と配置ルールを定義します。

```
BriefBot/
├── .kiro/
│   ├── steering/     # プロジェクト全体の前提知識（product / tech / structure）
│   ├── specs/        # 機能ごとのスペック（requirements / design / tasks）
│   ├── templates/    # スペック文書のテンプレート
│   └── hooks/        # Kiro エージェントフック
├── .claude/commands/ # Claude Code 用スペック駆動コマンド
└── src/              # TODO: アプリケーションコード
```

## 命名規則
- スペックディレクトリ: `.kiro/specs/<feature-name>/`（kebab-case）
<!-- TODO: ファイル・モジュールの命名規則 -->
