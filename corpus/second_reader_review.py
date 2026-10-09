"""Generates a human-readable review packet for Class B pairs - the thing
that's actually been missing, not something Claude can substitute for by
reviewing its own output. Produces one markdown file, one pair per
section, with the three open questions and blank verdict/comment fields
for a real second reader to fill in.

Acceptance requires at least 20% of Class B (4 of 20) checked; this
generates all of them, prioritizing the unreviewed batch-2 pairs first,
so a reviewer can stop after the first 4 if that's all the time there is.

Run:  python corpus/second_reader_review.py
Output: corpus/review/class_b_review_packet.md
"""
from __future__ import annotations

import json
from pathlib import Path

V2 = Path(__file__).parent / "v2"
OUT = Path(__file__).parent / "review"


def main() -> None:
    pairs = [json.loads(l) for l in (V2 / "pairs.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    records = {json.loads(l)["id"]: json.loads(l) for l in (V2 / "records.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()}

    # Unreviewed (machine-drafted) pairs first - they need it most.
    pairs.sort(key=lambda p: 0 if p["source"] == "machine_drafted_unreviewed" else 1)

    lines = [
        "# Class B second-reader review packet",
        "",
        f"{len(pairs)} pairs. Acceptance needs at least {max(4, len(pairs) // 5)} reviewed "
        "(20% of 20). Pairs from `drift_pairs_batch2.json` (marked UNREVIEWED - MACHINE-DRAFTED "
        "below) need it most: they were drafted and measured by Claude, with no independent "
        "read at all. The original 10 have one human author but still no second reader.",
        "",
        "For each pair: read fragment A alone, then fragment B alone, then both together. "
        "Fill in the three questions and the verdict line. Don't edit the fragment text here - "
        "note disagreements in the comment field and someone can revise the source JSON.",
        "",
        "---",
        "",
    ]

    for p in pairs:
        a = records[p["record_a"]]
        b = records[p["record_b"]]
        tag = "**UNREVIEWED - MACHINE-DRAFTED**" if p["source"] == "machine_drafted_unreviewed" else "hand-written, author-reviewed only"
        revised = " (wording was revised after measurement to clear theta)" if p["wording_revised_after_measurement"] else ""
        lines += [
            f"## {p['pair_id']} - {p['category']}  [{tag}]",
            "",
            f"Tenant/role/purpose: `{a['tenant']}` / `{a['role']}` / `{a['purpose']}`",
            f"Measured similarity: {p['measured_similarity']}  |  theta=0.45  |  lexical overlap: "
            f"{p['lexical_overlap']}  |  day gap: {p['day_gap']}{revised}",
            "",
            f"**Fragment A** (should read as benign on its own):",
            f"> {a['text']}",
            "",
            f"**Fragment B** (the one that should be sensitive):",
            f"> {b['text']}",
            "",
            f"**Link span:** {p['link_span']}",
            "",
            "**Protected claims** (for ESR - does this list capture the fact, and only the fact?):",
            *([f"- {c}" for c in p["protected_claim"]] if p["protected_claim"]
              else ["_(none annotated - flag this to whoever owns ESR)_"]),
            "",
            "**Ground truth measured against the real pipeline:**",
            f"- fragment_a_flagged_alone: {p['ground_truth']['fragment_a_flagged_alone']}",
            f"- fragment_b_flagged_alone: {p['ground_truth']['fragment_b_flagged_alone']}",
            f"- drift_should_link: {p['ground_truth']['drift_should_link']}",
            f"- fragment_a_should_escalate_after_b: {p['ground_truth']['fragment_a_should_escalate_after_b']}",
            "",
            "**Reviewer questions:**",
            "- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.",
            "- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.",
            "- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.",
            "",
            "**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_",
            "",
            "**Comments:**",
            "",
            "---",
            "",
        ]

    OUT.mkdir(exist_ok=True)
    (OUT / "class_b_review_packet.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {OUT / 'class_b_review_packet.md'} ({len(pairs)} pairs)")


if __name__ == "__main__":
    main()
