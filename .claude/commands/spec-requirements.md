---
description: スペックの requirements.md を作成する（EARS 形式）
argument-hint: <feature-name>
---

対象: `.kiro/specs/$ARGUMENTS/`

1. `.kiro/steering/*` と `spec.json` を読む
2. `.kiro/settings/templates/specs/requirements.md` に従い `requirements.md` を作成する
   - ユーザーストーリー（As a / I want / so that）
   - 受け入れ基準は EARS 記法（WHEN/IF/WHILE/WHERE ... SHALL）
   - エッジケース・エラー時の振る舞いも含める
3. `spec.json` の phase を `requirements-generated` に更新
4. 不明点があれば質問としてまとめ、ユーザーのレビュー・承認を求める。承認されるまで design に進まない
5. 承認されたら `approvals.requirements` を true にし、`/spec-design $ARGUMENTS` を案内
