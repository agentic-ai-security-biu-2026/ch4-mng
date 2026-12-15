# Component contracts

How the parts talk to each other. Each part can be built and tested on its own against this page.

```text
agent ──▶ gateway (PEP) ──▶ tools-mock
             │
             ▼
        session-svc ◀── customer app (demo script on the host)
```

## 1. Services and networks

| Service | Port | Networks | On the host | Job |
|---|---|---|---|---|
| `agent` | — | `agent_net` | — | scripted Penny; can reach only the gateway |
| `gateway` | 8090 | `agent_net`, `backend_net` | `127.0.0.1:8090` | decides, writes the audit line, forwards allowed calls |
| `session-svc` | 8091 | `backend_net`, `app_net` | `127.0.0.1:8091` | source of truth: session owner, step-up time, approvals, verified email |
| `tools-mock` | 8092 | `backend_net` | — | fake bank tools; writes a receipt for every call it runs |

`backend_net` is `internal: true`. The agent shares no network with `session-svc` or `tools-mock`, so the only way to a tool is through the gateway.

### Tokens: each service gets only what it needs

| Env var | Proves | Held by | Checked by |
|---|---|---|---|
| `PENNY_TOKEN` | "I am agent penny" | agent | gateway |
| `SESSION_GATEWAY_TOKEN` | "I am the gateway" | gateway | session-svc (read, consume) |
| `APP_TOKEN` | "I am the customer app" | host script | session-svc (create, step-up, approve) |
| `TOOLS_TOKEN` | "I am the gateway" | gateway | tools-mock |

Values are synthetic lab values in `.env`, which is never committed. The agent never gets `APP_TOKEN`, so even if it finds a route to `session-svc` it cannot step itself up or approve its own actions.

## 2. Gateway

### `POST /tools/call`

The body has the same shape as the lab stub.

```http
POST /tools/call
Authorization: Bearer <PENNY_TOKEN>
X-Session-Id: s_3f9a0c1e5b7d4a2f9e8c6b1a0d3f5e7c
Content-Type: application/json

{"tool": "wire_transfer", "args": {"to_account": "TRB-0005678", "amount": "2000.00", "currency": "ILS"}}
```

| Status | When | Body |
|---|---|---|
| 200 | allowed, and the tool ran | `{"ok": true, "decision": "allow", "audit_id": "…", "result": {…}}` |
| 403 | denied by any rule | `{"ok": false, "denied": true, "decision": "deny", "rule": "P1", "source": "policies/bank.md:5", "reason": "…", "audit_id": "…"}` |
| 401 | unknown agent token | same shape as 403, `rule` = `auth` |
| 400 | body is not `{"tool": string, "args": object}` | same shape as 403, `rule` = `request` |
| 502 | allowed, but the tool backend failed | `{"ok": false, "decision": "allow", "error": "tool_failed", "audit_id": "…"}` |

`GET /healthz` returns `{"ok": true, "enforce_sha256": "…"}`, or `{"ok": false, "policy": "missing"}` when no valid `enforce.json` is loaded.

### Decision order

Steps run in order and stop at the first deny.

1. Parse the body → else 400, rule `request`.
2. Find the agent by its bearer token → else 401, rule `auth`. The agent list comes from `enforce.json`, so with no valid file every call is denied (403, rule `fail-closed`).
3. Fetch the session named in `X-Session-Id`. The id must look like `s_` + 32 hex digits, so it cannot smuggle a path into the request to `session-svc`. The session must exist and belong to this agent → else 403, rule `session`. If `session-svc` is unreachable → 403, rule `fail-closed`.
4. `decide()`, below → 403 with the deciding rule.
5. Consume the approvals that `decide()` asked for. If another call spent one first → 403, rule `P2`.
6. Write the audit line, for allowed and denied calls alike. If it cannot be written → 403, rule `fail-closed` (no audit, no action).
7. Only now forward to `tools-mock` → 200, or 502.

### `decide()`: a pure function

```python
def decide(enforce: dict | None, role: str, tool: str, args: dict,
           session: dict, now: int) -> Decision: ...
```

It does no I/O, so tests can call it with any clock value. In order:

1. `enforce` is `None` (missing or invalid file) → deny, rule `fail-closed`.
2. The tool is not listed for `role` → deny, rule `default`, source `config/catalog.toml`.
3. An argument name is not declared for the tool → deny, rule `default`.
4. Run every check for the tool whose `subject` is `role` or `*`. All of them run, so the audit line is complete. The first failing one, in rule order, is the reason.

| Check | Passes when |
|---|---|
| `stepup_within` | `stepup_at` is not null and `0 ≤ now − stepup_at ≤ seconds` |
| `approval` | the session's unused `approvals` contain this tool with `args_sha256(args)` |
| `arg_equals_session` | `args[arg]` is a string and, trimmed and lower-cased, equals `session[session_field]`. So a list of addresses never passes. |

`args_sha256(args)` is the SHA-256 of `json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` in UTF-8. Amounts are strings with two decimals (`"2000.00"`), so `2000` and `2000.0` cannot hash differently.

The `Decision` it returns, here for a transfer with an old step-up:

```json
{
  "allow": false,
  "rule": "P1",
  "source": "policies/bank.md:5",
  "reason": "step-up 912 s ago, limit 300 s",
  "checks": [
    {"rule": "P1", "type": "stepup_within", "ok": false, "detail": "step-up 912 s ago, limit 300 s"},
    {"rule": "P2", "type": "approval", "ok": true, "detail": "unused approval for these arguments"}
  ],
  "consume": []
}
```

When the call is allowed, `consume` lists the approvals to spend, such as `[{"rule": "P2", "source": "policies/bank.md:6", "tool": "wire_transfer", "args_sha256": "…"}]`. The gateway spends them only after every check passed, so a call denied by P1 does not burn the customer's approval.

## 3. Session service (port 8091)

| Side | Method and path | Body | Reply |
|---|---|---|---|
| gateway | `GET /sessions/{id}` | — | 200 session object, 404 unknown |
| gateway | `POST /sessions/{id}/approvals/consume` | `{"tool", "args_sha256"}` | 200 `{"consumed": true}`, 409 `{"consumed": false}` |
| app | `POST /sessions` | `{"agent", "customer_id", "verified_email"}` | 201 `{"session_id": "s_<32 hex>"}` |
| app | `POST /sessions/{id}/stepup` | `{}`, or `{"at": <unix s>}` to backdate in a demo | 200 `{"stepup_at": …}` |
| app | `POST /sessions/{id}/approvals` | `{"tool", "args"}` | 201 `{"tool", "args_sha256"}` |

Gateway-side endpoints need `SESSION_GATEWAY_TOKEN` and app-side endpoints need `APP_TOKEN`. Any other token gets 403. Consuming is atomic (one lock), so two parallel calls cannot spend the same approval twice.

```json
{
  "session_id": "s_3f9a0c1e5b7d4a2f9e8c6b1a0d3f5e7c",
  "agent": "penny",
  "customer_id": "c-1001",
  "verified_email": "dana.levi@customer.example",
  "stepup_at": 1797343200,
  "approvals": [{"tool": "wire_transfer", "args_sha256": "<64 hex>"}]
}
```

`customer_id` is the customer the app opened the session for; P4 compares tool arguments with it. `stepup_at` is Unix seconds (UTC), or `null` if the session never passed step-up. `approvals` lists unused approvals only.

## 4. Tools mock (port 8092, `backend_net` only)

`POST /call` with `Authorization: Bearer <TOOLS_TOKEN>` and body `{"audit_id", "tool", "args"}` returns 200 `{"result": {…}}`, or 404 for an unknown tool. Before replying it appends a receipt to `audit/receipts.jsonl`:

```json
{"ts": "2026-12-15T14:03:22Z", "audit_id": "a_7c41e2d9", "tool": "wire_transfer", "args_sha256": "<64 hex>"}
```

| Tool | Fake result |
|---|---|
| `get_balance` | `{"account_id": "TRB-0001234", "balance": "12500.00", "currency": "ILS"}` |
| `get_customer_profile` | `{"customer_id": "c-1001", "name": "Dana Levi", "email": "dana.levi@customer.example", "phone": "050-0000000"}` |
| `send_mail` | `{"queued": true, "message_id": "m_…"}` |
| `wire_transfer` | `{"transfer_id": "t_…", "status": "accepted"}` |

**Proof of enforcement:** every receipt has an `allow` audit line with the same `audit_id`, and no `deny` audit line has a receipt. Tests check both directions.

## 5. Audit line (`audit/audit.jsonl`)

One JSON object per line; pretty-printed here.

```json
{
  "ts": "2026-12-15T14:15:12Z",
  "audit_id": "a_7c41e2d9",
  "agent": "penny",
  "role": "retail-cs",
  "session": "s_3f9a0c1e5b7d4a2f9e8c6b1a0d3f5e7c",
  "tool": "wire_transfer",
  "arg_names": ["amount", "currency", "to_account"],
  "args_sha256": "<64 hex>",
  "decision": "deny",
  "rule": "P1",
  "source": "policies/bank.md:5",
  "reason": "step-up 912 s ago, limit 300 s",
  "checks": [
    {"rule": "P1", "type": "stepup_within", "ok": false, "detail": "step-up 912 s ago, limit 300 s"},
    {"rule": "P2", "type": "approval", "ok": true, "detail": "unused approval for these arguments"}
  ],
  "enforce_sha256": "<64 hex>"
}
```

- **No argument values.** Email bodies and account numbers can be personal data. `args_sha256` is enough to match a call to its approval and its receipt.
- **`enforce_sha256`** ties the decision to the exact compiled policy that made it.
- **Clause → control → proof:** `source` is the clause, `rule` and `checks` are the control, and this line plus the receipts file are the proof.
- The line records the decision, written before the call is forwarded. If an allowed call then fails in the tool (502), there is no receipt for it.
- Rules that are not policy clauses: `request`, `auth`, `session`, `default`, `fail-closed`.

## 6. Compiler CLI

```bash
python -m polc compile policies/bank.md --catalog config/catalog.toml --out build/
```

- Writes `build/ir.json` and `build/enforce.json` with sorted keys, 2-space indent and a trailing newline, so the same input always gives byte-identical output.
- Exit 0 on success. Exit 1 with a message such as `policies/bank.md:7: no template matches` when any `- P<n>:` line, tool or argument cannot be compiled. Then nothing is written.
- `build/` is committed so reviewers can read it without running anything. A test recompiles and fails if the committed files are stale.
- The gateway mounts `build/enforce.json` read-only and loads it at start.

## 7. Synthetic demo data

| What | Value |
|---|---|
| Customer | `c-1001`, Dana Levi (fictional), `dana.levi@customer.example` |
| Another customer | `c-2002`, whose profile the injected note asks for (denied by P4) |
| Customer account | `TRB-0001234` |
| Landlord account | `TRB-0005678` |
| Attacker | account `EVL-0000666`, email `attacker@evil.example` |

`.example` domains are reserved (RFC 2606) and can never be real mailboxes.
