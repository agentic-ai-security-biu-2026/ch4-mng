"""The policy decision: a pure function with no I/O, so tests can call it with any clock."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from services.common import args_sha256

CATALOG = "config/catalog.toml"


@dataclass
class Decision:
    allow: bool
    rule: str = ""
    source: str = ""
    reason: str = ""
    checks: list[dict] = field(default_factory=list)
    consume: list[dict] = field(default_factory=list)


# One function per condition type: (check, args, session, now) -> (ok, detail).
# Filled in the next step. A check type with no function here always fails,
# so a policy the gateway does not understand yet denies instead of allowing.
CHECKS: dict[str, Callable[[dict, dict, dict, int], tuple[bool, str]]] = {}


def decide(enforce: dict | None, role: str, tool: str, args: dict,
           session: dict, now: int) -> Decision:
    if enforce is None:
        return Decision(False, "fail-closed", "gateway", "no valid enforce.json loaded")
    if tool not in enforce["roles"].get(role, []):
        return Decision(False, "default", CATALOG, f"role {role} may not call {tool}")
    undeclared = sorted(set(args) - set(enforce["args"].get(tool, [])))
    if undeclared:
        return Decision(False, "default", CATALOG, "undeclared argument: " + ", ".join(undeclared))

    results, consume, failed = [], [], None
    for check in enforce["checks"].get(tool, []):
        if check["subject"] not in ("*", role):
            continue
        fn = CHECKS.get(check["type"])
        ok, detail = fn(check, args, session, now) if fn else (
            False, f"check type {check['type']} is not implemented")
        results.append({"rule": check["rule"], "type": check["type"], "ok": ok, "detail": detail})
        if not ok and failed is None:
            failed = Decision(False, check["rule"], check["source"], detail)
        if ok and check["type"] == "approval":
            consume.append({"rule": check["rule"], "source": check["source"],
                            "tool": tool, "args_sha256": args_sha256(args)})
    if failed:
        failed.checks = results
        return failed
    return Decision(True, checks=results, consume=consume)
