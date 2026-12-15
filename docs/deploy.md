# Deploying the hosted copy

A public site where anyone can use Throughline. Plain Dockerfile, listens on `$PORT` (default 7860), so it runs on Hugging Face Spaces (Docker SDK), Render, Railway or Fly. Cost: $0, no card, on the free tiers. This repo creates no account and holds no token: you do the hosting steps below.

## What the hosted copy is, and is not

| | Hosted copy | Local (README quickstart) |
|---|---|---|
| Graph | SelfGraph SQLite, built on first start from the committed extraction cache (0 provider calls) | HydraDB 0.5.0 in Docker |
| Built-in workspace | read-only, 606 of 609 articles (3 fail to write on every backend, D-040), shared | same on HydraDB |
| Your own workspace | one private workspace per browser session, deleted after 24 h idle, lost on restart | `my` and `demo`, persistent |
| Model access | visitor's own key, else owner's optional capped demo key, else replay of 3 stored examples | owner's `.env` key |
| Benchmark and demo video | ran on HydraDB, not on this copy | yes |

The page footer says so: "This hosted copy uses SelfGraph's SQLite backend because free hosts cannot run the HydraDB container; the benchmark and demo ran on HydraDB 0.5.0. See README to run with HydraDB."

HydraDB cloud: hydradb.com sells a managed plan ("Ship", from $25 a month; no free tier as of 2026-12-15, checked on hydradb.com and github.com/hydra-db). The code can run against it by setting `THROUGHLINE_GRAPH_BACKEND=hydradb` and the Bolt address and token variables of `src/throughline/graph/store.py`, but the cloud's Bolt endpoint was not tested, it costs money, and nothing here depends on it.

## Hugging Face Spaces (recommended)

1. Create a free account at huggingface.co (no card). New Space: owner you, name `throughline`, SDK **Docker**, template **Blank**, hardware **CPU basic (free)**, visibility **Public**. Note the Space URL, `https://huggingface.co/spaces/<user>/throughline`.
2. In the Space, Settings, Variables and secrets. Add as **Variables**: `THROUGHLINE_HOSTED` = `1` (the image already sets it; this makes it visible). Optional **Secrets** for a demo key: `THROUGHLINE_DEMO_KEY` = a Gemini key made for this purpose only (a throw-away AI Studio project, never your main key) and `THROUGHLINE_DEMO_DAILY_CAP` = `30` (calls a day for all visitors; per visitor 5, `THROUGHLINE_DEMO_IP_CAP`). Leave the secrets out and the site runs in replay mode: examples work, other questions ask the visitor for their own key.
3. Build the push directory and push it (use a Hugging Face access token with write access as the password when git asks; do not paste it anywhere else):

   ```
   python scripts/make_space_bundle.py          # writes dist/space (2.7 MB, 767 files)
   cd dist/space
   git init -b main && git add -A && git commit -m "Throughline Space"
   git remote add space https://huggingface.co/spaces/<user>/throughline
   git push space main
   ```

   (Alternative: link the GitHub repo through Space settings is not available for Docker Spaces; use the push above.)
4. Wait for the build: about 3 to 5 minutes (it installs the packages and spaCy model, then downloads the 12 MB dataset and checks its hash). Then the first start builds the graph: about 3.5 minutes on a fast machine (205 s measured; the free 2 vCPU tier may take longer) with the app not yet answering. Later restarts take about 6 s if the disk survived, otherwise the build repeats. A sleeping free Space wakes with a rebuild.
5. Logs: the Space page, tab **Logs** (Build and Container). Look for the line `graph: {"articles_total": 609, "articles_written": 606, ... "provider_calls": 0 ...}`, then `Uvicorn running`. Health: `https://<user>-throughline.hf.space/api/health` shows `"hosted": true` and `"mode": "replay"` (or `demo_key`).
6. Put the direct address `https://<user>-throughline.hf.space` in the README ("Hosted demo", replace `[add live URL]`) and the submission. Prefer the direct address to the huggingface.co page: the session cookie is more reliable outside the frame.

## Render, Railway, Fly (6 lines each)

Render: New, Web Service, from the GitHub repo, Runtime **Docker**, plan Free. Environment: `THROUGHLINE_HOSTED=1`, optional `THROUGHLINE_DEMO_KEY`, `THROUGHLINE_DEMO_DAILY_CAP`.
It injects `PORT`; health check path `/api/health`. The free instance has 512 MB RAM, close to the 253 MB idle plus the graph build: watch the first start.
Free instances spin down after 15 minutes idle, then rebuild the graph on the next visit (about 3.5 minutes): fine for a link in a README, poor for a live demo.

Railway: New Project, Deploy from GitHub repo, it detects the Dockerfile. Variables: `THROUGHLINE_HOSTED=1`, optional demo key and cap.
Generate a domain under Settings, Networking. The trial credit is not unlimited and may need a card after it runs out: not $0 for long.
Set the health check path to `/api/health`. `PORT` is injected.

Fly: `fly launch --no-deploy` (accept the Dockerfile; internal port 7860), `fly secrets set THROUGHLINE_DEMO_KEY=...`, `fly deploy`.
Fly asks for a card even on the free allowance, so it is not a no-card option; use it only if you already have an account.
Set `[http_service] auto_stop_machines = "stop"` to keep cost near zero.

## Cost

$0 and no card on Hugging Face Spaces (free CPU basic: 2 vCPU, 16 GB RAM, ephemeral disk) and Render free. The only metered thing is the Gemini free tier: visitors use their own keys; the optional demo key is capped at 30 calls a day (about 30 questions at most, free tier is 500 a day per model).

## Measured here (Docker Desktop, Windows, this machine)

| What | Number |
|---|---|
| Image size | 629 MB |
| Cold build (empty cache) | about 3 minutes; rebuild with a warm cache 11 s |
| First start (graph build, 0 provider calls) | 205 s to answer `/api/health`; 606 of 609 articles written, 3 write errors (D-040), 1,892 relations |
| Restart with the graph on disk | 6 s |
| Memory, idle after the first requests | about 253 MiB (102 MiB after a restart) |
| Container run with no keys | `/api/health` ok, `/api/workspaces` lists the built-in workspace (609 articles) and a private one, the 3 examples replay with 0 calls, a live question and adding a source both return 403 `key_required` with the friendly message, `/` returns the page with its CSP |

## Security checklist

- [ ] The Space has no secret except the optional `THROUGHLINE_DEMO_KEY`, and that key belongs to a throw-away Google project with nothing else in it. Delete it after the judging window.
- [ ] `THROUGHLINE_HOSTED=1` (health shows `"hosted": true`). Without it the shared `my` and `demo` workspaces would be writable by everyone.
- [ ] Do not set `GEMINI_API_KEY` on the Space. The hosted process ignores it, but there is no reason to have it.
- [ ] The Space is public but the code in it has no `.env`, no tokens: `scripts/make_space_bundle.py` refuses to bundle `.env`. Check the file list on the Space.
- [ ] Open the site in a private window, ask an example (works with no key), paste a bogus key and add a source (the model's refusal is shown, no stack trace).
- [ ] Response headers on `/` include `content-security-policy` and `x-content-type-options` (browser dev tools, Network).
- [ ] Remember what is in the logs: no request headers, no keys, no article text. Hugging Face itself still sees your traffic like any host.

## What changes under `THROUGHLINE_HOSTED=1`

- The `my` and `demo` registry workspaces are removed; each browser session gets its own private writable workspace (`tl_session` cookie), the built-in workspace stays shared and read-only, asks are private to the session, the built-in workspace has no watchlist.
- Visitor keys (`X-Gemini-Key`), the optional demo key with its caps, and replay mode replace the owner's `.env` key; `/api/health` hides ledger and quota detail.
- Limits: 5 sources per add (`THROUGHLINE_MAX_URLS`), 20 write requests a minute per address (`THROUGHLINE_WRITE_RATE`), 256 KB bodies (`THROUGHLINE_MAX_BODY_BYTES`), 200 session workspaces (`THROUGHLINE_MAX_WORKSPACES`), 24 h idle expiry (`THROUGHLINE_IDLE_HOURS`), `THROUGHLINE_PROXY_HOPS` proxies in front (default 1).
- Always on, hosted or not: security headers and a 4 MB body limit.

## Fallback: show the real HydraDB build live

`scripts/share_live.ps1` starts the local app and opens a Cloudflare quick tunnel if `cloudflared` is installed (it prints how to install it otherwise). It spends your own free-tier quota and writes to your shared workspaces: use it for a supervised showing of a few hours, not as the public site.

## Not verified

- The deploy itself (no account was created and nothing was pushed from here).
- How many proxies Hugging Face adds to `X-Forwarded-For`; if the header is absent the per-visitor demo cap and the rate limit share one bucket for everybody (the daily cap still holds).
- The free tier's first-start time and memory limit with a 2 vCPU host; the session cookie inside the huggingface.co frame.
- The hosted run with a real visitor key or demo key in the container: covered by tests with fake and mock providers, not by a live Docker run.
