"""Session service: the source of truth the agent cannot touch.

Holds, per session: which agent and customer it belongs to, the customer's
verified email, when step-up last passed, and the customer's unused approvals.
The gateway reads and consumes; only the customer app can create, step up and
approve. State is in memory (a restart clears it), which is enough for the lab.
"""
from __future__ import annotations

import os
import secrets
import threading
import time

from services.common import JSONHandler, args_sha256, serve, token_is

GATEWAY_TOKEN = os.environ.get("SESSION_GATEWAY_TOKEN", "")
APP_TOKEN = os.environ.get("APP_TOKEN", "")

SESSIONS: dict[str, dict] = {}
LOCK = threading.Lock()


def _is_text(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


class Handler(JSONHandler):
    def do_GET(self) -> None:  # noqa: N802
        parts = self.path.strip("/").split("/")
        if len(parts) != 2 or parts[0] != "sessions":
            return self.reply(404, {"error": "not_found"})
        if not token_is(self.bearer(), GATEWAY_TOKEN):
            return self.reply(403, {"error": "forbidden"})
        with LOCK:
            session = SESSIONS.get(parts[1])
            view = None if session is None else {**session, "approvals": list(session["approvals"])}
        if view is None:
            return self.reply(404, {"error": "unknown_session"})
        self.reply(200, view)

    def do_POST(self) -> None:  # noqa: N802
        parts = self.path.strip("/").split("/")
        if parts[0] != "sessions" or len(parts) > 4:
            return self.reply(404, {"error": "not_found"})
        gateway_route = parts[2:] == ["approvals", "consume"]
        if not token_is(self.bearer(), GATEWAY_TOKEN if gateway_route else APP_TOKEN):
            return self.reply(403, {"error": "forbidden"})
        try:
            body = self.body()
        except ValueError:
            return self.reply(400, {"error": "bad_json"})
        if not isinstance(body, dict):
            return self.reply(400, {"error": "body_must_be_object"})

        if len(parts) == 1:
            return self.create(body)
        with LOCK:
            session = SESSIONS.get(parts[1])
            if session is None:
                return self.reply(404, {"error": "unknown_session"})
            if parts[2:] == ["stepup"]:
                return self.stepup(session, body)
            if parts[2:] == ["approvals"]:
                return self.approve(session, body)
            if gateway_route:
                return self.consume(session, body)
        self.reply(404, {"error": "not_found"})

    def create(self, body: dict) -> None:
        fields = ("agent", "customer_id", "verified_email")
        if not all(_is_text(body.get(f)) for f in fields):
            return self.reply(400, {"error": "need agent, customer_id, verified_email"})
        sid = "s_" + secrets.token_hex(16)
        with LOCK:
            SESSIONS[sid] = {"session_id": sid, **{f: body[f] for f in fields},
                             "stepup_at": None, "approvals": []}
        self.reply(201, {"session_id": sid})

    def stepup(self, session: dict, body: dict) -> None:
        at = body.get("at", int(time.time()))
        if type(at) is not int:
            return self.reply(400, {"error": "at must be unix seconds"})
        session["stepup_at"] = at
        self.reply(200, {"stepup_at": at})

    def approve(self, session: dict, body: dict) -> None:
        if not _is_text(body.get("tool")) or not isinstance(body.get("args"), dict):
            return self.reply(400, {"error": "need tool and args"})
        approval = {"tool": body["tool"], "args_sha256": args_sha256(body["args"])}
        session["approvals"].append(approval)
        self.reply(201, approval)

    def consume(self, session: dict, body: dict) -> None:
        wanted = {"tool": body.get("tool"), "args_sha256": body.get("args_sha256")}
        if wanted in session["approvals"]:
            session["approvals"].remove(wanted)
            return self.reply(200, {"consumed": True})
        self.reply(409, {"consumed": False})


if __name__ == "__main__":
    serve(Handler, 8091)
