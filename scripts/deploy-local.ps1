# GetAJob — Windows Deployment Script
# Builds Docker images and deploys to Kubernetes (local or AKS)
#
# Usage:
#   .\scripts\deploy-local.ps1              # Docker Compose (local dev)
#   .\scripts\deploy-local.ps1 -Target aks  # Deploy to AKS cluster
#
# Prerequisites:
#   - Docker Desktop running
#   - kubectl configured (for k8s deployment)
#   - az CLI logged in (for AKS deployment)

param(
    [ValidateSet("compose", "aks")]
    [string]$Target = "compose",
    [switch]$SkipBuild,
    [switch]$SkipFrontend
)

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path "$ProjectDir\docker-compose.yml")) {
    $ProjectDir = Split-Path -Parent $PSScriptRoot
}

Write-Host "=== GetAJob Deployment ===" -ForegroundColor Cyan
Write-Host "Target: $Target"
Write-Host "Project: $ProjectDir"
Write-Host ""

# Check Docker is running
try {
    docker info | Out-Null
} catch {
    Write-Host "ERROR: Docker is not running. Start Docker Desktop first." -ForegroundColor Red
    exit 1
}

if ($Target -eq "compose") {
    # ── Docker Compose (local development) ──────────────────────
    Write-Host "--- Docker Compose Build & Deploy ---" -ForegroundColor Yellow
    Push-Location $ProjectDir

    if (-not $SkipBuild) {
        docker compose build
        if ($LASTEXITCODE -ne 0) {
            Write-Host "ERROR: Docker Compose build failed" -ForegroundColor Red
            Pop-Location
            exit 1
        }
    }

    docker compose up -d
    if ($LASTEXITCODE -ne 0) {
        Write-Host "ERROR: Docker Compose up failed" -ForegroundColor Red
        Pop-Location
        exit 1
    }

    Pop-Location

    Write-Host ""
    Write-Host "=== Deployment Complete ===" -ForegroundColor Green
    Write-Host "  Frontend: http://localhost:3000"
    Write-Host "  API:      http://localhost:8000"
    Write-Host "  API Docs: http://localhost:8000/docs"
    Write-Host ""
    Write-Host "  Logs:     docker compose logs -f"
    Write-Host "  Stop:     docker compose down"

} elseif ($Target -eq "aks") {
    # ── AKS Deployment ──────────────────────────────────────────
    Write-Host "--- AKS Deployment ---" -ForegroundColor Yellow

    # Check az CLI
    try {
        az account show | Out-Null
    } catch {
        Write-Host "ERROR: az CLI not logged in. Run: az login" -ForegroundColor Red
        exit 1
    }

    # Check/create ACR
    $ResourceGroup = "getajob-rg"
    $AcrName = "getajobacr"
    $AksName = "ensemble-lab-aks"

    Write-Host "Checking Azure Container Registry..."
    $acrExists = az acr show --name $AcrName --resource-group $ResourceGroup 2>$null
    if (-not $acrExists) {
        Write-Host "Creating resource group: $ResourceGroup"
        az group create --name $ResourceGroup --location eastus2 | Out-Null

        Write-Host "Creating ACR: $AcrName"
        az acr create --resource-group $ResourceGroup --name $AcrName --sku Basic | Out-Null
    }
    Write-Host "  ACR: $AcrName.azurecr.io"

    # Attach ACR to AKS
    $AksRg = (az aks show --name $AksName --query "resourceGroup" -o tsv 2>$null)
    if ($AksRg) {
        Write-Host "Attaching ACR to AKS cluster..."
        az aks update --name $AksName --resource-group $AksRg --attach-acr $AcrName 2>$null
    }

    if (-not $SkipBuild) {
        # Build and push images
        Write-Host ""
        Write-Host "--- Building and pushing images ---"
        Push-Location $ProjectDir

        az acr login --name $AcrName

        $images = @("api", "worker")
        if (-not $SkipFrontend -and (Test-Path "frontend")) {
            $images += "frontend"
        }

        foreach ($img in $images) {
            $tag = "$AcrName.azurecr.io/getajob-${img}:latest"
            Write-Host "Building $tag ..."
            docker build -f "docker/$img.Dockerfile" -t $tag .
            if ($LASTEXITCODE -ne 0) {
                Write-Host "ERROR: Build failed for $img" -ForegroundColor Red
                Pop-Location
                exit 1
            }
            Write-Host "Pushing $tag ..."
            docker push $tag
        }

        Pop-Location
    }

    # Apply k8s manifests
    Write-Host ""
    Write-Host "--- Applying Kubernetes manifests ---"
    Push-Location $ProjectDir

    # Update image references for ACR
    kubectl apply -k k8s/

    # Patch deployments with ACR image paths
    kubectl set image deployment/getajob-api api="$AcrName.azurecr.io/getajob-api:latest" -n getajob
    kubectl set image deployment/getajob-worker worker="$AcrName.azurecr.io/getajob-worker:latest" -n getajob
    if (-not $SkipFrontend -and (Test-Path "frontend")) {
        kubectl set image deployment/getajob-frontend frontend="$AcrName.azurecr.io/getajob-frontend:latest" -n getajob
    }

    Pop-Location

    # Wait for rollout
    Write-Host ""
    Write-Host "--- Waiting for rollout ---"
    kubectl rollout status deployment/getajob-api -n getajob --timeout=120s
    kubectl rollout status deployment/getajob-worker -n getajob --timeout=120s

    Write-Host ""
    Write-Host "--- Status ---"
    kubectl get pods -n getajob
    Write-Host ""
    kubectl get svc -n getajob
    Write-Host ""
    kubectl get ingress -n getajob 2>$null

    Write-Host ""
    Write-Host "=== AKS Deployment Complete ===" -ForegroundColor Green
    Write-Host ""
    Write-Host "  Port forward for local access:"
    Write-Host "    kubectl port-forward svc/getajob-api 8000:8000 -n getajob"
    Write-Host "    kubectl port-forward svc/getajob-frontend 3000:3000 -n getajob"
}
