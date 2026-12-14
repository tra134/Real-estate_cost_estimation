#!/usr/bin/env bash
# Daily run: crawl both sources, block on the PII audit, then build Silver.
# One failing source does not stop the other; a PII hit stops Silver.
#
# After Silver the live-backtest steps run: `dn score` (status=1 if it fails, since a missing score
# day breaks the series), then `dn backtest-report` and `dn monitor` (logged only: a failed report
# or monitor never changes the status). `dn monitor` is skipped while the subcommand is absent.
#
# Alerts: at the start the run logs the health of earlier days (so a day that
# stopped half-way or never ran shows up in the log). At the end, if
# DNPRICE_HEARTBEAT_URL is set, it pings that URL (healthchecks.io style:
# `<url>/fail` on failure). A dead-man's switch on that service also catches
# runs that never start. Alert problems never change the run's exit status.
set -uo pipefail

cd "$(dirname "$0")/../.."
DN=.venv/bin/dn
DS="$(date -u +%F)"
PAGES="${DNPRICE_MAX_PAGES:-10}"
# 5 s between requests, so 200 detail pages is about 17 minutes per source.
FETCH="${DNPRICE_MAX_FETCH:-200}"
# Muaban has three category feeds (about 600 listings online) and every listing still online
# is re-fetched daily, so it gets a larger cap: 600 x 5 s is about 50 minutes.
MUABAN_FETCH="${DNPRICE_MUABAN_MAX_FETCH:-600}"
mkdir -p data/logs
exec >>"data/logs/crawl-$DS.log" 2>&1
echo "== $(date -Is) daily run ds=$DS"

# Earlier incomplete/missed days get written into today's log. Never blocks the run.
"$DN" crawl-health --days 7 || echo "crawl-health: problem found (see above)"

alert() { # alert <status>: heartbeat ping and desktop notification, both best-effort
  local st="$1" url="${DNPRICE_HEARTBEAT_URL:-}"
  if [ -n "$url" ]; then
    [ "$st" -eq 0 ] || url="${url%/}/fail"
    curl -fsS -m 10 --retry 2 -o /dev/null "$url" || echo "heartbeat ping failed (ignored)"
  fi
  if [ "$st" -ne 0 ] && command -v notify-send >/dev/null 2>&1; then
    timeout 5 notify-send "dnprice daily crawl failed" "status=$st, see data/logs/crawl-$DS.log" \
      >/dev/null 2>&1 || true
  fi
  return 0
}

status=0
for src in mogi muaban; do
  cap="$FETCH"; [ "$src" = muaban ] && cap="$MUABAN_FETCH"
  "$DN" crawl --source "$src" --max-pages "$PAGES" --max-fetch "$cap" || { echo "crawl $src failed"; status=1; }
done
if ! "$DN" audit-pii --ds "$DS"; then
  echo "PII audit failed: Silver not built"
  echo "== $(date -Is) done status=1"
  alert 1
  exit 1
fi
if "$DN" silver --ds "$DS"; then
  "$DN" score --ds "$DS" || { echo "score failed"; status=1; }
  "$DN" backtest-report || echo "backtest-report failed (ignored)"
  if "$DN" monitor --help >/dev/null 2>&1; then
    "$DN" monitor --ds "$DS" || echo "monitor failed (ignored)"
  fi
else
  status=1
fi
echo "== $(date -Is) done status=$status"
alert "$status"
exit "$status"
