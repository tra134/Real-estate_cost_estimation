#!/usr/bin/env bash
# One command for the whole loop, one day, no Airflow:
#   crawl -> audit-pii -> silver -> gold-export -> score -> backtest-report -> monitor
# Usage: infra/daily/run-loop.sh [YYYY-MM-DD]      (default: today, UTC)
#   SKIP_CRAWL=1  reuse the Bronze already on disk (re-run a day, or test without the network)
# Stops at the first failing step, so a PII hit never reaches Silver.
# `dn monitor` is skipped while that subcommand does not exist.
set -euo pipefail

cd "$(dirname "$0")/../.."
DN="${DN:-.venv/bin/dn}"
[ -x "$DN" ] || DN="uv run dn"
DS="${1:-$(date -u +%F)}"
PAGES="${DNPRICE_MAX_PAGES:-10}"
FETCH="${DNPRICE_MAX_FETCH:-200}"
MUABAN_FETCH="${DNPRICE_MUABAN_MAX_FETCH:-600}"

step() { echo "== $(date -Is) $*"; }

if [ "${SKIP_CRAWL:-0}" != 1 ]; then
  for src in mogi muaban; do
    cap="$FETCH"; [ "$src" = muaban ] && cap="$MUABAN_FETCH"
    step "crawl $src"
    # crawl labels Bronze with today's UTC date, so it only fits a run for today.
    # shellcheck disable=SC2086
    $DN crawl --source "$src" --max-pages "$PAGES" --max-fetch "$cap" || echo "crawl $src failed (continuing)"
  done
fi
step "audit-pii"; $DN audit-pii --ds "$DS"
step "silver"; $DN silver --ds "$DS"
step "gold-export"; $DN gold-export
step "score"; $DN score --ds "$DS"
step "backtest-report"; $DN backtest-report
if $DN monitor --help >/dev/null 2>&1; then
  step "monitor"; $DN monitor --ds "$DS"
else
  echo "monitor: subcommand not available yet, skipped"
fi
step "loop done ds=$DS"
