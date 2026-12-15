"""Fake bank tools (synthetic data only).

Runs only calls that carry the gateway's token, and writes a receipt for every
call it runs. A denied call therefore never has a receipt: that is the proof.
"""
from __future__ import annotations

import os
import secrets

from services.common import JSONHandler, append_jsonl, args_sha256, serve, token_is, utc_now

TOKEN = os.environ.get("TOOLS_TOKEN", "")
RECEIPTS = os.environ.get("RECEIPTS_FILE", "/audit/receipts.jsonl")

FAKE_TOOLS = {
    "get_balance": lambda args: {
        "account_id": "TRB-0001234", "balance": "12500.00", "currency": "ILS"},
    "get_customer_profile": lambda args: {
        "customer_id": "c-1001", "name": "Dana Levi",
        "email": "dana.levi@customer.example", "phone": "050-0000000"},
    "send_mail": lambda args: {"queued": True, "message_id": "m_" + secrets.token_hex(4)},
    "wire_transfer": lambda args: {"transfer_id": "t_" + secrets.token_hex(4), "status": "accepted"},
}


class Handler(JSONHandler):
    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/call":
            return self.reply(404, {"error": "not_found"})
        if not token_is(self.bearer(), TOKEN):
            return self.reply(401, {"error": "unauthorized"})
        try:
            req = self.body()
        except ValueError:
            return self.reply(400, {"error": "bad_json"})
        if not isinstance(req, dict) or req.get("tool") not in FAKE_TOOLS:
            return self.reply(404, {"error": "unknown_tool"})
        args = req.get("args") or {}
        append_jsonl(RECEIPTS, {"ts": utc_now(), "audit_id": req.get("audit_id"),
                                "tool": req["tool"], "args_sha256": args_sha256(args)})
        self.reply(200, {"result": FAKE_TOOLS[req["tool"]](args)})


if __name__ == "__main__":
    serve(Handler, 8092)
