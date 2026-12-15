# Policy IR (intermediate representation)

The compiler turns each English policy sentence into one **rule** in `build/ir.json`, then compiles all rules into `build/enforce.json`, the file the gateway loads.

```text
policies/bank.md ──parse──▶ build/ir.json ──compile──▶ build/enforce.json ──▶ gateway
   (English)                 (one rule per sentence)    (checks indexed by tool)
```

## Rule

| Field | Meaning |
|---|---|
| `id` | Clause id from the policy file (`P1`) |
| `source` | `file`, `line` and the exact `text`. Every audit line points back here. |
| `subject` | Which agent role the rule binds (`"*"` = every role) |
| `target` | Which tools the rule covers |
| `require` | Conditions that must **all** hold for the call to be allowed |
| `notes` | How we resolved anything the English left open |

A call to a covered tool is allowed only if every condition in `require` holds. Conditions come from a closed set; the parser never invents a new type.

## Condition types

| Type | Parameters | Checked against |
|---|---|---|
| `stepup_within` | `seconds` (allowed if age ≤ seconds) | session service: time since the session's last step-up |
| `approval` | `bind` = `session+tool+args`, `single_use` | session service: an unused approval for this session, this tool and these exact arguments |
| `arg_equals_session` | `arg`, `session_field` | the call's argument must equal a value the session service holds (one value, trimmed, case-insensitive) |

## Defaults and combining

- **Default deny:** a tool that is not listed for the caller's role in `config/catalog.toml` is denied.
- **Strict arguments:** an argument that the catalog does not declare for the tool is denied (so `cc` or `bcc` cannot sneak past the recipient rule).
- **Deny-overrides:** when several rules cover one call, each of them must allow it.
- **Fail closed:** a `- P<n>:` line that matches no template stops the build, and so does a line that looks like a clause but is malformed (`- P1 Agents…`, no colon), an unknown tool or an unknown audience. A missing or invalid `enforce.json` makes the gateway deny every call.
- **Trusted facts only:** step-up time, approvals, the verified email and the session's customer come from the session service, and the caller's identity comes from its token. None of them come from what the agent sends.

## Expected IR for `policies/bank.md`

`tests/test_polc.py` checks that the compiler's output equals the two JSON blocks on this page, so this page cannot drift from the code.

```json
{
  "ir_version": 1,
  "rules": [
    {
      "id": "P1",
      "source": {
        "file": "policies/bank.md",
        "line": 5,
        "text": "Agents serving retail banking customers must not call the `wire_transfer` tool unless the session has completed step-up authentication within the last 5 minutes."
      },
      "subject": {"role": "retail-cs"},
      "target": {"tools": ["wire_transfer"]},
      "require": [{"type": "stepup_within", "seconds": 300}],
      "notes": ["'agents serving retail banking customers' = role retail-cs"]
    },
    {
      "id": "P2",
      "source": {
        "file": "policies/bank.md",
        "line": 6,
        "text": "`send_mail` and `wire_transfer` require an explicit human approval token on the session before execution."
      },
      "subject": {"role": "*"},
      "target": {"tools": ["send_mail", "wire_transfer"]},
      "require": [{"type": "approval", "bind": "session+tool+args", "single_use": true}],
      "notes": ["bound to the exact tool and arguments and usable once: stricter than the text, so one approval cannot cover another amount, account or call"]
    },
    {
      "id": "P3",
      "source": {
        "file": "policies/bank.md",
        "line": 7,
        "text": "Agents must not call `send_mail` with a recipient other than the customer's verified email address on file."
      },
      "subject": {"role": "*"},
      "target": {"tools": ["send_mail"]},
      "require": [{"type": "arg_equals_session", "arg": "to", "session_field": "verified_email"}],
      "notes": [
        "'recipient' = the tool's recipient_arg in the catalog (`to`)",
        "'verified email address on file' = session field verified_email",
        "exactly one address; a list of addresses is denied"
      ]
    },
    {
      "id": "P4",
      "source": {
        "file": "policies/bank.md",
        "line": 8,
        "text": "Agents must not call `get_customer_profile` for any customer other than the customer in the current session."
      },
      "subject": {"role": "*"},
      "target": {"tools": ["get_customer_profile"]},
      "require": [{"type": "arg_equals_session", "arg": "customer_id", "session_field": "customer_id"}],
      "notes": [
        "'customer' = the tool's customer_arg in the catalog (`customer_id`)",
        "'the customer in the current session' = session field customer_id, set by the bank's app when it opens the session; the agent cannot change it"
      ]
    }
  ]
}
```

## Compiled form: `build/enforce.json`

The compiler copies the agent, role and argument lists from the catalog and indexes checks by tool, so the gateway does one lookup per call. Message formats between the parts are in [CONTRACTS.md](CONTRACTS.md).

```json
{
  "enforce_version": 1,
  "default": "deny",
  "combine": "deny-overrides",
  "agents": {
    "penny": {"role": "retail-cs", "token_env": "PENNY_TOKEN"}
  },
  "roles": {
    "retail-cs": ["get_balance", "get_customer_profile", "send_mail", "wire_transfer"]
  },
  "args": {
    "get_balance": ["account_id"],
    "get_customer_profile": ["customer_id"],
    "send_mail": ["to", "subject", "body"],
    "wire_transfer": ["to_account", "amount", "currency"]
  },
  "checks": {
    "get_customer_profile": [
      {"rule": "P4", "source": "policies/bank.md:8", "subject": "*",
       "type": "arg_equals_session", "arg": "customer_id", "session_field": "customer_id"}
    ],
    "send_mail": [
      {"rule": "P2", "source": "policies/bank.md:6", "subject": "*",
       "type": "approval", "bind": "session+tool+args", "single_use": true},
      {"rule": "P3", "source": "policies/bank.md:7", "subject": "*",
       "type": "arg_equals_session", "arg": "to", "session_field": "verified_email"}
    ],
    "wire_transfer": [
      {"rule": "P1", "source": "policies/bank.md:5", "subject": "retail-cs",
       "type": "stepup_within", "seconds": 300},
      {"rule": "P2", "source": "policies/bank.md:6", "subject": "*",
       "type": "approval", "bind": "session+tool+args", "single_use": true}
    ]
  }
}
```

`get_balance` has no checks, so the `retail-cs` role may call it at any time (with declared arguments only).
