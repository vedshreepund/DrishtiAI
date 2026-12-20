# Windows PowerShell equivalent of publish-images.sh.
# Usage: $env:AWS_PROFILE="drishtiai"; $env:AWS_REGION="ap-south-1"; .\scripts\aws\publish-images.ps1 [-Tag <tag>]
param([string]$Tag)
$ErrorActionPreference = "Stop"
$Region = if ($env:AWS_REGION) { $env:AWS_REGION } else { "ap-south-1" }
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
if (-not $Tag) { $Tag = "$(git -C $Root rev-parse --short HEAD)-$(Get-Date -Format yyyyMMddHHmm)" }
if ($Tag -notmatch '^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$') { throw "Invalid image tag" }
$Account = aws sts get-caller-identity --query Account --output text
if ($LASTEXITCODE -ne 0 -or $Account -notmatch '^\d{12}$') { throw "AWS identity lookup failed" }
$Registry = "$Account.dkr.ecr.$Region.amazonaws.com"
aws ecr get-login-password --region $Region | docker login --username AWS --password-stdin $Registry
if ($LASTEXITCODE -ne 0) { throw "ECR login failed" }

function Publish($Repo, $Context, [string[]]$BuildArgs = @()) {
  $found = aws ecr describe-repositories --region $Region --query "repositories[?repositoryName=='$Repo'].repositoryName" --output text
  if ($LASTEXITCODE -ne 0) { throw "ECR lookup failed" }
  if (-not $found) {
    aws ecr create-repository --repository-name $Repo --region $Region `
      --image-scanning-configuration scanOnPush=true --image-tag-mutability IMMUTABLE | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Cannot create $Repo" }
  }
  docker build --platform linux/amd64 @BuildArgs -t "$Registry/${Repo}:$Tag" $Context
  if ($LASTEXITCODE -ne 0) { throw "docker build failed for $Repo" }
  docker push "$Registry/${Repo}:$Tag"
  if ($LASTEXITCODE -ne 0) { throw "docker push failed for $Repo" }
}
Publish "drishtiai/backend" (Join-Path $Root "backend")
Publish "drishtiai/ai" (Join-Path $Root "ai")
Publish "drishtiai/video-worker" (Join-Path $Root "workers\video-worker")
# Same-origin build for the Profile A host (browser calls /api and /lessons on the CloudFront domain)
Publish "drishtiai/frontend" (Join-Path $Root "frontend") @("--build-arg", "NEXT_PUBLIC_API_URL=/api", "--build-arg", "NEXT_PUBLIC_LESSON_API=")
Write-Host "`nPushed tag: $Tag"
Write-Host "Next: .\scripts\aws\deploy.ps1 -Tag $Tag"
