# Deferred until the codebase is finished

Setup the owner chose to postpone on 2026-11-09. Nothing here blocks writing code.

## Daily crawl and nightly backup (enabled 2026-11-22)

Both timers are on, with `loginctl enable-linger`, so they also run when logged out:

- `dnprice-crawl.timer`, 21:00 Vietnam time: `infra/daily/daily-crawl.sh` crawls Mogi and Muaban (10 listing pages, up to 200 detail pages each), runs `dn audit-pii` and stops if it fails, then runs `dn silver`. The log goes to `data/logs/crawl-<date>.log`
- `dnprice-backup.timer`, 23:30: uploads `data/` to Drive (below)

A missed run happens at next boot (`Persistent=true`). Check with `systemctl --user list-timers 'dnprice-*'`. Turn off with `systemctl --user disable --now dnprice-crawl.timer dnprice-backup.timer`.

The old `dnprice-count` timer is not needed; the crawl log has the daily counts.

## Drive backup

Backup target is Google Drive, through the `gdrive:` rclone remote. Everything goes into one folder, `dnprice/data/` on Drive, with subfolders `bronze`, `silver`, `gold`, `logs` and `state`. Nothing is written anywhere else on Drive. Bronze is only ever copied, so a file deleted on the laptop stays on Drive.

Run once by hand: `infra/backup/backup-to-drive.sh`. Drive creates small files slowly (about one per second), so the first run takes several minutes; later runs upload only new files.

Restore: `rclone copy gdrive:dnprice/data data/ --transfers 8`. Tested on 2026-11-22: 368 files restored identical, both SQLite snapshots pass `integrity_check`; it took about 20 minutes because Drive is slow with many small files.

## Other setup

- [ ] Run `gh auth login` if Claude should open PRs
- [ ] Back up `.claude/`, which exists only on this laptop

## Small fixes

- [ ] `plan.md` points to `plan_v1.md`, which isn't on `main`. The original is on the `plan` branch on GitHub, so either update the reference or add the file
