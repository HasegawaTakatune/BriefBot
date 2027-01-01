---
inclusion: always
---

# Technology Stack

> このファイルは **技術選定の方針・コーディング規約・テスト方針** の正です。
> 現在の構成や仕組みの説明は `docs/` を正とし、ここには書き写しません（二重管理を避けるため）。

## 詳細の参照先
| 知りたいこと | 正とする文書 |
|---|---|
| 言語のバージョン・使用ライブラリ | `docs/ARCHITECTURE.md` |
| 開発環境（コンテナ）の作り方・実行方法 | `docs/DOCKER.md` |
| テスト・Lint・型チェックのコマンド、ブランチ・PR・マージの決まり事 | `docs/CONTRIBUTING.md` |
| 定期実行・CLI・処理の流れ・Gemini API の呼び出し | `docs/BACKEND.md` |
| 通知履歴などのデータ形式 | `docs/DATA.md` |
| 設定項目と既定値 | `docs/CONFIG.md` |
| 秘密情報の管理・脆弱性対策 | `docs/SECURITY.md` |
| CI・依存の更新・保守の自動化 | `docs/CICD.md` |

## 技術選定の方針
- 言語は Python、パッケージ管理は uv を使う
- 開発・テストは Docker コンテナ内で行う（PC に Python・uv は入れない）。本番の GitHub Actions では Docker を使わず uv を直接使う
- ローカルの開発では Gemini API を使わない（API キーも不要）。実際の Gemini を使う動作確認は GitHub Actions の手動実行（ドライラン）で行う
- Gemini API は無料枠の範囲内で利用する。呼び出し回数を増やす変更では、記事をまとめて送ることを前提にする
- Discord への通知は Webhook で行う（Bot は使わない）
- 常駐サーバーや外部のデータベースは持たない

## 設計の原則
- **外部 I/O の分離**: Gemini と Discord は `Protocol`（`LlmClient` / `Notifier`）で分離し、テストで差し替えられるようにする
- **元データの優先**: 通知する記事の URL・配信元・公開日時は Gemini の出力を使わず、収集した元データから付ける（存在しないリンクを通知しないため）
- **部分的な失敗で止めない**: フィード 1 件・バッチ 1 つ・ジャンル 1 つの失敗はその範囲だけをスキップし、実行レポート（`RunReport`）に警告またはエラーとして記録する（エラーがあれば終了コードは 0 以外）
- **設定で変える**: 運用で変える値はコードではなく `config/` に置く（`structure.md` の「設定の置き場所」）

## コーディング規約
- すべての関数に型ヒントを付け、`mypy` の strict を通す
- Lint・Format は `ruff` に従う（ルールと行の長さは `pyproject.toml` を正とする）
- 設定モデルは未知の項目を拒否し（`extra="forbid"`）、問題はすべて集めてから報告する
- 小さく、テスト可能な単位で実装する
- 秘密情報（API キー・Webhook URL）をコード・ログ・例外メッセージに出さない

## テスト方針
- `pytest` によるユニットテストを基本とする
- テストで外部 API を実際に呼ばない。フィードは `tests/fixtures/feeds/`、Gemini は `FakeLlmClient`、HTTP 通信は `respx` を使う
- 待機（`sleep`）や時計（`clock`）は引数で差し替えられるようにし、待たずにテストする
- 同梱の設定ファイル（`config/*.yaml`）が読み込めることもテストする

<!-- updated_at: 2026-12-23 / docs/ との二重管理をやめ、方針・規約だけを残した -->
