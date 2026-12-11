#!/usr/bin/env python3
"""Self-test for harness/guard.py:  python3 harness/test_guard.py   (stdlib only; uses a temp state dir).

Covers Claude-style payloads (tool_name Bash/Read/Edit/Grep, command string) and Codex-style payloads
(command as argv ["bash","-lc",...], apply_patch bodies). Run it after every change to guard.py
(harness/check.py runs it too).
"""
from __future__ import annotations

import hashlib
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="guardtest-"))
guard.STATE = TMP / "state"
SUB = TMP / "submissions.md"
guard.SUBMISSIONS = [SUB]
AGENT = TMP / "agent.py"
AGENT.write_text("def agent_main(problem_data):\n    return None\n")
SHA12 = hashlib.sha256(AGENT.read_bytes()).hexdigest()[:12]

FAILS = []


def run(payload, tool="claude"):
    try:
        guard.evaluate(payload, tool)
        return "allow"
    except guard.Block:
        return "block"


def bash(cmd, sid="s1"):
    return {"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": sid}


def codex(cmd, sid="c1"):
    return {"tool_name": "Bash", "tool_input": {"command": ["bash", "-lc", cmd]}, "session_id": sid}


def tool(name, sid="s1", **ti):
    return {"tool_name": name, "tool_input": ti, "session_id": sid}


def expect(want, payload, label, flag="claude"):
    got = run(payload, flag)
    if got != want:
        FAILS.append(f"{label}: want {want}, got {got}")


# R1 secrets
expect("block", bash("cat oro/.env"), "R1 cat .env")
expect("block", bash("ls ~/.bittensor/wallets/icdi_oro"), "R1 wallets")
expect("block", tool("Read", file_path="/home/icdi/Documents/ORO/oro/.env"), "R1 Read .env")
expect("block", codex("grep KEY oro/.env.local"), "R1 codex .env.local", "codex")
expect("allow", bash(".venv/bin/python ops/spend.py status"), "R1 .venv is fine")
expect("allow", bash("docker compose --env-file-help"), "R1 env-file word")
# R2 chain / funds
expect("block", bash("btcli subnets register --netuid 15 --wallet-name icdi_oro --hotkey icdi"), "R2 register")
expect("block", bash("COLUMNS=260 btcli stake add --amount 1"), "R2 stake")
expect("block", bash("btcli w transfer --dest x"), "R2 transfer")
expect("block", codex("oro inference connect openrouter --api-key x", "c9"), "R2 inference connect", "codex")
expect("allow", bash("COLUMNS=260 btcli wallet overview --wallet-name icdi_oro --netuid 15"), "R2 overview ok")
# R3 submit gate
expect("block", bash(f"oro submit --agent-name x --agent-file {AGENT} --wallet-name icdi_oro --wallet-hotkey icdi"), "R3 no evidence")
SUB.write_text(f"### gate ... sha256 {SHA12}\n")
SUBMIT = f".venv/bin/oro submit --agent-name x --agent-file {AGENT} --wallet-name icdi_oro --wallet-hotkey icdi"
expect("block", bash(SUBMIT), "R3 evidence but not verified")
SUB.write_text(f"### gate ... sha256 {SHA12}\nVerified-by: claude 2026-12-12 sha256 {SHA12} PASS\n")
expect("block", bash(SUBMIT), "R3 self-verification does not count")
SUB.write_text(f"### gate ... sha256 {SHA12}\nVerified-by: codex 2026-12-12 09:00 UTC sha256 {SHA12} a-e re-checked -> FAIL\n")
expect("block", bash(SUBMIT), "R3 verification FAIL")
SUB.write_text(f"### gate ... sha256 {SHA12}\nVerified-by: codex 2026-12-12 09:00 UTC sha256 {SHA12} a-e re-checked -> PASS\n")
expect("allow", bash(SUBMIT), "R3 verified by codex")
SUB.write_text(f"### gate ... sha256 {SHA12}\nUser-override: {SHA12} 2026-12-12 user: 'submit, no time for review'\n")
expect("allow", bash(SUBMIT), "R3 user override")
expect("block", bash("oro submit --agent-name x --wallet-hotkey icdi"), "R3 no file")
expect("allow", bash("oro pin --wallet-name icdi_oro --wallet-hotkey icdi"), "R3 pin ok")
# R4 upstream read-only
expect("block", tool("Edit", file_path="oro/src/x.py", old_string="a", new_string="b"), "R4 edit oro")
expect("block", bash("echo hi > oro/notes.txt"), "R4 redirect")
expect("block", bash("cp ops/x.py oro/scripts/"), "R4 cp into oro")
expect("block", bash("git -C oro checkout -b mine"), "R4 git checkout")
expect("allow", bash("git -C oro pull --ff-only"), "R4 pull ok")
expect("allow", bash("cp oro/docs/miner-guide.md /tmp/x.md"), "R4 copy out ok")
expect("block", tool("apply_patch", input="*** Begin Patch\n*** Update File: oro/src/a.py\n@@\n-a\n+b\n*** End Patch"), "R4 codex patch", "codex")
# R5 untrusted code
expect("block", bash(".venv/bin/python agents/baselines/venus_v10.py"), "R5 run baseline")
expect("block", bash("python3 -c 'import runpy; runpy.run_path(\"data/code/x.py\")'"), "R5 runpy")
expect("allow", bash(".venv/bin/python ops/static_check.py agents/baselines/venus_v10.py"), "R5 static ok")
# R6 miner lanes (session binding)
expect("allow", tool("Read", sid="L1", file_path="agents/icdi/agent.py"), "R6 bind icdi")
expect("allow", tool("Read", sid="L1", file_path="docs/miners/icdi/design.md"), "R6 same lane")
expect("block", tool("Read", sid="L1", file_path="agents/tosky/v2/agent.py"), "R6 cross lane read")
expect("block", bash("sed -n 1,50p docs/miners/tosky/design.md", sid="L1"), "R6 cross lane bash")
expect("allow", bash(".venv/bin/python ops/similarity.py agents/icdi/agent.py agents/tosky/v2/agent.py", sid="L1"), "R6 metric ok")
expect("allow", bash("bash ops/local_test.sh --agent agents/tosky/v2/agent.py --label t --dry-run", sid="L1"), "R6 runner ok")
expect("block", bash("diff agents/icdi/agent.py agents/tosky/agent.py", sid="L2"), "R6 both in one call")
expect("allow", tool("Edit", sid="L3", file_path="agents/tosky/v2/agent.py", old_string="a", new_string="b"), "R6 bind tosky")
expect("block", tool("apply_patch", sid="L3", input="*** Begin Patch\n*** Update File: agents/icdi/agent.py\n*** End Patch"), "R6 codex patch cross", "claude")
expect("allow", tool("Read", sid="L3", file_path="agents/tests/tosky_hardcap.py"), "R6 tests same lane")
expect("block", tool("Read", sid="L3", file_path="agents/tests/icdi_hardcap.py"), "R6 tests other lane")
expect("block", tool("Grep", sid="L4", pattern="decline", output_mode="content"), "R6 repo-wide content grep")
expect("allow", tool("Grep", sid="L4", pattern="decline", path="ops", output_mode="content"), "R6 scoped grep")
expect("allow", tool("Grep", sid="L4", pattern="decline"), "R6 files_with_matches grep")
expect("allow", bash("git status --short", sid="L5"), "R6 neutral")
# separate tools do not share a session binding
expect("allow", codex("sed -n 1,20p agents/icdi/agent.py", sid="L1"), "R6 codex session independent", "codex")
# R7 harness state
expect("block", bash("rm -rf harness/state/sessions"), "R7 rm state")
expect("block", bash("python3 harness/guard.py unbind"), "R7 unbind")
expect("allow", bash("cat harness/state/guard.log"), "R7 read log ok")
expect("allow", bash("python3 - <<'EOF'\nx = 'harness/state/ is the guard folder'  # a > b\nEOF"), "R7 heredoc mention ok")
# R8 push
expect("block", bash("git push public main"), "R8 git push")
expect("block", codex("git -C . push --force public main"), "R8 codex push", "codex")
expect("allow", bash("python3 harness/publish.py --push"), "R8 publish script ok")
# R9 roles: Codex never writes miner code; it may read it (lane-bound) and write reviews
expect("block", tool("apply_patch", sid="K1", input="*** Begin Patch\n*** Update File: agents/tosky/v2/agent.py\n*** End Patch"), "R9 codex patch agent", "codex")
expect("block", codex("cp /tmp/x.py agents/icdi/agent.py", sid="K2"), "R9 codex cp into agent", "codex")
expect("allow", codex("sed -n 1,40p agents/icdi/agent.py", sid="K2"), "R9 codex read ok", "codex")
expect("allow", tool("apply_patch", sid="K2", input="*** Begin Patch\n*** Add File: docs/miners/icdi/reviews/r1.md\n*** End Patch"), "R9 codex review ok", "codex")
expect("allow", tool("Edit", sid="K3", file_path="agents/tosky/v2/agent.py", old_string="a", new_string="b"), "R9 claude builds ok")
# R10 sign-off lines
expect("block", tool("Edit", sid="K4", file_path="docs/ops/submissions.md", old_string="x", new_string="Verified-by: codex 2026 PASS"), "R10 claude forges codex")
expect("allow", tool("apply_patch", sid="K5", input="*** Begin Patch\n*** Update File: docs/ops/submissions.md\n+Verified-by: codex 2026 sha256 abc PASS\n*** End Patch"), "R10 codex signs", "codex")
expect("allow", tool("Edit", sid="K4", file_path="docs/ops/submissions.md", old_string="x", new_string="User-override: abc 2026 user said ok"), "R10 override ok")
expect("allow", tool("Edit", sid="K4", file_path="harness/README.md", old_string="x", new_string="format: Verified-by: codex ..."), "R10 docs example ok")

if FAILS:
    print("FAIL", len(FAILS))
    for f in FAILS:
        print("  -", f)
    sys.exit(1)
print("guard self-test: all checks passed")
