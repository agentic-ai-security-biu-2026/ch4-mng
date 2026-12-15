"""The customer's banking app, played by a script on the host.

It is the only holder of APP_TOKEN: it opens sessions, records step-up and
approves specific calls. The agent never has this token.

    python3 -m demo.app new-session
    python3 -m demo.app stepup <session_id> [seconds_ago]
    python3 -m demo.app approve <session_id> <call>     # a name from services/agent.py CALLS
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from services.agent import CALLS, CUSTOMER_EMAIL
from services.common import call_json

CUSTOMER = {"agent": "penny", "customer_id": "c-1001", "verified_email": CUSTOMER_EMAIL}


def setting(name: str, default: str = "") -> str:
    """From the environment, else from .env in the current folder."""
    if name in os.environ:
        return os.environ[name]
    env = Path(".env")
    for line in env.read_text().splitlines() if env.exists() else []:
        key, _, value = line.partition("=")
        if key.strip() == name:
            return value.strip()
    return default


URL = f"http://127.0.0.1:{setting('SESSION_PORT', '8091')}/sessions"
TOKEN = setting("APP_TOKEN")


def main(cmd: str, *rest: str) -> None:
    if cmd == "new-session":
        status, body = call_json("POST", URL, TOKEN, CUSTOMER)
    elif cmd == "stepup":
        ago = int(rest[1]) if len(rest) > 1 else 0
        status, body = call_json("POST", f"{URL}/{rest[0]}/stepup", TOKEN, {"at": int(time.time()) - ago})
    elif cmd == "approve" and len(rest) == 2 and rest[1] in CALLS:
        tool, args = CALLS[rest[1]]
        status, body = call_json("POST", f"{URL}/{rest[0]}/approvals", TOKEN, {"tool": tool, "args": args})
    else:
        sys.exit(__doc__)
    if status >= 300:
        sys.exit(f"session-svc answered {status}: {body}")
    print(body["session_id"] if cmd == "new-session" else json.dumps(body))


if __name__ == "__main__":
    main(*(sys.argv[1:] or ["help"]))
