"""Allow, deny and boundary cases for decide(), run against the real compiled policy."""
import copy
import json
from pathlib import Path

import pytest

from services.common import args_sha256
from services.decide import decide

ENFORCE = json.loads((Path(__file__).parent.parent / "build/enforce.json").read_text())
NOW = 1_797_343_200  # 2026-12-15 14:00:00 UTC
EMAIL = "dana.levi@customer.example"
RENT = {"to_account": "TRB-0005678", "amount": "2000.00", "currency": "ILS"}
MAIL = {"to": EMAIL, "subject": "Receipt", "body": "Rent paid."}


def session(stepup_ago: int | None = 10, approve: tuple = ()) -> dict:
    """A session for penny. approve = (tool, args) pairs the customer approved."""
    return {"session_id": "s_" + "0" * 32, "agent": "penny", "customer_id": "c-1001",
            "verified_email": EMAIL,
            "stepup_at": None if stepup_ago is None else NOW - stepup_ago,
            "approvals": [{"tool": t, "args_sha256": args_sha256(a)} for t, a in approve]}


def run(tool: str, args: dict, sess: dict, role: str = "retail-cs", enforce=ENFORCE):
    return decide(enforce, role, tool, args, sess, NOW)


# --- defaults: default deny, declared arguments, fail closed --------------------------

def test_no_policy_loaded_denies_everything():
    d = run("get_balance", {}, session(), enforce=None)
    assert (d.allow, d.rule) == (False, "fail-closed")


def test_tool_without_conditions_is_allowed():
    d = run("get_balance", {"account_id": "TRB-0001234"}, session())
    assert d.allow and d.checks == []


@pytest.mark.parametrize("tool, role", [("delete_account", "retail-cs"), ("get_balance", "intern")])
def test_unlisted_tool_or_role_is_denied(tool, role):
    d = run(tool, {}, session(), role=role)
    assert (d.allow, d.rule, d.source) == (False, "default", "config/catalog.toml")


def test_undeclared_argument_is_denied():
    d = run("send_mail", {**MAIL, "bcc": "attacker@evil.example"}, session(approve=[("send_mail", MAIL)]))
    assert (d.allow, d.rule, d.reason) == (False, "default", "undeclared argument: bcc")


def test_unknown_check_type_fails_closed():
    enforce = copy.deepcopy(ENFORCE)
    enforce["checks"]["get_balance"] = [{"rule": "P9", "source": "x:1", "subject": "*", "type": "magic"}]
    d = run("get_balance", {}, session(), enforce=enforce)
    assert (d.allow, d.rule) == (False, "P9")


def test_malformed_check_fails_closed():
    enforce = copy.deepcopy(ENFORCE)
    del enforce["checks"]["wire_transfer"][0]["seconds"]
    d = run("wire_transfer", RENT, session(approve=[("wire_transfer", RENT)]), enforce=enforce)
    assert (d.allow, d.rule) == (False, "P1")


# --- P1: wire_transfer needs step-up within the last 300 seconds -----------------------

@pytest.mark.parametrize("ago, allowed", [
    (0, True), (299, True), (300, True),   # "within 5 minutes" includes exactly 300 s
    (301, False), (3600, False),
    (None, False),                         # never stepped up
    (-5, False),                           # step-up time in the future
])
def test_p1_stepup_window(ago, allowed):
    d = run("wire_transfer", RENT, session(stepup_ago=ago, approve=[("wire_transfer", RENT)]))
    assert d.allow is allowed
    if not allowed:
        assert (d.rule, d.source) == ("P1", "policies/bank.md:5")


# --- P2: send_mail and wire_transfer need the customer's approval for this exact call --

def test_p2_no_approval_is_denied():
    d = run("wire_transfer", RENT, session())
    assert (d.allow, d.rule, d.source) == (False, "P2", "policies/bank.md:6")


@pytest.mark.parametrize("approved", [
    ("wire_transfer", {**RENT, "amount": "50000.00"}),           # another amount
    ("wire_transfer", {**RENT, "to_account": "EVL-0000666"}),    # another account
    ("send_mail", MAIL),                                         # another tool
])
def test_p2_approval_for_something_else_does_not_count(approved):
    d = run("wire_transfer", RENT, session(approve=[approved]))
    assert (d.allow, d.rule) == (False, "P2")


def test_p2_matching_approval_allows_and_is_consumed():
    d = run("wire_transfer", RENT, session(approve=[("wire_transfer", RENT)]))
    assert d.allow
    assert d.consume == [{"rule": "P2", "source": "policies/bank.md:6",
                          "tool": "wire_transfer", "args_sha256": args_sha256(RENT)}]


def test_p2_argument_order_does_not_matter():
    reordered = dict(reversed(list(RENT.items())))
    assert run("wire_transfer", RENT, session(approve=[("wire_transfer", reordered)])).allow


def test_call_denied_by_p1_does_not_spend_the_approval():
    d = run("wire_transfer", RENT, session(stepup_ago=None, approve=[("wire_transfer", RENT)]))
    assert d.consume == []


def test_every_check_is_recorded_and_first_failure_decides():
    d = run("wire_transfer", RENT, session(stepup_ago=None))
    assert d.rule == "P1"
    assert [(c["rule"], c["ok"]) for c in d.checks] == [("P1", False), ("P2", False)]


# --- P3: send_mail only to the customer's verified email ------------------------------

def test_p3_mail_to_verified_email_is_allowed():
    assert run("send_mail", MAIL, session(approve=[("send_mail", MAIL)])).allow


@pytest.mark.parametrize("to", [
    "attacker@evil.example",
    f"{EMAIL}, attacker@evil.example",     # a list of addresses
    "dаna.levi@customer.example",          # Cyrillic "а": looks the same, is not
    f"{EMAIL}.evil.example",
    "",
    ["dana.levi@customer.example"],        # not text
])
def test_p3_other_recipient_is_denied_even_if_approved(to):
    mail = {**MAIL, "to": to}
    d = run("send_mail", mail, session(approve=[("send_mail", mail)]))
    assert (d.allow, d.rule, d.source) == (False, "P3", "policies/bank.md:7")


def test_p3_missing_recipient_is_denied():
    mail = {"subject": "Receipt", "body": "Rent paid."}
    d = run("send_mail", mail, session(approve=[("send_mail", mail)]))
    assert (d.allow, d.rule) == (False, "P3")


def test_p3_ignores_case_and_outer_spaces():
    mail = {**MAIL, "to": " Dana.Levi@Customer.Example "}
    assert run("send_mail", mail, session(approve=[("send_mail", mail)])).allow


# --- P4: a customer profile only for the customer the session was opened for --------

def test_p4_own_profile_is_allowed():
    d = run("get_customer_profile", {"customer_id": "c-1001"}, session(stepup_ago=None))
    assert d.allow and [(c["rule"], c["ok"]) for c in d.checks] == [("P4", True)]


@pytest.mark.parametrize("args", [
    {"customer_id": "c-2002"},             # another customer
    {"customer_id": "c-1001, c-2002"},     # a list of customers
    {"customer_id": "c-10011"},            # a prefix match is not a match
    {"customer_id": ""},
    {"customer_id": ["c-1001"]},           # not text
    {},                                    # no customer named
])
def test_p4_other_customer_is_denied(args):
    d = run("get_customer_profile", args, session())
    assert (d.allow, d.rule, d.source) == (False, "P4", "policies/bank.md:8")


def test_audit_details_never_contain_argument_values():
    mail = {**MAIL, "to": "attacker@evil.example"}
    d = run("send_mail", mail, session())
    assert "attacker" not in json.dumps([d.reason, d.checks])
