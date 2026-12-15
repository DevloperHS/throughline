# Deploying the hosted copy

A public site where anyone can use Throughline. Plain Dockerfile, listens on `$PORT`, so it runs on Render (primary path, free plan), Hugging Face Spaces (only with a PRO subscription), Railway or Fly. This repo creates no account, calls no hosting API and holds no token: you do the hosting steps below.

**Hugging Face does not work for free.** On 2026-12-15 creating a Docker Space for this project was refused with HTTP 402: "hosting Gradio and Docker Spaces on free cpu-basic requires a PRO subscription". Only Static Spaces are free, and this app needs a server. Render's free web service is the chosen host (D-220).

## What the hosted copy is, and is not

| | Hosted copy | Local (README quickstart) |
|---|---|---|
| Graph | SelfGraph SQLite, built into the Docker image from the committed extraction cache (0 provider calls) | HydraDB 0.5.0 in Docker |
| Built-in workspace | read-only, 606 of 609 articles (3 fail to write on every backend, D-040), shared | same on HydraDB |
| Your own workspace | one private workspace per browser session, deleted after 24 h idle, lost on restart or sleep | `my` and `demo`, persistent |
| Model access | visitor's own key, else owner's optional capped demo key, else replay of 4 stored examples | owner's `.env` key |
| Benchmark and demo video | ran on HydraDB, not on this copy | yes |

The page footer says so: "This hosted copy uses SelfGraph's SQLite backend because free hosts cannot run the HydraDB container; the benchmark and demo ran on HydraDB 0.5.0. See README to run with HydraDB."

HydraDB cloud: hydradb.com sells a managed plan ("Ship", from $25 a month; no free tier as of 2026-12-15, checked on hydradb.com and github.com/hydra-db). The code can run against it by setting `THROUGHLINE_GRAPH_BACKEND=hydradb` and the Bolt address and token variables of `src/throughline/graph/store.py`, but the cloud's Bolt endpoint was not tested, it costs money, and nothing here depends on it.

## Render, free web service (primary)

Render free web service limits (https://render.com/docs/free, read 2026-12-15): 512 MB RAM and 0.1 CPU, spins down after 15 minutes without inbound traffic, spins back up in about a minute, local files are lost on every redeploy, restart or spin-down, no persistent disk, 750 free instance hours a month per workspace.

Card: the free-tier page does not say that signing up or running a free web service needs a card or other payment method; it mentions payment methods only for overages (if you have not added one and use up the free outbound bandwidth, Render suspends your free services for the rest of the month). Whether the sign-up flow still asks for a card for you is not stated in the docs I read: unverified. If it asks, stop and decide yourself.

### Before you start

The repo must be reachable by Render. A public repo needs nothing. A private repo works if you authorise the Render GitHub app for it (step 2). The repo ships `render.yaml` (a Blueprint), so you can create everything from it.

### Steps

1. Go to https://render.com, click **Get Started**, choose **GitHub** and sign in with your GitHub account (this is the sign-up).
2. When Render asks which repositories it may access, choose **Only select repositories** and pick `DevloperHS/throughline` (this is the authorisation of the Render GitHub app; needed for a private repo, harmless for a public one). You can change it later under GitHub, Settings, Applications.
3. In the Render dashboard click **New** (top right), then **Blueprint**.
4. Select the repository `DevloperHS/throughline`, click **Connect**. Render reads `render.yaml` from the default branch and shows one web service, `throughline`, plan **Free**, runtime **Docker**.
5. Render asks for the one value marked `sync: false`: `THROUGHLINE_DEMO_KEY`. Optional. To enable the demo key, paste a Gemini key made for this purpose only (a throw-away AI Studio project, never your main key). Leave it empty to run in replay mode (the four examples answer, other questions ask the visitor for their own key). Paste it only into this Render field.
6. Click **Deploy Blueprint** (or **Apply**). Render builds the image.

No Blueprint? **New**, **Web Service**, pick the repo, **Language/Runtime: Docker**, name `throughline`, instance type **Free**, open **Advanced**, set **Health Check Path** to `/api/health`, add environment variables `THROUGHLINE_HOSTED` = `1`, `THROUGHLINE_DEMO_DAILY_CAP` = `30` and optionally `THROUGHLINE_DEMO_KEY`, then **Deploy Web Service**.

### Expected times

- First build: about 4 to 8 minutes on Render (3 to 4 minutes on a fast local machine: packages, spaCy model, the 12 MB dataset with a hash check, then the built-in graph, which takes about 205 s here and is now done at build time). The free build machine is slower than this one, so allow more: unverified.
- Every start and every wake from sleep: the graph is copied from the image and the app answers `/api/health` in about 3.5 s here (measured in Docker with 512 MB). On Render the 0.1 CPU share makes it slower; expect a few seconds to the roughly one minute Render needs to spin an instance up.

### Logs, health and the URL

- Logs: the service page, tab **Logs** (build output while deploying, then the app). Look for the line `graph: {"articles_total": 609, "articles_written": 606, ... "provider_calls": 0, ... "from_baked": true}`, then `Uvicorn running`.
- The URL is shown under the service name, `https://throughline-<random>.onrender.com`. Health: `https://<your-url>/api/health` shows `"hosted": true` and `"mode": "replay"` (or `demo_key`).
- Put the URL in the README ("Hosted demo", replace `[add live URL]`) and in the submission.

### Sleep and wake

After 15 minutes without traffic the instance spins down. The next visit wakes it (about a minute on Render's side, then the app starts in seconds). Everything in memory or on disk is gone: visitors' private workspaces, their sources and history. The built-in workspace is rebuilt from the image each time, so it is always there. For a live demo or the judging window, open the site a few minutes before. Optional suggestion, not set up here: an external uptime monitor that requests `/api/health` every 10 minutes keeps it awake, at the cost of burning the 750 free hours (a month has about 744 hours, so one always-on free service just fits); Render's terms on pings were not checked.

### Auto deploy

`autoDeployTrigger: commit` redeploys on every push to the default branch. (Render's spec marks the older `autoDeploy` field as deprecated.)

## Hugging Face Spaces (needs PRO)

Docker Spaces on free cpu-basic need a PRO subscription (HTTP 402, verified 2026-12-15 with the `hf` CLI). Only Static Spaces are free. If you do have PRO, the bundle script still works:

1. New Space: owner you, name `throughline`, SDK **Docker**, template **Blank**, visibility **Public**.
2. In the Space, Settings, Variables and secrets: optional secrets `THROUGHLINE_DEMO_KEY` and `THROUGHLINE_DEMO_DAILY_CAP` = `30`.
3. Build the push directory and push it (use a Hugging Face access token with write access as the password when git asks; do not paste it anywhere else):

   ```
   python scripts/make_space_bundle.py          # writes dist/space
   cd dist/space
   git init -b main && git add -A && git commit -m "Throughline Space"
   git remote add space https://huggingface.co/spaces/<user>/throughline
   git push space main
   ```

4. Logs: the Space page, tab **Logs**. Health: `https://<user>-throughline.hf.space/api/health`. Prefer the direct `*.hf.space` address to the huggingface.co page: the session cookie is more reliable outside the frame.

## Railway, Fly (6 lines each)

Railway: New Project, Deploy from GitHub repo, it detects the Dockerfile. Variables: `THROUGHLINE_HOSTED=1`, optional demo key and cap. Generate a domain under Settings, Networking. The trial credit is not unlimited and may need a card after it runs out: not $0 for long. Set the health check path to `/api/health`. `PORT` is injected.

Fly: `fly launch --no-deploy` (accept the Dockerfile; internal port 7860), `fly secrets set THROUGHLINE_DEMO_KEY=...`, `fly deploy`. Fly asks for a card even on the free allowance, so it is not a no-card option; use it only if you already have an account. Set `[http_service] auto_stop_machines = "stop"` to keep cost near zero.

## Cost

$0 on Render's free web service (card: see above, unverified). The only metered thing is the Gemini free tier: visitors use their own keys; the optional demo key is capped at 30 calls a day (about 30 questions at most, free tier is 500 a day per model).

## Measured here (Docker Desktop, Windows, this machine)

| What | Number |
|---|---|
| Image size | 686 MB (graph baked in) |
| Cold build with the graph bake | 3 min 35 s (partly cached layers) |
| Container start to `/api/health` OK, run with `--memory=512m --memory-swap=512m` | 3.5 s (graph copied from the image; before, 205 s) |
| Memory with a 512 MB limit | peak 269 MiB over the four examples, an add-source refusal and a burst of 6 threads x 15 rounds of health, workspaces and example asks; not OOM-killed, 0 restarts |
| Behaviour with no keys | `/api/health` ok, 4 examples replay with 0 provider calls, add source and a new question return 403 `key_required` with the friendly message |

Not the same as Render's 0.1 CPU: Docker here had all cores, so request times on Render will be slower.

## Security checklist

- [ ] The service has no secret except the optional `THROUGHLINE_DEMO_KEY`, and that key belongs to a throw-away Google project with nothing else in it. Delete it after the judging window.
- [ ] `THROUGHLINE_HOSTED=1` (health shows `"hosted": true`). Without it the shared `my` and `demo` workspaces would be writable by everyone.
- [ ] Do not set `GEMINI_API_KEY` on the service. The hosted process ignores it, but there is no reason to have it.
- [ ] The repo has no `.env` and no tokens (CI checks `.env.example`; `scripts/make_space_bundle.py` refuses to bundle `.env`).
- [ ] Open the site in a private window, ask an example (works with no key), paste a bogus key and add a source (the model's refusal is shown, no stack trace).
- [ ] Response headers on `/` include `content-security-policy` and `x-content-type-options` (browser dev tools, Network).
- [ ] Remember what is in the logs: no request headers, no keys, no article text. The host itself still sees your traffic.

## What changes under `THROUGHLINE_HOSTED=1`

- The `my` and `demo` registry workspaces are removed; each browser session gets its own private writable workspace (`tl_session` cookie), the built-in workspace stays shared and read-only, asks are private to the session, the built-in workspace has no watchlist.
- Visitor keys (`X-Gemini-Key`), the optional demo key with its caps, and replay mode replace the owner's `.env` key; `/api/health` hides ledger and quota detail.
- Limits: 5 sources per add (`THROUGHLINE_MAX_URLS`), 20 write requests a minute per address (`THROUGHLINE_WRITE_RATE`), 256 KB bodies (`THROUGHLINE_MAX_BODY_BYTES`), 200 session workspaces (`THROUGHLINE_MAX_WORKSPACES`), 24 h idle expiry (`THROUGHLINE_IDLE_HOURS`), `THROUGHLINE_PROXY_HOPS` proxies in front (default 1).
- Always on, hosted or not: security headers and a 4 MB body limit.
- The graph is built into the image at `/app/baked` (`THROUGHLINE_BAKED_DIR`) and copied to `THROUGHLINE_DATA_DIR` at start; a graph already in the data directory (a mounted volume) is kept; with no baked graph the entrypoint builds it as before (about 3.5 minutes).

## Fallback: show the real HydraDB build live

`scripts/share_live.ps1` starts the local app and opens a Cloudflare quick tunnel if `cloudflared` is installed (it prints how to install it otherwise). It spends your own free-tier quota and writes to your shared workspaces: use it for a supervised showing of a few hours, not as the public site.

## Not verified

- The Render deploy itself (no account was created and nothing was pushed or called from here), the Render build time, and whether sign-up asks for a card.
- Speed under Render's 0.1 CPU share (the 512 MB fit was tested, the CPU limit was not).
- How many proxies Render adds to `X-Forwarded-For`; if the header is absent the per-visitor demo cap and the rate limit share one bucket for everybody (the daily cap still holds).
- The hosted run with a real visitor key or demo key in the container: covered by tests with fake and mock providers, not by a live Docker run.
