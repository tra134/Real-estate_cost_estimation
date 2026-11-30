# Deferred until the codebase is finished

Setup the owner chose to postpone on 2026-11-09. Nothing here blocks writing code.

## Daily crawl and nightly backup (enabled 2026-11-22)

Both timers are on, with `loginctl enable-linger`, so they also run when logged out:

- `dnprice-crawl.timer`, 21:00 Vietnam time: `infra/daily/daily-crawl.sh` crawls Mogi and Muaban (10 listing pages, up to 200 detail pages each), runs `dn audit-pii` and stops if it fails, then runs `dn silver`. The log goes to `data/logs/crawl-<date>.log`
- `dnprice-backup.timer`, 23:30: uploads `data/` to Drive (below)

A missed run happens at next boot (`Persistent=true`). Check with `systemctl --user list-timers 'dnprice-*'`. Turn off with `systemctl --user disable --now dnprice-crawl.timer dnprice-backup.timer`.

## Crawl alerts and heartbeat

The daily script logs `dn crawl-health` at the start of each run, so an earlier day that stopped half-way (`INCOMPLETE`) or never ran (`MISSED`) appears in the next log. Run it by hand any time: `uv run dn crawl-health` (exit 1 if the latest expected day failed; it also warns when fewer than 5 new listings arrived in 7 days, `--min-new-week` changes that).

A laptop that sleeps or is off cannot report its own death, so the heartbeat is an outside service that expects a ping every day and tells you when it does not come. The owner agreed to it on 2026-11-30; the account and check are created by the owner. To enable it:

1. Create a free check on healthchecks.io (or any service with the same URL style), schedule "every 1 day", grace about 3 hours. Copy its ping URL
2. Put the URL in `~/.config/dnprice/heartbeat.env` (outside git; a commented template exists since 2026-11-30): `DNPRICE_HEARTBEAT_URL=https://hc-ping.com/<uuid>`. `dnprice-crawl.service` already reads that file (`EnvironmentFile=-...`, the `-` makes it optional), so no reload is needed
3. The script pings the URL after each run, and `<url>/fail` when the run failed. A failed ping never fails the run. If `notify-send` is installed, a failure also shows a desktop notification

Quick test without a crawl: `curl -m 10 <url>` and `curl -m 10 <url>/fail`.

## Drive backup

Backup target is Google Drive, through the `gdrive:` rclone remote. Everything goes into one folder, `dnprice/data/` on Drive, with subfolders `bronze`, `silver`, `gold`, `logs` and `state`. Nothing is written anywhere else on Drive. Bronze is only ever copied, so a file deleted on the laptop stays on Drive.

Run once by hand: `infra/backup/backup-to-drive.sh`. Drive creates small files slowly (about one per second), so the first run takes several minutes; later runs upload only new files.

Restore: `rclone copy gdrive:dnprice/data data/ --transfers 8`. Tested on 2026-11-22: 368 files restored identical, both SQLite snapshots pass `integrity_check`; it took about 20 minutes because Drive is slow with many small files.

## Other setup

- [ ] Run `gh auth login` if Claude should open PRs
- [ ] Back up `.claude/`, which exists only on this laptop

## Small fixes

- [ ] `plan.md` points to `plan_v1.md`, which isn't on `main`. The original is on the `plan` branch on GitHub, so either update the reference or add the file
