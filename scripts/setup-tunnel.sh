#!/bin/bash
# Set up Cloudflare Tunnel for remote access from work laptop
#
# This creates an outbound-only HTTPS tunnel from your home machine
# to Cloudflare's edge network. Your work laptop connects through
# Cloudflare — no inbound ports, works through corporate proxies.
#
# Prerequisites:
#   - Cloudflare account with a domain
#   - cloudflared installed: winget install Cloudflare.cloudflared
#
# Usage: bash scripts/setup-tunnel.sh <your-domain.com>

set -euo pipefail

DOMAIN="${1:-}"

if [ -z "$DOMAIN" ]; then
    echo "Usage: bash scripts/setup-tunnel.sh <your-domain.com>"
    echo ""
    echo "Example: bash scripts/setup-tunnel.sh mydomain.com"
    echo "This will create: getajob.mydomain.com"
    exit 1
fi

TUNNEL_NAME="getajob"
HOSTNAME="getajob.${DOMAIN}"

echo "=== Cloudflare Tunnel Setup ==="
echo "Domain: $HOSTNAME"
echo ""

# Step 1: Login to Cloudflare
echo "--- Step 1: Authenticate with Cloudflare ---"
echo "A browser window will open. Log in and authorize cloudflared."
cloudflared tunnel login

# Step 2: Create tunnel
echo ""
echo "--- Step 2: Create tunnel ---"
TUNNEL_ID=$(cloudflared tunnel create "$TUNNEL_NAME" 2>&1 | grep -oP '[a-f0-9-]{36}' | head -1)
echo "Tunnel created: $TUNNEL_ID"

# Step 3: Route DNS
echo ""
echo "--- Step 3: Route DNS ---"
cloudflared tunnel route dns "$TUNNEL_NAME" "$HOSTNAME"
echo "DNS routed: $HOSTNAME → tunnel $TUNNEL_ID"

# Step 4: Create k8s secret
echo ""
echo "--- Step 4: Create Kubernetes secret ---"
CREDS_FILE="$HOME/.cloudflared/${TUNNEL_ID}.json"
if [ -f "$CREDS_FILE" ]; then
    kubectl create namespace getajob 2>/dev/null || true
    kubectl create secret generic cloudflare-tunnel-credentials \
        --from-file=credentials.json="$CREDS_FILE" \
        -n getajob \
        --dry-run=client -o yaml | kubectl apply -f -
    echo "Secret created in getajob namespace"
else
    echo "WARNING: Credentials file not found at $CREDS_FILE"
    echo "Create the secret manually:"
    echo "  kubectl create secret generic cloudflare-tunnel-credentials \\"
    echo "    --from-file=credentials.json=<path-to-credentials.json> \\"
    echo "    -n getajob"
fi

# Step 5: Update the tunnel config
echo ""
echo "--- Step 5: Update tunnel config ---"
echo "Update k8s/cloudflare-tunnel.yaml:"
echo "  - Replace REPLACE_WITH_TUNNEL_ID with: $TUNNEL_ID"
echo "  - Replace getajob.yourdomain.com with: $HOSTNAME"

echo ""
echo "=== Setup complete ==="
echo ""
echo "Next steps:"
echo "  1. Edit k8s/cloudflare-tunnel.yaml with the tunnel ID above"
echo "  2. Deploy: kubectl apply -f k8s/cloudflare-tunnel.yaml"
echo "  3. Access from work laptop: https://$HOSTNAME"
