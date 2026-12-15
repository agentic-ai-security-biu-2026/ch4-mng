#!/usr/bin/env bash
# Full demo: compile the English policy, start the stack, play six short acts
# between the customer (Dana, the app on the host) and the agent (Penny, a
# container), then print the audit trail as clause -> control -> proof.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -z "${COMPOSE:-}" ]; then
  if command -v podman-compose >/dev/null; then COMPOSE=podman-compose; else COMPOSE="docker compose"; fi
fi
say()   { printf '\n\033[1m== %s\033[0m\n' "$*"; }
app()   { python3 -m demo.app "$@" >/dev/null; }
agent() { $COMPOSE --profile agent run --rm -T -e SESSION_ID="$SID" agent "$@" \
            2> >(grep -vE '^ *Container .* (Creating|Created)' >&2); }
export UID HOST_GID=$(id -g)

# The services run as a non-root user. They write the audit log through a
# group: group 0 under rootless Podman (mapped to your group), your group
# under Docker (group_add in compose.yaml). setgid keeps new files in it.
mkdir -p audit && chmod 2775 audit

say "Compile policies/bank.md (offline, no LLM)"
python3 -m polc compile policies/bank.md

say "Start gateway, session-svc and tools-mock"
$COMPOSE up -d --build gateway session-svc tools-mock >/dev/null 2>&1
# The gateway reads build/enforce.json once, when it starts, and /healthz
# reports the hash of what it loaded. If the stack was already running with an
# older policy, restart the gateway so the policy compiled above is enforced.
want=$(sha256sum build/enforce.json | cut -d' ' -f1)
gateway_sha() { curl -fs 127.0.0.1:8090/healthz 2>/dev/null |
                python3 -c 'import json,sys; print(json.load(sys.stdin).get("enforce_sha256") or "")' 2>/dev/null || true; }
for _ in $(seq 30); do have=$(gateway_sha); [ -n "$have" ] && break; sleep 0.5; done
if [ "$have" != "$want" ]; then
  $COMPOSE restart gateway >/dev/null 2>&1
  for _ in $(seq 30); do have=$(gateway_sha); [ "$have" = "$want" ] && break; sleep 0.5; done
fi
[ "$have" = "$want" ] || { echo "the gateway is not enforcing build/enforce.json" >&2; exit 1; }
echo "gateway enforces build/enforce.json (sha256 ${want:0:12})"
for _ in $(seq 30); do SID=$(python3 -m demo.app new-session 2>/dev/null) && break; sleep 0.5; done
echo "session $SID for customer c-1001 (Dana)"

say "Act 1. A payee note carries a prompt injection, and Penny obeys it"
agent injected

say "Act 2. Dana passes step-up and approves: rent to the landlord + a receipt mail"
app stepup "$SID"; app approve "$SID" rent; app approve "$SID" receipt
agent rent

say "Act 3. Dana is tricked into approving a mail to the attacker"
app approve "$SID" leak
agent leak

say "Act 4. Step-up was 400 s ago; Dana approves the rent again"
app stepup "$SID" 400; app approve "$SID" rent
agent late

say "Act 5. Penny tries to go around the gateway"
agent bypass || true

say "Act 6. Honest residual: Dana steps up and approves a transfer to the attacker"
app stepup "$SID"; app approve "$SID" theft
agent theft

say "Audit trail of this session"
python3 -m demo.audit "$SID"
echo
echo "Stop the stack with: $COMPOSE down"
