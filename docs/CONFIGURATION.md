# Configuration

All settings are environment variables prefixed `HRM_`.
* **Locally** they come from `.env`, copied from `.env.example`.
* **On AWS** they come from the ECS task definition, with secrets taken from Secrets Manager (see [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md)).
* A real environment variable always overrides `.env`.

`settings.py` reads them once at start. Code must call `get_settings()` rather than importing the `settings` object, so that tests can reload it.

## App

| Variable | Default | Purpose |
|---|---|---|
| `HRM_ENVIRONMENT` | `development` | `production` forces secure cookies, never shows sign-in codes, hides `/docs`, refuses to start without a secret key, and blocks `seed-demo` |
| `HRM_COMPANY_NAME` | `Kairoz` | Shown in pages and emails |
| `HRM_SECRET_KEY` | dev key | Signs session cookies and hashes sign-in codes. Changing it signs everyone out. **Secret** |
| `HRM_PUBLIC_BASE_URL` | `http://127.0.0.1:8000` | Used in email links and the logo URL in emails |
| `HRM_TIMEZONE` | `Asia/Kolkata` | Attendance times, the late cutoff and "today" |
| `HRM_DEFAULT_LANGUAGE` | `en` | Interface and email language (`en` or `ar`) for people who have not picked one. Everyone can switch with the language menu; see [LANGUAGES.md](LANGUAGES.md) |

## First HR administrator

| Variable | Purpose |
|---|---|
| `HRM_BOOTSTRAP_HR_EMAIL` | If no HR admin exists, one is created at start with this email |
| `HRM_BOOTSTRAP_HR_NAME` | Display name for that account |
| `HRM_BOOTSTRAP_HR_PASSWORD` | Optional fixed temporary password. Locally, if empty, a temporary password is printed. In production, if empty, nothing is created and you use `create-hr` instead |
| `HRM_BOOTSTRAP_ADMIN_EMAIL`, `HRM_BOOTSTRAP_ADMIN_NAME`, `HRM_BOOTSTRAP_ADMIN_PASSWORD` | Same, for the first **Admin** (KZA… user ID: payroll, legal & compliance, accounts, logs). Or run `python -m hr_management create-admin --email … --name …` |

## Recruitment

| Variable | Default | Purpose |
|---|---|---|
| `HRM_ATS_PASS_SCORE` | `75` | Resume score needed for the mock test (a score equal to the mark passes) |
| `HRM_TEST_PASS_PERCENT` | `70` | Mock test percentage needed for the interview |
| `HRM_INTERVIEW_PASS_SCORE` | `75` | Interview score needed for selection |

These three are the defaults. An HR administrator can replace them for one opening or for all openings from **HR → Calibration**, based on past applicants; the calibrated value wins.
| `HRM_AUTO_SELECT` | `true` | `true`: a passed interview means the candidate is selected and the onboarding email goes out at once. `false`: HR decides on the hiring board |
| `HRM_TEST_LENGTH` | `standard` | `quick` = 10, `standard` = 20, `full` = 30 questions |
| `HRM_TEST_DIFFICULTY` | `mixed` | `mixed`, `easy`, `medium` or `hard` |
| `HRM_TEST_GRACE_SECONDS` | `60` | Network grace period after the timer ends |
| `HRM_INTERVIEW_MODE` | `standard` | `quick` = 5, `standard` = 8, `deep` = 10 questions |
| `HRM_MAX_UPLOAD_MB` | `5` | Maximum size for resumes and receipts |
| `HRM_CANDIDATE_LINK_DAYS` | `14` | How long the one-click links in emails to resume-drive candidates stay valid |

## Screening quality

| Variable | Default | Purpose |
|---|---|---|
| `HRM_ATS_SCORING` | `employer` | `employer`: the resume score weighs skills (40) and experience (45) and gives formatting little weight (structure 10, writing 5). `ats`: the job-seeker ATS score (20/30/35/15) |
| `HRM_OCR` | `auto` | Reading scanned PDFs and photos: `auto` (Tesseract if installed, it is in the Docker image), `tesseract`, `textract` (Amazon Textract, needs `textract:DetectDocumentText`, charged per page) or `off` |
| `HRM_OCR_MAX_PAGES` | `4` | Pages of a scanned resume that are read |
| `HRM_OCR_LANG` | `eng` | Tesseract language pack(s), e.g. `eng+hin` if that pack is installed |
| `HRM_INTERVIEW_REVIEW` | `flagged` | `flagged`: an interview below the pass mark or with a flag goes to HR review and is never rejected automatically. `off`: a low score rejects automatically (old behaviour) |
| `HRM_INTERVIEW_REQUIRE_AI` | `true` in production, else `false` | `true`: an interview scored without the AI judge (no key, or the call failed) always goes to HR review |
| `HRM_INTERVIEW_LLM_MAX_TOKENS` | `3500` | Output budget for the AI judge's single call per interview |
| `HRM_PROCTORING` | `camera` | `camera`: the mock test and interview need the camera and microphone check and on-device monitoring. `off`: no camera |
| `HRM_PROCTOR_TERMINATE_AFTER` | `3` | Monitoring warnings that end an assessment (it is then graded on saved answers and flagged) |
| `HRM_PROCTOR_ASSET_DIR` | `<data dir>/proctor` | Where the self-hosted camera-monitoring files are (the Docker image sets `/opt/hrm/proctor`). If empty, the browser loads them from the public CDN |
| `HRM_CODE_RUNNER` | `local` | Where interview code runs: `local` (sandboxed child process on this server), `service` (the code-runner sidecar at `HRM_CODE_RUNNER_URL`, used on AWS) or `off` (not executed; reviewed by the AI judge and HR) |
| `HRM_CODE_RUNNER_URL` | – | Address of the code-runner service, e.g. `http://127.0.0.1:8090` |
| `HRM_CODE_RUNNER_TOKEN` | – | Shared secret between the portal and the code runner (same value on both). **Secret** |
| `HRM_CODE_RUNNER_PARALLEL` | `4` | Programs the code runner runs at the same time |
| `HRM_NODE_BINARY` | `node` | Node.js used to run JavaScript answers (Node 20+). Without Node, JavaScript answers are reviewed, not run |

## Resume drive (Microsoft SharePoint / OneDrive)

All empty = SharePoint off; HR uploads resumes in the portal instead. Filled = HR can also drop resumes into the opening's SharePoint folder and click **Sync** (screening also syncs first), and resumes uploaded in the portal are copied to SharePoint.

| Variable | Default | Purpose |
|---|---|---|
| `HRM_MS_TENANT_ID` | – | Microsoft Entra ID (Azure AD) tenant ID |
| `HRM_MS_CLIENT_ID` | – | App registration (client) ID. Needs the Graph **application** permission `Files.ReadWrite.All` with admin consent |
| `HRM_MS_CLIENT_SECRET` | – | App client secret (store it in Secrets Manager in production) |
| `HRM_MS_DRIVE_ID` | – | Drive ID of the company document library (`GET /sites/{site-id}/drives`) |
| `HRM_MS_RESUME_FOLDER` | `HR Resumes` | Root folder. Each opening gets `<root>/<Opening title> (<key>)/` |

## People operations

| Variable | Default | Purpose |
|---|---|---|
| `HRM_PROBATION_MONTHS` | `6` | Sets `probation_end` for new employees |
| `HRM_WORK_WEEK_DAYS` | `5` | `5` = Monday to Friday, `6` = Monday to Saturday (leave days, payroll working days, attendance) |
| `HRM_OFFICE_START_TIME` | `09:30` | Late cutoff = this time plus the grace minutes |
| `HRM_LATE_GRACE_MINUTES` | `15` | |
| `HRM_CHECKIN_METHODS` | `face,biometric` | How employees check in; add `button` for the old one-click check-in. See [CHECK_IN.md](CHECK_IN.md) |
| `HRM_CHECKIN_REQUIRE_LOCATION` | `true` | Location at the moment of check-in: GPS, or typed when GPS is not available |
| `HRM_FACE_MATCH_THRESHOLD` | `0.40` | Face match strictness (cosine similarity) |
| `HRM_FACE_LIVENESS` | `true` | Ask for a small head turn so a still photo is refused |
| `HRM_FACE_ENROLL_APPROVAL` | `true` | HR approves new face set-ups |
| `HRM_FACE_MODEL_DIR` | `data/models` | Face model files (Docker: `/opt/hrm/models`) |
| `HRM_FACE_AUTO_DOWNLOAD` | on in development | Download the face models on first use |
| `HRM_WEBAUTHN_RP_ID` | – | Domain for fingerprint check-in; empty = the domain of `HRM_PUBLIC_BASE_URL` |
| `HRM_UNPLANNED_LEAVE_FROM` | – | A missed working day (no check-in, no approved leave) is **Unplanned Leave**: deducted from Casual Leave, then Earned Leave; with no balance left it is **LWP** and cut from salary. Counting starts when the employee's portal account was created, or from this date (`YYYY-MM-DD`) if later |

## Sign-in and sessions

| Variable | Default | Purpose |
|---|---|---|
| `HRM_DEV_RETURN_OTP` | `true` | Shows the candidate's code on screen. Always off in production |
| `HRM_OTP_TTL_MINUTES` | `10` | How long a candidate code is valid |
| `HRM_SESSION_MAX_AGE_SECONDS` | `43200` | Session length (12 hours) |
| `HRM_PASSWORD_MIN_LENGTH` | `10` | Minimum is 8 regardless |
| `HRM_LOGIN_MAX_FAILURES` / `HRM_LOGIN_LOCK_MINUTES` | `5` / `15` | Account lockout |
| `HRM_COOKIE_SECURE` | off in dev, on in production | HTTPS-only cookie |

## Database

| Variable | Purpose |
|---|---|
| `HRM_DATABASE_URL` | Full URL, e.g. `postgresql://user:pass@host:5432/db`. Empty means SQLite at `data/hr_management.db` |
| `HRM_DB_HOST`, `HRM_DB_PORT`, `HRM_DB_NAME`, `HRM_DB_USER`, `HRM_DB_PASSWORD`, `HRM_DB_SSLMODE` | Used when `HRM_DATABASE_URL` is empty and `HRM_DB_HOST` is set. This is how ECS injects the RDS-managed secret |
| `HRM_DATA_DIR` | Local data folder (SQLite, local files, email outbox) |

## Files

| Variable | Default | Purpose |
|---|---|---|
| `HRM_STORAGE_BACKEND` | `local` | `local` (`data/files`) or `s3` |
| `HRM_S3_BUCKET`, `HRM_S3_PREFIX` | — / `hrm` | S3 location. Objects are encrypted with SSE-S3 |
| `HRM_AWS_REGION` | `ap-south-1` | Region for S3 and SES |

## Email

| Variable | Purpose |
|---|---|
| `HRM_EMAIL_BACKEND` | `console` (default), `smtp` or `ses` |
| `HRM_EMAIL_FROM` | Sender, e.g. `Kairoz HR <hr@kairoz.com>`. Must be verified in SES |
| `HRM_SUPPORT_EMAIL` | Shown as "Need help?" on the sign-in pages and as Help & support / Contact HR in the portals. Default `info@kairozcorporation.com` |
| `HRM_PRODUCT_NAME` | Name of the tool shown next to the logo and in browser tab titles (`<company> <name>`). Default `Workspace` → "Kairoz Workspace" |
| `HRM_EMAIL_REPLY_TO` | Optional Reply-To address (e.g. `hr@kairoz.com`) |
| `HRM_SMTP_HOST`, `HRM_SMTP_PORT`, `HRM_SMTP_USERNAME`, `HRM_SMTP_PASSWORD`, `HRM_SMTP_USE_TLS` | SMTP settings |

## Optional LLM layer

| Variable | Purpose |
|---|---|
| `HRM_LLM_API_KEY` | OpenAI Responses-API-compatible key. Enables the **AI interview judge** (the main judge of interview answers), the AI review in resume scoring, generated test questions, and LLM planning in the assistant. **Secret**. Strongly recommended for hiring: without it every interview is scored by key-point rules only and, in production, goes to HR review |
| `HRM_LLM_MODEL`, `HRM_LLM_ENDPOINT` | Model (default `gpt-4o-mini`) and a custom endpoint |
| `HRM_LLM_DAILY_BUDGET_USD`, `HRM_LLM_USER_DAILY_BUDGET_USD` | Spend caps. Above them the app quietly falls back to its rules |
| `HRM_INTERVIEW_LLM_API_KEY`, `HRM_MOCK_TEST_LLM_API_KEY`, `HRM_ASSISTANT_LLM_API_KEY` | Keys for a single feature. Each falls back to the shared key |
| `HRM_MOCK_TEST_LLM` | `off` disables generated questions |

## Rate limits

Set `HRM_RATE_LIMITS=off` to disable them all. Each limit is written `count/window_seconds`:

| Variable | Default |
|---|---|
| `HRM_LIMIT_OTP_REQUEST_EMAIL` | `3/900` |
| `HRM_LIMIT_OTP_REQUEST_IP` | `20/900` |
| `HRM_LIMIT_OTP_VERIFY_IP` | `30/900` |
| `HRM_LIMIT_STAFF_LOGIN_IP` | `30/900` |
| `HRM_LIMIT_PASSWORD_RESET_IP` | `10/900` ("Forgot password?" codes per IP) |
| `HRM_LIMIT_PASSWORD_RESET_USER` | `3/900` (codes per user ID) |
| `HRM_LIMIT_PASSWORD_RESET_VERIFY_IP` | `30/900` (code attempts per IP) |
| `HRM_LIMIT_ASSISTANT` | `120/3600` |
| `HRM_LIMIT_CODE_RUN` | `40/3600` (per application: "Run sample tests") |
| `HRM_LIMIT_PROCTOR_EVENT` | `300/3600` (per application: camera-monitoring events) |


## When emails to company addresses do not arrive

The app sends to every address the same way; it does not treat `@gmail.com` differently from
`@yourcompany.com`. Every email carries `Date` and `Message-ID` headers, and every attempt is on
**Admin → Email log**. If the log says **sent** but the person got nothing, the receiving side
dropped or quarantined it:

* **Amazon SES in sandbox mode** delivers only to verified addresses. The log shows
  "Email address is not verified". Request production access in the SES console.
* **Company mail (Microsoft 365, Google Workspace)** quarantines mail that fails SPF, DKIM or
  DMARC. Send from a domain you control (`HRM_EMAIL_FROM=hr@kairoz.com`), add the SPF and DKIM
  records your mail provider gives you, and ask IT to check the quarantine.
* **Gmail SMTP with a different From address**: Gmail rewrites or flags it. Use an address of
  the Gmail account, or a proper SMTP service for the company domain.

Use **Admin → Email log → Send test email** to check one address and see the exact error.
When an employee's credentials email fails, HR sees the reason straight away and can press
**Resend credentials** on the employee page after fixing it.
