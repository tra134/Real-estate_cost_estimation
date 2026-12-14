# Public demo deploy (Fly.io)

One container serves the web app and the API on the same origin, so there is no CORS to set up.
The Silver data is copied into the image at build time from the local `data/silver`. It is never
pushed to GitHub, and nothing is built from GitHub.

## Render Free (chosen 2026-12-14)

The owner wanted the demo live the same day and at no cost, so it runs on **Render's free web
service** from a **private image on GitHub Container Registry (GHCR)**. The same image as below:
Render never sees the repo, and the Silver data never reaches GitHub's code pages.

Trade-off: a free service sleeps after 15 minutes without visits, and the next visit waits about a
minute while it wakes. 512 MB RAM (the app uses about 90 MB), 750 free hours a month, no card.

```bash
# 1. Build with today's Silver and push (gh needs the write:packages scope:
#    gh auth refresh -h github.com -s write:packages)
gh auth token | docker login ghcr.io -u tra134 --password-stdin
docker build -t ghcr.io/tra134/dnprice-demo:$(date +%F) -t ghcr.io/tra134/dnprice-demo:latest .
docker push ghcr.io/tra134/dnprice-demo --all-tags
#    The package is private by default; keep it that way.

# 2. Render dashboard (once): New -> Web Service -> Existing Image
#    Image URL: ghcr.io/tra134/dnprice-demo:latest
#    Credential: add a registry credential (GitHub username + a classic token with
#    read:packages only, created at github.com/settings/tokens)
#    Region: Singapore. Instance type: Free. Health check path: /healthz
#    Environment variables:
#      DNPRICE_CLIENT_IP_HEADER=CF-Connecting-IP   # Cloudflare in front of Render overwrites it
#      DNPRICE_HIDE_IMAGES=1
#      DNPRICE_RATE_LIMIT_CHAT=10
#      DNPRICE_RATE_LIMIT_DEFAULT=120
#    Render sets PORT itself; the image's CMD listens on it.

# 3. Update later: rebuild and push step 1, then "Manual Deploy -> Deploy latest reference"
```

Do not use `X-Forwarded-For` for the rate limiter: on Render the caller controls its left part.
`CF-Connecting-IP` is written by Cloudflare on every request to a public Render service.

The Fly.io steps below still work if the demo later needs no cold start.

## Why Fly.io (first choice, 2026-12-13)

| Option | Fit for this demo |
| --- | --- |
| **Fly.io** (chosen) | `fly deploy` builds the local folder (data included) with our `Dockerfile`. One small machine in Singapore (`sin`), close to Da Nang. It stops when idle and starts on the next visit. Free plan: $1 credit without a card, $5 of usage a month with a card; a 512 MB `shared-cpu-1x` costs about $3.69 a month if it runs all the time, and nothing for CPU/RAM while stopped |
| Render | The free web service sleeps after 15 minutes and takes about a minute to wake. It builds from a Git repo or pulls a prebuilt image from a registry, so the data would sit in a registry image |
| Railway | No lasting free tier; trial credit only |
| Google Cloud Run | Generous free tier, but needs a billing account, `gcloud`, Artifact Registry and IAM. `gcloud run deploy --source` reads `.gitignore` when there is no `.gcloudignore`, so `data/` would silently be left out |

The app uses about 90 MB of RAM with today's Silver (876 listings), so 512 MB leaves plenty of room.
It must run as **one machine**: the rate limiter and the `/predict` cache live in process memory.

## What is in the image

- `Dockerfile`: stage 1 (`node:22-slim`) builds `web/dist` with `VITE_API_URL=/` (same origin);
  stage 2 (`python:3.12-slim` + uv) installs the `api` and `rag` extras from `uv.lock` (no dev, no
  `ml` group), then copies `src/`, `web/dist` and `data/silver`. It runs as a non-root user.
- `.dockerignore`: an allow-list. Only `pyproject.toml`, `uv.lock`, `README.md`, `src/`, `web/`
  and `data/silver/` reach the build. Bronze, `data/state` (the crawl frontier), logs, `.env`,
  `.claude`, notebooks and `node_modules` never do.
- `fly.toml`: app name, region, port 8080, `/healthz` check, auto stop/start, one 512 MB machine,
  and the public settings below.

Public settings (see `docs/api.md`):

| Setting | Where | Effect |
| --- | --- | --- |
| `DNPRICE_PUBLIC=1` | Dockerfile | `/docs`, `/redoc`, `/openapi.json` are off |
| `DNPRICE_WEB_DIST` | Dockerfile | the API serves the web app at `/` |
| `DNPRICE_CLIENT_IP_HEADER=Fly-Client-IP` | fly.toml | rate limits count the real visitor IP, not Fly's proxy |
| `DNPRICE_HIDE_IMAGES=1` | fly.toml | no hotlinked Mogi/Muaban photos; the link to the original stays |
| `GEMINI_API_KEY` | Fly secret, optional | without it `/chat` answers in offline mode |

## First deploy (tonight)

Run everything from the worktree `/home/traphan/Desktop/Real-estate-wt/deploy` (branch
`chore/deploy-demo`). The main checkout has unfinished work from another branch, which would end
up in the image if you deployed from there.

```bash
cd /home/traphan/Desktop/Real-estate-wt/deploy

# 1. Fresh copy of Silver into this folder (gitignored, never committed)
rsync -a --delete ../../Real-estate_cost_estimation/data/silver/ data/silver/

# 2. Optional local check (about 2 minutes the first time)
docker build -t dnprice-demo:local .
docker run --rm -p 8080:8080 dnprice-demo:local   # open http://localhost:8080, Ctrl+C to stop

# 3. Install the Fly CLI and log in (opens the browser; sign up if you have no account)
curl -L https://fly.io/install.sh | sh
export PATH="$HOME/.fly/bin:$PATH"   # or open a new terminal
fly auth login

# 4. Create the app. The name must be unique on Fly.io; if `dnprice-demo` is taken,
#    pick another and change `app = ...` at the top of fly.toml to match.
fly apps create dnprice-demo

# 5. Deploy: builds with your local Docker, pushes to Fly's registry, starts ONE machine
fly deploy --local-only --ha=false

# 6. Check
fly status
curl https://dnprice-demo.fly.dev/healthz
fly logs        # Ctrl+C to stop following
```

Then open `https://dnprice-demo.fly.dev` (with your app name) and try the Định giá form, the
Thị trường tab, Tin rao and the chat widget.

If `fly deploy --local-only` has trouble with your Docker, drop `--local-only` and Fly builds the
same uploaded folder on its own builder.

## Before the interview

A stopped machine wakes on the first visit in a few seconds. To avoid even that, keep one running:

```bash
# in fly.toml set: min_machines_running = 1
fly deploy --local-only --ha=false
```

Set it back to `0` afterwards (and redeploy) so it stops costing while idle.

## Optional: LLM mode for the chat

```bash
fly secrets set GEMINI_API_KEY=<your key>   # restarts the machine
fly secrets unset GEMINI_API_KEY            # back to offline mode
```

Only do this with a key that has a spending cap: every visitor's chat message then costs tokens.
The chat limit is 10 messages per minute per IP (`DNPRICE_RATE_LIMIT_CHAT` in fly.toml).

## Update the data later

The data is baked into the image, so new Silver means a new deploy:

```bash
cd /home/traphan/Desktop/Real-estate-wt/deploy      # or the main checkout, once this branch is merged
rsync -a --delete ../../Real-estate_cost_estimation/data/silver/ data/silver/
fly deploy --local-only --ha=false
curl https://dnprice-demo.fly.dev/healthz           # `listings` and `loaded_at` should change
```

Code changes deploy the same way. After this branch is merged, deploy from the main checkout on a
clean `main` (`data/silver` is already there).

## Roll back, pause, remove

```bash
fly releases                       # list deploys
fly deploy --image <image from an older release> --ha=false   # roll back
fly scale count 0                  # stop the demo completely (no CPU/RAM cost)
fly scale count 1                  # start it again
fly apps destroy dnprice-demo      # delete the app and its images
```

## Risks that remain

- **Third-party content.** Titles, prices, street names and links to Mogi/Muaban listings are
  shown publicly (`/listings`, `/listings/{id}`, `/predict` comparables, chat citations).
  Descriptions and contact fields are not served, and PII was scrubbed at crawl time, but the
  titles are the sites' content. To reduce it: keep the demo link private (send it only to the
  interviewer), stop the app after the interview (`fly scale count 0`), and if needed shorten or
  drop titles and show only the price, area, ward and a "Xem tin gốc" link.
- **Photos.** Hidden by `DNPRICE_HIDE_IMAGES=1`. Setting it to `0` hotlinks Mogi/Muaban image URLs
  from a public site (their bandwidth, their copyright, and the photos break when they block it).
  If photos matter for the demo, show them only in a local run.
- **No authentication.** Anyone with the URL can use every endpoint. The rate limits (120/min, chat
  10/min per IP) and Fly's auto-stop keep abuse cheap, but a determined client with many IPs is
  not stopped. Fly has no hard spending cap: check the billing page after the demo.
- **Gemini cost.** Only if a key is set as a secret (see above).
- **`/healthz` is public** and shows the listing count and load time; harmless, but it is there.
- **Model quality.** `/predict` is the ward × type median baseline; say so in the interview.
- **Data age.** The image holds the Silver of the day it was built; redeploy to refresh it.
