
param(
    [Parameter(Mandatory = $true)]
    [string]$ImageTag
)

$ErrorActionPreference = "Stop"

$Image = "ghcr.io/nouranreda19/paylink:$ImageTag"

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
$Timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$RollbackTag = "rollback-$Timestamp"
$RollbackImage = "paylink-app:$RollbackTag"

function Test-PayLinkDeployment {
    for ($i = 0; $i -lt 30; $i++) {
        $Status = docker inspect --format='{{.State.Health.Status}}' paylink-app 2>$null

        if ($Status -eq "healthy") {
            break
        }

        if ($Status -eq "unhealthy") {
            return $false
        }

        Start-Sleep -Seconds 5
    }

    if ($Status -ne "healthy") {
        return $false
    }

    try {
        $Health = Invoke-RestMethod -Uri "http://localhost:8000/health" -TimeoutSec 10

        if ($Health.status -ne "ok" -or $Health.database -ne "connected") {
            return $false
        }
    }
    catch {
        return $false
    }

    foreach ($Container in $Containers) {
        $State = docker inspect --format='{{.State.Status}}' $Container 2>$null

        if ($LASTEXITCODE -ne 0 -or $State -ne "running") {
            return $false
        }
    }

    return $true
}

try {
    Write-Host "Checking current deployment..."

    $ImageIds = @()

    foreach ($Container in $Containers) {
        $Id = docker inspect --format='{{.Image}}' $Container 2>$null

        if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($Id)) {
            throw "Missing container: $Container"
        }

        $ImageIds += $Id
    }

    $UniqueIds = @($ImageIds | Select-Object -Unique)

    if ($UniqueIds.Count -ne 1) {
        throw "The four services do not share one image. Align them before deployment."
    }

    $CurrentImageId = $UniqueIds[0]

    Write-Host "Saving rollback image: $RollbackImage"

    docker tag $CurrentImageId $RollbackImage

    if ($LASTEXITCODE -ne 0) {
        throw "Could not save the previous image."
    }

    Write-Host "Pulling $Image"

    docker pull $Image

    if ($LASTEXITCODE -ne 0) {
        throw "Image pull failed. Existing deployment remains unchanged."
    }

    $env:PAYLINK_IMAGE = $Image

    Write-Host "Deploying all four services..."

    docker compose up -d --no-build --no-deps $Services

    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose deployment failed."
    }

    Write-Host "Checking application, database, and worker services..."

    if (-not (Test-PayLinkDeployment)) {
        throw "Deployment health verification failed."
    }

    Write-Host ""
    Write-Host "======================================"
    Write-Host "PAYLINK DEPLOYMENT SUCCESSFUL"
    Write-Host "Image: $Image"
    Write-Host "Rollback image: $RollbackImage"
    Write-Host "======================================"
    Write-Host "To roll back, run:"
    Write-Host ".\rollback.ps1 -PreviousTag $RollbackTag"
}
catch {
    Write-Host ""
    Write-Host "Deployment failed: $($_.Exception.Message)"
    Write-Host "Attempting automatic rollback..."

    if (docker image inspect $RollbackImage 2>$null) {
        $env:PAYLINK_IMAGE = $RollbackImage

        docker compose up -d --no-build --no-deps $Services

        if ($LASTEXITCODE -eq 0 -and (Test-PayLinkDeployment)) {
            Write-Host "Previous deployment successfully restored."
        }
        else {
            Write-Host "WARNING: Automatic rollback could not be verified."
            Write-Host "Inspect containers and logs before further deployment."
        }
    }
    else {
        Write-Host "No saved rollback image was found."
    }

    throw
}
finally {
    $env:PAYLINK_IMAGE = $PreviousEnv
}
