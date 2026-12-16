
param(
    [Parameter(Mandatory = $true)]
    [string]$PreviousTag
)

$ErrorActionPreference = "Stop"

$image = "paylink-app:$PreviousTag"

Write-Host "Checking whether image exists: $image"

docker image inspect $image | Out-Null

if ($LASTEXITCODE -ne 0) {
    throw "Image not found: $image"
}

Write-Host "Switching PayLink application to $image"

$env:PAYLINK_IMAGE = $image

docker compose up -d --no-build --no-deps app

if ($LASTEXITCODE -ne 0) {
    throw "Rollback failed while restarting the app."
}

Write-Host "Waiting for application health..."

$healthy = $false

for ($i = 0; $i -lt 30; $i++) {
    $status = docker inspect --format='{{.State.Health.Status}}' paylink-app 2>$null

    if ($status -eq "healthy") {
        $healthy = $true
        break
    }

    if ($status -eq "unhealthy") {
        break
    }

    Start-Sleep -Seconds 5
}

if (-not $healthy) {
    throw "The selected image did not become healthy. Check: docker compose logs app"
}

Write-Host "Rollback completed successfully."
