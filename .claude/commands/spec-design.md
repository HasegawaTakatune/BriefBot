---
description: スペックの design.md を作成する
argument-hint: <feature-name>
---

対象: `.kiro/specs/$ARGUMENTS/`

1. `spec.json` の `approvals.requirements` が true か確認（false なら中止して承認を求める）
2. `.kiro/steering/*`、`requirements.md`、既存コードを調査する
3. `.kiro/settings/templates/specs/design.md` に従い `design.md` を作成する
   - アーキテクチャ（Mermaid 図）、コンポーネント/インターフェース、データモデル、エラー処理、テスト戦略
   - 全要件が設計のどこに対応するかをトレーサビリティ表で示す
4. `spec.json` の phase を `design-generated` に更新し、レビュー・承認を求める
5. 承認されたら `approvals.design` を true にし、`/spec-tasks $ARGUMENTS` を案内
