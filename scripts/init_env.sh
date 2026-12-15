#!/usr/bin/env bash
# 建立 .env：沒有 .env 時由 .env.example 複製並把 JWT_SECRET 換成隨機值；已有 .env 不動。
# 用法：init_env.sh [目錄]（預設為 repo 根）。絕不印出任何 secret 值。
set -euo pipefail

dir=${1:-"$(cd "$(dirname "$0")/.." && pwd)"}
example="$dir/.env.example"
target="$dir/.env"

# 取 ^JWT_SECRET= 行等號後的全部內容（僅允許恰好一行）
get_secret() {
  awk 'index($0,"JWT_SECRET=")==1 { n++; v=substr($0,12) } END { if (n!=1) exit 1; print v }' "$1"
}

[ -f "$example" ] || { echo "找不到 $example" >&2; exit 1; }
example_secret=$(get_secret "$example") || { echo ".env.example 必須恰好有一行 JWT_SECRET=" >&2; exit 1; }

if [ -f "$target" ]; then
  if cur=$(get_secret "$target") && [ "$cur" = "$example_secret" ]; then
    echo "⚠️ .env 的 JWT_SECRET 與公開的 .env.example 相同，建議更換" >&2
  fi
  exit 0
fi

tmp=$(mktemp "$dir/.env.tmp.XXXXXX")
trap 'rm -f "$tmp"' EXIT

if command -v openssl >/dev/null 2>&1; then
  new=$(openssl rand -hex 32) || { echo "openssl 產生隨機值失敗" >&2; exit 1; }
else
  new=$(python3 -c 'import secrets;print(secrets.token_hex(32))') || { echo "python3 產生隨機值失敗" >&2; exit 1; }
fi

NEW="$new" awk 'index($0,"JWT_SECRET=")==1 { print "JWT_SECRET=" ENVIRON["NEW"]; next } { print }' "$example" > "$tmp"

out=$(get_secret "$tmp") || { echo "驗證失敗：JWT_SECRET 行數不為 1" >&2; exit 1; }
[[ $out =~ ^[0-9a-f]{64}$ ]] || { echo "驗證失敗：JWT_SECRET 不是 64 字元小寫 hex" >&2; exit 1; }
[ "$out" != "$example_secret" ] || { echo "驗證失敗：JWT_SECRET 與範例相同" >&2; exit 1; }

chmod 600 "$tmp"
mv "$tmp" "$target"
trap - EXIT
echo "已從 .env.example 建立 .env，JWT_SECRET 已換成隨機值"
