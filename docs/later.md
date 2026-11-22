# Deferred until the codebase is finished

Setup the owner chose to postpone on 2026-11-09. Nothing here blocks writing code.

## Turn on the daily count

The count has one baseline run (2026-11-09) and no schedule yet. Listing history can't be backfilled, so walk-forward validation can only start counting from the day this is on.

Run from the project folder:

```
mkdir -p ~/.config/systemd/user && cp infra/systemd/dnprice-count.* ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now dnprice-count.timer && loginctl enable-linger $USER
```

Check it with `systemctl --user list-timers dnprice-count.timer`. It runs at 21:00 Vietnam time, or at next boot if the laptop was off.

The first run after a long gap will report more new listings than one day's worth, so don't use that run as a daily volume figure.

Before relying on it, make sure `.venv` exists (`uv sync`) and the code is on the checked-out branch.

## Turn on the nightly Drive backup

Backup target is Google Drive, through the `gdrive:` rclone remote. Everything goes into one folder, `dnprice/data/` on Drive, with subfolders `bronze`, `silver`, `gold`, `logs` and `state`. Nothing is written anywhere else on Drive. Bronze is only ever copied, so a file deleted on the laptop stays on Drive.

Run once by hand: `infra/backup/backup-to-drive.sh`. Drive creates small files slowly (about one per second), so the first run takes several minutes; later runs upload only new files.

Enable the nightly run (23:30 Vietnam time, or at next boot):

```
cp infra/systemd/dnprice-backup.* ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now dnprice-backup.timer
```

Restore: `rclone copy gdrive:dnprice/data data/ --transfers 8`. Tested on 2026-11-22: 368 files restored identical, both SQLite snapshots pass `integrity_check`; it took about 20 minutes because Drive is slow with many small files.

## Other setup

- [ ] Run `gh auth login` if Claude should open PRs
- [ ] Back up `.claude/`, which exists only on this laptop

## Small fixes

- [ ] `plan.md` points to `plan_v1.md`, which isn't on `main`. The original is on the `plan` branch on GitHub, so either update the reference or add the file
