$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$work = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ("drishti-" + [guid]::NewGuid()))
$env:E2E_VIDEO = Join-Path $work.FullName "lesson.mp4"
$env:E2E_FULL_STACK = "1"
$env:PLAYWRIGHT_START = "npm run start"
$env:NODE_ENV = "development"
$env:LOG_LEVEL = "warn"
$env:AUTH_MODE = "mock"
$env:USE_MOCK_AWS = "true"
$env:USE_MOCK_AI = "false"
$env:AI_SERVICE_URL = "http://127.0.0.1:8000"
$env:AI_SERVICE_API_KEY = [guid]::NewGuid().ToString("N")
$env:INTERNAL_API_KEY = "local-dev-internal-key"
$env:STORAGE_MODE = "backend-mock"
$env:BACKEND_INTERNAL_URL = "http://127.0.0.1:4000"
$env:ANALYSIS_ROOT = Join-Path $work.FullName "analysis"
$env:LESSON_DB = Join-Path $work.FullName "lessons.sqlite"
$env:YOUTUBE_API_KEY = " "
$env:GEMINI_API_KEY = " "
$env:DRISHTIAI_MODE = "prepared"
Push-Location $root
$servers = @()
try {
  foreach ($port in 4000,8000,3000) {
    if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains $port) {
      throw "Port $port is in use. Stop the existing service before running isolated tests."
    }
  }
  ffmpeg -v error -f lavfi -i "testsrc=size=640x360:rate=15:duration=24" -f lavfi -i "sine=frequency=330:duration=24" -c:v libx264 -pix_fmt yuv420p -c:a aac -shortest $env:E2E_VIDEO
  if ($LASTEXITCODE) { throw "Video generation failed" }
  $servers += Start-Process node -ArgumentList "--import","tsx","src/server.ts" -WorkingDirectory "$root\backend" -PassThru -WindowStyle Hidden -RedirectStandardError "$work\backend.err"
  $servers += Start-Process "$root\ai\.venv\Scripts\python.exe" -ArgumentList "scripts/e2e/ai_with_test_double.py" -WorkingDirectory $root -PassThru -WindowStyle Hidden -RedirectStandardError "$work\ai.err"
  foreach ($url in "http://127.0.0.1:4000/api/health","http://127.0.0.1:8000/health") {
    $until = (Get-Date).AddMinutes(2)
    do {
      try { $null = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 3; break }
      catch { Start-Sleep 1 }
      if ((Get-Date) -gt $until) { throw "Startup failed for $url. Inspect $work" }
    } while ($true)
  }
  node tests/integration/upload-to-descriptions.e2e.mjs $env:E2E_VIDEO
  $failed = $LASTEXITCODE
  node tests/integration/failure-scenarios.e2e.mjs
  $failed += $LASTEXITCODE
  Set-Location frontend
  $env:NODE_ENV = "production"
  npm.cmd run test:e2e -- --workers=1
  if ($failed -or $LASTEXITCODE) { throw "Integration checks failed. Logs in $work" }
} finally {
  foreach ($server in $servers) {
    if (!$server.HasExited) { taskkill.exe /PID $server.Id /T /F | Out-Null }
  }
  Pop-Location
}
