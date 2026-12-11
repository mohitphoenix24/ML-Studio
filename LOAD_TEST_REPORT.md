# Load test & capacity report

Backend: FastAPI + XGBoost, packaged as the Docker image built from this repo (`docker build -t xgb-api .`).
Goal: find out how much traffic one small AWS App Runner instance can take, what it costs, and what changes when a second instance is added.

## 1. Test setup

| Item | Value |
|---|---|
| Container limits | 0.25 vCPU, 1 GB RAM (the smallest sensible App Runner size) |
| Workers | 1 uvicorn worker (as in the Dockerfile) |
| Endpoint tested | `POST /api/models/california_housing/predict` with `explain: true` (includes the SHAP contributions, the most expensive option) |
| Load pattern | N simultaneous users, each sending the next request as soon as the previous one returns (no pauses), 10 seconds per level |
| Load generator | Python threads on the same machine as the container |
| Date | 2026-12-10 |

## 2. Results (single instance)

| Simultaneous users | Predictions / second | Typical response time (p50) | p95 response time | Errors |
|---|---|---|---|---|
| 1 | 19 | 86 ms | 90 ms | 0 |
| 10 | 18 | 598 ms | 800 ms | 0 |
| 50 | 21 | 2,982 ms | 3,403 ms | 0 |
| 100 | 25 | 5,904 ms | 6,398 ms | 0 |

Memory after the test: about 218 MiB of the 1 GiB limit (idle: about 200 MiB).

### What the numbers say
- **Throughput tops out at about 20 predictions per second.** It does not grow with more users, so the instance is CPU-bound at 0.25 vCPU. Extra users only wait in the queue, which is why response time grows in step with the number of users.
- **No errors at any level.** Under overload the service gets slower; it does not fail.
- **Memory is not a constraint.** The app needs about 220 MB, so a 0.5 GB size would also fit; 1 GB leaves headroom.
- The test is deliberately harsh: real users pause between clicks, so far more real users than "simultaneous users" above can be served.

## 3. What this means for expected traffic

| Scenario | Load on the instance | Verdict |
|---|---|---|
| 10 visitors / month | negligible | trivially fine |
| 1,000 visitors / month (about 33 / day) | visits almost never overlap | fine on one instance |
| 1,000 visitors within one hour, 5 predictions each | 5,000 requests, about 4 minutes of work at 20 req/s | fine |
| About 100 people clicking at the same second | response time of several seconds | slow but still working; see limit below |

**Hard limit to know:** App Runner's default is 100 concurrent requests per instance. With the maximum set to 1 instance, requests beyond that are rejected (HTTP 429). Setting the maximum to 2-3 removes that risk.

Note: each open browser tab also calls `/api/health` every 8 seconds (the "API online" indicator). That is cheap, but it counts as traffic and keeps the instance in the "active" billing state while a tab is open.

## 4. Cost estimate (AWS App Runner, us-east-1)

Prices from the AWS App Runner pricing page (checked 2026-12-10): $0.007 per GB-hour for always-on memory, $0.064 per vCPU-hour while handling requests.

| Container size | Always-on memory / month | Active CPU, 10 visitors | Active CPU, 1,000 visitors | Estimated monthly total |
|---|---|---|---|---|
| 0.25 vCPU / 0.5 GB | about $2.55 | about $0.03 | about $1.30 | about $2.70 - $3.90 |
| **0.25 vCPU / 1 GB (recommended)** | about $5.10 | about $0.03 | about $1.30 | **about $5.20 (10 visitors) / about $6.50 (1,000 visitors)** |
| 1 vCPU / 2 GB | about $10.20 | about $0.15 | about $5.30 | about $10.50 / about $15.60 |

Other items: ECR image storage about $0.05 / month; CloudWatch logs and data transfer are pennies at this traffic; the https URL is included (no load balancer needed); the frontend on Vercel/Netlify is free. Leave automatic deployments off (they add a monthly fee). A paused App Runner service costs nothing except the ECR storage.

The active-CPU figures are estimates (visitors x session length x hourly rate), not measurements.

## 5. Running two instances

Tested locally: two copies of the container behind a round-robin load balancer, 40 predictions sent.

| Result | Detail |
|---|---|
| Predictions | Correct from both instances (same model files); traffic split evenly |
| Availability | If one instance fails, the other keeps serving |
| Monitoring tab | **Wrong.** Each instance counts only what it served: instance 1 counted 20, instance 2 counted 20, the UI showed 20 instead of 40. Request totals also differed between instances (32 vs 31) and so jump around on refresh |
| Also affected | Latency charts and the drift panel (same in-memory store) |

Cause: latency/drift statistics live in each process's memory.
Fix, if two or more instances run permanently: shared storage for the metrics (Redis/ElastiCache), or use the existing Prometheus endpoint `/metrics` with a Prometheus-compatible service. Not implemented, because one instance does not need it.

An AWS Application Load Balancer is not needed on App Runner (it has one built in and scales instances itself). A self-built ECS + ALB setup is considerably more expensive and more work for this traffic level.

## 6. Recommendation

1. Deploy on App Runner at **0.25 vCPU / 1 GB**, minimum 1 instance.
2. Set the **maximum to 2-3** so a traffic spike scales out automatically (the Monitoring tab is only inaccurate while extra instances exist).
3. Health check: HTTP `/api/health`.
4. Set an **AWS Budgets alert at $10**.
5. Run `./scripts/check_deploy.sh <backend-url> <frontend-url>` after each deployment.
6. Move to 1 vCPU, or add shared metrics storage, only when real traffic or a fixed two-instance setup requires it.

## 7. Limitations of this test
- Run on a development machine with Docker CPU/memory limits, not on AWS; real App Runner numbers will differ somewhat.
- The load generator shared the machine with the container and used some of its CPU, so the real ceiling may be slightly higher.
- Only the predict endpoint with explanations was tested, in 10-second runs; no long-duration (soak) test was done.
