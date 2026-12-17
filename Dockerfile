# syntax=docker/dockerfile:1
# BriefBot の開発・実行用イメージ。PC に Python や uv を入れずに、コンテナの中で同じ環境を使う。
# 使い方は README の「Docker で動かす」を参照。

# Python のマイナーバージョンは .python-version / pyproject.toml の requires-python（3.12）と揃える
FROM python:3.12-slim

# uv はバージョンを固定する（Dependabot の docker 更新で上がる）
COPY --from=ghcr.io/astral-sh/uv:0.13.17 /uv /uvx /usr/local/bin/

# - UV_PROJECT_ENVIRONMENT: 仮想環境はソースの外に置く。ソースをバインドマウントしても消えず、
#   ホストの .venv とも混ざらない
# - UV_PYTHON_DOWNLOADS: uv にイメージ内の Python を使わせ、別の Python をダウンロードさせない
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}"

WORKDIR /app

# 依存パッケージだけを先に入れて、ソース変更時もこの層のキャッシュを使えるようにする
COPY pyproject.toml uv.lock .python-version README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project

COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen

# 既定はドライラン（Discord に投稿しない）。実際に投稿するときは --dry-run を外したコマンドを渡す
CMD ["uv", "run", "--frozen", "python", "-m", "briefbot", "--dry-run"]
