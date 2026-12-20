# Copperleaf Demand Planner

An AI-assisted demand forecasting and ingredient ordering app for **Copperleaf Pizza Co.**, a fictional 8-location pizza chain. All data is synthetic.

It forecasts daily demand for 16 menu items (the "SKUs"), measures forecast accuracy against the current planning method, turns the forecast into ingredient orders for the Monday and Thursday deliveries, and writes a weekly planner note with Claude that is fact-checked before anyone relies on it.

![Overview](docs/screenshots/02_overview.png)

**Contents:** [Results](#results) · [Run it on your computer](#run-it-on-your-computer) · [Troubleshooting](#troubleshooting) · [How errors are handled](#how-errors-are-handled) · [Deploy to AWS](#deploy-to-aws) · [Other clouds](#other-clouds) · [Developer setup](#developer-setup-without-docker) · [Project layout](#project-layout) · [Honest notes](#honest-notes)

## Results

Backtest from Sep 1 to Nov 30, 2026, scored on true demand:

| Measure | Current method | This tool |
|---|---|---|
| Weekly forecast error (WAPE, by item) | 10.7% | **7.8%** (27% lower) |
| Forecast bias | −3.9% | −2.9% |
| Lost sales (share of demand) | 2.0% | **1.6%** |
| Item-days with a stockout | 3.6% | **3.1%** |
| Waste (share of ingredient purchases) | 3.5% | 3.6% (about the same) |
| AI summary numbers matching the data | not applicable | 100% (enforced by the fact-check) |

"Current method" means a same-weekday average of the last 4 weeks for forecasting, and *order up to 14-day average usage × days to cover × 1.10* for ordering. Both ordering policies are replayed day by day on the same true demand, with first-in-first-out stock and shelf-life expiry.

**Built with:** Python 3.12 and FastAPI (backend), plain JavaScript and Chart.js (frontend), PostgreSQL 16 (primary plus streaming replica), scikit-learn (forecast), Claude API (weekly note), Docker Compose (local), and Terraform for AWS (CloudFront, ALB, ECS Fargate, RDS Multi-AZ). Architecture and failover details are in **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

---

## Run it on your computer

About 10 minutes the first time. Everything runs inside Docker, so you don't need to install PostgreSQL or Python libraries.

### 1. Install the prerequisites (once)

| Need | Windows | Mac |
|---|---|---|
| **Docker Desktop** | Install from docker.com. Accept the WSL 2 option when asked, and restart if prompted. | Install from docker.com (pick Apple chip or Intel). |
| **Python 3.10+**, only for the two helper scripts | Install from python.org and tick "Add python.exe to PATH". | Already there as `python3`, or install from python.org. |

Then **start Docker Desktop** and wait until it shows "Docker Desktop is running" (the whale icon stops animating).

### 2. Open a terminal in the project folder

Unzip `copperleaf-planner.zip`, then:
- **Windows:** open the `copperleaf-planner` folder in File Explorer, click the address bar, type `powershell` and press Enter.
- **Mac:** open Terminal, type `cd ` (with a space), drag the `copperleaf-planner` folder into the window and press Enter.

### 3. Create your settings file

```bash
# Windows
py tools\setup_env.py
# Mac
python3 tools/setup_env.py
```

It asks three questions. Press Enter to accept the defaults. It creates a `.env` file with random secrets, picks a free port (**8088** unless that's taken), and **prints the admin password once. Save it.** It's also stored in `.env`.

<details><summary>No Python? Create .env by hand</summary>

Copy `.env.example` to `.env` and fill in every empty value. To make random secrets in PowerShell:
`[Convert]::ToBase64String((1..48 | % {Get-Random -Max 256}))`. On a Mac: `openssl rand -base64 48`.
ADMIN_PASSWORD needs at least 10 characters, mixing letters with numbers or symbols.
</details>

### 4. Start the app

```bash
docker compose up --build
```

The first start downloads images and builds the app (3–6 minutes). It's ready when the log goes quiet after lines like `backend-1 | ... Application startup complete`. Leave this window open. To run it in the background instead, add `-d`: `docker compose up --build -d`.

### 5. Open it and sign in

Go to **http://localhost:8088**, or use the port the setup script printed. Sign in with the admin email and password from step 3. Then:

1. **Admin → Run forecast now.** It takes about a minute (14 weekly model retrains, scoring, two ordering simulations, the 21-day order plan). The table refreshes by itself.
2. Look at **Overview**, **Forecast**, **Accuracy** and **Order plan**.
3. **AI summary → Generate new summary.** Without a Claude API key it uses a built-in template, which is still fact-checked.
4. **Admin → Users:** add a planner with the *user* role, then sign in as them to see the view-only version.

### 6. Check, stop, reset

| Task | Command |
|---|---|
| Check everything is healthy | `py tools\doctor.py` (Windows) or `python3 tools/doctor.py` (Mac) |
| See which containers are running | `docker compose ps` |
| See logs | `docker compose logs -f backend-1 backend-2` |
| Stop | `Ctrl+C` in the window, or `docker compose down` |
| Start again later (data is kept) | `docker compose up -d` |
| Wipe everything and start fresh | `docker compose down -v`, then `docker compose up --build` |
| Forgot the admin password | `docker compose exec backend-1 python -m scripts.set_password admin@example.com` |

### Try a failover

- **Database replica down:** `docker compose stop db-replica`. The app keeps working, and http://localhost:8088/health/ready reports `"status": "degraded"`. Restore it with `docker compose start db-replica`.
- **One app server down:** `docker compose stop backend-1`. nginx sends every request to `backend-2`, and users see no difference. Restore it with `docker compose start backend-1`.

---

## Troubleshooting

Run the doctor first. It checks Docker, `.env`, the port, and every container, and says what to fix:
`py tools\doctor.py` (Windows) or `python3 tools/doctor.py` (Mac).

| What you see | Why | Fix |
|---|---|---|
| **"Whitelabel Error Page … no explicit mapping for /error"** | That page comes from a **Java/Spring Boot app** that is already using the port. It isn't Copperleaf. Older versions of this project used port 8080, which Java apps (Spring Boot, Tomcat, Jenkins) often take. | Use the port in your `.env` (default **8088**) and open http://localhost:8088. If that's taken too, set `WEB_PORT=8090` in `.env` and run `docker compose up -d`. To find the other program: Windows `netstat -ano \| findstr :8080`, then look up the PID in Task Manager. Mac: `lsof -i :8080`. |
| `Bind for 0.0.0.0:8088 failed: port is already allocated` | Another program is using that port. | Change `WEB_PORT` in `.env`, then `docker compose up -d`. |
| `Cannot connect to the Docker daemon` / `error during connect` | Docker Desktop isn't running. | Start Docker Desktop and wait until it says "running". |
| `env file .env not found` | Step 3 wasn't done in this folder. | Run `tools/setup_env.py` from the project folder. |
| Page shows **"Connection problem … starting up or restarting"** | The backends are still starting, or they crashed. | Wait 30 seconds and click **Try again**. If it continues: `docker compose ps`, then `docker compose logs backend-1`. |
| **"Sign-in failed. Invalid email or password"** | The admin account is only created on the **first** start, so changing ADMIN_PASSWORD in `.env` later doesn't update it. | `docker compose exec backend-1 python -m scripts.set_password admin@example.com`, or wipe with `docker compose down -v` and start again. |
| **"Account locked"** | 5 wrong passwords in a row. | Wait 15 minutes, or reset the password as above (this also unlocks). |
| **"No successful forecast run yet"** | No forecast has been run. | Admin → **Run forecast now**. |
| Forecast run shows **failed** with a message | The message says why (for example, data not loaded). | Follow the message. Data issues: `docker compose run --rm loader`. Other errors: `docker compose logs backend-1`. |
| `loader` exited with an error | It couldn't reach the database, or a data file is missing. | `docker compose logs loader` shows a plain-English reason. |
| `db-replica` keeps restarting | First-time copy from the primary failed. | `docker compose logs db-replica`. Usually fixed by `docker compose down -v`, then `docker compose up --build`. |
| `/replica-entrypoint.sh: bad interpreter` or `$'\r': command not found` | Windows line endings were added to a script (for example by Git or an editor). | Re-extract the zip. If you use Git, the included `.gitattributes` keeps them right; run `git add --renormalize .`. |
| Charts are blank with "Charts need an internet connection" | Chart.js loads from a CDN (cdn.jsdelivr.net), and that site is blocked. | Allow cdn.jsdelivr.net, or download `chart.umd.min.js` into `frontend/js/` and point `index.html` at it. |
| An error shows a **Reference** code | Every request has an ID, written to the server log. | Windows: `docker compose logs backend-1 backend-2 \| findstr <code>`. Mac: `docker compose logs backend-1 backend-2 \| grep <code>`. |

---

## How errors are handled

| Layer | What happens |
|---|---|
| **API responses** | Every error has the same JSON shape: `{"error": {"code", "message", "request_id", "details"}}`. Messages say what to do next. Stack traces, SQL and hostnames are never sent to the browser. They're logged with the request ID. |
| **Bad input** | 422 with the problem for each field (for example `email: value is not a valid email address`). Unknown items or locations get a clear 404. |
| **Database down or failing over** | 503 "database unavailable, try again in a minute" with a `Retry-After` header. Reads fall back from the replica to the primary automatically. On startup the backend waits for the database instead of crashing. |
| **Database not set up** | 503 telling you to run the loader. |
| **Duplicates and conflicts** | 409 (for example, a user email that already exists). |
| **Unexpected bugs** | 500 "something went wrong", with a reference ID. The full stack trace goes to the log. |
| **Claude API problems** | Specific messages for a wrong key, no access to the model, an unknown model, rate limits, timeouts and network failures. 60-second timeout with 2 retries. |
| **Forecast runs** | Input data is checked first, and missing or incomplete data stops the run with a plain reason. Any failure is saved on the run and shown on the Admin page. A run interrupted by a restart is marked failed so a new one can start. |
| **Startup settings** | A missing or weak `JWT_SECRET`, a wrong database URL, or a short admin password stops the backend with a log line that says exactly what to fix. |
| **Data loader** | Explains connection failures and missing files in plain English. The load runs in one transaction, so a failure saves nothing half-done. `--if-empty` makes restarts safe. |
| **Frontend** | 30-second timeouts. GET requests retry once on network blips and 502/503. Errors show a title, a message, the reference ID and a **Try again** button. Background errors and going offline show a notice in the corner. An expired session sends you to sign-in. |
| **nginx (local) / ALB (AWS)** | If one backend fails, the request is retried on the other. If all are down, the API returns a JSON "starting or restarting" message instead of an HTML error page. |

Error handling has its own tests in `backend/tests/test_errors.py`, part of the 29 tests in total.

---

## Deploy to AWS

This puts the same app on AWS with redundancy across two availability zones:
- CloudFront and S3 for the website.
- An Application Load Balancer.
- 2–6 backend containers on ECS Fargate.
- PostgreSQL on RDS: a Multi-AZ primary plus a read replica.
- Secrets Manager for passwords and keys.
- CloudWatch alarms to your email.
- A weekly forecast job (Saturday 06:00 UTC).

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for what happens when each part fails.

> **Cost:** At the default sizes this costs roughly a few hundred US dollars a month (Multi-AZ database, a replica, 2 NAT gateways, a load balancer, containers). Remove it after a demo with `bash infra/destroy_aws.sh`. For a cheaper demo, set `single_nat_gateway = true` and `create_read_replica = false` in `terraform.tfvars`. That gives up some redundancy.

### Prerequisites

1. **AWS account** with permission to create VPC, RDS, ECS, ECR, ALB, CloudFront, S3, IAM, Secrets Manager and CloudWatch resources (AdministratorAccess on a personal account is simplest).
2. **AWS CLI v2**, then `aws configure` (or `aws sso login`). Check with `aws sts get-caller-identity`.
3. **Terraform 1.6 or newer.** Check with `terraform -version`.
4. **Docker Desktop**, running.
5. **jq** (a JSON tool): Mac `brew install jq`; Windows inside WSL `sudo apt install jq`.
6. **Windows only:** run the deploy from **WSL** (Ubuntu) or **Git Bash**, because the scripts are bash.

### Deploy (one command)

```bash
cp infra/terraform/aws/terraform.tfvars.example infra/terraform/aws/terraform.tfvars
# edit terraform.tfvars: region, alarm_email, admin_email
bash infra/deploy_aws.sh v1
```

The script checks your tools and login first. It then creates the image repository, builds and pushes the backend image (linux/amd64), and creates everything else with Terraform (10–20 minutes the first time, mostly the database). Finally it waits for healthy containers, loads the data once inside the private network, uploads the website, clears the CDN cache, and checks `/health/ready`. If any step fails, it says where and why. It's safe to run again.

At the end it prints the **app URL** and the command to get the **generated admin password**:

```bash
aws secretsmanager get-secret-value --secret-id copperleaf-prod/app --query SecretString --output text | jq -r .ADMIN_PASSWORD
```

### After deploying

| Task | How |
|---|---|
| Turn on email alarms | Click the confirmation link AWS emails to `alarm_email`. |
| Add the Claude API key | `aws secretsmanager put-secret-value --secret-id copperleaf-prod/anthropic-api-key --secret-string "YOUR_KEY"`, then `aws ecs update-service --cluster copperleaf-prod --service backend --force-new-deployment` |
| Deploy new code | `bash infra/deploy_aws.sh v2` (always use a new tag, since image tags can't be overwritten) |
| See logs | `aws logs tail /ecs/copperleaf-prod/backend --follow` |
| Test a database failover | `aws rds reboot-db-instance --db-instance-identifier copperleaf-prod-db --force-failover`. The app keeps working after about 1–2 minutes. |
| Test a container failure | Stop one task in the ECS console. The load balancer routes around it and ECS starts a replacement. |
| Use HTTPS to the load balancer too | Create an ACM certificate and set `certificate_arn` in `terraform.tfvars`. |
| Remove everything | `bash infra/destroy_aws.sh` (asks you to type `delete`; keeps a final database snapshot) |

<details><summary>What the script does, step by step (to run by hand)</summary>

```bash
cd infra/terraform/aws
terraform init
terraform apply -target=aws_ecr_repository.backend
ECR=$(terraform output -raw ecr_repository_url)
aws ecr get-login-password | docker login --username AWS --password-stdin ${ECR%%/*}
(cd ../../.. && docker build --platform linux/amd64 -f backend/Dockerfile -t $ECR:v1 . && docker push $ECR:v1)
terraform apply -var backend_image_tag=v1
aws ecs wait services-stable --cluster copperleaf-prod --services backend
# one-off data load (see infra/deploy_aws.sh for the full run-task command)
aws s3 sync ../../../frontend s3://$(terraform output -raw web_bucket) --exclude Dockerfile --exclude nginx.conf
aws cloudfront create-invalidation --distribution-id $(terraform output -raw cloudfront_distribution_id) --paths "/*"
terraform output app_url
```
</details>

## Other clouds

The app runs anywhere that offers containers plus managed PostgreSQL. It only needs the environment variables in `.env.example`. Only the AWS version has Terraform here. On other clouds the equivalent services are:

| Piece | AWS (included) | Azure | Google Cloud |
|---|---|---|---|
| Backend containers | ECS Fargate | Container Apps | Cloud Run |
| PostgreSQL with automatic failover | RDS Multi-AZ | Database for PostgreSQL, zone-redundant HA | Cloud SQL, high availability |
| Read replica (`DATABASE_READ_URL`) | RDS read replica | Read replica | Read replica |
| Website | S3 + CloudFront | Static Web Apps or Storage + Front Door | Cloud Storage + Cloud CDN |
| Load balancer | ALB | Built into Container Apps / Front Door | Built into Cloud Run / HTTPS LB |
| Secrets | Secrets Manager | Key Vault | Secret Manager |
| Weekly job | EventBridge → ECS task | Container Apps job | Cloud Scheduler → Cloud Run job |

---

## Developer setup (without Docker)

You need PostgreSQL 16 running locally with an empty database called `copperleaf`, and Python 3.12.

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate     Mac: source .venv/bin/activate
pip install -r requirements-dev.txt
# create backend/.env with at least:
#   DATABASE_URL=postgresql+psycopg://postgres:YOURPASSWORD@localhost:5432/copperleaf
#   JWT_SECRET=<48+ random characters>
#   ADMIN_EMAIL=admin@example.com
#   ADMIN_PASSWORD=<10+ characters, letters and numbers>
#   CORS_ORIGINS=http://localhost:5500
python -m scripts.load_data --data-dir ../data --schema ../db/schema.sql
uvicorn app.main:app --reload            # API docs at http://localhost:8000/docs
```

For the frontend, set `apiBase: "http://localhost:8000"` in `frontend/js/config.js`, then run `python -m http.server 5500` from `frontend/` and open http://localhost:5500.

**Tests:** these need a throwaway PostgreSQL database, which the API tests wipe.

```bash
cd backend
# Mac/Linux
TEST_DATABASE_URL=postgresql+psycopg://postgres:PASSWORD@localhost:5432/copperleaf_test pytest -q
# Windows PowerShell
$env:TEST_DATABASE_URL="postgresql+psycopg://postgres:PASSWORD@localhost:5432/copperleaf_test"; pytest -q
```

There are 29 tests: accuracy formulas, the AI fact-check, ordering logic, logins, roles, lockout, audit log, and error handling.

---

## Project layout

```
backend/
  app/
    main.py            startup checks, health endpoints, admin bootstrap
    errors.py          error handling: JSON error shape, request IDs, database/validation/unexpected errors
    config.py          settings from environment variables, with startup validation
    database.py        primary/replica connections, read fallback, retry
    security.py        bcrypt, JWT, role checks
    routers/           auth, users (admin), planning (dashboards, runs, summaries)
    services/          forecasting, metrics, ordering, pipeline, ai_summary
  scripts/             load_data.py, run_forecast.py, set_password.py
  tests/               29 tests
frontend/              index.html, js/ (api.js, app.js), css/, nginx.conf
db/schema.sql          tables, keys, indexes, views (schemas: planning, app, validation)
data/                  synthetic CSVs, data dictionary, generator script
tools/                 setup_env.py (creates .env), doctor.py (checks your setup)
infra/
  postgres/            replication setup for the local stack
  terraform/aws/       AWS infrastructure
  deploy_aws.sh        one-command deploy
  destroy_aws.sh       remove everything from AWS
docs/                  architecture, failover, screenshots
```

## Honest notes

- **Data:** All data is synthetic, and Copperleaf is fictional. The generator (`data/generate_data.py`) is seeded, so it is reproducible.
- **True demand:** `validation.true_demand` is only used to score forecasts and replay policies. It is never used for training. In real life it doesn't exist, because observed sales are cut short by stockouts.
- **Tuning:** The safety-stock settings and feature set were chosen on the same Sep–Nov backtest they are reported on. A stricter setup would tune on an earlier period.
- **What was and wasn't run before delivery:**
  - The backend, database replication, failover, error handling, all 29 tests and every page in a browser were run and checked.
  - The Docker Compose file and nginx config were checked for syntax but not started, because the build environment had no Docker engine.
  - The Terraform files parse and all references resolve, but `terraform plan` wasn't run. The deploy script runs it for you.
