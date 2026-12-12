---
description: tasks.md のタスクを実装する
argument-hint: <feature-name> [task-number]
---

入力: $ARGUMENTS （タスク番号省略時は未完了の最初のタスク）

1. `approvals.tasks` が true か確認（false なら中止）
2. steering・requirements・design・tasks を読む
3. 対象タスクを **1 つだけ** 実装する（テストを先に書き、実装し、テストを通す）
4. 完了したら `tasks.md` の該当チェックを `[x]` にし、変更内容を報告する
5. 自動で次のタスクに進まず、ユーザーの指示を待つ
