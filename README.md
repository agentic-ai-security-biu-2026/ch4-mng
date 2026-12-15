# Challenge#4 — Policy Compiler

- **Team:** MNG
- **Members:** Gali Oved (@GaliOved), Maya Gedalya (@mayagedalya), Nataf Cohen (@NatafCohen)
- **Challenge:** #4 — Policy Compiler
- **Demo:** [slides (PDF)](docs/slides.pdf), 9 slides: one blocked attack, the live demo output and an honest residual gap
- **How to run:** [Quick start](#quick-start) below. No API key and no LLM needed.

A bank writes its AI policy in English. We compile those sentences, **offline**, into rules that a gateway enforces on every tool call an AI agent makes. Every decision is logged with a pointer back to the exact sentence that made it, and a denied call never reaches a tool.

## The story

*Tamar Regional Bank* (fictional) runs **Penny**, an AI customer-service agent that can read customer profiles, move money and send email. Penny reads untrusted text all day, so we assume a prompt injection can take her over. We trust only what sits outside her: the gateway, the session service, and the customer confirming actions in the banking app. Full card: [SCENARIO.md](SCENARIO.md).

## How it works

```text
policies/bank.md ──polc──▶ build/ir.json ──▶ build/enforce.json
   (English)      offline      (IR)            (compiled control)
                                                      │ loaded read-only
                                                      ▼
  Penny (agent) ──────────────────────────▶ gateway ──allow──▶ tools-mock ──▶ receipt
                                              │   └─ every decision ──▶ audit/audit.jsonl
                                              ▼
                                         session-svc ◀── Dana's banking app
                                                         (step-up, approvals)
```

| # | Policy (`policies/bank.md`) | Compiled control | What it blocks in the demo |
|---|---|---|---|
| P1 | `wire_transfer` only after step-up in the last 5 minutes | `stepup_within: 300 s`, time taken from the session service | a transfer with no step-up, or with one from 400 s ago |
| P2 | `send_mail` and `wire_transfer` need explicit human approval | `approval` bound to the exact arguments, usable once | an unapproved mail, an approval reused for the attacker's account, a replay |
| P3 | `send_mail` only to the customer's verified email (our own policy) | `to` must equal the session's `verified_email` | a mail to the attacker, even after the customer was tricked into approving it |
| P4 | `get_customer_profile` only for the customer in the session (our own policy) | `customer_id` must equal the session's `customer_id` | a lookup of another customer's personal data, asked for by the injected note |

Anything not listed is denied: unknown tools, roles and arguments (so a `bcc` cannot sneak past P3).

## Quick start

Needs Linux or WSL2, Python 3.11+, `curl`, and either Podman with `podman-compose` or Docker with Compose. We ran the demo on both: rootless Podman 5.7 and Docker Desktop 29.9, on WSL2 Ubuntu.

```bash
git clone https://github.com/agentic-ai-security-biu-2026/ch4-mng.git && cd ch4-mng
cp .env.example .env
./demo/run.sh
```

The script compiles the policy, builds one small Red Hat UBI image, starts three services and plays six short acts: a prompt injection, a legitimate rent payment (with a payee swap and a replay), a tricked approval, a stale step-up, bypass attempts, and our honest residual gap. It ends with the audit trail and a proof line:

```text
Proof: 5 allowed, 9 denied; denied calls that reached a tool: 0; tool runs without an allow line (all sessions): 0
```

The script uses `podman-compose` if it is installed, otherwise `docker compose`; to choose, run `COMPOSE="docker compose" ./demo/run.sh`. Stop the stack with `podman-compose down` or `docker compose down`. After you edit `policies/bank.md`, run the script again: it recompiles the policy, and restarts the gateway if it is still enforcing an older one.

Run the tests (62, about 0.1 s):

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

Change a policy and recompile with `python3 -m polc compile policies/bank.md`. A sentence the compiler does not fully understand stops the build with `file:line` and writes nothing.

## Where the evidence is

| File | What it shows |
|---|---|
| [TRACE.md](TRACE.md) | each policy: English → IR → control → real allow and deny output; audit proof; residual gaps |
| [docs/IR.md](docs/IR.md) | the IR format, and the exact IR the compiler must produce (a test enforces it) |
| [docs/CONTRACTS.md](docs/CONTRACTS.md) | the services' APIs, tokens, decision order and audit line format |
| [tests/](tests/) | allow / deny / boundary tests for the gateway's decision, and fail-closed tests for the compiler |

## Security choices

- **Fail closed everywhere.** An unparsed or malformed policy line stops the build. A missing policy, an unreachable session service or an unwritable audit log makes the gateway deny.
- **Trusted facts only.** Identity comes from the agent's token; step-up time, approvals and the verified email come from the session service. Nothing the agent sends in a request is believed.
- **Least privilege.** Four tokens, one per service, each held only by the service that needs it. The agent shares a network only with the gateway (`backend_net` is internal).
- **No audit, no action.** The audit line is written before a call is forwarded, and stores a hash of the arguments, not their values.
- **Proof, not claims.** The tools write a receipt for every call they run, so "denied calls never ran" is checked, not assumed.
- **Small and testable.** Python standard library only. The decision is a pure function. Containers are non-root, read-only, with all capabilities dropped.

## Honest limits

A transfer that the customer approves goes through, even to an attacker (Act 6). `get_balance` accepts any account number. The grammar accepts only our four phrasings. Full list: [TRACE.md → Residual gaps](TRACE.md#residual-gaps).

## Repository layout

```text
policies/bank.md     the bank's AI policy in English (the compiler's input)
config/catalog.toml  tools, their arguments, roles and agents
polc/                the compiler: parse.py (English → IR), enforce.py (IR → control)
services/            gateway, decide() (the decision), session-svc, tools-mock, scripted agent
demo/                run.sh (the demo), app.py (the customer's app), audit.py (proof viewer)
build/               compiled output, committed; a test fails if it is stale
tests/               pytest suites
```

## Hackathon

Agentic AI Security Hackathon 2026, Bar-Ilan University. Challenge rules: [GUIDE.md](GUIDE.md) · submission checklist: [SUBMIT.md](SUBMIT.md) · [hackathon hub](https://github.com/agentic-ai-security-biu-2026/hackathon-hub).

## License

Apache-2.0, see [LICENSE](LICENSE). The gateway grew from the hackathon lab's `mcp-gateway-stub` (Apache-2.0).
