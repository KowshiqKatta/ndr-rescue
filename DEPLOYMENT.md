# Deployment — Railway Free plan

Goal: public HTTPS URL, persistent SQLite, one process, zero paid hosting.
Railway's current Free plan documents a small persistent volume and monthly
resource allowance without a card; verified trial accounts can access outbound
network. Free services may sleep and stop at quota exhaustion. No free
availability guarantee. Review the current dashboard for actual plan limits.
Do not upgrade or enable paid billing without your own explicit choice.

Official reference:
- https://docs.railway.com/pricing/free-plan
- https://docs.railway.com/volumes
- https://docs.railway.com/builds/dockerfiles
- https://docs.railway.com/networking/public-networking
- https://docs.railway.com/deployments/healthchecks

Do not use an unverified trial as proof of real API access. The app needs
outbound HTTPS to both OpenAI and the TMS. Keep the service running through
31 January and monitor the quota during the evaluation period. Free tier
availability is a limitation, not a claim of a guaranteed SLA.

## Before you push

From the activated working venv and project root:
```powershell
python scripts/pin_deploy_dependencies.py
python -m unittest discover -s tests -p "test_*.py" -v
git status --short
git check-ignore .env data/ndr_rescue.db
```

The helper pins only direct runtime packages that are already installed.
Keep your original requirements.txt too. The Docker base matches your local
Python 3.14. The Linux Docker build and deployment were verified on Railway.

Ensure these are excluded in your existing .gitignore; add missing lines:
```
.env
.env.*
!.env.example
.venv/
venv/
__pycache__/
*.pyc
.pytest_cache/
data/
logs/
*.db
*.db-*
*.sqlite
*.sqlite3
*.sqlite3-*
*.jsonl
*.zip
*.pem
*.key
```

Review your source, docs, and staged paths; the final docs deliberately label
not-yet-verified cases. Then stage and scan BEFORE public push:
```powershell
git add .
git diff --cached --name-only
python scripts/check_repo.py
```
If the check flags a file, do not push. Remove the file from staging/history
as appropriate, and rotate any exposed real secret; do not simply hide the
current file. The script is a basic scanner, not a full audit.

```powershell
git commit -m "Add deployment configuration and project documentation"
git branch -M main
```

Make a new public repository on GitHub (do not initialize it with a new
README/license, since you already have a repository). Copy its exact HTTPS URL.
If git remote -v has no origin, set it:
```powershell
git remote add origin https://github.com/YOUR_USERNAME/ndr-rescue.git
git push -u origin main
```
If origin already exists, check its URL before changing it. No fabricated or
backdated commits. Verify the public repo in an incognito tab, and check that
.env, data, .venv, and secrets are absent.

## Railway dashboard

1. Sign up at https://railway.com/ using GitHub. Verify the account if required.
2. New project -> deploy from GitHub repository -> select your ndr-rescue repo.
   The repository Dockerfile installs the pinned packages and starts Uvicorn.
3. Attach a persistent volume to the FastAPI service and set mount path **/data**.
   Do not use the container's ephemeral filesystem for the database.
4. Configure service variables (copy the actual values privately from your local
   .env; DO NOT paste them into GitHub or ChatGPT):

| Variable | Value |
|---|---|
| TMS_BASE_URL | Your working sandbox URL |
| TMS_API_KEY | Your demo sandbox tenant key |
| TMS_CREDENTIAL_SECRET | Stable Fernet key |
| OPENAI_API_KEY | Your OpenAI key |
| OPENAI_MODEL | Exact working model from local .env |
| ENABLE_EVAL | true |
| NDR_DB_PATH | /data/ndr_rescue.db |
| OPS_USERNAME | ops (or your selected demo username) |
| OPS_PASSWORD | Your limited sandbox demo password |
| ENABLE_POLLING | false initially; true after verifying TMS calls |
| POLL_INTERVAL_SECONDS | 60 initially; consider increasing after smoke test if necessary |
| POLL_PAGE_SIZE | 10 |
| REMINDER_AFTER_MINUTES | 20 |
| HANDOFF_AFTER_MINUTES | 20 |

The Docker CMD listens on the injected PORT and binds to 0.0.0.0. Set exactly one
replica, one worker. Do not add a start command override unless needed.
5. Configure /health as the health check path. Generate a public HTTPS domain in
   Settings -> Networking -> Public Networking -> Generate Domain.
6. Wait for successful build/deploy. Read the service logs. Verify /health.
   The host starts with a new empty DB; this is intentional. Use the existing
   demo sandbox key and click Sync next TMS page (or create a fresh test NDR on
   your local system with that key, then start the AWB on the deployed console).
7. Check real TMS API access and OpenAI output from the live URL. When both
   work, enable ENABLE_POLLING=true, restart, and check usage and logs.
8. Test persistence: start a demo conversation, record its ID/AWB, redeploy
   or restart once, then verify the same case, prior messages and actions
   still exist. Keep TMS_CREDENTIAL_SECRET unchanged.
9. Test an incognito window on a different network: public /health, /docs,
   /ops with sandbox demo login, customer link, both evaluator routes using
   a fresh shipment. Record which actions worked and fix any outstanding cases.
10. Save the HTTPS URL in README only once verified. Keep real API keys private.
    Share sandbox-only test login with the evaluators via their submission notes,
    not a real API credential. Avoid real user information in demo.

## Zero-cost evaluation precautions

- Select the free tier, not an automatic paid upgrade. Monitor resource
  consumption and confirm the monthly quota, renewal date, and stateful volume
  retention in the account. Outbound polling can keep the service awake, so
  usage matters even with no UI activity.
- If quota is tight, increase interval or pause ingestion outside testing windows
  (the app's automated polling capability remains implemented); document the
  runtime choice honestly. With polling off, evaluators still have exact API
  hooks and the authenticated manual sync. Verify acceptable behavior under
  actual plan restrictions. Do not use tricks to circumvent provider limits.
- Free hosting is not an always-on guarantee; a quota-exhausted or expired
  trial can break the link. If free networking/volume is unavailable, solve
  this BEFORE submission rather than locking a nonworking URL.
- OpenAI usage is separate from hosting. Use your existing API account and
  monitor its actual usage; the public evaluation hooks can consume credits.
  Keep credentials appropriately scoped.

## Verified deployment ? 25 December 2026

- URL: https://ndr-rescue-production-aa087eb4.up.railway.app
- Health endpoint: /health
- Operations dashboard: /ops
- Persistent volume mount: /data
- Database path: /data/ndr_rescue.db
- One service replica and one application worker.
- Live conversations and conversation history survived redeployment.
- The workspace currently uses Railway's 30-day trial. Transition to the permanent Free plan and continued availability through 31 January 2027 remain operational risks.
