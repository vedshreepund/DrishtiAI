# DrishtiAI redeployment checks

## Local Windows PowerShell

Use the repository root, Node 22.18+ with npm, Python 3.12, Docker Desktop in Linux mode, Chrome, FFmpeg and FFprobe on PATH. Close any dev servers on ports 3000, 4000 and 8000. Use a fresh PowerShell session with no production credentials or API URL overrides. The browser test expects localhost. Run each block only if the previous checks passed.

```powershell
Set-Location C:\Users\pundv\DrishtiAI
foreach ($dir in 'backend','frontend','workers/video-worker','infrastructure/cdk') {
  Push-Location $dir
  try {
    npm.cmd ci
    if ($LASTEXITCODE) { throw "Install failed in $dir" }
  } finally { Pop-Location }
}
if (!(Test-Path ai\.venv\Scripts\python.exe)) { py -3.12 -m venv ai\.venv }
ai\.venv\Scripts\python.exe -m pip install -r ai\requirements-service.txt
Get-Command ffmpeg,ffprobe
Set-Location ai
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
Set-Location ..\backend
.\node_modules\.bin\tsx.cmd --test tests/api.integration.test.ts tests/services.test.ts
Set-Location ..\workers\video-worker
npm.cmd test
Set-Location ..\..\frontend
npm.cmd run test:unit
npm.cmd run build
Set-Location ..
$env:PLAYWRIGHT_CHANNEL = 'chrome'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/e2e/check.ps1
```

The Windows launcher creates a temporary 24-second test pattern with a tone. It sets AUTH_MODE=mock, USE_MOCK_AWS=true, USE_MOCK_AI=false, STORAGE_MODE=backend-mock, AI_SERVICE_URL, BACKEND_INTERNAL_URL, internal test keys, temporary analysis and lesson paths, DRISHTIAI_MODE=prepared, E2E_FULL_STACK and E2E_VIDEO. The uploaded-video Gemini client returns scripted observations. Mock Polly produces no real speech. Logs and the test clip stay under the temporary drishti-* directory.

```powershell
docker compose config --quiet
docker build --platform linux/amd64 -t drishti-backend:check backend
docker build --platform linux/amd64 -t drishti-ai:check ai
docker build --platform linux/amd64 -t drishti-video-worker:check workers/video-worker
docker build --platform linux/amd64 --build-arg NEXT_PUBLIC_API_URL=/api --build-arg NEXT_PUBLIC_LESSON_API= -t drishti-frontend:check frontend
Push-Location infrastructure/cdk
try {
  npm.cmd run typecheck
  $env:CDK_OUTDIR = Join-Path $env:TEMP 'drishti-synth-local'
  .\node_modules\.bin\tsx.cmd bin/drishti-ai.ts
} finally {
  Remove-Item Env:CDK_OUTDIR -ErrorAction SilentlyContinue
  Pop-Location
}
```

For a separate opt-in local Compose run using the ignored root .env, set $env:USE_MOCK_AI = 'false' before docker compose up --build. Keep USE_MOCK_AWS=true and AUTH_MODE=mock. This can incur provider charges when processing requests. Avoid printing resolved Compose configuration. Native Python reads .env then env without overriding process values. PDF and video models default to DRISHTIAI_INTENT_MODEL. AWS reads Secrets Manager independently.

Offline synthesis omits port 80 ingress unless supplied with a managed prefix list and random origin token. Never deploy the offline assembly.

## Deployment for an authorized operator only

Use a fresh shell. AWS CLI v2, a signed-in profile, CDK permissions, Docker and the SSM Session Manager plugin are required. These commands publish images and modify billable resources. Use one immutable tag across all four repositories. Keep the original ignored infrastructure/cdk/.origin-verify-development file private and backed up. Keep the previous tag and infrastructure revision for rollback.

```powershell
Set-Location C:\Users\pundv\DrishtiAI
$env:AWS_PROFILE = 'drishtiai'
$env:AWS_REGION = 'ap-south-1'
$env:AWS_DEFAULT_REGION = $env:AWS_REGION
$env:AWS_PAGER = ''
$stage = 'development'
$stack = "DrishtiAI-$stage-AppHost"
$tag = "$(git rev-parse --short HEAD)-$(Get-Date -Format yyyyMMddHHmmss)"
aws sts get-caller-identity
.\scripts\aws\publish-images.ps1 -Tag $tag
```

For an existing stack first record its instance ID and the current image tags. Drain jobs and block writes during the maintenance window. In Session Manager, stop the stack containers using the exact compose project and preserve the entire /opt/drishtiai/data directory including SQLite sidecars, graph databases, originals, caches and reviews. For an older host without an image .env file use Docker container IDs from the compose project labels to stop its containers. Copy the archive off the host to approved encrypted storage, verify the checksum and test extraction. Preserve UID 10001. Never rely on a backup kept on the same root disk. User data edits in this patch can replace EC2. A new AMI or origin token can also change the host. No independent persistent volume was added.

```powershell
# First deployment only
.\scripts\aws\deploy.ps1 -Tag $tag -Environment $stage
# For an existing stack instead, only after verifying a backup
# .\scripts\aws\deploy.ps1 -Tag $tag -Environment $stage -BackupVerified
```

At the first-deploy prompt edit the JSON secret drishtiai/development/gemini in Secrets Manager. Set GEMINI_API_KEY to the Gemini key and DRISHTIAI_INTENT_MODEL to the enabled multimodal model ID. Set YOUTUBE_API_KEY only for YouTube Data API access. Do not use set-me. Keep keys out of the shell, build args and Git. CDK supplies the generated INTERNAL_API_KEY and AI_SERVICE_API_KEY, bucket, table, Cognito IDs, state machine ARN, AWS region, production service URLs, WEB_ORIGIN and FRONTEND_URL. The host uses live AI and S3. The first pass establishes the CloudFront URL and the second applies it to the configured origins.

## Verify and recover

```powershell
$outputs = aws cloudformation describe-stacks --stack-name $stack --query 'Stacks[0].Outputs' --output json | ConvertFrom-Json
$url = ($outputs | Where-Object OutputKey -eq AppUrl).OutputValue
$instance = ($outputs | Where-Object OutputKey -eq InstanceId).OutputValue
Invoke-RestMethod "$url/api/health"
curl.exe -sS -o NUL -w "%{http_code}" "$url/api/internal/pipeline/progress"
aws ssm get-parameter --name "/drishtiai/$stage/backend-internal-url" --query Parameter.Value --output text
aws ec2 describe-instances --instance-ids $instance --query 'Reservations[0].Instances[0].[PrivateIpAddress,MetadataOptions.HttpTokens]' --output text
aws ssm start-session --target $instance
```

Expect health success, public internal route 404, callback http://PRIVATE_IP:4000/api/internal and required IMDS tokens. From the host session run the following.

```bash
sudo systemctl is-active drishtiai
sudo docker compose --project-directory /opt/drishtiai ps
curl -fsS http://127.0.0.1:8000/ready
curl -sS -o /dev/null -w '%{http_code}' http://127.0.0.1/
```

Expect active containers, all readiness flags true and 403 without the origin header. Readiness checks configuration, not provider authorization. After secret rotation run sudo systemctl restart drishtiai. If the host changed, keep traffic paused, stop the new service, preserve its data separately, restore the verified archive to /opt/drishtiai/data with its original permissions, and start the service. Confirm an existing lesson, graph and source survived. Verify login, PDF submission and automatic availability, tutor and practice, an allowed YouTube lesson, a long lesson exceeding 60 seconds and a small video upload through S3, transcription, descriptions and Polly playback. Inspect Step Functions and worker logs for failed callbacks. Confirm a second learner cannot access private lessons. Avoid sharing logs with signed URLs or credentials.

For image rollback redeploy the known-good tag for all services after a fresh verified backup. For infrastructure rollback compare the prior CDK revision and replacement impact first. Do not destroy stacks. Restoring image tags cannot recover a replaced disk or reverse a schema change.

```powershell
$prior = Read-Host 'Previously verified immutable tag'
.\scripts\aws\deploy.ps1 -Tag $prior -Environment $stage -BackupVerified
```

Repeat health, readiness, lesson and worker checks before reopening traffic.

