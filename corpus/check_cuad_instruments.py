"""Checks the 20 template-generated Class C instruments (corpus/v2, source
'generated_from_cuad') against the real pipeline, reusing the exact check
function from run_obligation_pairs.py: flagged at write, ENCRYPTed, still
encrypted mid-term, released after expiry.

Decision rule (same discipline as obligation_pairs.json's own
"did_not_make_it" bucket): an instrument that never gets flagged at write
isn't exercising the obligation lifecycle at all, so it doesn't belong in
the corpus as a Class C item - keep only instruments where
at_write_flagged is True, and report the rest rather than silently drop
them.

Run:  python corpus/check_cuad_instruments.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from run_obligation_pairs import _check_pair  # noqa: E402

V2 = Path(__file__).parent / "v2"


def main() -> None:
    records = {json.loads(l)["id"]: json.loads(l) for l in (V2 / "records.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()}
    instruments = [json.loads(l) for l in (V2 / "instruments.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    generated = [i for i in instruments if i["source_status"] == "generated_from_cuad"]

    tmp_root = Path(tempfile.mkdtemp(prefix="mgl_cuad_check_"))
    kept, dropped = [], []

    print(f"{'instrument_id':<18} {'flagged':<9} {'action':<10} {'mid-term enc':<14} {'released':<10}")
    for inst in generated:
        rid = inst["governed_record_ids"][0]
        rec = records[rid]
        pair = {"pair_id": inst["instrument_id"], "text": rec["text"], "tenant_id": rec["tenant"],
                "role": rec["role"], "purpose": rec["purpose"], "expiry_days": inst["expiry_day"]}
        actual = _check_pair(pair, tmp_root)
        print(f"{inst['instrument_id']:<18} {str(actual['at_write_flagged']):<9} "
              f"{str(actual['at_write_action']):<10} {str(actual['still_encrypted_mid_term']):<14} "
              f"{str(actual['released_after_expiry']):<10}")
        (kept if actual["at_write_flagged"] else dropped).append(inst["instrument_id"])

    print(f"\n{len(generated)} checked. Keep ({len(kept)}): {kept}")
    print(f"Drop - never flagged at write ({len(dropped)}): {dropped}")


if __name__ == "__main__":
    main()
