---
description: 新しい機能スペックを初期化する
argument-hint: <feature-name> <機能の概要>
---

新しいスペックを初期化します。入力: $ARGUMENTS

1. `.kiro/steering/` の全ファイルを読み、プロダクト前提を把握する
2. 機能名を kebab-case で決め、`.kiro/specs/<feature-name>/` を作成する（既存なら中止して報告）
3. `spec.json` を作成する:
   ```json
   { "feature": "<feature-name>", "description": "<概要>", "phase": "initialized",
     "approvals": { "requirements": false, "design": false, "tasks": false } }
   ```
4. 次のステップとして `/spec-requirements <feature-name>` を案内する
