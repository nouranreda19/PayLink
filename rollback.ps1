
param(
    [Parameter(Mandatory = $true)]
    [string]$PreviousTag
)

$ErrorActionPreference = "Stop"

$Image = "paylink-app:$PreviousTag"

$Services = @(
    "app",
    "notifications-worker",
    "reconciliation-consumer",
    "reconciliation-scheduler"
)

$Containers = @(
    "paylink-app",
    "paylink-notifications-worker",
    "paylink-reconciliation-consumer",
    "paylink-reconciliation-scheduler"
)

$PreviousEnv = $env:PAYLINK_IMAGE

try {
    Write-Host "Checking rollback image: $Image"

    docker image inspect $Image | Out-Null

    if ($LASTEXITCODE -ne 0) {
        throw "Rollback image not found: $Image"
    }

    $env:PAYLINK_IMAGE = $Image

    Write-Host "Restoring all four PayLink services..."

    docker compose up -d --no-build --no-deps $Services

    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose rollback command failed."
    }

    Write-Host "Waiting for application health..."

    $Healthy = $false

    for ($i = 0; $i -lt 30; $i++) {
        $Status = docker inspect --format='{{.State.Health.Status}}' paylink-app 2>$null

        if ($Status -eq "healthy") {
            $Healthy = $true
            break
        }

        if ($Status -eq "unhealthy") {
            break
        }

        Start-Sleep -Seconds 5
    }

    if (-not $Healthy) {
        throw "Application did not become healthy."
    }

    $Health = Invoke-RestMethod -Uri "http://localhost:8000/health" -TimeoutSec 10

    if ($Health.status -ne "ok" -or $Health.database -ne "connected") {
        throw "Application or database health verification failed."
    }

    foreach ($Container in $Containers) {
        $State = docker inspect --format='{{.State.Status}}' $Container

        if ($LASTEXITCODE -ne 0 -or $State -ne "running") {
            throw "$Container is not running."
        }
    }

    Write-Host ""
    Write-Host "======================================"
    Write-Host "PAYLINK ROLLBACK SUCCESSFUL"
    Write-Host "Restored image: $Image"
    Write-Host "All four services are running."
    Write-Host "======================================"
}
finally {
    $env:PAYLINK_IMAGE = $PreviousEnv
}
