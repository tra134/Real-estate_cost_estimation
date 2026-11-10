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

## Other setup

- [ ] Choose a backup target (Cloudflare R2 or Google Drive), set up nightly sync of Bronze, and test one restore (`plan.md` §3.5). Do this before real crawl data accumulates
- [ ] Run `gh auth login` if Claude should open PRs
- [ ] Back up `.claude/`, which exists only on this laptop

## Small fixes

- [ ] `.claude/hooks/git-guard.sh`: a push chained with another command that mentions `main` is wrongly blocked. It should check only the push part of the command. Pushing as its own command works
- [ ] `plan.md` points to `plan_v1.md`, which isn't on `main`. The original is on the `plan` branch on GitHub, so either update the reference or add the file
