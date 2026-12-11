#!/usr/bin/env python
"""READ-ONLY chain lookups for SN15 (netuid 15). No wallet files, keys, signing or extrinsics.

  python ops/chain_read.py                 # subnet owner, registration/pruning exposure, hotkey->coldkey
  python ops/chain_read.py --hotkey 5F...  # extra public hotkeys

Endpoint: $ORO_CHAIN_ENDPOINT, else the one the user set in btcli:
wss://bittensor-finney.api.onfinality.io/public-ws.  Output: data/chain_owners.json
Uses async_substrate_interface directly (the full bittensor SDK is not installed in .venv).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from oroapi import ROOT, duck  # noqa: E402

ENDPOINT = os.environ.get("ORO_CHAIN_ENDPOINT", "wss://bittensor-finney.api.onfinality.io/public-ws")
NETUID = 15
OUR_UIDS = {"icdi": 75, "tosky": 131}      # from `btcli wallet overview` (names/UIDs only)


def hotkeys_of_interest(extra):
    con = duck(read_only=True)
    hk = {}
    for name, h, v in con.execute("SELECT agent_name, miner_hotkey, version_number FROM top_history").fetchall():
        hk.setdefault(h, set()).add(f"champion:{name} v{v}")
    for h, n in con.execute("""SELECT miner_hotkey, race_number FROM race_qualifiers
                               WHERE race_number BETWEEN 40 AND 48 AND race_rank <= 10""").fetchall():
        hk.setdefault(h, set()).add(f"top10:r{n}")
    for h, name in con.execute("""SELECT DISTINCT miner_hotkey, agent_name FROM race_qualifiers
                                  WHERE agent_name LIKE 'ORO%'""").fetchall():
        hk.setdefault(h, set()).add(f"name:{name}")
    for h in extra:
        hk.setdefault(h, set()).add("extra")
    con.close()
    return hk


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hotkey", action="append", default=[])
    a = ap.parse_args()
    from async_substrate_interface.sync_substrate import SubstrateInterface
    s = SubstrateInterface(url=ENDPOINT, ss58_format=42, type_registry_preset="substrate-node-template")
    q = lambda fn, params: s.query("SubtensorModule", fn, params).value  # noqa: E731
    out = {"endpoint": ENDPOINT, "netuid": NETUID, "block": s.get_block_number(None)}
    for name in ("SubnetOwner", "SubnetOwnerHotkey", "ImmunityPeriod", "SubnetworkN", "MaxAllowedUids", "Burn"):
        try:
            out[name] = q(name, [NETUID])
        except Exception as e:  # noqa
            out[name] = f"ERR {repr(e)[:100]}"
    keys, regblk = {}, {}
    for k, v in s.query_map("SubtensorModule", "Keys", [NETUID]):
        keys[int(k.value if hasattr(k, "value") else k)] = str(v.value if hasattr(v, "value") else v)
    for k, v in s.query_map("SubtensorModule", "BlockAtRegistration", [NETUID]):
        regblk[int(k.value if hasattr(k, "value") else k)] = int(v.value if hasattr(v, "value") else v)
    emission = list(q("Emission", [NETUID]) or [])
    incentive = list(q("Incentive", [NETUID]) or [])
    last_update = list(q("LastUpdate", [NETUID]) or [])
    out["n_neurons"] = len(keys)
    imm = out["ImmunityPeriod"]
    cur = out["block"]
    out["our_uids"] = {}
    zero_nonimmune = [u for u in keys if (emission[u] if u < len(emission) else 0) == 0 and cur - regblk.get(u, 0) > imm]
    for name, uid in OUR_UIDS.items():
        age = cur - regblk[uid]
        older_zero = sum(1 for u in zero_nonimmune if regblk[u] < regblk[uid])
        out["our_uids"][name] = {
            "uid": uid, "hotkey_ss58": keys[uid], "registered_block": regblk[uid], "age_blocks": age,
            "age_days": round(age * 12 / 86400, 2), "immune": age <= imm,
            "emission": emission[uid] if uid < len(emission) else None,
            "incentive": incentive[uid] if uid < len(incentive) else None,
            "last_update_blocks_ago": cur - last_update[uid] if uid < len(last_update) else None,
            "zero_emission_nonimmune_uids_registered_before_it": older_zero,
            "zero_emission_nonimmune_uids_total": len(zero_nonimmune)}
    owners = {}
    for h, why in hotkeys_of_interest(a.hotkey).items():
        try:
            ck = str(s.query("SubtensorModule", "Owner", [h]).value)
        except Exception as e:  # noqa
            ck = f"ERR {repr(e)[:80]}"
        owners[h] = {"coldkey": ck, "why": sorted(why)}
    out["owners"] = owners
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "chain_owners.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({k: v for k, v in out.items() if k != "owners"}, indent=1, default=str))
    print(f"{len(owners)} hotkeys resolved -> data/chain_owners.json", flush=True)
    try:
        s.close()
    finally:
        os._exit(0)          # the websocket thread otherwise keeps the process alive


if __name__ == "__main__":
    main()
