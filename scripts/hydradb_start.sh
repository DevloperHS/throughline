#!/usr/bin/env bash
# Start (or restart) a local HydraDB 0.5.0 dev node. Data lives in .hydradb/ (gitignored).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .hydradb/store
[ -f .hydradb/auth-token ] || python -c "import secrets;open('.hydradb/auth-token','w').write(secrets.token_urlsafe(32))"
W="$(pwd -W 2>/dev/null || pwd)"
docker rm -f hydradb >/dev/null 2>&1 || true
MSYS_NO_PATHCONV=1 docker run -d --name hydradb \
  -p 127.0.0.1:7687:7687 -p 127.0.0.1:8443:8443 -p 127.0.0.1:9090:9090 \
  -v "$W/.hydradb/store:/data" -v "$W/.hydradb/auth-token:/run/secrets/auth-token:ro" \
  -e CLOUD_PROVIDER=local -e LOCAL_PATH=/data -e GRAPH_NAMESPACE=default -e GRAPH_ID=default \
  -e GRAPH_CELL_ID=cell-0 -e GRAPH_CELLS=cell-0 -e GRAPH_NODE_ID=node-0 \
  -e GRAPH_ADVERTISED_BOLT_ADDR=127.0.0.1:7687 -e GRAPH_BOLT_NODE_ADDRESSES=node-0=127.0.0.1:7687 \
  -e GRAPH_AUTH_TOKEN_FILE=/run/secrets/auth-token -e GRAPH_ALLOW_PLAINTEXT=true \
  -e GRAPH_USAGE_REPORT_ENABLED=false \
  ghcr.io/hydra-db/hydradb:0.5.0 >/dev/null
for _ in $(seq 1 30); do curl -fsS http://127.0.0.1:9090/readyz >/dev/null 2>&1 && echo "HydraDB ready on bolt://127.0.0.1:7687" && exit 0; sleep 2; done
echo "HydraDB did not become ready" >&2; exit 1
