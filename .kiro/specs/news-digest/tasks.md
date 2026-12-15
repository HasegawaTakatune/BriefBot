# Implementation Plan

各タスクはテストを先に書き（Red）、実装して通し（Green）、整える（Refactor）順で進める。
完了したら `[ ]` を `[x]` に更新する。

- [x] 1. プロジェクト基盤のセットアップ
  - `pyproject.toml` を作成（Python 3.12、src レイアウト、依存: feedparser / httpx / google-genai / pydantic / pyyaml / tenacity / python-dotenv、dev: pytest / pytest-asyncio / respx / ruff / mypy）
  - ruff・mypy・pytest の設定を `pyproject.toml` に記載し、`uv.lock` を生成
  - `src/briefbot/__init__.py`、空の `__main__.py`、`tests/` と `tests/fixtures/` を作成
  - `.env.example`（`GEMINI_API_KEY` と Webhook 4 種）を作成
  - `uv run pytest` / `ruff check` / `mypy src` が通ることを確認するスモークテストを追加
  - _Requirements: 1.3_

- [x] 2. ドメインモデルと実行レポート
- [x] 2.1 ドメインモデルの実装
  - `models.py` に `GenreId`、`FeedSource`、`Article`、`ScoredArticle`、`DigestItem` を pydantic で定義
  - tz-aware な日時の強制、`importance` の 1〜5 制約をテスト
  - _Requirements: 3.2, 5.5_
- [x] 2.2 RunReport とログのマスク
  - `report.py` に `RunReport`（warn / error / count / summary / exit_code）を実装
  - 終了コード（0 / 1 / 2）の判定をテスト
  - API キー・Webhook URL をマスクする logging フィルタを実装し、マスクされることをテスト
  - _Requirements: 9.3, 9.4, 9.5_

- [x] 3. 設定の読み込みと検証
- [x] 3.1 設定モデルとローダー
  - `config.py` に `Settings` / `GenreConfig` / `FeedConfig` / `TopicConfig` / `AppConfig` と `load_config(config_dir)` を実装
  - ジャンル別の `selection` 上書きのマージを実装
  - 不正パターン（必須項目欠落・未定義ジャンル ID・URL 形式・`owner/repo` 形式・名前重複）で `ConfigError` がファイル名と項目を含むことをテスト
  - _Requirements: 2.1, 2.2, 2.3, 2.6, 7.3_
- [x] 3.2 自動フィード展開
  - `expand_feeds(config)` を実装（topic.feeds → lang-framework、github → releases.atom、community_feeds 有効時のみ Zenn / Qiita、無効なフィード・追跡対象の除外、同一 URL の統合）
  - 各パターンをテスト
  - _Requirements: 2.4, 2.5, 2.8_
- [x] 3.3 初期設定ファイルの作成
  - `config/settings.yaml`・`genres.yaml`・`feeds.yaml`（調査済み候補すべて）・`topics.yaml`（Laravel / Python / TypeScript / Vue / Nuxt / PHP / Rust、Zenn・Qiita 名つき）を作成
  - リポジトリ同梱の `config/` が `load_config` で検証を通ることをテスト
  - _Requirements: 2.7, 2.8_

- [x] 4. 重複排除
- [x] 4.1 URL 正規化と重複排除
  - `urlnorm.py` に `normalize_url` と `dedup_by_url` を実装
  - トラッキングパラメータ（utm_* / fbclid / gclid）・末尾スラッシュ・大文字小文字・フラグメント・クエリ順の差異をテスト
  - 重複時に固定ジャンルフィード由来の記事が残ることをテスト
  - _Requirements: 4.1, 4.2_
- [x] 4.2 通知履歴（直近 24 時間の重複排除）
  - `history.py` に `HistoryEntry` / `NotifiedDigest` / `NotificationHistory`（load / is_notified / recent_digests / record / save）を実装
  - `settings.yaml` に `history`（path / retention_hours）を追加し、`config.py` の `Settings` で検証
  - `DigestItem` に `member_urls`（グループ全記事の正規化 URL）を追加
  - 24 時間超の破棄、ファイルなし・破損時の空履歴と警告、URL 照合、ジャンル別の通知済み一覧（同じ通知の URL 違いは 1 件）、保存と再読み込みの往復をテスト
  - _Requirements: 4.3, 4.4, 4.6, 4.7_

- [x] 5. フィード収集
- [x] 5.1 フィード解析と記事抽出
  - `tests/fixtures/` に RSS 2.0・Atom・RDF のサンプルを用意
  - フィードのバイト列から `Article` を生成する関数を実装（published → updated の順で日時採用、HTML 除去、800 文字切り詰め、短い ID 採番）
  - 収集ウィンドウの境界、日時欠落・URL 欠落の除外をテスト
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_
- [x] 5.2 並行取得とエラー処理
  - `collect(feeds, window, report)` を httpx.AsyncClient で実装（同時接続数・タイムアウト・User-Agent）
  - respx で一部失敗（タイムアウト / 404 / 解析不能）時に警告して継続すること、全失敗時に `CollectError` となることをテスト
  - _Requirements: 3.6, 3.7, 3.8_

- [x] 6. LLM クライアント
- [x] 6.1 再試行と Gemini クライアント（generateContent 版）
  - `retry.py` に一時的エラー向けの指数バックオフ再試行を実装
  - `llm.py` に `LlmClient` プロトコル、`GeminiClient`（JSON スキーマ指定、呼び出し間隔の制御、再試行）、テスト用 `FakeLlmClient` を実装
  - 呼び出し間隔の待機・再試行回数・スキーマ不適合時の例外をテスト（SDK はモック）
  - 実装時点で無料枠で利用可能な最新モデルを確認し、`settings.yaml` の既定値に設定
  - _Requirements: 5.2, 5.9, 5.11, 9.1_
- [x] 6.2 Interactions API への移行
  - `GeminiClient` を `client.interactions.create`（`response_format` で JSON スキーマ指定、`store=false`、`temperature` は指定時のみ `generation_config`）に置き換え、`output_text` を検証
  - リクエスト内容・応答の検証・再試行・呼び出し間隔のテストを Interactions API 用に更新（SDK はモック）
  - _Requirements: 5.2, 5.9, 5.11, 9.1_

- [x] 7. Gemini 分析
- [x] 7.1 第 1 段: 採点（score）
  - `analyzer.score` を実装（バッチ分割、ID・タイトル・概要・フィード名・固定ジャンルによる入力、URL を渡さない、ジャンル定義・追跡対象・重要度基準・除外基準を含むプロンプト）
  - FakeLlmClient で、固定ジャンル優先・excluded 除外・sufficient=false 除外・存在しない ID 破棄・バッチ失敗時の除外と error 記録をテスト
  - _Requirements: 5.1, 5.3, 5.4, 5.5, 5.6, 5.10, 6.3, 6.4, 9.2_
- [x] 7.2 候補の選定
  - `selector.select_candidates` と `limit_digests` を実装
  - 閾値・`max_items × 3` の候補上限・最終上限・重要度 → 公開日時の並び順・ジャンル別上書きをテスト
  - _Requirements: 7.1, 7.2, 7.3_
- [x] 7.3 第 2 段: グループ化と要約（digest）
  - `analyzer.digest` を実装（入力情報のみに基づく日本語 200 文字以内の要約を指示するプロンプト）
  - URL・配信元・公開日時・重要度を代表記事の元データから付与することをテスト
  - 存在しない ID の破棄、ID の重複所属の解消、空要約の破棄、200 文字超の切り詰め、失敗時の error 記録をテスト
  - _Requirements: 5.7, 5.8, 6.1, 6.2, 6.3, 6.5, 9.2_
- [x] 7.4 通知済みの出来事の除外（digest）
  - `digest` に `notified`（直近 24 時間に同ジャンルで通知済みの見出し・要約）を渡し、プロンプトと出力スキーマ（`already_notified`）に追加
  - `already_notified=true` のグループの除外と件数の集計、`member_urls` の付与、`notified` に URL を含めないことをテスト
  - _Requirements: 4.5_

- [x] 8. Discord 通知
- [x] 8.1 メッセージ組み立て
  - DigestItem から Webhook ペイロード（見出し content、Embed: タイトル・URL・要約・配信元・重要度★・公開日時・色）を生成する関数を実装
  - Embed 10 件 / 合計 6000 文字 / タイトル 256 文字の制限に従う分割をテスト
  - _Requirements: 8.3, 8.4_
- [x] 8.2 Webhook 送信とドライラン
  - `DiscordWebhookNotifier` を実装（環境変数から URL 取得、未設定時スキップ・警告、429 の retry_after 待機、5xx 再試行、最終失敗時の error 記録、0 件時は見出し（0 件）だけ投稿、全メッセージの投稿に成功したら True を返す）
  - `DryRunNotifier` を実装（標準出力へ整形表示）
  - respx で各ケースをテスト
  - _Requirements: 1.4, 8.1, 8.2, 8.5, 8.6, 8.7, 8.8_

- [x] 9. パイプラインと CLI
- [x] 9.1 パイプライン統合
  - `pipeline.run` を実装（設定・通知履歴の読み込み → 収集 → 重複排除（実行内・通知済み URL）→ score → 選定 → digest（通知済みの出来事を照合）→ 上限適用 → 通知 → 投稿成功分を履歴に記録・保存（ドライラン時は保存しない）→ サマリー出力）
  - `GEMINI_API_KEY` 未設定・設定エラー時に収集前に終了コード 2 で終了することをテスト
  - フィクスチャフィード + FakeLlmClient + DryRunNotifier による統合テストで、出力内容・件数集計・終了コードを検証
  - 通知履歴ありで 2 回続けて実行し、同じ URL・同じ出来事が 2 回目に通知されないこと、ドライランで履歴が更新されないことをテスト
  - _Requirements: 2.6, 3.7, 4.3, 4.4, 4.5, 4.7, 4.8, 9.2, 9.3, 9.4_
- [x] 9.2 CLI エントリーポイント
  - `__main__.py` に `--dry-run` / `--config-dir` / `--window-hours` / `--log-level` を実装し、`.env` を読み込む
  - 引数の解釈と終了コードの受け渡しをテスト
  - _Requirements: 1.3, 1.4_

- [x] 10. GitHub Actions ワークフロー
  - `.github/workflows/news-digest.yml` を作成（cron `37 20 * * *` / `37 8 * * *`、`workflow_dispatch` の dry_run 入力、concurrency、timeout、uv セットアップ、Secrets の受け渡し）
  - 通知履歴を `actions/cache/restore`（`restore-keys` で直近の履歴）で復元し、実行後に `actions/cache/save`（実行ごとに別のキー、失敗時も保存、ドライラン時は保存しない）で保存
  - アクションのバージョンを最新安定版に固定
  - `.github/workflows/ci.yml` を作成（push / PR 時に ruff・mypy・pytest を実行）
    - ※ ci.yml はタスク 1〜4 の PR で前倒し作成済み
  - `README.md` にセットアップ手順（必要な Secrets、Webhook の作成方法、ローカル実行方法、追跡対象の変更方法）を追記
  - _Requirements: 1.1, 1.2, 2.5, 4.3, 4.8_

- [x] 11. Gemini モデルのフォールバック
  - `GeminiSettings` に `fallback_models`（既定は空）と `retries_before_fallback`（既定 1）を追加し、`config/settings.yaml` に `gemini-3.8-flash` → `gemini-3.6-flash` → `gemini-3.5-flash-lite` を設定
  - `GeminiClient` を `[model, *fallback_models]` の順に試すよう変更（5xx・タイムアウト・分単位の 429 は `retries_before_fallback` 回の再試行後に切り替え、1 日の上限は再試行せず切り替え、失敗したモデルは以降使わない、429 以外の 4xx・スキーマ不適合では切り替えない）
  - `calls_by_model` を記録し、`pipeline` でサマリーへの出力とフォールバック時の警告を行う
  - フォールバックの各ケース・全モデル失敗・成功回数の集計・サマリーと警告をテスト。`docs/SETUP.md` のトラブルシューティングを更新
  - _Requirements: 5.11, 9.6, 9.7, 9.8, 9.9, 9.10, 9.11_

- [x] 12. 失敗した採点バッチの再送
  - `GeminiSettings` に `rescore_failed_batches`（既定 true）と `rescore_wait_seconds`（既定 30）を追加し、`config/settings.yaml` に記載
  - `analyzer.score` で、失敗したバッチ（`LlmQuotaExhausted`・`LlmTimeBudgetExceeded` を除く）を警告して再送待ちにし、全バッチの後に待機してから 1 回だけ再送する
  - 再送に成功したら結果を採用して警告・`score_batches_recovered` を集計し、再送も失敗したら除外して error を記録する
  - 再送の成功 / 失敗、上限・時間超過で再送しないこと、設定で無効にできること、待機時間（`sleep` を差し替え）をテスト。`docs/SETUP.md` を更新
  - _Requirements: 9.2, 9.12_

- [x] 13. 処理できなかった記事があるジャンルの見出し注記
  - `RunReport` に `mark_incomplete` / `incomplete_genres` を追加し、`score`（最終的に失敗したバッチに含まれるジャンル。`auto` の記事があれば全ジャンル）と `digest`（失敗したジャンル）で記録する
  - `Notifier.send` に `incomplete` 引数を追加し、見出しの末尾に「⚠️ Gemini の障害で一部の記事を処理できませんでした」を付ける（Discord・ドライランとも）
  - `pipeline` から `incomplete` を渡し、注記の有無（0 件・1 件以上）、影響ジャンルの判定をテスト
  - _Requirements: 8.8, 8.9, 9.2_
