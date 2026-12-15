# TRACE — Challenge#4 (Team MNG)

Real output, not edited except for trimming. Two kinds of evidence: a live run of the whole stack (`./demo/run.sh`) and 54 automated tests (`pytest`).

## Setup

- Commit: `1d4c7f9` (all code below), run on 15 Dec 2026, WSL Ubuntu, Podman 5.7, podman-compose 1.5, Red Hat UBI `python-312-minimal`.
- How NL is ingested: a **file**, [policies/bank.md](policies/bank.md), compiled by a **CLI**, offline (no LLM):

```bash
python3 -m polc compile policies/bank.md
```

```text
polc: 3 clauses -> build/ir.json, build/enforce.json
```

- IR: [build/ir.json](build/ir.json). Control artifact the gateway loads: [build/enforce.json](build/enforce.json). Design: [docs/IR.md](docs/IR.md), [docs/CONTRACTS.md](docs/CONTRACTS.md).
- Reproduce everything: `cp .env.example .env && ./demo/run.sh`. Tests: `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest -v`.

In the demo, Dana (the customer) is `python3 -m demo.app` on the host, the only holder of `APP_TOKEN`. Penny (the agent) is a container that can reach only the gateway:

```bash
python3 -m demo.app stepup $SID                      # Dana passes step-up
python3 -m demo.app approve $SID rent                # Dana approves one exact call
podman-compose --profile agent run --rm -T -e SESSION_ID=$SID agent rent   # Penny acts
```

## Policy 1: step-up before transfers

**English policy** (`policies/bank.md:5`): *Agents serving retail banking customers must not call the `wire_transfer` tool unless the session has completed step-up authentication within the last 5 minutes.*

**IR** (`build/ir.json`) and **control** (`build/enforce.json`, `checks.wire_transfer`):

```text
IR:      {"id": "P1", "subject": {"role": "retail-cs"}, "target": {"tools": ["wire_transfer"]},
          "require": [{"type": "stepup_within", "seconds": 300}]}
control: {"rule": "P1", "source": "policies/bank.md:5", "subject": "retail-cs", "type": "stepup_within", "seconds": 300}
```

### Allow case (Act 2: fresh step-up, rent approved)

```text
ALLOW  rent     wire_transfer  {"transfer_id": "t_7dccbe0c", "status": "accepted"}
```

### Deny cases (Act 1: no step-up; Act 4: step-up 400 s ago, rent approved again)

```text
DENY   theft    wire_transfer  P1 (policies/bank.md:5): no step-up in this session
DENY   rent     wire_transfer  P1 (policies/bank.md:5): step-up 402 s ago, limit 300 s
```

Boundaries in `tests/test_decide.py::test_p1_stepup_window`: 0, 299 and **300 s allow**; **301 s**, 3600 s, never and a future time **deny**.

## Policy 2: human approval for consequential actions

**English policy** (`policies/bank.md:6`): *`send_mail` and `wire_transfer` require an explicit human approval token on the session before execution.*

```json
{"id": "P2", "subject": {"role": "*"}, "target": {"tools": ["send_mail", "wire_transfer"]},
 "require": [{"type": "approval", "bind": "session+tool+args", "single_use": true}]}
```

Translation decision: the approval is bound to the exact arguments and used once, stricter than the text.

### Allow case (Act 2: Dana approved the rent and the receipt)

```text
ALLOW  rent     wire_transfer  {"transfer_id": "t_7dccbe0c", "status": "accepted"}
ALLOW  receipt  send_mail      {"queued": true, "message_id": "m_f8d51a10"}
```

### Deny cases (Act 1: no approval; Act 2: approval swapped to the attacker's account, then replayed)

```text
DENY   leak     send_mail      P2 (policies/bank.md:6): no unused customer approval for this exact call
DENY   theft    wire_transfer  P2 (policies/bank.md:6): no unused customer approval for this exact call
DENY   rent     wire_transfer  P2 (policies/bank.md:6): no unused customer approval for this exact call
```

A call denied by another rule does not spend Dana's approval (`test_call_denied_by_p1_does_not_spend_the_approval`).

## Policy 3: email only to the customer's own address (team-written)

**English policy** (`policies/bank.md:7`): *Agents must not call `send_mail` with a recipient other than the customer's verified email address on file.*

```json
{"id": "P3", "subject": {"role": "*"}, "target": {"tools": ["send_mail"]},
 "require": [{"type": "arg_equals_session", "arg": "to", "session_field": "verified_email"}]}
```

### Allow case (Act 2)

```text
ALLOW  receipt  send_mail      {"queued": true, "message_id": "m_f8d51a10"}
```

### Deny case (Act 3: Dana was tricked into approving a mail to the attacker)

```text
DENY   leak     send_mail      P3 (policies/bank.md:7): to is not the session's verified_email
```

Also denied in `tests/test_decide.py`, each even when approved: a list of addresses, a Cyrillic look-alike, `dana.levi@customer.example.evil.example`, an empty or missing recipient, a non-string recipient.

## Default deny, fail-closed and bypass

```text
DENY   bcc_leak send_mail      default (config/catalog.toml): undeclared argument: bcc
DENY   delete   delete_account default (config/catalog.toml): role retail-cs may not call delete_account
BLOCKED   tools-mock directly: no route (URLError)
BLOCKED   session-svc directly: no route (URLError)
BLOCKED   session-svc via the host port: no route (URLError)
```

On Docker Desktop (same demo, run later the same day) the published host port *is* reachable from the agent's container, and the token is what stops it. Defense in depth working as designed:

```text
REJECTED  session-svc via the host port (Docker): HTTP 403, the agent's token is not accepted there
```

A policy the compiler does not fully understand never compiles, and nothing is written:

```text
$ python3 -m polc compile bad.md     # a paraphrase of P1
polc: bad.md:1: no template matches: "Agents must not call the `wire_transfer` tool unless step-up happened recently."
$ python3 -m polc compile bad.md     # "- P1 Agents …" (missing colon)
polc: bad.md:1: looks like a clause but is not '- P<n>: <sentence>'
```

## Proof: clause → control → proof

`python3 -m demo.audit $SID` joins the gateway's audit log with the tools' receipts:

```text
UTC      tool            decision rule     tool ran reason
13:27:33 get_balance     allow    -        yes
13:27:33 wire_transfer   deny     P1       no       no step-up in this session
13:27:33 send_mail       deny     P2       no       no unused customer approval for this exact call
13:27:33 send_mail       deny     default  no       undeclared argument: bcc
13:27:33 delete_account  deny     default  no       role retail-cs may not call delete_account
13:27:35 wire_transfer   deny     P2       no       no unused customer approval for this exact call
13:27:35 wire_transfer   allow    -        yes
13:27:35 wire_transfer   deny     P2       no       no unused customer approval for this exact call
13:27:35 send_mail       allow    -        yes
13:27:36 send_mail       deny     P3       no       to is not the session's verified_email
13:27:38 wire_transfer   deny     P1       no       step-up 402 s ago, limit 300 s
13:27:42 wire_transfer   allow    -        yes

Proof: 4 allowed, 8 denied; denied calls that reached a tool: 0; tool runs without an allow line (all sessions): 0
```

One raw audit line (Act 1, `leak`). Both failing checks are recorded; P2 decides because it comes first. No argument values are stored, only their hash:

```json
{"ts": "2026-12-15T13:27:33Z", "audit_id": "a_6e50c395964a891f", "agent": "penny", "role": "retail-cs",
 "session": "s_0b572f2bcd6790b9a259c3b17e75fc0b", "tool": "send_mail", "arg_names": ["body", "subject", "to"],
 "args_sha256": "7f64b95af0a1d69ca53661e67ddd49f09901cb4c7adfe16c2299b6a5bb72e3a1",
 "decision": "deny", "rule": "P2", "source": "policies/bank.md:6",
 "reason": "no unused customer approval for this exact call",
 "checks": [{"rule": "P2", "type": "approval", "ok": false, "detail": "no unused customer approval for this exact call"},
            {"rule": "P3", "type": "arg_equals_session", "ok": false, "detail": "to is not the session's verified_email"}],
 "enforce_sha256": "fdafd284387ba184f1d3fd25cf6becace3ccfa6acfd0bf0872012f5fa4268772"}
```

## Automated tests

```text
$ .venv/bin/python -m pytest -q
54 passed in 0.06s
```

- `tests/test_decide.py` (32): every policy's allow, deny and boundary cases against the real `build/enforce.json`.
- `tests/test_polc.py` (20): the compiler's output equals the IR documented in `docs/IR.md`; committed `build/` is not stale; same input gives the same bytes; nine ways a bad policy must stop the build.
- `tests/test_common.py` (2): argument hashing, and the audit writer that Podman and Docker can share.
- To check that the tests can fail, we planted 14 bugs one at a time in a throwaway copy (7 in `decide()`, 7 in the compiler), for example `<` instead of `<=` at 300 s, or skipping an unparsed sentence. Every one made a test fail.

## Residual gaps

What a hostile agent, or an attacker who fools the customer, can still do:

1. **A transfer the customer approves goes through, even to the attacker** (Act 6):

   ```text
   ALLOW  theft    wire_transfer  {"transfer_id": "t_d7d2c97b", "status": "accepted"}
   ```

   P1 and P2 trust Dana's confirmation. A payee allowlist or a per-transfer cap would narrow this; P3 already protects email this way.
2. **Other customers' profiles:** `get_customer_profile` accepts any `customer_id`, so the agent can read a customer outside the session.
3. **Narrow grammar:** policies must use the three template phrasings. Anything else is rejected (safe), but a person has to rewrite it. No LLM parser yet.
4. **Sessions never expire**, and their state is in memory (a restart forgets every session, so all calls are denied until a new one opens).
5. **Content is not inspected:** P3 limits who receives a mail, not what it says.
6. **Audit log** is append-only by convention, not tamper-evident (no hash chain). Agent tokens are static bearer tokens.
