# Deploying to AWS - complete guide

```
Browser ──► Vercel/Netlify (React, static files)
   │
   └─ HTTPS API calls ──► AWS App Runner (Docker container: FastAPI + XGBoost models)
                                   ▲
                          Amazon ECR (stores the image)
```

Only the backend runs on AWS. The frontend is static files on Vercel/Netlify.
Order matters: backend first (you need its URL) -> frontend (needs the backend URL) -> back to the backend to allow the frontend's URL (CORS).

Everything below uses the AWS CLI; the Console equivalents are noted where easier.

---

## Step 0 - One-time setup

### 0.1 Don't use the root account
AWS Console -> IAM -> Users -> Create user (e.g. `deployer`) -> attach policies:
- `AmazonEC2ContainerRegistryFullAccess`
- `AWSAppRunnerFullAccess`
- `IAMFullAccess` (only needed once, to create the App Runner ECR access role in step 2; remove afterwards)

Then Security credentials -> Create access key -> "CLI". Save the key pair.

### 0.2 Configure the CLI
```bash
aws configure          # paste access key + secret, region us-east-1, output json
aws sts get-caller-identity     # must print your account id
```

### 0.3 Variables used by every later step
```bash
export AWS_REGION=us-east-1
export ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
export REPO=xgb-api
export IMAGE=$ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com/$REPO:latest
```
(Re-export these in any new terminal.)

### 0.4 Set a billing alarm FIRST
Console -> Billing -> Budgets -> Create budget -> Monthly cost budget, **$10**, email alert at 80%.
This is your safety net against a surprise bill.

---

## Step 1 - Test the image locally
```bash
docker build -t xgb-api .
docker run --rm -p 8000:8000 xgb-api
./scripts/check_deploy.sh http://localhost:8000      # other terminal; must end with failed=0
```
Apple Silicon Mac? Build with `docker build --platform linux/amd64 -t xgb-api .` (App Runner is x86).

---

## Step 2 - Push the image to ECR
```bash
aws ecr create-repository --repository-name $REPO --region $AWS_REGION

aws ecr get-login-password --region $AWS_REGION \
  | docker login --username AWS --password-stdin $ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com

docker tag xgb-api:latest $IMAGE
docker push $IMAGE          # ~1.2 GB, first push takes a few minutes
```

Create the role that lets App Runner pull from your ECR (once):
```bash
aws iam create-role --role-name AppRunnerECRAccess \
  --assume-role-policy-document '{
    "Version":"2012-10-17",
    "Statement":[{"Effect":"Allow","Principal":{"Service":"build.apprunner.amazonaws.com"},"Action":"sts:AssumeRole"}]
  }'
aws iam attach-role-policy --role-name AppRunnerECRAccess \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSAppRunnerServicePolicyForECRAccess

export ROLE_ARN=arn:aws:iam::$ACCOUNT:role/AppRunnerECRAccess
```
(Wait ~10 seconds after creating the role before step 3 so it propagates.)

---

## Step 3 - Create the App Runner service

### 3.1 Scaling policy
```bash
aws apprunner create-auto-scaling-configuration \
  --auto-scaling-configuration-name xgb-scaling \
  --min-size 1 --max-size 2 --max-concurrency 100 \
  --region $AWS_REGION \
  --query AutoScalingConfiguration.AutoScalingConfigurationArn --output text
export ASG_ARN=<paste the ARN it printed>
```
- `min-size 1`: one container always warm (no cold starts).
- `max-size 2`: caps your cost; raise only if you really need it.

### 3.2 Source config (reused later for updates)
`CORS` is a JSON list inside a string, so write it to a file instead of fighting shell quoting:
```bash
cat > source.json <<EOF
{
  "ImageRepository": {
    "ImageIdentifier": "$IMAGE",
    "ImageRepositoryType": "ECR",
    "ImageConfiguration": {
      "Port": "8000",
      "RuntimeEnvironmentVariables": {
        "XGB_CORS_ORIGINS": "[\"https://placeholder.vercel.app\"]"
      }
    }
  },
  "AuthenticationConfiguration": { "AccessRoleArn": "$ROLE_ARN" },
  "AutoDeploymentsEnabled": false
}
EOF
```
(`source.json` contains no secrets. Don't commit it unless you want to.)

### 3.3 Create
```bash
aws apprunner create-service \
  --service-name xgb-api \
  --source-configuration file://source.json \
  --instance-configuration Cpu=256,Memory=1024 \
  --health-check-configuration Protocol=HTTP,Path=/api/health,Interval=10,Timeout=5,HealthyThreshold=1,UnhealthyThreshold=5 \
  --auto-scaling-configuration-arn $ASG_ARN \
  --region $AWS_REGION \
  --query 'Service.[ServiceArn,ServiceUrl]' --output text
export SERVICE_ARN=<paste the ServiceArn>
```
**Size:** `Cpu=256,Memory=1024` = 0.25 vCPU / 1 GB. This is what the load test recommends: ~20 predictions/second, about $9-10/month.
Need more speed? `Cpu=1024,Memory=2048` gives ~4x the throughput (about $40/month).

### 3.4 Wait for it
```bash
aws apprunner describe-service --service-arn $SERVICE_ARN --region $AWS_REGION \
  --query 'Service.[Status,ServiceUrl]' --output text
```
Repeat until `RUNNING` (3-6 minutes). Your backend URL is `https://<ServiceUrl>`.
```bash
export API=https://<ServiceUrl>
```
If status becomes `CREATE_FAILED`, jump to Troubleshooting.

---

## Step 4 - Test the backend on AWS
```bash
./scripts/check_deploy.sh $API
```
It checks health, models, a real prediction per model, latency, error rate, `/metrics`. Must end with `failed=0`.
Also open `$API/docs` in a browser.

---

## Step 5 - Deploy the frontend (Vercel)
```bash
cd frontend
npx vercel                                   # first time: log in, accept defaults (Vite)
npx vercel env add VITE_API_URL production   # value: https://<ServiceUrl>  (no trailing slash)
npx vercel --prod
```
Note the URL it prints, e.g. `https://your-app.vercel.app`.
`VITE_API_URL` is baked in at build time, so if you change it you must redeploy the frontend.

Netlify instead: build `npm run build`, publish dir `dist`, base dir `frontend`, same env var.

---

## Step 6 - Allow the frontend on the backend (CORS)
Replace the placeholder with your real frontend URL (add custom domains to the list if any):
```bash
sed -i 's#https://placeholder.vercel.app#https://your-app.vercel.app#' source.json
aws apprunner update-service --service-arn $SERVICE_ARN \
  --source-configuration file://source.json --region $AWS_REGION
```
It redeploys (~2-3 min). Verify:
```bash
./scripts/check_deploy.sh $API https://your-app.vercel.app
```

---

## Step 7 - Click through the real app
Open the Vercel URL, ideally on your phone over mobile data:
1. Predict tab -> "Load real example" -> Predict (should be well under a second).
2. Monitoring tab -> run the traffic simulator -> charts fill.
3. Browser DevTools -> Console: no CORS or mixed-content errors.

---

## Day-2 operations

| Task | Command |
|---|---|
| Ship a new model/code | `make train` (if models changed) -> `docker build -t xgb-api .` -> `docker tag` + `docker push $IMAGE` -> `aws apprunner start-deployment --service-arn $SERVICE_ARN` |
| Change CORS / env vars | edit `source.json` -> `aws apprunner update-service ...` (step 6) |
| Status | `aws apprunner describe-service --service-arn $SERVICE_ARN --query Service.Status` |
| Logs | Console -> CloudWatch -> Log groups -> `/aws/apprunner/xgb-api/...` (service + application logs) |
| Metrics | App Runner console -> Metrics tab (requests, 4xx/5xx, latency, CPU/memory) |
| Stop paying for compute | `aws apprunner pause-service --service-arn $SERVICE_ARN` (resume with `resume-service`; you still pay a little for ECR storage) |
| Tear everything down | see "Cleanup" below |

## Testing availability

| What | How |
|---|---|
| One-shot smoke test | `./scripts/check_deploy.sh $API https://your-app.vercel.app` |
| Continuous uptime | Free monitor (UptimeRobot / Better Stack) hitting `$API/api/health` every 1-5 min with email alerts |
| Watch live | `watch -n 5 'curl -s -o /dev/null -w "%{http_code} %{time_total}s\n" $API/api/health'` |
| Load | `hey -z 30s -c 20 $API/api/health`; watch p95 and errors (see LOAD_TEST_REPORT.md for expected numbers) |
| Frontend | Open the Vercel URL from another network / phone |

## Cost (approx., us-east-1, 0.25 vCPU / 1 GB, min 1 instance)
- Provisioned memory 1 GB x 730 h x $0.007 = ~$5.1/month (billed even when idle)
- Active CPU only while handling requests: cents at 10 visitors/month
- ECR storage (1.2 GB): ~$0.12/month
- CloudWatch logs: ~$0-1
- Total: **roughly $6-10/month.** Vercel/Netlify free tier covers the frontend.

## Known limits
- Latency/drift stats live in the container's memory. They reset on every deploy/restart, and with 2 instances each shows only its own share. Fine for a demo; for long-term history scrape `/metrics` with Prometheus or push to CloudWatch.
- One instance is a single point of failure during deploys/crashes. For real availability set min size 2 (about double the cost).
- Beyond 100 concurrent requests per instance, App Runner returns 429 once max instances are reached.

## Troubleshooting
| Symptom | Likely cause / fix |
|---|---|
| `CREATE_FAILED`, health check failing | Check CloudWatch application logs. Common: wrong port (must be 8000), image built for ARM (rebuild with `--platform linux/amd64`), health path not `/api/health`. |
| `denied`/`no basic auth credentials` on push | Re-run the `ecr get-login-password` login (tokens expire after 12 h). |
| `AccessDeniedException` creating service | Role not propagated yet (wait 10 s), or the deployer user lacks `AWSAppRunnerFullAccess`. |
| Frontend loads but shows "Can't reach the API" | `VITE_API_URL` wrong/missing at build time (redeploy frontend), or CORS list doesn't exactly match the frontend origin (scheme + host, no trailing slash). |
| Browser console: mixed content | `VITE_API_URL` uses `http://`; use the `https://` App Runner URL. |
| 429 responses | You hit max concurrency with max instances; raise `--max-size` or the CPU size. |

## Cleanup (stop all charges)
```bash
aws apprunner delete-service --service-arn $SERVICE_ARN --region $AWS_REGION
aws apprunner delete-auto-scaling-configuration --auto-scaling-configuration-arn $ASG_ARN --region $AWS_REGION
aws ecr delete-repository --repository-name $REPO --force --region $AWS_REGION
aws iam detach-role-policy --role-name AppRunnerECRAccess --policy-arn arn:aws:iam::aws:policy/service-role/AWSAppRunnerServicePolicyForECRAccess
aws iam delete-role --role-name AppRunnerECRAccess
```

---

## Live setup: ECS Fargate behind API Gateway (ap-south-1), added 2026-12-10

The deployed backend is not App Runner. It is one ECS Fargate task with a public IP that changes on every restart.
To give it a permanent URL, API Gateway reaches the task privately through Cloud Map, which ECS keeps up to date:

```
Netlify (_redirects) ──► https://7mg4b4gk2i.execute-api.ap-south-1.amazonaws.com
   ──► HTTP API xgb-api ($default route) ──► VPC link n84moq ──► Cloud Map api.xgb.local (SRV) ──► current ECS task :8000
```

| Resource | ID |
|---|---|
| ECS cluster / service | `xgb-cluster` / `xgb-api-direct` (registers its task in Cloud Map) |
| Cloud Map namespace / service | `xgb.local` (`ns-iajjjfsybwgen65c`) / `api` (`srv-cyb3j3kicpcczbf5`) |
| API Gateway HTTP API | `7mg4b4gk2i`, integration `rzu7eu2`, route `$default` |
| VPC link + its security group | `n84moq`, `sg-05f93768392e14741` |

Restarts and redeploys need no frontend change. Cost: about $1/month (HTTP API $1 per million requests, Cloud Map, Route 53 private zone).
Limits: API Gateway times out requests after 30 s (returns 503) and throttles at 10,000 req/s per account by default.

Cleanup (in this order):
```bash
R=ap-south-1
aws apigatewayv2 delete-api --api-id 7mg4b4gk2i --region $R
aws apigatewayv2 delete-vpc-link --vpc-link-id n84moq --region $R
aws ecs update-service --cluster xgb-cluster --service xgb-api-direct --service-registries '[]' --region $R
aws servicediscovery delete-service --id srv-cyb3j3kicpcczbf5 --region $R
aws servicediscovery delete-namespace --id ns-iajjjfsybwgen65c --region $R
aws ec2 delete-security-group --group-id sg-05f93768392e14741 --region $R   # after the VPC link is gone
```
