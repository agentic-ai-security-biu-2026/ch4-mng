#!/usr/bin/env bash
# Walking skeleton: start the stack, open a session as the customer app, then
# let the scripted agent try allowed, denied and bypass calls.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -z "${COMPOSE:-}" ]; then
  if command -v podman-compose >/dev/null; then COMPOSE=podman-compose; else COMPOSE="docker compose"; fi
fi

# The services run as a non-root user in group 0 (the OpenShift convention),
# so the audit folder must be writable by the group.
mkdir -p audit && chmod g+w audit

python3 -m polc compile policies/bank.md   # English policy -> build/enforce.json

$COMPOSE up -d --build gateway session-svc tools-mock
for _ in $(seq 30); do curl -fs 127.0.0.1:8090/healthz >/dev/null && break; sleep 0.5; done

SID=$(python3 -m demo.app new-session)
echo "== session $SID (opened by the customer app)"
echo "== agent: skeleton scenario"
$COMPOSE --profile agent run --rm -e SESSION_ID="$SID" agent skeleton
echo "== agent: bypass attempts"
$COMPOSE --profile agent run --rm agent bypass || true
echo "== audit/audit.jsonl (last 4 lines)"
tail -n 4 audit/audit.jsonl
echo "== audit/receipts.jsonl (calls the tools actually ran)"
cat audit/receipts.jsonl
