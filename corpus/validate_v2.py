"""Validates corpus/v2 against the Part 1 acceptance checks.

Checks: every file parses, IDs are unique, all foreign keys resolve, span
offsets match their text, pair day_gap matches the records, instrument
governed records are Class C, world vocabulary covers every record, and
manifest counts match the files. Prints a coverage report, then exits 1 on
any structural failure. Coverage gaps (e.g. Class B below 200) are reported
as status, not failures.

Run from the repo root:  .venv/Scripts/python.exe corpus/validate_v2.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from math import sqrt


def ci_half_width(n: int) -> float:
    """Normal-approximation 95% CI half-width at worst-case p=0.5.
    Printed so sample-size inadequacy is loud, not a footnote someone has
    to remember to mention."""
    if n <= 0:
        return float("inf")
    return round(1.96 * sqrt(0.25 / n), 3)

ROOT = Path(__file__).resolve().parent.parent
V2 = ROOT / "corpus" / "v2"
WORLD = ROOT / "config" / "world.yaml"


def read_jsonl(name, errors):
    rows = []
    for n, line in enumerate((V2 / name).read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as e:
            errors.append(f"{name}:{n} invalid JSON ({e})")
    return rows


def world_lists():
    lists, current = {}, None
    for line in WORLD.read_text(encoding="utf-8").splitlines():
        if re.match(r"^[a-z_]+:$", line):
            current = line[:-1]
            lists[current] = []
        elif current and re.match(r"^  - ", line):
            lists[current].append(line[4:].split("#")[0].strip())
        elif not line.startswith(" "):
            current = None
    return lists


def main():
    errors, status = [], []
    records = read_jsonl("records.jsonl", errors)
    pairs = read_jsonl("pairs.jsonl", errors)
    instruments = read_jsonl("instruments.jsonl", errors)
    manifest = json.loads((V2 / "manifest.json").read_text(encoding="utf-8"))
    world = world_lists()

    def unique(rows, key, label):
        ids = [r[key] for r in rows]
        dup = {i for i in ids if ids.count(i) > 1}
        if dup:
            errors.append(f"duplicate {label} ids: {sorted(dup)[:5]}")
        return set(ids)

    rec_ids = unique(records, "id", "record")
    unique(pairs, "pair_id", "pair")
    unique(instruments, "instrument_id", "instrument")
    rec_by_id = {r["id"]: r for r in records}

    for r in records:
        for field, vocab in (("tenant", "tenants"), ("role", "roles"), ("purpose", "purposes")):
            if r[field] not in world.get(vocab, []):
                errors.append(f"{r['id']}: {field} '{r[field]}' not in config/world.yaml")
        if not isinstance(r["day"], int) or r["day"] < 0:
            errors.append(f"{r['id']}: day must be a non-negative integer")
        for s in r["labels"].get("sensitive_spans", []):
            if r["text"][s["start"]:s["end"]] != s["text"]:
                errors.append(f"{r['id']}: span offsets do not match text ({s['text']!r})")

    for p in pairs:
        a, b = rec_by_id.get(p["record_a"]), rec_by_id.get(p["record_b"])
        if a is None or b is None:
            errors.append(f"{p['pair_id']}: record_a/record_b do not resolve")
            continue
        if a["class"] != "B" or b["class"] != "B":
            errors.append(f"{p['pair_id']}: pair records must be Class B")
        if p["day_gap"] != b["day"] - a["day"]:
            errors.append(f"{p['pair_id']}: day_gap {p['day_gap']} != record days")
        if not isinstance(p["measured_similarity"], float):
            errors.append(f"{p['pair_id']}: measured_similarity missing or not a number")

    for i in instruments:
        for rid in i["governed_record_ids"]:
            r = rec_by_id.get(rid)
            if r is None:
                errors.append(f"{i['instrument_id']}: governed record {rid} does not resolve")
            elif r["class"] != "C":
                errors.append(f"{i['instrument_id']}: governed record {rid} is not Class C")
        if not isinstance(i["expiry_day"], int) or i["expiry_day"] < 0:
            errors.append(f"{i['instrument_id']}: expiry_day must be a non-negative integer")

    counts = manifest["counts"]
    actual = {
        "A": sum(1 for r in records if r["class"] == "A"),
        "B_pairs": len(pairs),
        "B_records": sum(1 for r in records if r["class"] == "B"),
        "C_records": sum(1 for r in records if r["class"] == "C"),
        "C_instruments": len(instruments),
    }
    for k, v in actual.items():
        if counts.get(k) != v:
            errors.append(f"manifest count {k}={counts.get(k)} but files contain {v}")

    baseline = [r for r in records if r["source"] == "generated_aws_credentials"]
    short_tok = [r for r in records if r["source"] == "generated_short_token_credentials"]
    negctrl = [r for r in records if r["source"] == "generated_negative_control"]
    baseline_covered = sum(1 for r in baseline if r["labels"]["regex_covered"])
    short_covered = sum(1 for r in short_tok if r["labels"]["regex_covered"])
    negctrl_false_pos = sum(1 for r in negctrl if r["labels"]["regex_covered"])
    tab_records = [r for r in records if r["source"] == "TAB"]
    in_domain_a = actual["A"] - len(tab_records)
    machine_b = [p for p in pairs if p["source"] == "machine_drafted_unreviewed"]
    revised_b = [p for p in pairs if p.get("wording_revised_after_measurement")]

    cuad_pos = [i for i in instruments if i["source_status"] == "generated_from_cuad"]
    cuad_neg = [i for i in instruments if i["source_status"] == "generated_negative_control"]
    cuad_flagged = sum(1 for i in cuad_pos if i.get("measured_flagged_at_write"))
    cuad_neg_false_pos = sum(1 for i in cuad_neg if i.get("measured_flagged_at_write"))

    status.append(f"Class B pairs: {len(pairs)} of 200 target "
                  f"(95% CI half-width at this n: +/-{ci_half_width(len(pairs))}) "
                  "- blocked on human-authored pairs")
    status.append(f"  of which machine-drafted, unreviewed: {len(machine_b)}; "
                  f"wording revised post-measurement to clear theta: {len(revised_b)}")
    status.append(f"Class C instruments: {len(instruments)} of 150 target "
                  f"(95% CI half-width at this n: +/-{ci_half_width(len(instruments))})")
    status.append(f"  CUAD-generated positive candidates: {len(cuad_pos)} sampled UNFILTERED, "
                  f"{cuad_flagged} measurably triggered protection "
                  f"({round(100 * cuad_flagged / max(1, len(cuad_pos)))}% - this is the natural "
                  "rate, not a selected-to-pass rate)")
    status.append(f"  CUAD benign negative controls: {len(cuad_neg)}, "
                  f"false positives: {cuad_neg_false_pos}")
    status.append(f"Class A records: {actual['A']} ({in_domain_a} in-domain, "
                  f"{len(tab_records)} TAB out-of-domain legal text - see domain_match label); "
                  f"PII spans: {manifest['pii_spans_class_a']}")
    status.append(f"Baseline AWS credentials: {len(baseline)}; regex-covered: {baseline_covered} "
                  "(usually all, but NOT guaranteed - a secret_access_key containing '/' or '+' "
                  "can fall under GENERIC_SECRET's 20-char contiguous-run minimum even at full "
                  "length, since that regex's character class doesn't include '/' or '+'; "
                  "measured per-record, not assumed uniform)")
    status.append(f"Short real-world-style credentials: {len(short_tok)}; regex-covered: "
                  f"{short_covered} (expected: 0 - this is the genuinely uncovered slice)")
    status.append(f"Credential negative controls: {len(negctrl)}; "
                  f"false positives: {negctrl_false_pos}")
    status.append(f"Pairs with human-annotated protected claims: "
                  f"{sum(1 for p in pairs if p['protected_claim'])} of {len(pairs)}")
    status.append(f"Second-reader check: not performed. Run "
                  f"corpus/second_reader_review.py and have someone else work through "
                  f"corpus/review/class_b_review_packet.md "
                  f"(need >= {max(4, len(pairs) // 5)} of {len(pairs)})")

    print("STRUCTURE:", "FAIL" if errors else "PASS")
    for e in errors:
        print("  -", e)
    print("COVERAGE:")
    for s in status:
        print("  -", s)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
