#!/usr/bin/env bash
set -euo pipefail

NAMESPACE="fsi-ai-gateway-rhoai"
IMAGE="quay.io/navila/ai-gateway-rhoai:latest"
DEMO_IMAGE="quay.io/navila/gateway-demo-rhoai:latest"
GW_URL="https://ai-gateway-fsi-ai-gateway-rhoai.apps.cluster-9n5fl.9n5fl.sandbox3963.opentlc.com"
DEMO_URL="https://gateway-demo-fsi-ai-gateway-rhoai.apps.cluster-9n5fl.9n5fl.sandbox3963.opentlc.com"

GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
info()    { echo -e "${GREEN}[INFO]${NC}  $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC}  $*"; }
die()     { echo -e "${RED}[ERROR]${NC} $*"; exit 1; }
section() { echo -e "\n${GREEN}══════════════════════════════════${NC}"; echo -e "${GREEN} $*${NC}"; echo -e "${GREEN}══════════════════════════════════${NC}"; }

section "Preflight"
command -v oc     &>/dev/null || die "oc not found"
command -v podman &>/dev/null || die "podman not found"
[[ -z "${ANTHROPIC_API_KEY:-}" ]] && die "ANTHROPIC_API_KEY not set"
info "Cluster: $(oc whoami --show-server)"
info "Keeping v1 and v2 running — this is v3 RHOAI edition"

section "Verify RHOAI Granite is reachable"
oc run granite-test --image=curlimages/curl --rm --restart=Never   -n "$NAMESPACE" --   curl -sf http://granite-3-1-8b-instruct-predictor.ic-shared-llm.svc.cluster.local:8080/v1/models   -H "Authorization: Bearer EMPTY" 2>/dev/null && info "Granite reachable" || warn "Granite test failed — check ic-shared-llm namespace"

section "Namespace"
if oc get project "$NAMESPACE" &>/dev/null; then
  info "Project $NAMESPACE already exists"
else
  oc new-project "$NAMESPACE"     --description="FSI AI Gateway v3 — RHOAI KServe 100% on-cluster"     --display-name="FSI AI Gateway (RHOAI)"
fi
oc project "$NAMESPACE"

section "Service accounts"
oc apply -f openshift/serviceaccounts.yaml

section "Secrets"
if oc get secret ai-gateway-secrets -n "$NAMESPACE" &>/dev/null; then
  oc delete secret ai-gateway-secrets -n "$NAMESPACE"
fi
oc create secret generic ai-gateway-secrets   --from-literal=ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY"   --from-literal=MAAS_API_KEY="EMPTY"   --from-literal=REDIS_SENTINEL_PASSWORD="fsi-gateway-redis-secret-change-in-prod"   -n "$NAMESPACE"

section "Redis HA"
oc apply -f openshift/redis-ha.yaml
oc rollout status deployment/redis-primary  -n "$NAMESPACE" --timeout=3m
oc rollout status deployment/redis-replica  -n "$NAMESPACE" --timeout=3m
oc rollout status deployment/redis-sentinel -n "$NAMESPACE" --timeout=3m

section "Build gateway image"
podman build -t "$IMAGE" .
podman push "$IMAGE"

section "Deploy gateway"
oc apply -f openshift/configmap.yaml
oc apply -f openshift/deployment.yaml
oc apply -f openshift/service-route.yaml
oc apply -f openshift/networkpolicy.yaml
oc rollout status deployment/ai-gateway -n "$NAMESPACE" --timeout=5m

section "Build demo image"
podman build   --no-cache   --build-arg REACT_APP_GATEWAY_URL="$GW_URL"   -f demo/Dockerfile   -t "$DEMO_IMAGE"   demo/
podman push "$DEMO_IMAGE"

section "Deploy demo"
oc apply -f demo/openshift-demo.yaml
oc rollout status deployment/gateway-demo -n "$NAMESPACE" --timeout=3m

section "Smoke test"
sleep 3
HTTP=$(curl -sk -o /dev/null -w "%{http_code}" "$GW_URL/health")
[[ "$HTTP" == "200" ]] && info "Health: OK" || warn "Health returned $HTTP"

info "Providers:"
curl -sk "$GW_URL/v1/providers" | python3 -m json.tool

info "Quick inference test (Granite on RHOAI):"
curl -sk -X POST "$GW_URL/v1/chat"   -H "Content-Type: application/json"   -d '{"message":"What are the fees for an international wire transfer?","department":"CX"}'   | python3 -m json.tool | grep "route\|model_used\|provider\|latency_ms"

section "Done"
echo ""
echo "  v3 RHOAI:  $GW_URL"
echo "  v3 Demo:   $DEMO_URL"
echo "  v2 MaaS:   https://ai-gateway-fsi-ai-gateway-maas.apps.cluster-9n5fl.9n5fl.sandbox3963.opentlc.com"
echo "  v1 Orig:   https://ai-gateway-fsi-ai-gateway.apps.cluster-9n5fl.9n5fl.sandbox3963.opentlc.com"
echo ""
