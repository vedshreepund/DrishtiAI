# Windows PowerShell equivalent of deploy.sh (Profile A). Asks before creating billable resources.
# Usage: .\scripts\aws\deploy.ps1 -Tag <tag> [-Environment development]
param(
  [Parameter(Mandatory)][string]$Tag,
  [ValidatePattern('^[a-zA-Z0-9-]+$')][string]$Environment = "development",
  [switch]$BackupVerified
)
$ErrorActionPreference = "Stop"
$Region = if ($env:AWS_REGION) { $env:AWS_REGION } else { "ap-south-1" }
$env:AWS_REGION = $Region; $env:AWS_DEFAULT_REGION = $Region
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$Cdk = Join-Path $Root "infrastructure\cdk"
if ($Tag -notmatch '^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$') { throw "Invalid image tag" }
$Account = aws sts get-caller-identity --query Account --output text
if ($LASTEXITCODE -ne 0 -or $Account -notmatch '^\d{12}$') { throw "AWS identity lookup failed" }
$env:CDK_DEFAULT_ACCOUNT = $Account; $env:CDK_DEFAULT_REGION = $Region
$Stack = "DrishtiAI-$Environment-AppHost"

$existing = aws cloudformation list-stacks --query "StackSummaries[?StackName=='$Stack' && StackStatus!='DELETE_COMPLETE'].StackId" --output text
if ($LASTEXITCODE -ne 0) { throw "Cannot determine host stack status" }
if ($existing -and !$BackupVerified) {
  throw "Host replacement can erase /opt/drishtiai/data. Back up and verify it before passing -BackupVerified."
}
$SecretFile = Join-Path $Cdk ".origin-verify-$Environment"
if (-not (Test-Path $SecretFile)) {
  if ($existing) { throw "Restore the original origin verification file before updating." }
  $bytes = New-Object byte[] 32
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  ($bytes | ForEach-Object { $_.ToString("x2") }) -join "" | Set-Content -NoNewline $SecretFile
}
$OriginVerify = (Get-Content $SecretFile -Raw).Trim()
if ($OriginVerify -notmatch '^[0-9a-f]{64}$') { throw "Invalid origin token file" }
$PrefixList = aws ec2 describe-managed-prefix-lists `
  --filters "Name=prefix-list-name,Values=com.amazonaws.global.cloudfront.origin-facing" `
  --query "PrefixLists[0].PrefixListId" --output text

if ($LASTEXITCODE -ne 0 -or $PrefixList -notmatch '^pl-[0-9a-f]+$') { throw "CloudFront origin prefix list unavailable" }
foreach ($repo in 'backend','ai','frontend','video-worker') {
  aws ecr describe-images --repository-name "drishtiai/$repo" --image-ids "imageTag=$Tag" --query 'imageDetails[0].imageDigest' --output text | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "Missing $repo image for $Tag" }
}

function Get-AppUrl {
  $url = aws cloudformation describe-stacks --stack-name $Stack `
    --query "Stacks[0].Outputs[?OutputKey=='AppUrl'].OutputValue" --output text
  if ($LASTEXITCODE -ne 0 -or -not $url -or $url -eq "None") { return $null }
  return $url
}
$Origin = if ($existing) { Get-AppUrl }
if ($existing -and !$Origin) { throw "Existing stack URL unavailable" }
if (-not $Origin) { $Origin = "https://pending-first-deploy.invalid" }

Write-Host "Account $Account, region $Region, environment $Environment, images $Tag, origin $Origin"
$ok = Read-Host "This creates or updates billable AWS resources. Continue? [y/N]"
if ($ok -notmatch "^[Yy]$") { exit 1 }

function Invoke-Deploy([string]$FrontendOrigin) {
  npx.cmd cdk deploy --all --require-approval broadening `
    --context env=$Environment --context frontendOrigin=$FrontendOrigin `
    --context workerImageTag=$Tag --context backendImageTag=$Tag `
    --context aiImageTag=$Tag --context frontendImageTag=$Tag `
    --context originVerify=$OriginVerify --context cloudFrontPrefixListId=$PrefixList `
    --outputs-file "outputs-$Environment.json"
  if ($LASTEXITCODE -ne 0) { throw "cdk deploy failed" }
}
Push-Location $Cdk
try {
  npm.cmd ci
  if ($LASTEXITCODE) { throw "npm ci failed" }
  npx.cmd cdk bootstrap "aws://$Account/$Region"
  if ($LASTEXITCODE) { throw "CDK bootstrap failed" }
  Invoke-Deploy $Origin
  $Real = Get-AppUrl
  if (!$Real) { throw "Missing deployed URL" }
  if ($Real -and $Real -ne $Origin) {
    Write-Host "Second pass with the real origin $Real"
    $Origin = $Real
    Invoke-Deploy $Origin
  }
  if (!$existing) {
    Write-Host "Set GEMINI_API_KEY and DRISHTIAI_INTENT_MODEL in Secrets Manager drishtiai/$Environment/gemini now."
    Write-Host "YOUTUBE_API_KEY is optional for PDF and uploaded video use."
    [void](Read-Host "Press Enter after saving the secret to restart and verify the host")
  }
  $Instance = aws cloudformation describe-stacks --stack-name $Stack `
    --query "Stacks[0].Outputs[?OutputKey=='InstanceId'].OutputValue" --output text
  if ($LASTEXITCODE -or $Instance -notmatch '^i-[a-f0-9]+$') { throw "Missing host ID" }
  $until = (Get-Date).AddMinutes(10)
  do {
    $ping = aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$Instance" --query "InstanceInformationList[0].PingStatus" --output text
    if ($LASTEXITCODE) { throw "SSM lookup failed" }
    if ($ping -eq "Online") { break }
    if ((Get-Date) -gt $until) { throw "SSM host offline" }
    Start-Sleep 10
  } while ($true)
  $params = Join-Path $Cdk "cdk.out\restart.json"
  @{commands=@("set -e","cloud-init status --wait","systemctl restart drishtiai","curl -fsS http://127.0.0.1:8000/ready")} |
    ConvertTo-Json -Compress | Set-Content -Encoding ascii $params
  $id = aws ssm send-command --instance-ids $Instance --document-name AWS-RunShellScript --parameters "file://$params" --query Command.CommandId --output text
  if ($LASTEXITCODE -or !$id) { throw "SSM restart request failed" }
  $until = (Get-Date).AddMinutes(20)
  do {
    Start-Sleep 5
    $status = aws ssm list-command-invocations --command-id $id --query "CommandInvocations[0].Status" --output text
    if ($LASTEXITCODE -or (Get-Date) -gt $until) { throw "Check SSM command $id" }
  } while ($status -in "Pending","InProgress","Delayed","None")
  if ($status -ne "Success") {
    throw "Host not ready. Inspect SSM command $id. On first deployment set the Gemini secret, restart drishtiai and verify /ready."
  }
} finally { Pop-Location }
Write-Host "App: $Origin   Outputs: infrastructure\cdk\outputs-$Environment.json"
