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


# Each condition type from docs/IR.md: (check, tool, args, session, now) -> (ok, detail).
# Details never contain argument values: they go into the audit log.

def stepup_within(check: dict, tool: str, args: dict, session: dict, now: int) -> tuple[bool, str]:
    at = session.get("stepup_at")
    if type(at) is not int:
        return False, "no step-up in this session"
    age, limit = now - at, check["seconds"]
    if age < 0:
        return False, "step-up time is in the future"
    return age <= limit, f"step-up {age} s ago, limit {limit} s"


def approval(check: dict, tool: str, args: dict, session: dict, now: int) -> tuple[bool, str]:
    if check.get("bind") != "session+tool+args" or check.get("single_use") is not True:
        return False, "unsupported approval binding"
    wanted = {"tool": tool, "args_sha256": args_sha256(args)}
    if wanted in session.get("approvals", []):
        return True, "unused approval for these arguments"
    return False, "no unused customer approval for this exact call"


def arg_equals_session(check: dict, tool: str, args: dict, session: dict, now: int) -> tuple[bool, str]:
    name, field_name = check["arg"], check["session_field"]
    given, expected = args.get(name), session.get(field_name)
    if not isinstance(given, str) or not isinstance(expected, str) or not expected.strip():
        return False, f"{name} is missing or not text"
    if given.strip().lower() != expected.strip().lower():
        return False, f"{name} is not the session's {field_name}"
    return True, f"{name} matches the session's {field_name}"


CHECKS: dict[str, Callable[[dict, str, dict, dict, int], tuple[bool, str]]] = {
    "stepup_within": stepup_within,
    "approval": approval,
    "arg_equals_session": arg_equals_session,
}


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
        try:
            ok, detail = fn(check, tool, args, session, now) if fn else (
                False, f"check type {check['type']} is not implemented")
        except (KeyError, TypeError, ValueError) as err:  # a malformed check denies
            ok, detail = False, f"check could not be evaluated ({type(err).__name__})"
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
