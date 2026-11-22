#!/usr/bin/env bash
# Back up data/ to one Google Drive folder (default gdrive:dnprice/data).
# Everything goes under that folder; nothing is written elsewhere on Drive.
set -euo pipefail

cd "$(dirname "$0")/../.."
REMOTE="${DNPRICE_REMOTE:-gdrive:dnprice/data}"

# SQLite files may be open, so upload consistent snapshots, not the live files.
snap="$(mktemp -d)"
trap 'rm -rf "$snap"' EXIT
for db in data/state/*.db; do
  [ -e "$db" ] || continue
  python3 -c 'import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2])
src.backup(dst); dst.close(); src.close()' "$db" "$snap/$(basename "$db")"
done

# Bronze is append-only history: copy, never delete on Drive.
rclone copy data/bronze "$REMOTE/bronze"
# Silver, Gold and logs are rebuilt from Bronze: mirror them.
for d in silver gold logs; do
  [ -d "data/$d" ] && rclone sync "data/$d" "$REMOTE/$d" --exclude "_staging/**"
done
rclone sync "$snap" "$REMOTE/state"
echo "backup ok -> $REMOTE"
