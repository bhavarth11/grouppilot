#!/usr/bin/env bash
# Assemble a Vercel deploy folder: web/ (Next.js) and api/ (FastAPI with the mock TBO in-process).
# Usage: scripts/build_vercel.sh [out_dir]   then: cd out_dir && vercel deploy --prod
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$ROOT/.vercel-build}"
rm -rf "$OUT" && mkdir -p "$OUT/api" "$OUT/web"
cd "$ROOT"
tar --exclude=node_modules --exclude=.next --exclude='*.tsbuildinfo' --exclude=Dockerfile --exclude=AGENTS.md -cf - web | tar -xf - -C "$OUT"
printf 'NEXT_PUBLIC_API_URL=/api\nNEXT_PUBLIC_STATE_SYNC=1\n' > "$OUT/web/.env.production"
cp -r services/api/grouppilot services/tbo_mock/tbo_mock policy seeds "$OUT/api/"
find "$OUT/api" -name __pycache__ -prune -exec rm -rf {} +
cp deploy/vercel/main.py deploy/vercel/statesync.py "$OUT/api/"
uv export --frozen --no-dev --no-hashes --no-emit-project --quiet > "$OUT/api/requirements.txt"
echo "vercel-blob==0.6.2  # statesync.py: demo snapshots" >> "$OUT/api/requirements.txt"
cp deploy/vercel/vercel.json "$OUT/vercel.json"
echo "Built $OUT"
