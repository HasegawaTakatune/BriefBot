# Requirements Document

## Introduction
BriefBot の中核機能「news-digest」の要件を定義する。
複数ニュースサイトの RSS フィードから記事を定期収集し、Gemini API で重要度付け・ジャンル判定・重複排除・要約を行い、
重要な記事のみをジャンル別の Discord チャンネルへ Webhook で通知する。
実行基盤は GitHub Actions、言語は Python とする（`.kiro/steering/tech.md` 参照）。

### ジャンル（Discord チャンネル）
| ID | ジャンル名 |
|---|---|
| `it-security` | IT・ITエンジニア・脆弱性 |
| `lang-framework` | 言語・フレームワーク |
| `economy` | 経済 |
| `society` | 政治・国内・国際 |

### 用語
- **固定ジャンルフィード**: 設定でジャンルが決まっているフィード（例: JVN → `it-security`）
- **総合フィード**: 複数ジャンルの記事を含むフィード。ジャンルは Gemini が判定する（例: InfoQ, Hacker News）
- **追跡対象**: 重点的に追う言語・フレームワーク（初期: Laravel, Python, TypeScript, Vue, Nuxt, PHP, Rust）
- **収集ウィンドウ**: 1 回の実行で対象とする記事の公開日時の範囲

## Requirements

### Requirement 1: 定期実行

**User Story:** As a ビジネスマン, I want 毎日決まった時刻にニュースが届くこと, so that 朝と夕方の決まったタイミングで最新情報をまとめて確認できる。

#### Acceptance Criteria
1. The system SHALL GitHub Actions のスケジュール実行により、毎日 JST 5:37 と JST 17:37 に起動し、6:00・18:00 ごろに通知が届くようにする（cron は UTC `37 20 * * *` / `37 8 * * *`。GitHub Actions は毎時 0 分が混雑して遅延・欠落しやすいため、0 分を避けて少し早めに開始する）。
2. The system SHALL GitHub Actions の手動実行（`workflow_dispatch`）でも起動できる。
3. The system SHALL ローカル環境からコマンド 1 つで同じ処理を実行できる。
4. WHERE ドライランモードが指定された場合 the system SHALL Discord へ投稿せず、投稿予定の内容を標準出力に出力する。

### Requirement 2: 設定によるフィード・ジャンル・追跡対象の管理

**User Story:** As a 運用者, I want 収集元や追跡する言語・フレームワークを設定ファイルの編集だけで変更できること, so that コードを変更せずに関心の変化へ追従できる。

#### Acceptance Criteria
1. The system SHALL ジャンル、フィード、追跡対象を `config/` 配下の設定ファイルから読み込む。
2. The system SHALL 各フィードについて「名前」「URL」「固定ジャンル または 総合フィードである旨」「有効/無効」を設定できる。
3. The system SHALL 各追跡対象について「名前」「関連キーワード」「公式フィード URL（任意・複数可）」「GitHub リポジトリ（任意・`owner/repo` 形式）」「有効/無効」を設定できる。
4. WHEN 追跡対象に GitHub リポジトリが設定されている THEN the system SHALL `https://github.com/<owner>/<repo>/releases.atom` を収集対象フィードとして自動的に追加する。
5. WHEN 追跡対象の追加・削除・無効化を行う THEN the system SHALL コードの変更なしに次回実行から反映する。
6. IF 設定ファイルの形式が不正（必須項目の欠落、未定義のジャンル ID の参照、URL 形式の誤りなど）THEN the system SHALL 収集を開始せず、問題箇所を示すエラーメッセージを出力して異常終了する。
7. The system SHALL 初期設定として、追跡対象 7 件と、各ジャンルの推奨フィード（調査済み候補）を含む設定ファイルを提供する。
8. The system SHALL Zenn・Qiita の言語別フィードを、初期設定では無効の状態で提供する。

### Requirement 3: RSS フィードからの記事収集

**User Story:** As a ビジネスマン, I want 複数サイトの記事が自動で集められること, so that 各サイトを個別に巡回する時間を減らせる。

#### Acceptance Criteria
1. WHEN 実行が開始される THEN the system SHALL 有効な全フィード（追跡対象から自動生成したものを含む）を取得し、RSS / Atom / RDF 形式を解析する。
2. The system SHALL 各記事から「タイトル」「URL」「公開日時」「本文概要（RSS の summary / description）」「フィード名」を抽出する。
3. The system SHALL 公開日時が収集ウィンドウ（直近 12 時間）内の記事のみを処理対象とする。
4. IF 記事に公開日時が含まれない THEN the system SHALL その記事を処理対象から除外する。
5. IF 記事に URL が含まれない THEN the system SHALL その記事を処理対象から除外する。
6. IF あるフィードの取得がタイムアウト・HTTP エラー・解析エラーで失敗した THEN the system SHALL そのフィードをスキップして警告を記録し、他のフィードの処理を継続する。
7. IF 有効な全フィードの取得に失敗した THEN the system SHALL 異常終了する。
8. The system SHALL フィード取得時に適切なタイムアウトを設定し、識別可能な User-Agent を送信する。

### Requirement 4: 重複排除（実行内・直近 24 時間）

**User Story:** As a ビジネスマン, I want 同じ記事・同じ出来事が 1 日のうちに二重に届かないこと, so that 朝と夕方の通知を効率よく読める。

#### Acceptance Criteria
1. WHEN 複数のフィードから同一 URL の記事が収集された THEN the system SHALL 1 件にまとめてから Gemini に渡す。
2. The system SHALL URL の比較時に、トラッキング用クエリパラメータ（`utm_*` など）と末尾スラッシュの差異を無視する。
3. The system SHALL 通知した記事の履歴（URL・見出し・要約・通知日時）を実行をまたいで保持し、通知から 24 時間を過ぎた履歴は破棄する。
4. WHEN 収集した記事の URL が直近 24 時間以内に通知した記事の URL と一致する THEN the system SHALL その記事を Gemini に渡す前に除外する。
5. WHEN 記事が直近 24 時間以内に同じジャンルで通知した記事と同一の出来事を扱うと Gemini が判定した THEN the system SHALL その記事を通知しない。ただし、通知済みの内容に新しい事実が加わった続報は同一の出来事とみなさず、通知対象とする。
6. IF 通知履歴が存在しない、または読み込めない THEN the system SHALL 警告を記録し、履歴が空であるものとして処理を継続する。
7. The system SHALL Discord への投稿に成功した記事のみを通知履歴に記録する。
8. WHERE ドライランモードが指定された場合 the system SHALL 通知履歴を更新しない。

### Requirement 5: Gemini による分析（ジャンル判定・重要度付け・重複排除・要約）

**User Story:** As a ビジネスマン, I want 記事が重要度順に絞り込まれ要約されること, so that 重要な情報を短時間で把握し、見逃しを減らせる。

#### Acceptance Criteria
1. The system SHALL 記事を 1 件ずつではなく、複数件をまとめたバッチ単位で Gemini API に送信する。
2. The system SHALL 1 回の実行における Gemini API の呼び出し回数を、無料枠のレート制限内に収まるよう制御する（バッチサイズ・呼び出し間隔は設定で変更可能）。
3. WHEN 総合フィードの記事を分析する THEN the system SHALL Gemini に記事のジャンルを 4 ジャンルのいずれか、または「対象外」に判定させる。
4. WHEN 固定ジャンルフィードの記事を分析する THEN the system SHALL 設定されたジャンルを採用する。
5. The system SHALL 各記事に Gemini による重要度スコア（1〜5）を付与させる。
6. WHEN `lang-framework` ジャンルの記事を分析する THEN the system SHALL 追跡対象に関する記事、および追跡対象外でも注目度の高い新しい言語・フレームワークに関する記事を重要と判定させる。
7. The system SHALL 異なる URL でも同一の出来事を扱う記事群を Gemini に同一グループと判定させ、グループごとに代表記事を 1 件選ばせる。
8. The system SHALL 各代表記事について、日本語で 200 文字以内の要約を Gemini に作成させる（英語記事も日本語で要約する）。
9. The system SHALL Gemini の応答を構造化データ（JSON スキーマ指定）として受け取り、スキーマに適合しない応答を検出する。
10. The system SHALL エンタメ・芸能に該当する記事を Gemini に「対象外」と判定させ、通知対象から除外する。
11. The system SHALL 使用する Gemini モデル名、および障害時に切り替えるフォールバック先のモデル名（優先順の一覧）を設定で変更可能にする。

### Requirement 6: 根拠に基づく要約（ハルシネーション対策）

**User Story:** As a ビジネスマン, I want 要約が元記事の内容だけに基づいていること, so that 誤った情報に惑わされず安心して読める。

#### Acceptance Criteria
1. The system SHALL Gemini に、入力した記事情報（タイトル・本文概要）に含まれる内容のみで要約を作成するよう指示する。
2. The system SHALL 通知するすべての要約に、元記事の URL を必ず付与する。
3. IF Gemini の応答に入力に存在しない記事 URL または記事 ID が含まれる THEN the system SHALL その項目を破棄する。
4. IF 記事の本文概要が空、または要約の根拠として不十分であると Gemini が判定した THEN the system SHALL その記事を通知対象から除外する。
5. The system SHALL ソース記事が存在しない情報を通知しない。

### Requirement 7: 通知対象の選定

**User Story:** As a ビジネスマン, I want 本当に重要な記事だけが届くこと, so that 通知量に圧倒されずに済む。

#### Acceptance Criteria
1. The system SHALL 重要度スコアが閾値（初期値: 4）以上の記事のみを通知対象とする。
2. The system SHALL 1 回の実行で 1 ジャンルあたりに通知する記事数を上限（初期値: 10 件）までとし、重要度の高い順に選ぶ。
3. The system SHALL 閾値と上限をジャンルごとに設定で変更可能にする。

### Requirement 8: Discord への通知

**User Story:** As a ビジネスマン, I want ジャンルごとのチャンネルに読みやすい形式で届くこと, so that 関心のあるジャンルから効率よく確認できる。

#### Acceptance Criteria
1. The system SHALL 通知対象の記事を、ジャンルに対応する Discord チャンネルの Webhook URL へ投稿する。
2. The system SHALL 各ジャンルの Webhook URL を環境変数（GitHub Secrets）から読み込む。
3. The system SHALL 各記事を「タイトル」「要約」「元記事リンク」「配信元」「重要度」を含む形式（Embed）で投稿する。
4. The system SHALL Discord の制限（1 メッセージあたりの Embed 数・文字数）を超えないよう、投稿を分割する。
5. IF Discord から HTTP 429（レート制限）が返された THEN the system SHALL 指定された待機時間の経過後に再送する。
6. IF あるジャンルへの投稿が再試行後も失敗した THEN the system SHALL エラーを記録して他のジャンルへの投稿を継続し、最終的に異常終了とする。
7. IF あるジャンルの Webhook URL が未設定 THEN the system SHALL そのジャンルの投稿をスキップして警告を記録する。
8. IF あるジャンルに通知対象の記事が 1 件もない THEN the system SHALL そのジャンルに見出し（例:「📰 2026-12-13 18:00 のニュース（0 件）」）だけを投稿し、処理が停止していないことを利用者が確認できるようにする。
9. IF Gemini 分析の失敗（9.2）により、あるジャンルの記事の一部または全部を処理できなかった可能性がある THEN the system SHALL そのジャンルの見出しに、処理できなかった記事がある旨（例:「📰 2026-12-13 18:00 のニュース（0 件）⚠️ Gemini の障害で一部の記事を処理できませんでした」）を付け、失敗による 0 件・件数減と、通知対象がないことによる 0 件を利用者が区別できるようにする。

### Requirement 9: エラー処理とログ

**User Story:** As a 運用者, I want 失敗を検知し原因を追えること, so that 通知が止まったときにすぐ対処できる。

#### Acceptance Criteria
1. IF Gemini API の呼び出しがレート制限・一時的エラーで失敗した THEN the system SHALL 指数バックオフで所定回数まで再試行する。
2. IF あるバッチの Gemini 分析が再試行後も（第 1 段の採点では 9.12 の再送後も）失敗した THEN the system SHALL そのバッチの記事を通知せず（未要約のまま投稿しない）、エラーを記録して残りのバッチを継続する。
3. IF 処理中にエラーが 1 件以上発生した THEN the system SHALL 処理完了後に非ゼロの終了コードで終了し、GitHub Actions の失敗として検知できるようにする。
4. The system SHALL 実行ごとに、取得フィード数・収集記事数・重複排除後件数・通知履歴による除外件数・通知件数（ジャンル別）・エラー件数をログに出力する。
5. The system SHALL API キーや Webhook URL をログに出力しない。
6. IF Gemini API の呼び出しがモデル側の混雑・サーバーエラー（5xx）、タイムアウト、または分単位のレート制限（429）で失敗し、そのモデルでの所定回数の再試行後も失敗した THEN the system SHALL 同じリクエストを、設定されたフォールバック先モデルのうち次の順位のモデルで送信する。
7. IF あるモデルで 1 日あたりの利用上限（429 RPD）に達した THEN the system SHALL そのモデルでは再試行せず、次の順位のフォールバック先モデルで同じリクエストを送信する。
8. WHEN あるモデルが 9.6 または 9.7 により失敗と判定された THEN the system SHALL その実行の以降の呼び出しでそのモデルを使わず、次の順位のモデルから呼び出す。
9. IF リクエスト内容の誤り（429 以外の 4xx）または応答のスキーマ不適合で失敗した THEN the system SHALL フォールバックせず、9.2 に従ってそのバッチ / ジャンルを失敗として扱う。
10. IF 設定されたすべてのモデルで失敗した THEN the system SHALL 9.2 に従ってそのバッチ / ジャンルを失敗として扱う。
11. WHEN フォールバック先のモデルを使って応答を得た THEN the system SHALL 警告を記録し（終了コードには影響しない）、モデルごとの呼び出し成功回数を実行サマリーに出力する。
12. IF 第 1 段（採点）のあるバッチが、1 日あたりの利用上限（すべてのモデル）または Gemini 呼び出しの合計時間超過以外の理由で失敗した THEN the system SHALL 残りのバッチの採点後に、設定された待機時間をおいてそのバッチを 1 回だけ再送する。再送に成功した場合はその結果を採用し、警告として記録する（終了コードには影響しない）。再送も失敗した場合は 9.2 に従う。再送の有無と待機時間は設定で変更可能にする。
