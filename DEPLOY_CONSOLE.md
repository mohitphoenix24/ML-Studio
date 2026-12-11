# Deploy the backend on AWS from the Console (ECS Fargate + Application Load Balancer)

Replaces the outdated App Runner parts of DEPLOY.md. Region for everything: **ap-south-1 (Mumbai)**.
Sign in with your main AWS account (not `deployer`), so you never hit permission errors.

## Why this design

```
Browser ──► Netlify (static site + /api proxy) ──► ALB (permanent DNS name) ──► ECS task(s) :8000
```

Your problem was that Netlify pointed at a container's own IP, and every new container gets a new IP.
The **Application Load Balancer (ALB)** has a DNS name that never changes. ECS registers each new container
with the ALB automatically, so a replacement container is picked up with no change on the frontend.

Approx. monthly cost (estimates, Mumbai): Fargate 0.5 vCPU / 1 GB about $18, ALB about $18, public IPv4 addresses
(ALB uses one per zone, the task uses one) about $11, so **roughly $45/month**. Billing -> Free Tier shows if the ALB hours are free for your account.

---

## Step 0 - Billing alarm (2 minutes)
Billing -> Budgets -> Create budget -> Monthly cost budget -> **$50** -> email alert at 80%.

## Step 1 - Build and push the image (on your computer)
The Console can't build images, so this part is a terminal. Run from the project root (`xgb-mlops-platform/`):

```bash
export AWS_REGION=ap-south-1
export ACCOUNT=$(aws sts get-caller-identity --query Account --output text)

aws ecr create-repository --repository-name xgb-api --region $AWS_REGION
aws ecr get-login-password --region $AWS_REGION \
  | docker login --username AWS --password-stdin $ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com

docker build --platform linux/amd64 -t xgb-api .
docker tag xgb-api:latest $ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/xgb-api:latest
docker push $ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/xgb-api:latest
```
Console check: ECR -> Repositories -> xgb-api shows an image tagged `latest`. Copy its **image URI** (used in Step 6).

## Step 2 - Two security groups (EC2 -> Security Groups -> Create)
Both in the **default VPC**.

| Name | Inbound rule | Why |
|---|---|---|
| `xgb-alb-sg` | Type **HTTP**, port 80, source **Anywhere-IPv4 (0.0.0.0/0)** | The internet reaches the load balancer |
| `xgb-task-sg` | Type **Custom TCP**, port **8000**, source **Custom -> xgb-alb-sg** (pick the group, not an IP) | Containers accept traffic **only** from the load balancer |

Create `xgb-alb-sg` first, because `xgb-task-sg` refers to it. Leave outbound rules as the default (all traffic).

## Step 3 - Target group (EC2 -> Target Groups -> Create target group)
- Target type: **IP addresses** (required for Fargate)
- Name: `xgb-tg`; Protocol **HTTP**; Port **8000**; VPC: default; Protocol version **HTTP1**
- Health checks: Protocol HTTP, path **`/api/health`**
- Expand **Advanced health check settings**:
  - Healthy threshold **2**, Unhealthy threshold **5**
  - Timeout **10** seconds, Interval **30** seconds, Success codes **200**
  (Lenient on purpose: a busy-but-working container must not be declared dead and replaced, which is what happened before.)
- Next -> **do not register any targets** (ECS does that) -> Create target group.

## Step 4 - Load balancer (EC2 -> Load Balancers -> Create -> Application Load Balancer)
- Name `xgb-alb`; Scheme **Internet-facing**; IP type **IPv4**
- Network: VPC default; Mappings: tick **all three zones** (ap-south-1a, 1b, 1c) with their default subnets
- Security group: select **`xgb-alb-sg`** and remove `default`
- Listener: **HTTP : 80** -> Forward to **`xgb-tg`**
- Create. Open the new load balancer and **copy its DNS name**, e.g. `xgb-alb-1234567890.ap-south-1.elb.amazonaws.com`. That is your permanent backend address.

## Step 5 - ECS cluster (ECS -> Clusters -> Create cluster)
Name `xgb-cluster`; Infrastructure: **AWS Fargate (serverless)** only. Create.

## Step 6 - Task definition (ECS -> Task definitions -> Create new task definition)
- Family `xgb-api`; Launch type **AWS Fargate**; OS/Architecture **Linux/X86_64**
- Task size: CPU **0.5 vCPU**, Memory **1 GB** (0.25 vCPU is the minimum, but the load test showed it is the bottleneck)
- Task execution role: **Create new role** (AWS creates `ecsTaskExecutionRole`)
- Container 1: Name **`api`** (exact, Step 7 uses it); Image URI from Step 1; Port **8000**, TCP
- Health check (under the container's HealthCheck section):
  - Command `CMD-SHELL,curl -f http://localhost:8000/api/health || exit 1`
  - Interval **30**, Timeout **10**, Retries **5**, Start period **60**
- Logging: keep **Use log collection** ticked (awslogs, group `/ecs/xgb-api`)
- You don't need the `XGB_CORS_ORIGINS` variable, because the browser only talks to Netlify (see Step 9).
- Create.

## Step 7 - Service (ECS -> Clusters -> xgb-cluster -> Services -> Create)
- Compute: **Launch type -> Fargate**, platform version LATEST
- Task definition family `xgb-api`, revision LATEST; Service name **`xgb-api`**; Desired tasks **1**
- Deployment options: Rolling update; tick **Use deployment circuit breaker** and **Rollback on failures**
- Networking:
  - VPC default; Subnets: the same three zones as the ALB
  - Security group: **Use an existing** -> **`xgb-task-sg`**, remove `default`
  - **Public IP: Turned on** (the default VPC has no NAT, so without it the task can't pull the image from ECR; `xgb-task-sg` still blocks everyone except the ALB)
- Load balancing: type **Application Load Balancer** -> Use an existing -> `xgb-alb`;
  Container to load balance: **`api 8000:8000`**; Listener: existing **80:HTTP**; Target group: existing **`xgb-tg`**;
  **Health check grace period: 60 seconds**
- Create. Wait until the service shows **Active** with 1/1 tasks running (2-4 minutes).

## Step 8 - Test the backend
1. EC2 -> Target Groups -> `xgb-tg` -> Targets tab: your task's IP should be **Healthy**.
2. From your computer:
   ```bash
   curl http://<ALB-DNS-NAME>/api/health
   ./scripts/check_deploy.sh http://<ALB-DNS-NAME>        # must end with failed=0
   ```

## Step 9 - Connect the frontend (Netlify)
1. Edit `frontend/public/_redirects` to a single line:
   ```
   /api/*  http://<ALB-DNS-NAME>/api/:splat  200
   ```
2. `cd frontend && npm run build`
3. Netlify -> your site -> Deploys -> drag the `frontend/dist` folder onto the box.
4. Open the site: top right should say **API online**.

Why `http` is fine here: with this `_redirects` rule Netlify's servers call your ALB, while your visitor's browser only
talks to Netlify over https. So there's no mixed-content error and no CORS to configure.
Limits: the hop Netlify -> ALB is not encrypted (fine for a public demo model; for real data add a custom domain
plus an ACM certificate and an HTTPS listener), and Netlify proxy requests time out after about 26 seconds.

## Step 9b - Alternative: host the frontend on S3 (no Netlify, no CloudFront)
S3's static website hosting serves the built site directly. Differences from Netlify:

| | Netlify (Step 9) | S3 website only |
|---|---|---|
| Address | https://your-site.netlify.app | `http://<bucket>.s3-website.ap-south-1.amazonaws.com` (**http only**, no padlock) |
| `/api` proxy (`_redirects`) | works | **not supported**: the browser calls the ALB directly, so it needs CORS |
| Browser parallel requests to the API | many (HTTP/2) | **max 6** (plain http is HTTP/1.1), so the 10,000-request test's "parallel 25/50/100" really runs 6 at a time |
| Cost | free | pennies |

Steps:
1. **S3 -> Create bucket**: name e.g. `xgb-studio-frontend-<your-initials>` (globally unique), region **ap-south-1**.
   Untick **Block all public access** and tick the acknowledgement. Create.
2. Bucket -> **Properties** -> bottom -> **Static website hosting -> Edit** -> Enable -> Index document `index.html`
   (no error document needed; the app uses `#/predict` style links). Save. Copy the **bucket website endpoint** shown there.
3. Bucket -> **Permissions -> Bucket policy -> Edit**, paste (replace the bucket name):
   ```json
   {"Version":"2012-10-17","Statement":[{"Sid":"PublicRead","Effect":"Allow","Principal":"*",
     "Action":"s3:GetObject","Resource":"arn:aws:s3:::YOUR-BUCKET-NAME/*"}]}
   ```
4. Build the frontend so it calls the ALB directly (no trailing slash):
   ```bash
   cd frontend
   VITE_API_URL=http://<ALB-DNS-NAME> npm run build
   ```
5. Bucket -> **Objects -> Upload** -> drag the **contents** of `frontend/dist` (index.html, favicon.svg, the `assets` folder), not the `dist` folder itself. Ignore `_redirects` (S3 doesn't use it).
6. **Allow the S3 address on the backend (CORS)**: ECS -> Task definitions -> `xgb-api` -> **Create new revision** -> container `api` -> Environment variables:
   - Key `XGB_CORS_ORIGINS`, value `["http://<bucket-website-endpoint>"]` (a JSON list in quotes-and-brackets, exactly the origin: `http://`, no trailing slash, no path)
   Create. Then ECS -> service -> **Update** -> pick the new revision, tick **Force new deployment**.
7. Open the bucket website endpoint in the browser: **API online** in the top right.

If the page loads but says "API offline", open DevTools -> Console: a CORS error means step 6's value doesn't exactly match the address in your address bar.

To get https later without CloudFront: use Netlify (Step 9) for the frontend, or add an ACM certificate + HTTPS listener on the ALB (needs a domain name).

## Step 10 - Prove it survives a new container (do this once)
ECS -> `xgb-api` service -> Tasks tab -> select the running task -> **Stop**.
ECS starts a replacement; the site shows errors for about 1-2 minutes and then recovers **with no change from you**.
(Check `curl http://<ALB-DNS-NAME>/api/health` again: same address, new container behind it.)

To avoid even that gap: Service -> Update -> Desired tasks **2**. Two containers across two zones means one always
serves while the other restarts. This doubles the Fargate cost.

---

## Load-testing safely
- Use the UI's "parallel" dropdown at **25 or lower** on 0.5 vCPU. At 100 parallel the container is saturated.
- Requests behind the ALB still queue; the lenient health check in Step 3/6 now keeps a busy container alive.
- ECS Service -> Metrics tab shows CPU. Sustained 100% means slow responses, not failure.

## Optional: autoscaling (ECS -> service -> Update -> Service auto scaling)
Min **1**, max **3**, policy "ECS service average CPU utilization", target **60%**. New containers register with the ALB by themselves.
The Monitoring tab undercounts while more than one container runs (each keeps its own statistics, see LOAD_TEST_REPORT.md).

## Day-2: ship new code
Repeat the build/tag/push from Step 1, then ECS -> service -> **Update -> Force new deployment**. Same address, no frontend change.

## Cleanup (stops all charges), in this order
1. ECS: service `xgb-api` -> Delete (tick force); cluster `xgb-cluster` -> Delete
2. EC2: load balancer `xgb-alb` -> Delete; wait a minute; target group `xgb-tg` -> Delete
3. EC2 security groups: delete `xgb-task-sg`, then `xgb-alb-sg`
4. ECR: repository `xgb-api` -> Delete
5. CloudWatch: log group `/ecs/xgb-api` -> Delete
6. IAM: role `ecsTaskExecutionRole` -> Delete (only if nothing else uses it)

## Troubleshooting
| Symptom | Likely cause |
|---|---|
| Task stops with "CannotPullContainerError" | Public IP off in Step 7, or wrong image URI, or the image wasn't pushed as `linux/amd64` |
| Target stays **Unhealthy** | `xgb-task-sg` doesn't allow port 8000 from `xgb-alb-sg`, or the health path isn't `/api/health` |
| ALB returns 503 | No healthy targets yet (wait) or the service isn't attached to `xgb-tg` |
| Site says "API offline" | `_redirects` has the wrong ALB name, or the frontend wasn't rebuilt and redeployed |
| Service keeps starting new tasks | Look at the Stopped tasks list for the reason; check the log group `/ecs/xgb-api` |
