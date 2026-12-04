# AWS deployment

One CloudFormation stack (`deploy/aws/cloudformation.yaml`) creates everything the portal needs in your existing VPC. The recommended region is `ap-south-1` (Mumbai).

```
            Route 53 / DNS: hr.kairoz.com
                        │
                 ┌──────▼──────┐  HTTPS (ACM certificate), HTTP → HTTPS redirect
                 │     ALB     │  public subnets
                 └──────┬──────┘
                        │ :8000, health check /health
        ┌───────────────▼───────────────┐
        │  ECS Fargate service (ARM64)  │  private subnets, 2–4 tasks, CPU autoscaling, ECS Exec enabled
        │  hr-management container      │  logs → CloudWatch /ecs/kairoz-hrm
        │  + code-runner sidecar        │  runs interview code; no secrets, read-only
        └───┬───────────┬───────────┬───┘
            │           │           │
   ┌────────▼───┐ ┌─────▼─────┐ ┌───▼────┐   Secrets Manager: app secret key, RDS-managed DB password,
   │ RDS Postgres│ │ S3 bucket │ │  SES   │   optional LLM key — injected as env vars, never in the image
   │ 16, encrypted│ │ private,  │ │ email  │
   │ backups 7d  │ │ encrypted │ └────────┘
   └────────────┘ └───────────┘
```

## What the stack creates

| Resource | Notes |
|---|---|
| RDS PostgreSQL 16 | Encrypted, private, deletion protection, 7-day backups, Performance Insights. The password is managed by RDS in Secrets Manager. Multi-AZ is optional (`DbMultiAz=true` for production) |
| S3 bucket | Resumes, receipts and generated documents. Private, SSE-S3, versioned, TLS-only bucket policy. Retained if the stack is deleted |
| Secrets Manager | `kairoz-hrm/secret-key` and `kairoz-hrm/code-runner-token`, generated automatically |
| ECS cluster + Fargate service | ARM64 (cheaper), rolling deploys with circuit-breaker rollback, CPU target-tracking autoscaling |
| Application Load Balancer | TLS 1.3 policy, 120-second idle timeout, HTTP → HTTPS redirect |
| IAM | The execution role can read only these secrets. The task role can use this bucket's `hrm/` prefix, send SES email, use ECS Exec and call Textract `DetectDocumentText` (used only with `HRM_OCR=textract`) |
| CloudWatch | Log group (30 days), alarms for unhealthy targets and 5xx responses |

## Before the first deploy

1. **AWS CLI v2 and Docker with buildx** on the machine that deploys, logged into the target account.
2. **VPC**: two public subnets (for the load balancer) and two private subnets with a NAT gateway (for the app and the database), each pair in different availability zones.
   - With no NAT gateway, pass public subnets as `PRIVATE_SUBNET_IDS` and set `ASSIGN_PUBLIC_IP=ENABLED`.
3. **Certificate**: request an ACM certificate for `hr.kairoz.com` in the same region and validate it through DNS.
4. **SES**:
   - Verify the domain `kairoz.com` (or the sender address).
   - Request production access to leave the sandbox. In the sandbox you can only email verified addresses, so candidates would not receive emails.
5. **Parameters**: `cp deploy/aws/params.example.env deploy/aws/params.env` and fill it in. The file is git-ignored.

## Deploy

```bash
deploy/aws/deploy.sh
```

The script:
1. creates the ECR repository if needed;
2. builds the image for `linux/arm64` and pushes it with a timestamp tag;
3. runs `aws cloudformation deploy`.

The first run takes about 15 minutes, most of it for RDS. Later runs only roll out the new image, with zero downtime.

When it finishes, point DNS at the `LoadBalancerDnsName` output. In Route 53, use an alias A record.

## Check-in by face and fingerprint

* The Docker image downloads the face models at build time (`/opt/hrm/models`), so the build machine needs internet access to `media.githubusercontent.com`.
* Camera, location and fingerprint need HTTPS; the stack's load balancer already serves `PublicBaseUrl` over HTTPS. Fingerprint devices are tied to that domain (`HRM_WEBAUTHN_RP_ID` defaults to it).
* Resumes uploaded to a portal resume folder are stored in the stack's private S3 bucket under `hrm/resume-folders/<opening key>/`.

## Hiring: scanned resumes, camera monitoring and interview code

* **Scanned resumes and photos** are read by Tesseract, which is installed in the image. To use Amazon Textract instead (better on poor scans, charged per page), set `HRM_OCR=textract`; the task role already allows it.
* **Camera monitoring**: the image downloads the MediaPipe files at build time (`/opt/hrm/proctor`, hash-checked), so the build machine needs internet access to `registry.npmjs.org` and `storage.googleapis.com`. Candidates' browsers load them from the portal, not from a CDN. No video or audio is uploaded.
* **Interview code** runs in the `code-runner` container of the same task (`HRM_CODE_RUNNER=service`, `http://127.0.0.1:8090`):
  - it gets only its own token (`kairoz-hrm/code-runner-token`): no database URL, app secret or API keys;
  - read-only root file system, all Linux capabilities dropped, a separate writable `/tmp`;
  - at start it removes the task-role credential address from its environment, and each candidate program runs with an empty environment, OS limits and no file, process or network access;
  - it is not essential: if it stops, the portal keeps running and code answers are reviewed without running and flagged for HR.
  - For the strictest isolation, run the same image as its own ECS service with no task role and point `HRM_CODE_RUNNER_URL` at it.
* **AI interview judge**: set `LLM_API_KEY_SECRET_ARN` (see Operations). In production, `HRM_INTERVIEW_REQUIRE_AI` is on, so without a key every interview goes to HR review.

## Optional: resume drive on the company SharePoint

Off by default; HR can always upload resumes in the portal. To connect the company SharePoint folder:

1. In Microsoft Entra ID, register an app (e.g. "Kairoz HR Portal"), add the Microsoft Graph **application** permission `Files.ReadWrite.All`, and have an admin **grant admin consent**. Create a client secret and note its expiry date.
2. Store the client secret in Secrets Manager as a plain string:
   `aws secretsmanager create-secret --name kairoz-hrm/ms-client-secret --secret-string '<secret value>' --region ap-south-1`
3. Find the drive ID of the document library (Graph Explorer, signed in as an admin):
   `GET https://graph.microsoft.com/v1.0/sites/<company>.sharepoint.com:/sites/<SiteName>` → copy `id`, then
   `GET https://graph.microsoft.com/v1.0/sites/<site-id>/drives` → copy the `id` of the library (usually "Documents").
4. In `deploy/aws/params.env` set `MS_TENANT_ID`, `MS_CLIENT_ID`, `MS_CLIENT_SECRET_ARN` (the ARN from step 2), `MS_DRIVE_ID` and optionally `MS_RESUME_FOLDER`, then run `deploy/aws/deploy.sh` again.
5. The app tasks reach `login.microsoftonline.com` and `graph.microsoft.com` over the same NAT gateway they use for SES and S3.

When the secret expires, put the new value in the same Secrets Manager secret and force a new ECS deployment.

Also optional in `params.env`: `UNPLANNED_LEAVE_FROM` (YYYY-MM-DD; missed days count as Unplanned Leave / LWP only from this date) and `CANDIDATE_LINK_DAYS` (default 14).

## Create the first HR administrator

In production no password is ever invented and logged, so create the admin with ECS Exec:

```bash
TASK=$(aws ecs list-tasks --cluster kairoz-hrm-cluster --service-name kairoz-hrm-web --query 'taskArns[0]' --output text)
aws ecs execute-command --cluster kairoz-hrm-cluster --task "$TASK" --container web --interactive \
  --command "python -m hr_management create-hr --email hr.admin@kairoz.com --name 'HR Admin'"
```

The command prints a `KZH` user ID and a temporary password, which must be changed at first sign-in. That admin can then add HR colleagues from **Access & accounts**.

## Operations

| Task | How |
|---|---|
| Logs | CloudWatch → `/ecs/kairoz-hrm`, or `aws logs tail /ecs/kairoz-hrm --follow` |
| Scale | Change `DESIRED_COUNT`/`MAX_COUNT` and redeploy. Autoscaling targets 60% CPU |
| Roll back | Redeploy with `IMAGE_TAG=<previous tag> deploy/aws/deploy.sh`. A failed deploy is rolled back automatically by the circuit breaker |
| Database backups | Automated (7 days) plus a final snapshot when the database is deleted. Restore by point-in-time to a new instance |
| Rotate the app secret | Rotate `kairoz-hrm/secret-key` in Secrets Manager, then force a new deployment. Everyone is signed out |
| Rotate the DB password | Built into RDS-managed secrets. Force a new ECS deployment afterwards so tasks pick it up |
| Enable the AI layer (recommended: it is the main interview judge) | Store the key as a plain-text secret, set `LLM_API_KEY_SECRET_ARN`, redeploy |
| Check the code runner | `aws logs tail /ecs/kairoz-hrm --follow --log-stream-name-prefix code-runner` |
| Schema upgrades | Automatic and additive on container start. No migration step is needed |

## Cost guide (ap-south-1, approximate)

| Item | Monthly cost |
|---|---|
| Fargate, 2 × (1 vCPU, 2 GB) ARM | about $60 |
| RDS `db.t4g.small`, single-AZ, 20 GB | about $35 (Multi-AZ doubles this) |
| ALB | about $20 |
| NAT gateway | about $35 plus data |
| S3, SES, CloudWatch | a few dollars |

For a pilot, `DESIRED_COUNT=1` and `db.t4g.micro` roughly halves the total.

## Security checklist

- [ ] `HRM_ENVIRONMENT=production` (set by the template)
- [ ] SES out of the sandbox, sender domain verified, DKIM and SPF set up
- [ ] DNS points to the ALB; the site is only reachable over HTTPS
- [ ] First HR admin created with ECS Exec and the password changed
- [ ] `DbMultiAz=true` for production availability
- [ ] Optional: put AWS WAF (managed rule groups) in front of the ALB
- [ ] Optional: KMS customer-managed keys for RDS and S3 if your compliance requires it
