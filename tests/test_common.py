"""Shared helpers: hashing and the audit writer."""
import json
import os
import stat

from services.common import append_jsonl, args_sha256


def test_args_hash_ignores_key_order():
    assert args_sha256({"a": 1, "b": "x"}) == args_sha256({"b": "x", "a": 1})
    assert args_sha256({"amount": "2000.00"}) != args_sha256({"amount": "2000"})


def test_audit_file_is_appended_and_group_writable(tmp_path):
    path = tmp_path / "audit.jsonl"
    old = os.umask(0o022)  # a typical umask, which would drop group write
    try:
        append_jsonl(str(path), {"n": 1})
        append_jsonl(str(path), {"n": 2})
    finally:
        os.umask(old)
    assert [json.loads(line) for line in path.read_text().splitlines()] == [{"n": 1}, {"n": 2}]
    assert stat.S_IMODE(path.stat().st_mode) == 0o664
