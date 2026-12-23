---
inclusion: always
---

# Project Structure

> このファイルは **配置と命名のルール** の正です。
> ディレクトリ構成とモジュールごとの役割の一覧は `docs/ARCHITECTURE.md` を正とし、ここには書き写しません。

## ドキュメントの置き場所
- 守るべき方針・規約は `.kiro/steering/`、現在の構成・仕様・手順の説明は `docs/` に書く
- 同じ内容を両方に書かない。必要ならもう一方からはリンクする

## モジュール構成の方針（`src/briefbot/`）
- パイプラインの段（収集・分析・選定・通知など）ごとにモジュールを分け、サブパッケージを作らずフラットに置く
- 段の呼び出し順は `pipeline.py` にまとめる。`__main__.py` は CLI（引数・ログ設定・終了コード）に徹する
- 段をまたいで受け渡すデータの型は `models.py`、設定の型と検証は `config.py` に置く
- import は `from briefbot.<module> import ...` の絶対 import を使う

## 設定の置き場所
- フィード・追跡対象・ジャンル・閾値・モデルなど、運用で変える値はコードではなく `config/*.yaml` に置く
- 秘密情報は YAML に書かず、環境変数名だけを書く（例: `webhook_env`）

## 命名規則
- スペックディレクトリ: `.kiro/specs/<feature-name>/`（kebab-case）
- Python モジュール・関数・変数: `snake_case`
- クラス: `PascalCase`
- 定数: `UPPER_SNAKE_CASE`
- テストファイル: `tests/test_<module>.py`（大きいモジュールは `tests/test_<module>_<観点>.py` に分ける。例: `test_collector_parse.py`）

<!-- updated_at: 2026-12-23 / 配置・命名のルールに絞り、ディレクトリ構成は docs/ARCHITECTURE.md に一本化 -->
