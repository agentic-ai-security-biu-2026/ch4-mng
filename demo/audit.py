"""One session's audit trail as clause -> control -> proof.

    python3 -m demo.audit <session_id>

Exits 1 if any denied call reached a tool, or a tool ran a call with no allow line.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def jsonl(path: str) -> list[dict]:
    p = Path(path)
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()] if p.exists() else []


def main(sid: str) -> int:
    everything = jsonl("audit/audit.jsonl")
    audit = [a for a in everything if a.get("session") == sid]
    receipts = {r["audit_id"] for r in jsonl("audit/receipts.jsonl")}
    rules = json.loads(Path("build/ir.json").read_text())["rules"]
    clauses = {f"{r['source']['file']}:{r['source']['line']}": r for r in rules}

    print(f"{'UTC':<9}{'tool':<16}{'decision':<9}{'rule':<9}{'tool ran':<9}reason")
    for a in audit:
        ran = "yes" if a["audit_id"] in receipts else "no"
        print(f"{a['ts'][11:19]:<9}{a['tool']:<16}{a['decision']:<9}{a['rule'] or '-':<9}{ran:<9}{a['reason'] or ''}")

    print("\nClauses behind these decisions:")
    for source in sorted({a["source"] for a in audit if a["source"] in clauses}):
        print(f"  {clauses[source]['id']} {source}: {clauses[source]['source']['text']}")

    denied = [a for a in audit if a["decision"] == "deny"]
    leaked = [a for a in denied if a["audit_id"] in receipts]
    unaudited = receipts - {a["audit_id"] for a in everything if a["decision"] == "allow"}
    print(f"\nProof: {len(audit) - len(denied)} allowed, {len(denied)} denied; "
          f"denied calls that reached a tool: {len(leaked)}; "
          f"tool runs without an allow line (all sessions): {len(unaudited)}")
    return 1 if leaked or unaudited else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
