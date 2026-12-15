"""Policy text -> IR rules. Offline: a small controlled-English grammar, no LLM.

Only lines of the form `- P<n>: <sentence>` are clauses. Each clause must match
one template in full, and every tool, argument and audience it names must exist
in the catalog. Anything else stops the build: a clause is never skipped,
because a skipped "must not" would silently allow.
"""
from __future__ import annotations

import re


class CompileError(Exception):
    def __init__(self, where: str, message: str) -> None:
        super().__init__(f"{where}: {message}")


CLAUSE = re.compile(r"- (P\d+): (.+)")
LOOKS_LIKE_CLAUSE = re.compile(r"\s*[-*]\s*P\d")
TOOL = r"`[a-z_]+`"
TOOLS = rf"{TOOL}(?:(?:, | and ){TOOL})*"
SUBJECT = r"(?P<subject>Agents(?: serving (?P<audience>[a-z ]+?))?)"
UNIT_SECONDS = {"second": 1, "minute": 60, "hour": 3600}

TEMPLATES = {
    "stepup": rf"{SUBJECT} must not call the (?P<tools>{TOOLS}) tools? unless the session has "
              r"completed step-up authentication within the last (?P<n>\d+) (?P<unit>second|minute|hour)s?\.",
    "approval": rf"(?P<tools>{TOOLS}) requires? an explicit human approval token on the session "
                r"before execution\.",
    "recipient": rf"{SUBJECT} must not call (?P<tools>{TOOL}) with a recipient other than the "
                 r"customer's verified email address on file\.",
    "customer": rf"{SUBJECT} must not call (?P<tools>{TOOL}) for any customer other than the "
                r"customer in the current session\.",
}
TEMPLATES = {kind: re.compile(pattern, re.IGNORECASE) for kind, pattern in TEMPLATES.items()}


def parse(text: str, file: str, catalog: dict) -> list[dict]:
    rules, seen = [], set()
    for number, line in enumerate(text.splitlines(), start=1):
        where = f"{file}:{number}"
        clause = CLAUSE.fullmatch(line.rstrip())
        if not clause:
            if LOOKS_LIKE_CLAUSE.match(line):
                raise CompileError(where, "looks like a clause but is not '- P<n>: <sentence>'")
            continue
        rule_id, sentence = clause[1], clause[2].strip()
        if rule_id in seen:
            raise CompileError(where, f"duplicate clause id {rule_id}")
        seen.add(rule_id)
        rule = {"id": rule_id, "source": {"file": file, "line": number, "text": sentence}}
        rules.append(rule | translate(sentence, catalog, where))
    if not rules:
        raise CompileError(file, "no clauses found")
    return rules


def translate(sentence: str, catalog: dict, where: str) -> dict:
    for kind, template in TEMPLATES.items():
        m = template.fullmatch(sentence)
        if m:
            break
    else:
        raise CompileError(where, f'no template matches: "{sentence}"')

    tools = re.findall(r"`([^`]+)`", m["tools"])
    for tool in tools:
        if tool not in catalog["tools"]:
            raise CompileError(where, f"unknown tool `{tool}`")
    role, notes = subject(m, catalog, where)

    if kind == "stepup":
        require = [{"type": "stepup_within", "seconds": int(m["n"]) * UNIT_SECONDS[m["unit"].lower()]}]
    elif kind == "approval":
        require = [{"type": "approval", "bind": "session+tool+args", "single_use": True}]
        notes.append("bound to the exact tool and arguments and usable once: stricter than the text, "
                     "so one approval cannot cover another amount, account or call")
    elif kind == "recipient":
        arg = catalog_arg(tools[0], "recipient_arg", catalog, where)
        require = [{"type": "arg_equals_session", "arg": arg, "session_field": "verified_email"}]
        notes += [f"'recipient' = the tool's recipient_arg in the catalog (`{arg}`)",
                  "'verified email address on file' = session field verified_email",
                  "exactly one address; a list of addresses is denied"]
    else:  # customer
        arg = catalog_arg(tools[0], "customer_arg", catalog, where)
        require = [{"type": "arg_equals_session", "arg": arg, "session_field": "customer_id"}]
        notes += [f"'customer' = the tool's customer_arg in the catalog (`{arg}`)",
                  "'the customer in the current session' = session field customer_id, "
                  "set by the bank's app when it opens the session; the agent cannot change it"]
    return {"subject": {"role": role}, "target": {"tools": tools}, "require": require, "notes": notes}


def catalog_arg(tool: str, key: str, catalog: dict, where: str) -> str:
    """The argument the catalog names for a role in the sentence, e.g. recipient_arg = "to"."""
    arg = catalog["tools"][tool].get(key)
    if not arg:
        raise CompileError(where, f"`{tool}` has no {key} in the catalog")
    return arg


def subject(m: re.Match, catalog: dict, where: str) -> tuple[str, list[str]]:
    """'Agents' binds every role; 'Agents serving <audience>' binds the role that serves it."""
    audience = m.groupdict().get("audience")
    if not audience:
        return "*", []
    for role, spec in catalog["roles"].items():
        if spec.get("serves", "").lower() == audience.lower():
            return role, [f"'{m['subject'].lower()}' = role {role}"]
    raise CompileError(where, f"unknown audience '{audience}': no role in the catalog serves it")
