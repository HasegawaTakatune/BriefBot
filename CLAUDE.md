# BriefBot — AI 開発ガイド

このプロジェクトは **Kiro スタイルのスペック駆動開発** を採用しています。
Kiro IDE と Claude Code のどちらからでも同じ `.kiro/` 構成で作業できます。

## 必ず読むもの
作業開始前に `.kiro/steering/` の全ファイルを読むこと。
- `product.md` — プロダクトの目的・機能
- `tech.md` — 技術スタック・規約・コマンド
- `structure.md` — ディレクトリ構成

## ワークフロー
新機能は以下の 3 フェーズで進める。**各フェーズでユーザーの承認を得てから次へ進む。**

| フェーズ | 成果物 | コマンド |
|---|---|---|
| 0. 初期化 | `.kiro/specs/<feature>/spec.json` | `/spec-init <feature> <概要>` |
| 1. 要件 | `requirements.md`（EARS 形式） | `/spec-requirements <feature>` |
| 2. 設計 | `design.md` | `/spec-design <feature>` |
| 3. タスク | `tasks.md` | `/spec-tasks <feature>` |
| 4. 実装 | コード + テスト | `/spec-impl <feature> [task]` |

その他: `/spec-status`（進捗確認）、`/steering`（steering 更新）

## ルール
- 承認されていないスペックに基づいて実装しない
- 実装は tasks.md のタスク単位で 1 つずつ行い、完了したら `[x]` を付ける
- 実装中に要件・設計の変更が必要になったら、先にスペック文書を更新して承認を得る
- 小さな修正やバグ修正はスペック不要（判断に迷う場合はユーザーに確認）
