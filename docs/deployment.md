# GetAJob Deployment Guide

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│  Kubernetes Cluster                                      │
│                                                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  │
│  │ frontend     │  │ api-server   │  │ worker        │  │
│  │ React/shadcn │  │ FastAPI      │  │ Playwright +  │  │
│  │ nginx:3000   │  │ uvicorn:8000 │  │ workflows     │  │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  │
│         │                  │                  │          │
│         └──────────────────┼──────────────────┘          │
│                            │                             │
│  ┌─────────────────────────▼─────────────────────────┐  │
│  │ SQLite (PVC)                                       │  │
│  └───────────────────────────────────────────────────┘  │
│                                                          │
│  ┌──────────────┐                                       │
│  │ cloudflared  │  ← Outbound tunnel for remote access  │
│  └──────────────┘                                       │
└─────────────────────────────────────────────────────────┘
```

## Quick Start — Docker Compose (Development)

```bash
cd getajob
docker compose up --build
```

Services:
- Frontend: http://localhost:3000
- API: http://localhost:8000
- API docs: http://localhost:8000/docs

## Local Kubernetes Deployment

### Prerequisites

- Docker Desktop or equivalent
- One of: minikube, k3s, or kind
- kubectl configured

### Option A: Automated Script

```bash
bash scripts/deploy-local.sh
```

### Option B: Manual Steps

```bash
# Build images
docker build -f docker/api.Dockerfile -t getajob-api:latest .
docker build -f docker/worker.Dockerfile -t getajob-worker:latest .
docker build -f docker/frontend.Dockerfile -t getajob-frontend:latest .

# Deploy
kubectl apply -k k8s/

# Check status
kubectl get pods -n getajob

# Port forward for access
kubectl port-forward svc/getajob-frontend 3000:3000 -n getajob
kubectl port-forward svc/getajob-api 8000:8000 -n getajob
```

### With minikube

```bash
# Start minikube
minikube start --cpus=4 --memory=4096

# Enable ingress
minikube addons enable ingress

# Point Docker to minikube
eval $(minikube docker-env)

# Build and deploy
bash scripts/deploy-local.sh

# Add to hosts file (run as admin)
echo "$(minikube ip) getajob.local" >> C:\Windows\System32\drivers\etc\hosts

# Access
open http://getajob.local
```

## Cloud Deployment

### AWS (EKS)

```bash
# Create EKS cluster
eksctl create cluster --name getajob --region us-east-1 --nodes 2

# Install ALB Ingress Controller
kubectl apply -k "github.com/aws/eks-charts/stable/aws-load-balancer-controller"

# Deploy with AWS overlay
kubectl apply -k k8s/overlays/aws/

# Update the ACM certificate ARN in k8s/overlays/aws/kustomization.yaml
```

### Azure (AKS)

```bash
# Create AKS cluster
az aks create -g getajob-rg -n getajob-aks --node-count 2

# Get credentials
az aks get-credentials -g getajob-rg -n getajob-aks

# Install Application Gateway Ingress Controller
helm install ingress-azure application-gateway-kubernetes-ingress/ingress-azure

# Deploy with Azure overlay
kubectl apply -k k8s/overlays/azure/
```

## Remote Access (Work Laptop)

The Cloudflare Tunnel creates an outbound-only HTTPS connection from your
home cluster to Cloudflare's edge. Your work laptop connects through
Cloudflare's CDN — no inbound ports needed, works through corporate
proxies since it's standard outbound HTTPS on port 443.

### Setup

```bash
# Install cloudflared
winget install Cloudflare.cloudflared

# Run setup script
bash scripts/setup-tunnel.sh yourdomain.com

# Edit k8s/cloudflare-tunnel.yaml with the tunnel ID
# Deploy the tunnel
kubectl apply -f k8s/cloudflare-tunnel.yaml
```

### How It Works

```
Work Laptop (corporate proxy)
    │
    ▼ HTTPS (port 443) — passes through any proxy
Cloudflare Edge
    │
    ▼ Encrypted tunnel
cloudflared pod (your home cluster)
    │
    ▼ Internal cluster networking
getajob-frontend / getajob-api
```

### Alternative: Tailscale

If you prefer a mesh VPN approach:

```bash
# Install Tailscale on home machine
winget install Tailscale.Tailscale

# Install on work laptop
# Access via Tailscale IP: http://100.x.y.z:3000
```

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `GETAJOB_DB_PATH` | `data/automation_platform.db` | SQLite database path |
| `GETAJOB_DEBUG` | `false` | Enable debug logging |
| `GETAJOB_HOST` | `0.0.0.0` | API bind host |
| `GETAJOB_PORT` | `8000` | API bind port |
| `GETAJOB_CORS_ORIGINS` | `["http://localhost:3000"]` | Allowed CORS origins |

## Monitoring

```bash
# View logs
kubectl logs -f deployment/getajob-api -n getajob
kubectl logs -f deployment/getajob-worker -n getajob

# Check health
curl http://localhost:8000/api/health

# View all resources
kubectl get all -n getajob
```
