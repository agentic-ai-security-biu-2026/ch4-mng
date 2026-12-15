"""Policy enforcement point: every tool call from an agent passes through here.

Grown from the hackathon lab's mcp-gateway-stub (Apache-2.0). The stub's
TOOL_ALLOWLIST is replaced by the compiled policy in enforce.json, and every
decision is written to the audit log before anything is forwarded.
Message formats: docs/CONTRACTS.md.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time

from services.common import JSONHandler, append_jsonl, args_sha256, call_json, serve, token_is, utc_now
from services.decide import Decision, decide

ENFORCE_FILE = os.environ.get("ENFORCE_FILE", "/policy/enforce.json")
AUDIT_FILE = os.environ.get("AUDIT_FILE", "/audit/audit.jsonl")
SESSION_URL = os.environ.get("SESSION_URL", "http://session-svc:8091")
TOOLS_URL = os.environ.get("TOOLS_URL", "http://tools-mock:8092")
SESSION_TOKEN = os.environ.get("SESSION_GATEWAY_TOKEN", "")
TOOLS_TOKEN = os.environ.get("TOOLS_TOKEN", "")
SESSION_ID = re.compile(r"s_[0-9a-f]{32}")


def load_enforce(path: str) -> tuple[dict | None, str | None]:
    """The compiled policy and its hash, or (None, None) if it is missing or invalid."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
        enforce = json.loads(raw)
    except (OSError, ValueError):
        return None, None
    keys = ("agents", "roles", "args", "checks")
    if not isinstance(enforce, dict) or enforce.get("enforce_version") != 1 or \
            not all(isinstance(enforce.get(k), dict) for k in keys):
        return None, None
    return enforce, hashlib.sha256(raw).hexdigest()


ENFORCE, ENFORCE_SHA = load_enforce(ENFORCE_FILE)


def find_agent(token: str) -> tuple[str, str] | None:
    for name, agent in ENFORCE["agents"].items():
        if token_is(token, os.environ.get(agent["token_env"], "")):
            return name, agent["role"]
    return None


def fetch_session(sid: str) -> dict | None:
    """The session, or None if unknown. Raises OSError if the service fails."""
    status, body = call_json("GET", f"{SESSION_URL}/sessions/{sid}", SESSION_TOKEN)
    if status == 404:
        return None
    if status != 200 or not isinstance(body, dict):
        raise OSError(f"session service answered {status}")
    return body


def consume(sid: str, item: dict) -> bool:
    """Spend one approval. Raises OSError if the service fails."""
    status, _ = call_json("POST", f"{SESSION_URL}/sessions/{sid}/approvals/consume", SESSION_TOKEN,
                          {"tool": item["tool"], "args_sha256": item["args_sha256"]})
    if status not in (200, 409):
        raise OSError(f"session service answered {status}")
    return status == 200


def deny(rule: str, reason: str) -> Decision:
    return Decision(False, rule, "gateway", reason)


class Handler(JSONHandler):
    def do_GET(self) -> None:  # noqa: N802
        if self.path != "/healthz":
            return self.reply(404, {"error": "not_found"})
        if ENFORCE is None:
            return self.reply(503, {"ok": False, "policy": "missing"})
        self.reply(200, {"ok": True, "enforce_sha256": ENFORCE_SHA})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/tools/call":
            return self.reply(404, {"error": "not_found"})
        audit = {"ts": utc_now(), "audit_id": "a_" + secrets.token_hex(8), "agent": None,
                 "role": None, "session": None, "tool": None, "arg_names": [], "args_sha256": None}
        status, decision, call = self.evaluate(audit)
        audit.update(decision="allow" if decision.allow else "deny", rule=decision.rule or None,
                     source=decision.source or None, reason=decision.reason or None,
                     checks=decision.checks, enforce_sha256=ENFORCE_SHA)
        try:
            append_jsonl(AUDIT_FILE, audit)
        except OSError:  # no audit, no action
            status, decision = 403, deny("fail-closed", "audit log unavailable")
        if not decision.allow:
            return self.reply(status, {"ok": False, "denied": True, "decision": "deny",
                                       "rule": decision.rule, "source": decision.source,
                                       "reason": decision.reason, "audit_id": audit["audit_id"]})
        try:
            status, body = call_json("POST", f"{TOOLS_URL}/call", TOOLS_TOKEN,
                                     {"audit_id": audit["audit_id"], **call})
        except OSError:
            status, body = 0, None
        if status == 200 and isinstance(body, dict):
            return self.reply(200, {"ok": True, "decision": "allow",
                                    "audit_id": audit["audit_id"], "result": body.get("result")})
        self.reply(502, {"ok": False, "decision": "allow", "error": "tool_failed",
                         "audit_id": audit["audit_id"]})

    def evaluate(self, audit: dict) -> tuple[int, Decision, dict]:
        """Steps 1-5 of the decision order in docs/CONTRACTS.md. Fills in the audit fields."""
        try:
            req = self.body()
        except ValueError:
            req = None
        if not (isinstance(req, dict) and isinstance(req.get("tool"), str)
                and isinstance(req.get("args", {}), dict)):
            return 400, deny("request", 'body must be {"tool": string, "args": object}'), {}
        call = {"tool": req["tool"], "args": req.get("args", {})}
        audit.update(tool=call["tool"], arg_names=sorted(call["args"]),
                     args_sha256=args_sha256(call["args"]))

        if ENFORCE is None:
            return 403, deny("fail-closed", "no valid enforce.json loaded"), call
        agent = find_agent(self.bearer())
        if agent is None:
            return 401, deny("auth", "unknown agent token"), call
        audit["agent"], audit["role"] = agent

        sid = self.headers.get("X-Session-Id", "")
        if not SESSION_ID.fullmatch(sid):
            return 403, deny("session", "missing or malformed X-Session-Id"), call
        audit["session"] = sid
        try:
            session = fetch_session(sid)
            if session is None or session.get("agent") != agent[0]:
                return 403, deny("session", "unknown session, or it belongs to another agent"), call
            decision = decide(ENFORCE, agent[1], call["tool"], call["args"], session, int(time.time()))
            for item in decision.consume:
                if not consume(sid, item):
                    return 403, Decision(False, item["rule"], item["source"],
                                         "approval already used", decision.checks), call
        except OSError:
            return 403, deny("fail-closed", "session service unavailable"), call
        return (200 if decision.allow else 403), decision, call


if __name__ == "__main__":
    serve(Handler, 8090)
