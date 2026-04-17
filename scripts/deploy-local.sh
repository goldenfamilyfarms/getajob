#!/bin/bash
# Deploy GetAJob to local Kubernetes cluster (minikube, k3s, or kind)
#
# Prerequisites:
#   - Docker installed and running
#   - kubectl configured for your local cluster
#   - minikube/k3s/kind running
#
# Usage: bash scripts/deploy-local.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo "=== GetAJob Local Kubernetes Deployment ==="
echo ""

# Detect cluster type
if command -v minikube &>/dev/null && minikube status &>/dev/null; then
    CLUSTER="minikube"
    echo "Detected: minikube"
    # Point Docker to minikube's daemon so images are available in-cluster
    eval "$(minikube docker-env)"
    # Enable ingress addon
    minikube addons enable ingress 2>/dev/null || true
elif command -v k3s &>/dev/null; then
    CLUSTER="k3s"
    echo "Detected: k3s"
elif command -v kind &>/dev/null; then
    CLUSTER="kind"
    echo "Detected: kind"
else
    echo "No local Kubernetes cluster detected."
    echo "Install one of: minikube, k3s, or kind"
    exit 1
fi

echo ""
echo "--- Building Docker images ---"
cd "$PROJECT_DIR"

docker build -f docker/api.Dockerfile -t getajob-api:latest .
echo "  ✓ getajob-api:latest"

docker build -f docker/worker.Dockerfile -t getajob-worker:latest .
echo "  ✓ getajob-worker:latest"

# Only build frontend if the directory exists
if [ -d "frontend" ]; then
    docker build -f docker/frontend.Dockerfile -t getajob-frontend:latest .
    echo "  ✓ getajob-frontend:latest"
else
    echo "  ⚠ frontend/ directory not found — skipping frontend build"
    echo "    Create the React app first: npx create-vite frontend --template react-ts"
fi

# Load images into kind if using kind
if [ "$CLUSTER" = "kind" ]; then
    echo ""
    echo "--- Loading images into kind ---"
    kind load docker-image getajob-api:latest
    kind load docker-image getajob-worker:latest
    [ -d "frontend" ] && kind load docker-image getajob-frontend:latest
fi

echo ""
echo "--- Applying Kubernetes manifests ---"
kubectl apply -k k8s/

echo ""
echo "--- Waiting for pods to be ready ---"
kubectl wait --for=condition=ready pod -l app.kubernetes.io/part-of=getajob -n getajob --timeout=120s 2>/dev/null || true

echo ""
echo "--- Status ---"
kubectl get pods -n getajob
echo ""
kubectl get svc -n getajob
echo ""
kubectl get ingress -n getajob 2>/dev/null || true

echo ""
echo "=== Deployment complete ==="
echo ""

if [ "$CLUSTER" = "minikube" ]; then
    MINIKUBE_IP=$(minikube ip)
    echo "Add to your hosts file (C:\\Windows\\System32\\drivers\\etc\\hosts):"
    echo "  $MINIKUBE_IP getajob.local"
    echo ""
    echo "Then access: http://getajob.local"
else
    echo "Access via port-forward:"
    echo "  kubectl port-forward svc/getajob-frontend 3000:3000 -n getajob"
    echo "  kubectl port-forward svc/getajob-api 8000:8000 -n getajob"
    echo ""
    echo "Then access: http://localhost:3000"
fi
