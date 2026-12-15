"""IR rules + tool catalog -> enforce.json, the file the gateway loads."""
from __future__ import annotations

from polc.parse import CompileError


def check_catalog(catalog: dict, where: str) -> None:
    """Every tool declares its arguments, every role names known tools, every agent a known role."""
    tools, roles = catalog.get("tools", {}), catalog.get("roles", {})
    if not tools or not roles:
        raise CompileError(where, "the catalog needs [tools.*] and [roles.*] sections")
    for tool, spec in tools.items():
        if not isinstance(spec.get("args"), list):
            raise CompileError(where, f"tool {tool} needs an args list")
    for role, spec in roles.items():
        for tool in spec.get("tools", []):
            if tool not in tools:
                raise CompileError(where, f"role {role} lists unknown tool {tool}")
    for agent, spec in catalog.get("agents", {}).items():
        if spec.get("role") not in roles or not spec.get("token_env"):
            raise CompileError(where, f"agent {agent} needs a known role and a token_env")


def compile_enforce(rules: list[dict], catalog: dict) -> dict:
    """Index every condition by the tool it guards, in clause-number order."""
    checks: dict[str, list[dict]] = {}
    for rule in sorted(rules, key=lambda r: int(r["id"][1:])):
        source = f"{rule['source']['file']}:{rule['source']['line']}"
        for tool in rule["target"]["tools"]:
            for condition in rule["require"]:
                checks.setdefault(tool, []).append(
                    {"rule": rule["id"], "source": source, "subject": rule["subject"]["role"], **condition})
    return {
        "enforce_version": 1,
        "default": "deny",
        "combine": "deny-overrides",
        "agents": {name: {"role": a["role"], "token_env": a["token_env"]}
                   for name, a in catalog.get("agents", {}).items()},
        "roles": {name: r["tools"] for name, r in catalog["roles"].items()},
        "args": {name: t["args"] for name, t in catalog["tools"].items()},
        "checks": checks,
    }
