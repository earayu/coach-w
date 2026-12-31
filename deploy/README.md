# Deploy

One Linux host runs the whole server side with docker compose: Caddy (TLS), LiveKit Server, the token API, the coach agent and PostgreSQL (runs and profiles). Design and port rationale: `docs/spec.md` section 10.

Deployed and verified on 2026-11-22 on a 2 vCPU / 4 GB Hong Kong host (Ubuntu 24.04, Docker 29.10, Compose v5.8): certificate issuance, token API, webhook isolation and a voice smoke test over both UDP and the 7881/TCP fallback (`docs/spec.md` 14.1). The image build and `docker compose config` also run in CI.

## Files

| File | Purpose |
|---|---|
| `docker-compose.yml` | the five services (Caddy is built from `../web/Dockerfile`) (`postgres:16-alpine` listens on 127.0.0.1 only, 384 MB limit, own `postgres_data` volume), all with host networking (as in LiveKit's VM guide; WebRTC needs the host's UDP ports) |
| `Caddyfile` | TLS for `COACHW_DOMAIN`; `/v1/*` → token API; `/u/*`, `/app/*` → the running pages' `index.html`, `/web-assets/*` → their static files (hashed names cached for a year); everything else → LiveKit signalling |
| `check-caddy.sh` | validates the Caddyfile in the built Caddy image and checks every route over HTTP (CI runs it) |
| `../web/Dockerfile` | the Caddy image: `caddy:2.11.9` plus the built running pages (no Node at run time) |
| `livekit.yaml` | production LiveKit config; keys, webhook key and public IP come from the environment |
| `livekit.dev.yaml` | local config used by `scripts/dev.sh` |
| `.env.example` | every setting; copy to `deploy/.env` on the host |
| `../server/Dockerfile` | one image for both `coachw.api` and `coachw.agent` |

## Prerequisites

- Linux host, 2 vCPU / 4 GB or more, public IPv4, Docker with the compose plugin.
- A domain whose A record points at the host. Mainland China hosts need ICP filing before serving 80/443 on a domain; otherwise use Hong Kong (spec 10).
- Firewall / security group inbound:

| Port | Use |
|---|---|
| 80/TCP | Let's Encrypt HTTP challenge, redirect to HTTPS |
| 443/TCP | HTTPS: token API and LiveKit signalling (WebSocket) through Caddy |
| 7881/TCP | WebRTC over TCP, when UDP is blocked |
| 50000–60000/UDP | WebRTC media |

Keep 7880 (LiveKit API), 8000 (token API) and 5432 (PostgreSQL) closed; they listen on 127.0.0.1.

## First deploy

```sh
cd /opt && git clone https://github.com/earayu/coach-w.git && cd coach-w/deploy
cp .env.example .env && chmod 600 .env
docker run --rm livekit/livekit-server:v1.13.11 generate-keys   # → LIVEKIT_API_KEY / SECRET
openssl rand -hex 8                                              # one invite code per person
openssl rand -hex 24                                             # → POSTGRES_PASSWORD
$EDITOR .env        # COACHW_DOMAIN, NODE_IP, LiveKit keys, DASHSCOPE_API_KEY, COACHW_INVITES, POSTGRES_PASSWORD
docker compose up -d --build
docker compose logs -f caddy      # wait for "certificate obtained successfully"
```

The first build takes a few minutes on 2 vCPU; the certificate came about 10 seconds after Caddy started.

Check from any machine:

```sh
curl https://coach.example.com/                     # LiveKit answers "OK"
curl -X POST https://coach.example.com/v1/session \
  -H 'Content-Type: application/json' \
  -d '{"invite_code":"<code>","athlete_id":"'"$(uuidgen)"'"}'   # 200, server_url wss://coach.example.com
curl -X POST https://coach.example.com/livekit/webhook          # 404: the webhook is internal
curl -sI https://coach.example.com/u/<handle> | head -1         # 200: the running page (its data 404s until public)
```

Voice smoke test against the host, from a Mac with the server deps (`cd server && uv sync`). It reads the agent log over SSH to check that `get_metrics` was called, and records the ICE path (`udp` or `tcp ...:7881`) in `artifacts/smoke_voice.json`:

```sh
cd server && uv run python tests/e2e/smoke_voice.py --invite <code> --api https://coach.example.com \
  --agent-log-cmd "ssh root@<host> docker compose -f /opt/coach-w/deploy/docker-compose.yml logs --no-color --no-log-prefix agent"
```

To exercise the 7881/TCP fallback, drop UDP from your own address on the host for one run and remove the rule afterwards: `iptables -I INPUT 1 -s <your-ip> -p udp --dport 50000:60000 -j DROP`, then the same rule with `-D`.

## Operating

- **Update:** `git pull && docker compose up -d --build`.
- **Invite someone / change minutes:** edit `COACHW_INVITES` in `.env`, then `docker compose up -d api`. Restarting the API forgets today's used minutes (in-memory, spec 3.1).
- **Resources:** `docker stats --no-stream`. On 2 vCPU / 4 GB with `COACHW_AGENT_IDLE_PROCESSES=2` the agent uses about 500 MB (idle and during one session), the other three containers about 130 MB together; PostgreSQL is capped at 384 MB (`shared_buffers` 64 MB, 30 connections).
- **Logs:** `docker compose logs -f agent api`; each container keeps at most 5 × 10 MB. Logs carry `athlete_id` and room names only; no names, invite codes or metric values (spec 11). Keep the agent at the default INFO level: DEBUG logs conversation text.
- **Transcripts:** the agent keeps every conversation, one JSON Lines file per session, in the `transcripts` volume (`/data/transcripts/<YYYY-MM-DD>/<room>.jsonl`; types `user`, `coach`, `cue`). Read them with `docker compose exec agent sh -c 'tail -n +1 /data/transcripts/$(date -u +%F)/*.jsonl'`. They are conversation text and may contain spoken numbers such as heart rate: they stay on the host, never in the repo. Set `COACHW_TRANSCRIPT_DIR=` (empty) in `.env` to turn them off. The api service mounts the same volume so `DELETE /v1/me` can erase the athlete's sessions, kept requests and feedback lines (COCH-42).
- **Feedback and requests:** product feedback the athlete gives by voice goes to `/data/transcripts/feedback/<YYYY-MM-DD>.jsonl` (`docker compose exec agent sh -c 'cat /data/transcripts/feedback/*.jsonl'`); what they asked the coach to keep doing is in `/data/transcripts/memory/<athlete_id>.json` (spec 4.2.2). Both hold only the athlete's words. Long-term runner memories (injuries, goals, preferences) are in the `coach_memories` table (spec 4.2.2).
- **Voice providers (Route A, spec 4.2.1):** the default is the deep coach (`v2_pipeline_sol`) when `MAGPIE_API_KEY` is set, otherwise the fast coach (`v2_pipeline_fast`, needs only `DASHSCOPE_API_KEY`). An older `deploy/.env` may still pin `COACHW_PROVIDER=qwen`: remove that line to switch to Route A. All model keys stay in `deploy/.env`; the app never sees them.
- **Secrets** live only in `deploy/.env` on the host. Never commit it.
- **Runs and profiles:** in PostgreSQL (`postgres_data` volume), raw routes included; they stay on the host. The API applies migrations on every start; to run them by hand: `docker compose exec api python -m coachw.db.migrate`. Public and dashboard APIs only return start/end-trimmed polylines (spec 11.2).
- **Health check:** `./deploy/ops-check.sh` on the host (read-only, prints no secret; from `deploy/.env` it reads only `COACHW_DOMAIN` and `POSTGRES_PORT`) runs the host and public checks: the five containers, PostgreSQL on `POSTGRES_PORT` and a schema version equal to the API image's newest migration, `127.0.0.1:8000/healthz`, the newest regular `*.sql.gz` in `/root/backups/pg` (younger than 26 h to the second, non-empty, valid gzip), memory, then the public `/privacy`, `/terms`, `/support`, `/download`, LiveKit `/`, and `/healthz` answering LiveKit's 404. Anything it cannot check (no docker, no compose project, no domain) is a FAIL, never a skip; it exits 1 on any failure, so cron or a monitor can run it. From a laptop use `./deploy/ops-check.sh --public-only --domain <domain>`. `/healthz` (COCH-53) answers `{ok, db_ok, schema_version, users_count, workouts_count, active_sessions, uptime_s}` (counts only; 503 when the database fails, with a 1 s pool wait and a 2 s statement / lock timeout so a stalled probe never keeps a pooled connection) and is internal: Caddy proxies only `/v1/*` to the API.
- **Backup:** `docker compose exec -T postgres pg_dump -U coachw coachw | gzip > coachw-$(date +%F).sql.gz` (contains raw routes: keep it private, `chmod 600`). Restore into an empty database: `gunzip -c coachw-<date>.sql.gz | docker compose exec -T postgres psql -U coachw coachw`.

## running_page sync

The owner's runs can go to a public [running_page](https://github.com/yihong0618/running_page) site (spec 11.1). The phone uploads them; the raw routes stay in PostgreSQL here, and the running_page workflow pulls them and trims each route's first and last 200 m (`IGNORE_START_END_RANGE: 200`) before it publishes anything.

1. In `deploy/.env`: `RUNNING_PAGE_READ_TOKEN` (`openssl rand -hex 32`), `RUNNING_PAGE_ALLOWED_ATHLETE_IDS` (the athlete ID from the app's settings), and to start the workflow right after an upload `RUNNING_PAGE_GITHUB_TOKEN` (fine-grained, only the running_page repo, Actions: read and write) with `RUNNING_PAGE_GITHUB_REPO`. Then `docker compose up -d api`.
2. In the running_page repo: secret `COACHW_RUNNING_PAGE_TOKEN` = the read token, variable `RUN_TYPE` = `coach_w`, and this step in `.github/workflows/run_data_sync.yml` next to the other importers:

```yaml
      - name: Import runs from coach-w
        if: env.RUN_TYPE == 'coach_w'
        env:
          COACHW_URL: ${{ vars.COACHW_RUNNING_PAGE_URL || 'https://coach.apemind.ai/v1/running-page/workouts' }}
          COACHW_TOKEN: ${{ secrets.COACHW_RUNNING_PAGE_TOKEN }}
        run: |
          work_dir="$(mktemp -d "$RUNNER_TEMP/coachw.XXXXXXXX")"
          trap 'rm -rf -- "$work_dir"' EXIT
          mkdir "$work_dir/exports"
          curl --fail --silent --show-error --retry 3 \
            -H "Authorization: Bearer $COACHW_TOKEN" "$COACHW_URL" -o "$work_dir/exports/coach-w.json"
          unset COACHW_TOKEN
          if [ ! -f run_page/data.db ]; then
            rm -f assets/year_*.svg assets/github*.svg assets/grid.svg assets/mol*.svg
          fi
          python run_page/health_auto_export_sync.py "$work_dir/exports"
```

   The raw export only lives in the runner's temp directory; `health_auto_export_sync.py` writes the trimmed routes to `run_page/data.db` and `activities.json`.
3. On the phone: Settings → running_page 同步 → turn on, allow Health access, then "同步全部历史跑步" once.

Check: `curl -H "Authorization: Bearer <read token>" https://<domain>/v1/running-page/workouts | head -c 300` (keep the output to yourself: it contains raw routes). The api log shows `running_page upload athlete_id=... created=N` and `running_page workflow dispatched`; never coordinates or tokens. Leaving `RUNNING_PAGE_ALLOWED_ATHLETE_IDS` empty stops all uploads; `RUNNING_PAGE_DATA_DIR=` (empty) turns both endpoints off.

## Moving the COCH-23 JSON runs into PostgreSQL

Before COCH-25 the runs were one JSON file each in the `running_page` volume. After updating, import them once (idempotent; the files are left in place):

```sh
curl -sH "Authorization: Bearer <read token>" https://<domain>/v1/running-page/workouts > /root/before.json   # old export, before updating
git pull && docker compose up -d --build
docker compose exec api python -m coachw.api.migrate_running_page --dry-run   # counts only: files / valid / invalid
docker compose exec api python -m coachw.api.migrate_running_page             # created / updated / unchanged
curl -sH "Authorization: Bearer <read token>" https://<domain>/v1/running-page/workouts > /root/after.json
python3 -c "import json;a,b=(json.load(open(f'/root/{n}.json'))['data']['workouts'] for n in ('before','after'));k=lambda w:w['id'];print(sorted(a,key=k)==sorted(b,key=k),len(a),len(b))"
shred -u /root/before.json /root/after.json
```

The owner is the single athlete in `RUNNING_PAGE_ALLOWED_ATHLETE_IDS` (or `--athlete-id`), bound to their invite name: the only name in `COACHW_INVITES`, otherwise pass `--invite-name <name>` (the name part of the owner's `code:name:minutes` entry) to both commands. From then on only that invite can read or change the owner's data through the API. Exit code 1 means some files did not parse; they are counted, not imported. Once the comparison prints `True`, the `running_page` volume can be archived.

## Not done yet

- TURN/TLS on 443 (for networks that block UDP and port 7881). Needs a second domain and Caddy's layer-4 module; add if mobile-network tests need it (spec 14.2).
- Automated provisioning (cloud-init / SSH deploy script).
