#!/usr/bin/env bash
# Daily run: crawl both sources, block on the PII audit, then build Silver.
# One failing source does not stop the other; a PII hit stops Silver.
set -uo pipefail

cd "$(dirname "$0")/../.."
DN=.venv/bin/dn
DS="$(date -u +%F)"
PAGES="${DNPRICE_MAX_PAGES:-10}"
# 5 s between requests, so 200 detail pages is about 17 minutes per source.
FETCH="${DNPRICE_MAX_FETCH:-200}"
mkdir -p data/logs
exec >>"data/logs/crawl-$DS.log" 2>&1
echo "== $(date -Is) daily run ds=$DS"

status=0
for src in mogi muaban; do
  "$DN" crawl --source "$src" --max-pages "$PAGES" --max-fetch "$FETCH" || { echo "crawl $src failed"; status=1; }
done
"$DN" audit-pii --ds "$DS" || { echo "PII audit failed: Silver not built"; exit 1; }
"$DN" silver --ds "$DS" || status=1
echo "== $(date -Is) done status=$status"
exit "$status"
