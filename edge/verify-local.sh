#!/usr/bin/env bash
# Linux/WSL with Node 24+ and wrangler 4.176.0 installed. No remote resources.
set -euo pipefail
cd "$(dirname "$0")"
export WRANGLER_SEND_METRICS=false
unset CLOUDFLARE_API_TOKEN CLOUDFLARE_API_KEY CLOUDFLARE_EMAIL
node --test *.test.mjs test.mjs
node verify-sqlite.mjs
for asset in public/*.js; do node --check "$asset"; done
state=$(mktemp -d)
echo "Isolated test storage: $state"
wrangler d1 migrations apply gerege-pilot --local --persist-to "$state"
wrangler d1 execute gerege-pilot --local --persist-to "$state" --command "SELECT count(*) FROM channel_messages; PRAGMA foreign_key_check;"
wrangler deploy --dry-run --outdir "$state/bundle"
