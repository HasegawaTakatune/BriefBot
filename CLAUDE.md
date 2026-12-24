# BriefBot — AI 開発ガイド

このプロジェクトは **Kiro スタイルのスペック駆動開発** を採用しています。
Kiro IDE と Claude Code のどちらからでも同じ `.kiro/` 構成で作業できます。

## 必ず読むもの
作業開始前に `.kiro/steering/` の全ファイルを読むこと。
- `product.md` — プロダクトの目的・機能
- `tech.md` — 技術選定の方針・規約・テスト方針（バージョン・コマンドなどの詳細は `docs/` への参照）
- `structure.md` — 配置と命名のルール（ディレクトリ構成の一覧は `docs/ARCHITECTURE.md`）

## ワークフロー
新機能は以下の 3 フェーズで進める。**各フェーズでユーザーの承認を得てから次へ進む。**

コマンドは Kiro のスキル（`.claude/skills/kiro-*`）を使う。テンプレートは `.kiro/settings/templates/` を正とする。

| フェーズ | 成果物 | コマンド |
|---|---|---|
| 0. 初期化 | `.kiro/specs/<feature>/spec.json` | `/kiro-spec-init <機能の説明>` |
| 1. 要件 | `requirements.md`（EARS 形式） | `/kiro-spec-requirements <feature>` |
| 2. 設計 | `design.md` | `/kiro-spec-design <feature>` |
| 3. タスク | `tasks.md` | `/kiro-spec-tasks <feature>` |
| 4. 実装 | コード + テスト | `/kiro-impl <feature> <タスク番号>` |

その他:
- 進捗確認: `/kiro-spec-status <feature>`
- steering の作成・同期: `/kiro-steering`
- 着手前の進め方の判断（既存スペックの更新か・新規スペックか・スペック不要か）: `/kiro-discovery <やりたいこと>`
- 検証: `/kiro-validate-gap`（既存コードとの差分）、`/kiro-validate-design`（設計レビュー）、`/kiro-validate-impl`（実装後の統合確認）

## ルール
- 承認されていないスペックに基づいて実装しない
- 実装は tasks.md のタスク単位で 1 つずつ行い、完了したら `[x]` を付ける（`/kiro-impl` はタスク番号を指定して実行する）
- 実装中に要件・設計の変更が必要になったら、先にスペック文書を更新して承認を得る
- 小さな修正やバグ修正はスペック不要（判断に迷う場合はユーザーに確認）
