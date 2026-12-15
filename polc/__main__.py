"""polc: compile English policy clauses into the gateway's enforce.json.

    python3 -m polc compile policies/bank.md --catalog config/catalog.toml --out build/

Writes build/ir.json and build/enforce.json. Same input, same bytes. On any
error it prints file:line and writes nothing.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tomllib
from pathlib import Path

from polc.enforce import check_catalog, compile_enforce
from polc.parse import CompileError, parse


def dump(obj: dict) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def label(path: Path) -> str:
    """The path as it should appear in audit lines: relative, with forward slashes."""
    return Path(os.path.relpath(path)).as_posix()


def build(policy: Path, catalog_path: Path) -> dict[str, str]:
    """Return {file name: content}. Raises CompileError."""
    try:
        catalog = tomllib.loads(catalog_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as err:
        raise CompileError(label(catalog_path), str(err)) from None
    try:
        text = policy.read_text(encoding="utf-8")
    except OSError as err:
        raise CompileError(label(policy), err.strerror or str(err)) from None
    check_catalog(catalog, label(catalog_path))
    rules = parse(text, label(policy), catalog)
    return {"ir.json": dump({"ir_version": 1, "rules": rules}),
            "enforce.json": dump(compile_enforce(rules, catalog))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="polc", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("compile", help="policy file -> ir.json + enforce.json")
    cmd.add_argument("policy", type=Path)
    cmd.add_argument("--catalog", type=Path, default=Path("config/catalog.toml"))
    cmd.add_argument("--out", type=Path, default=Path("build"))
    args = parser.parse_args(argv)

    try:
        files = build(args.policy, args.catalog)
    except CompileError as err:
        print(f"polc: {err}", file=sys.stderr)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        tmp = args.out / f".{name}.tmp"
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, args.out / name)  # atomic: the gateway never sees half a file
    clauses = len(json.loads(files["ir.json"])["rules"])
    print(f"polc: {clauses} clauses -> {label(args.out / 'ir.json')}, {label(args.out / 'enforce.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
