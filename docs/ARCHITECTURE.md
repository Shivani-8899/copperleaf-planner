# Architecture, failover and redundancy

## At a glance

```mermaid
flowchart LR
    U[Planner's browser] -->|HTTPS| CF[CloudFront]
    CF -->|static files| S3[(S3 bucket<br/>frontend)]
    CF -->|/api/* + secret header| ALB[Application Load Balancer<br/>public subnets, 2 AZs]
    subgraph AZ1[Availability zone A]
        T1[Backend task<br/>FastAPI on Fargate]
        P[(RDS PostgreSQL<br/>primary)]
    end
    subgraph AZ2[Availability zone B]
        T2[Backend task<br/>FastAPI on Fargate]
        SB[(Multi-AZ standby<br/>synchronous)]
        R[(Read replica)]
    end
    ALB --> T1 & T2
    T1 & T2 -->|writes| P
    T1 & T2 -->|reads| R
    P -. synchronous copy .-> SB
    P -. async replication .-> R
    T1 & T2 -->|AI summary| C[Claude API]
    EB[EventBridge<br/>Sat 06:00 UTC] -->|weekly forecast task| T3[Fargate one-off task]
    T3 --> P
```

| Layer | AWS service | Local Docker equivalent |
|---|---|---|
| Frontend (plain JavaScript) | S3 + CloudFront | `web` (nginx, port 8088) |
| Load balancing | Application Load Balancer | `web` (nginx upstream) |
| Backend (Python, FastAPI) | ECS Fargate, 2–6 tasks across 2 AZs | `backend-1`, `backend-2` |
| Database (PostgreSQL 16) | RDS Multi-AZ primary + read replica | `db-primary` + `db-replica` (streaming) |
| Secrets | Secrets Manager | `.env` file (not committed) |
| Weekly forecast job | EventBridge schedule → Fargate task | `python -m scripts.run_forecast` |
| Monitoring | CloudWatch alarms + SNS email, RDS events | `/health/ready`, container logs |

## Failure scenarios

| What fails | What happens automatically | Users notice | Data loss |
|---|---|---|---|
| One backend task crashes or hangs | ALB health check fails (3 × 15 s), traffic goes to the other task(s); ECS starts a replacement | In-flight requests only; the frontend retries once | None |
| Whole availability zone goes down | ALB, tasks, NAT gateway and database standby in the other AZ carry on; RDS promotes its standby; autoscaling adds tasks | About 1–2 minutes of failed writes during database failover | None (standby is synchronous) |
| Primary database instance fails | RDS Multi-AZ failover; the same endpoint name now points to the standby; the app's pool drops dead connections (`pool_pre_ping`) and retries | About 1–2 minutes | None |
| Read replica fails or lags | Reads fall back to the primary on the next request; replica skipped for 30 s, then retried; `/health/ready` reports `degraded`; replica-lag alarm fires | Nothing | None |
| Bad deployment | New tasks fail health checks; deployment circuit breaker rolls back; old tasks keep serving (100% minimum healthy) | Nothing | None |
| Accidental delete or bad data | Point-in-time restore (7 days of backups), deletion protection, final snapshot | Restore takes 30–60 minutes | Up to about 5 minutes |
| Forecast job fails | Run is marked `failed` with the error; dashboards keep showing the last successful run; admin can re-run | Stale (last week's) plan | None |
| Claude API unavailable | Summary request returns an error; existing summaries stay; template summary used if no key | No new AI note | None |
| Whole AWS region down | Not covered by this setup (see next steps) | Outage | Depends on DR option |

**Targets this design supports:** recovery time about 2 minutes and zero data loss for instance or zone failures; recovery time under 1 hour and data loss of about 5 minutes for data mistakes.

## How the app itself supports failover

- **Read/write split** (`backend/app/database.py`): writes always go to the primary, reads go to the replica, and reads fall back to the primary if the replica can't be reached.
- **Connection health:** `pool_pre_ping` discards connections broken by a failover; `with_retry` retries connection errors with backoff.
- **Health endpoints:** `/health/live` (process up; used by the load balancer) and `/health/ready` (primary reachable; reports a down replica as `degraded`).
- **Stateless backend:** sessions are signed JWT tokens, so any task can serve any request and tasks can be replaced freely.
- **Role checks re-read the database** on every request, so a disabled user loses access immediately on every instance.
- **Errors are predictable:** every failure returns the same JSON shape with a request ID (see README, "How errors are handled"); the backend waits for the database at startup instead of crashing; nginx (locally) answers with a JSON "restarting" message if all backends are down.

## Security

- Passwords hashed with bcrypt (cost 12). Accounts lock for 15 minutes after 5 failed logins. Login timing is the same whether or not the user exists.
- Two roles: **admin** (manage users, run forecasts, create AI summaries, see the audit log) and **user** (view dashboards, forecasts, accuracy and order plans).
- Every sign-in, failed sign-in, user change, forecast run and AI summary is written to `app.audit_log`.
- Network isolation: database subnets have no internet route; the database only accepts connections from backend tasks; backend tasks only accept traffic from the load balancer; the load balancer only accepts CloudFront traffic carrying a secret header.
- Encryption: TLS from browser to CloudFront, TLS required to PostgreSQL (`rds.force_ssl`), storage encrypted at rest (RDS, S3, ECR).
- Secrets are only in Secrets Manager (AWS) or `.env` (local), never in code or images. The Claude API key is added by hand so it is not stored in Terraform state.
- The AI note is checked before anyone sees it as trustworthy: every number and item name must come from the facts it was given.

## What was tested, and how

| Check | Where | Result |
|---|---|---|
| Unit tests: accuracy maths, AI fact-check, ordering logic | `pytest` | Pass |
| API and security tests: login, roles, lockout, deactivation, weak passwords, audit log | `pytest` against PostgreSQL 16 | Pass |
| Error handling: JSON error shape, request IDs, 404/422/409/503/500, no leaked internals, Claude API errors, bad config, empty data | `pytest` (29 tests in total) | Pass |
| Backend started with the database down | Native | Waits, then serves 503 "database unavailable" instead of crashing |
| Browser with all backends stopped | Headless Chrome | "Connection problem" message with a Try again button |
| Primary + streaming replica, reads from the replica | Native PostgreSQL 16 | Works |
| Replica stopped while the API is running | Native PostgreSQL 16 | API stays up and reports `degraded`; replication resumes on restart |
| Two backend instances behind a round-robin proxy | Local | Works |
| Full forecast run through the API, all pages in a browser | Headless Chrome | Works |
| `docker-compose.yml` | `docker compose config` | Valid (containers not started; no Docker engine in the build environment) |
| Terraform | HCL parse + reference check | Parses, all references resolve. `terraform validate` / `plan` not run: run them before applying |

## Next steps (not built)

- **Region-level disaster recovery:** copy RDS snapshots to a second region, or run a cross-region read replica, with Route 53 failover to a standby stack.
- **Custom domain + WAF** in front of CloudFront (rate limiting on `/api/auth/login`).
- **SSO** (for example Microsoft Entra ID) instead of local passwords for a real company rollout.
- **Database migrations** with Alembic instead of a single schema file.
- **CI/CD:** GitHub Actions to run tests, build and push the image, run `terraform plan`, and deploy.
