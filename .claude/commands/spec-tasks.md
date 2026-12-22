---
description: スペックの tasks.md（実装計画）を作成する
argument-hint: <feature-name>
---

対象: `.kiro/specs/$ARGUMENTS/`

1. `approvals.design` が true か確認（false なら中止）
2. `requirements.md` と `design.md` を読み、`.kiro/settings/templates/specs/tasks.md` に従い `tasks.md` を作成する
   - コーディング作業のみ（デプロイ・ユーザーテスト等は含めない）
   - テスト駆動で小さく積み上がる順序に並べる
   - 各タスクに `_Requirements: x.y_` を付与
3. `spec.json` の phase を `tasks-generated` に更新し、レビュー・承認を求める
4. 承認されたら `approvals.tasks` を true にし、`/spec-impl $ARGUMENTS` を案内
