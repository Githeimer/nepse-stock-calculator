# NEPSE Tracker

A NEPSE (Nepal Stock Exchange) portfolio tracker, built and run end to end on AWS: containerized services on EC2, keyless CI/CD with GitHub Actions and OIDC, scheduled market-data jobs, and price alerts over Amazon SES and Telegram.

**Live:** [nepse.himeshdulal.com.np](https://nepse.himeshdulal.com.np) (sign-in required)

## DevOps and cloud at a glance

| Area | What's in place |
|---|---|
| **Compute** | One EC2 instance (Ubuntu 24.04, `ap-south-1`) with an Elastic IP, swap for build headroom, and the server clock in Nepal time for market-hour schedules |
| **Containers** | Docker Compose with three services: the Next.js app (multi-stage build, standalone output, non-root user), Caddy, and an on-demand Python job image built with `uv` |
| **Networking and TLS** | Caddy reverse proxy with automatic Let's Encrypt certificates and HTTP/3; only ports 80/443 open publicly, SSH restricted to one IP; DNS on Cloudflare |
| **CI/CD** | GitHub Actions checks the code, then deploys through AWS Systems Manager. No SSH from CI and no stored AWS keys |
| **Identity and access** | GitHub OIDC federation into a single-purpose IAM role; an EC2 instance role for SES and SSM; least-privilege inline policies scoped to one instance, one document and one sender address |
| **Scheduling** | cron jobs for prices (every minute in market hours), Telegram linking (every 2 minutes) and the daily summary, with `flock` against overlapping runs and `logrotate` for logs |
| **Email** | Amazon SES with a DKIM-verified domain (records in Cloudflare), sending through the instance role with no SMTP credentials |
| **Data** | Supabase Postgres with Row Level Security; schema kept as versioned SQL migrations |
| **Secrets** | Kept only on the server in git-ignored `.env` files; GitHub holds no secrets at all |

## CI/CD pipeline

```mermaid
flowchart LR
    dev[git push to main] --> gha[GitHub Actions]
    subgraph gha_jobs [GitHub Actions]
        check[check<br/>compile Python<br/>build Next.js only if web code changed]
        auth[assume IAM role<br/>via OIDC token]
        ssm[SSM send-command<br/>run deploy.sh, stream output]
    end
    gha --> check --> auth --> ssm
    ssm --> ec2[EC2: deploy.sh]
    ec2 --> sel{what changed since<br/>each part's last build?}
    sel -->|app code| web[rebuild + restart web]
    sel -->|jobs/prices| job[rebuild price job image]
    sel -->|compose / Caddyfile| cfg[restart with new config]
```

- **Keyless authentication.** Each run requests a short-lived GitHub OIDC token. AWS exchanges it for temporary role credentials only if the token's `sub` claim matches this repository and the `main` branch. The trust policy pins GitHub's immutable owner and repo IDs (`repo:Owner@ID/repo@ID:...`), so a renamed or recreated repository with the same name can't use the role.
- **No SSH from CI.** The role can only call `ssm:SendCommand` on one instance with the `AWS-RunShellScript` document, plus `ssm:GetCommandInvocation`. The workflow polls the command and prints the server's output and errors in the Actions log, so a failed deploy fails the pipeline.
- **Selective, drift-proof deploys.** `deploy.sh` records the last commit built for each part (web, price job, config) and rebuilds only what changed since then, even if code reached the server another way. `git pull --ff-only` refuses to merge unexpected local changes.
- **Fail early.** Python files are compiled and the web app is built in CI before anything reaches the server. The web build is skipped when only the price job changed.
- **Serialized deploys.** A `concurrency` group ensures two pushes never deploy at the same time.

## Runtime architecture

```mermaid
flowchart LR
    U[Browser] -->|HTTPS| C[Caddy]
    subgraph ec2 [EC2 instance, Docker Compose]
        C --> W[Next.js app]
        CR[cron + flock] --> P[price job container]
    end
    W -->|user session, RLS| S[(Supabase Postgres + Auth)]
    P -->|direct connection| S
    P -->|fetch quotes| N[NEPSE market data]
    P -->|instance role| SES[Amazon SES]
    P -->|Bot API| TG[Telegram]
```

- **The price job is a short-lived container.** cron starts it, it runs for about 2 seconds, and it is removed. Measuring the run time first showed that once a minute is comfortable, so no always-on worker is needed.
- **Instance role inside containers.** The EC2 metadata hop limit is raised to 2 so containers can use the instance role, and SES access needs no keys.
- **Notifications.** Telegram chats are linked through one-time codes that the job matches. Users can't write chat IDs themselves, so alerts can't be pointed at someone else's chat. Every message sent is recorded in an `alert_log` table.

## Security

- **Least privilege throughout:** one IAM role per purpose, scoped resources, and a send-from condition on SES.
- **Row Level Security** on every table: users only ever reach their own rows, even if the app had a bug. Shared market prices are writable only by the job's direct connection.
- **No secrets in git or CI:** `.env` files exist only on the server (with `chmod 600`) and are ignored by git.
- **A small attack surface:** the app is reachable only through Caddy, Docker publishes only 80/443, and SSH is limited to one IP in the security group.

## The application

- **Lot-based tracking.** Buys are dated lots (market, IPO, right, bonus). Holdings, WACC and profit are derived by replaying the transaction history, never stored.
- **Sell preview** with broker commission, SEBON fee, DP charge and capital gains tax split by holding period (oldest lots first).
- **Exact money math** in integer paisa (`BigInt`), with edits re-validated so a later sale can never exceed the holdings.
- **Meroshare CSV import** of holdings and WACC.
- **Price plans** (sell targets, buy zones, stop-losses) with modes Alert, Summary and Watch. Price touches between polls are caught using the day's new high and low.

**Stack:** Next.js 16 (App Router, Server Actions), React 19, TypeScript · Supabase (Postgres, Auth, RLS) · Python 3, psycopg, boto3, uv · Docker Compose, Caddy · AWS EC2, IAM, SSM, SES · GitHub Actions · Cloudflare DNS.

## Repository layout

```
app/                     Next.js routes (tracker, plans, snapshot, settings)
lib/                     Calculation engine: paisa math, replay, sell preview, CSV parsing
jobs/prices/             Price job, alerts and daily summary (Python, own Dockerfile)
supabase/migrations/     Versioned SQL schema and RLS policies
Dockerfile               Multi-stage web image
docker-compose.yml       web, caddy and prices services
Caddyfile                Reverse proxy and automatic HTTPS
.github/workflows/       CI checks and OIDC + SSM deploy
```

## Running locally

Requires Node.js 22, [uv](https://docs.astral.sh/uv/), Docker and a Supabase project.

```bash
# Database: run supabase/migrations/*.sql in order in the Supabase SQL Editor

# Web app
npm install
cp .env.example .env.local      # Supabase URL and publishable key
npm run dev                      # http://localhost:3000

# Price job
cd jobs/prices && uv sync
uv run --env-file .env update_prices.py

# Or everything in containers
docker compose build && docker compose run --rm prices
```

| Variable | Where | Purpose |
|---|---|---|
| `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | `.env.local` (build args in Docker) | Supabase client |
| `DATABASE_URL` | `jobs/prices/.env` | Postgres session pooler |
| `TELEGRAM_BOT_TOKEN` | `jobs/prices/.env` | Telegram alerts |
| `ALERT_FROM_EMAIL`, `AWS_REGION` | `jobs/prices/.env` | SES sender and region |

## Disclaimer

Market data comes from NEPSE's public website through an unofficial client library and may be delayed or unavailable. This project is not affiliated with NEPSE, and nothing here is financial advice.