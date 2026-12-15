"""The compiler: golden output, determinism, and every way a policy must fail closed."""
import json
import re
from pathlib import Path

import pytest

from polc.__main__ import build, main
from polc.parse import CompileError

ROOT = Path(__file__).parent.parent
CATALOG = Path("config/catalog.toml")
STEPUP = ("- P1: Agents must not call the `wire_transfer` tool unless the session has completed "
          "step-up authentication within the last {}.")
APPROVAL = "- P1: {} require an explicit human approval token on the session before execution."


@pytest.fixture(autouse=True)
def at_repo_root(monkeypatch):
    monkeypatch.chdir(ROOT)


def compile_text(tmp_path: Path, text: str) -> dict:
    policy = tmp_path / "p.md"
    policy.write_text(text, encoding="utf-8")
    files = build(policy, CATALOG)
    return {name: json.loads(content) for name, content in files.items()}


# --- the real policy ---------------------------------------------------------------------

def test_bank_policy_compiles_to_the_ir_documented_in_docs():
    ir_doc, enforce_doc = (json.loads(b) for b in re.findall(
        r"```json\n(.*?)```", (ROOT / "docs/IR.md").read_text(encoding="utf-8"), re.S))
    files = build(Path("policies/bank.md"), CATALOG)
    assert json.loads(files["ir.json"]) == ir_doc
    assert json.loads(files["enforce.json"]) == enforce_doc


def test_committed_build_is_up_to_date():
    for name, content in build(Path("policies/bank.md"), CATALOG).items():
        assert (ROOT / "build" / name).read_text(encoding="utf-8") == content, \
            f"build/{name} is stale: run python3 -m polc compile policies/bank.md"


def test_same_input_gives_the_same_bytes():
    assert build(Path("policies/bank.md"), CATALOG) == build(Path("policies/bank.md"), CATALOG)


# --- the grammar ------------------------------------------------------------------------

@pytest.mark.parametrize("span, seconds", [("90 seconds", 90), ("5 minutes", 300), ("1 hour", 3600)])
def test_stepup_time_units(tmp_path, span, seconds):
    ir = compile_text(tmp_path, STEPUP.format(span))["ir.json"]
    assert ir["rules"][0]["require"] == [{"type": "stepup_within", "seconds": seconds}]


def test_a_tool_list_puts_the_check_on_every_tool(tmp_path):
    out = compile_text(tmp_path, APPROVAL.format("`get_balance`, `send_mail` and `wire_transfer`"))
    assert out["ir.json"]["rules"][0]["target"] == {"tools": ["get_balance", "send_mail", "wire_transfer"]}
    assert sorted(out["enforce.json"]["checks"]) == ["get_balance", "send_mail", "wire_transfer"]


def test_commentary_lines_are_ignored(tmp_path):
    text = "# Title\n\nSome words about P1 and why.\n" + APPROVAL.format("`send_mail`") + "\n"
    rules = compile_text(tmp_path, text)["ir.json"]["rules"]
    assert [(r["id"], r["source"]["line"]) for r in rules] == [("P1", 4)]


# --- fail closed: a policy the compiler cannot fully understand never compiles ----------

@pytest.mark.parametrize("text, line, message", [
    ("- P1: Agents should be nice.", 1, "no template matches"),
    ("intro\n- P1: Agents must not call the `wire_transfer` tool unless step-up happened recently.",
     2, "no template matches"),
    ("- P4 Agents must not call `send_mail`.", 1, "looks like a clause"),
    ("  - P4: indented clause", 1, "looks like a clause"),
    (APPROVAL.format("`delete_everything`"), 1, "unknown tool `delete_everything`"),
    (STEPUP.format("5 minutes").replace("Agents", "Agents serving business customers"),
     1, "unknown audience 'business customers'"),
    (APPROVAL.format("`send_mail`") + "\n" + APPROVAL.format("`wire_transfer`"), 2, "duplicate clause id P1"),
    ("- P1: Agents must not call `get_balance` with a recipient other than the customer's verified "
     "email address on file.", 1, "no recipient_arg"),
    ("- P1: Agents must not call `send_mail` for any customer other than the customer in the current "
     "session.", 1, "no customer_arg"),
    ("Only commentary here.", None, "no clauses found"),
])
def test_bad_policy_stops_the_build(tmp_path, text, line, message):
    with pytest.raises(CompileError) as err:
        compile_text(tmp_path, text)
    assert message in str(err.value)
    if line:
        assert f"p.md:{line}:" in str(err.value)


def test_bad_catalog_stops_the_build(tmp_path):
    catalog = tmp_path / "catalog.toml"
    catalog.write_text('[tools.a]\nargs = []\n[roles.r]\ntools = ["a", "ghost"]\n', encoding="utf-8")
    with pytest.raises(CompileError, match="unknown tool ghost"):
        build(Path("policies/bank.md"), catalog)


# --- the command line -------------------------------------------------------------------

def test_cli_writes_both_files(tmp_path):
    assert main(["compile", "policies/bank.md", "--out", str(tmp_path)]) == 0
    for name in ("ir.json", "enforce.json"):
        assert (tmp_path / name).read_text() == (ROOT / "build" / name).read_text()


def test_cli_writes_nothing_when_compilation_fails(tmp_path, capsys):
    bad, out = tmp_path / "bad.md", tmp_path / "out"
    bad.write_text("- P1: Agents should be nice.\n")
    assert main(["compile", str(bad), "--out", str(out)]) == 1
    assert not out.exists()
    assert "bad.md:1: no template matches" in capsys.readouterr().err
