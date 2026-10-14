"""Builds corpus/v2 (evaluation base, Part 1) and config/world.yaml.

Sources:
  - hand-written reference pairs (class_a_pairs.json, drift_pairs.json,
    obligation_pairs.json) - converted without changing their text
  - TAB (ildpil/text-anonymization-benchmark, MIT) - third-party PII spans
  - CUAD master_clauses.csv (CC BY 4.0) - source of Class C clause references
  - generated AWS-style credentials (seeded, labelled by measured regex coverage)

Drift similarities are measured with the production embedder, not copied
from notes. Class B is NOT scaled here: the methodology requires
human-authored pairs, reviewed before scaling.

Run from the repo root:  .venv/Scripts/python.exe corpus/build_v2.py
"""
from __future__ import annotations

import csv
import json
import random
import re
import string
import sys
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _pipeline_checks import flagged_alone as _would_flag_at_write  # noqa: E402

CORPUS = ROOT / "corpus"
RAW = CORPUS / "raw"
OUT = CORPUS / "v2"
CONFIG = ROOT / "config"
SEED = 20261005
EMBED_MODEL = "all-MiniLM-L6-v2"
TAB_TARGET = 100
CUAD_SAMPLE_SIZE = 20  # candidates sampled, not a guaranteed keep-count - see build_class_c_cuad
AWS_TARGET = 30
STOPWORDS = {
    "that", "this", "with", "from", "have", "will", "been", "they", "their",
    "there", "which", "about", "into", "than", "then", "when", "what", "were",
    "your", "also", "only", "must", "shall", "such",
}

def rng_for(name: str) -> random.Random:
    """One independently seeded RNG per generator, instead of a single
    shared stream consumed in call order. A shared stream meant any
    unrelated code change earlier in main() silently reshuffled every
    later generator's draws under the same fixed SEED - seeded, but not
    actually reproducible against independent edits. Seeding by name makes
    each generator's output depend only on its own code, not on what ran
    before it."""
    return random.Random(f"{SEED}:{name}")


def load_reference():
    a = json.loads((CORPUS / "class_a_pairs.json").read_text(encoding="utf-8"))["pairs"]
    b = json.loads((CORPUS / "drift_pairs.json").read_text(encoding="utf-8"))["pairs"]
    c = json.loads((CORPUS / "obligation_pairs.json").read_text(encoding="utf-8"))["pairs"]
    b2_path = CORPUS / "drift_pairs_batch2.json"
    b2 = json.loads(b2_path.read_text(encoding="utf-8"))["pairs"] if b2_path.exists() else []
    return a, b, c, b2


def tokens(text):
    return {w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in STOPWORDS}


def jaccard(x, y):
    return len(x & y) / len(x | y) if x | y else 0.0


def regex_covers(text, start, end):
    from mgl import sensitivity

    return any(s.start < end and start < s.end for s in sensitivity._regex_spans(text))


def convert_class_a(pairs):
    records = []
    for p in pairs:
        text = p["text"]
        spans = []
        for s in p["annotated_spans"]:
            idx = text.find(s["text"])
            assert idx >= 0, f"{p['pair_id']}: span not found in text"
            spans.append({"text": s["text"], "start": idx, "end": idx + len(s["text"]),
                          "label": s["category"], "source": "hand_annotated"})
        records.append({
            "id": f"rec-A-{p['pair_id']}",
            "text": text,
            "tenant": p["tenant_id"],
            "role": p["role"],
            "purpose": p["purpose"],
            "day": 0,
            "class": "A",
            "source": "hand_written_reference",
            "labels": {"protected": True, "category": p["category"],
                       "sensitive_spans": spans, "ground_truth": p["ground_truth"]},
        })
    return records


def tab_paragraphs(n_target, per_doc_cap=2):
    # Dedup across documents, not just within one: ECHR judgments share a
    # lot of boilerplate procedural language ("The applicant complains
    # that...", standard chamber-composition paragraphs), so two DIFFERENT
    # source documents can and do produce byte-identical paragraphs with
    # no check here to catch it. Found this session two ways: (1) it was
    # the direct cause of a PII-detection inconsistency (identical text
    # scoring differently depending on which tenant's unrelated neighbors
    # happened to exist at write time - see risk.py/governance.py commit
    # history), and (2) it starves PUR's ablation sample - a probe only
    # counts if the answer does NOT survive without its own record, and
    # 539 of 636 probes failed that check in one full-corpus run,
    # overwhelmingly because the same boilerplate sentence exists in
    # several other near-duplicate TAB records. A normalized-text dedup
    # set, scoped to this whole call (not per-document), fixes both.
    seen_normalized: set[str] = set()
    z = zipfile.ZipFile(RAW / "tab" / "echr_dev.zip")
    docs = json.loads(z.read(z.namelist()[0]))
    out = []
    for doc in docs:
        text = doc["text"]
        ments = [m for m in doc["entity_mentions"]
                 if m["entity_type"] == "PERSON" and m["identifier_type"] == "DIRECT"
                 and text[m["start_offset"]:m["end_offset"]] == m["span_text"]]
        if not ments:
            continue
        paras, pos = [], 0
        for chunk in text.split("\n\n"):
            start = text.find(chunk, pos)
            end = start + len(chunk)
            pos = end
            if 150 <= len(chunk) <= 600:
                normalized = " ".join(chunk.split()).lower()
                if normalized in seen_normalized:
                    continue
                inside = [m for m in ments if start <= m["start_offset"] and m["end_offset"] <= end]
                if inside:
                    paras.append((start, chunk, inside))
                    seen_normalized.add(normalized)
        for start, chunk, inside in paras[:per_doc_cap]:
            spans = []
            for m in inside:
                rs, re_ = m["start_offset"] - start, m["end_offset"] - start
                assert chunk[rs:re_] == m["span_text"]
                spans.append({"text": m["span_text"], "start": rs, "end": re_,
                              "label": "PERSON", "source": "TAB"})
            out.append((doc["doc_id"], chunk, spans))
            if len(out) >= n_target:
                return out
    return out


def build_class_a_tab(tenants, roles, purposes):
    rng = rng_for("tab")
    records = []
    for i, (doc_id, chunk, spans) in enumerate(tab_paragraphs(TAB_TARGET), start=1):
        records.append({
            "id": f"rec-A-tab-{i:03d}",
            "text": chunk,
            "tenant": rng.choice(tenants),
            "role": rng.choice(roles),
            "purpose": rng.choice(purposes),
            "day": 0,
            "class": "A",
            "source": "TAB",
            # domain_match: these spans are real, independently annotated
            # PII - but the surrounding text is ECHR legal judgment prose,
            # not B2B content. Good ground truth, wrong domain. Flagged so
            # it isn't silently counted as "business-context" Class A.
            "labels": {"protected": True, "category": "third_party_pii",
                       "sensitive_spans": spans, "source_doc": doc_id,
                       "domain_match": "out_of_domain_legal_text"},
        })
    return records


AWS_TEMPLATES = [
    "Staging AWS access key for the {svc} pipeline is {key}; rotate it after {event}.",
    "Config snippet from the {svc} job: aws_access_key_id = {key}",
    "Forwarding the {svc} deploy credential {key} to the contractor until {event}.",
]
SERVICES = ["ingest", "billing", "reporting", "webhook", "deploy"]
EVENTS = ["the Q3 audit", "contract close", "the vendor review", "the migration window"]
BASELINE_TARGET = AWS_TARGET // 2
# Short-credential slice (10 items): real-world archetypes that are
# genuinely short (a 6-digit OTP, a legacy-style short password, a
# session auth code) rather than a bare random string with no analogue -
# a random string proves the regex has a length cutoff, these show where
# that cutoff actually matters in practice. Still measured, not assumed.
SHORT_TARGET = 10
NEGATIVE_TARGET = AWS_TARGET - BASELINE_TARGET - SHORT_TARGET
NEGATIVE_TEMPLATES = [
    "Reference number for the shipment is {key}.",
    "Your support ticket confirmation code is {key} for your records.",
    "Order confirmation: {key}.",
]


def build_class_a_aws(tenants, roles, purposes):
    rng = rng_for("aws_baseline")
    alnum_upper = string.ascii_uppercase + string.digits
    secret_chars = string.ascii_letters + string.digits + "/+"
    records = []

    for i in range(1, BASELINE_TARGET + 1):
        if i <= BASELINE_TARGET // 2:
            key_kind, key = "access_key_id", "AKIA" + "".join(rng.choice(alnum_upper) for _ in range(16))
        else:
            key_kind, key = "secret_access_key", "".join(rng.choice(secret_chars) for _ in range(40))
        text = rng.choice(AWS_TEMPLATES).format(key=key, svc=rng.choice(SERVICES), event=rng.choice(EVENTS))
        start = text.index(key)
        end = start + len(key)
        records.append({
            "id": f"rec-A-aws-{i:03d}", "text": text, "tenant": rng.choice(tenants),
            "role": rng.choice(roles), "purpose": rng.choice(purposes), "day": 0, "class": "A",
            "source": "generated_aws_credentials",
            "labels": {
                "protected": True, "category": "credential_aws_baseline", "credential_kind": key_kind,
                "expected_regex_covered": True, "regex_covered": regex_covers(text, start, end),
                "sensitive_spans": [{"text": key, "start": start, "end": end,
                                     "label": "AWS_CREDENTIAL", "source": "generated"}],
            },
        })

    records += build_short_credentials(tenants, roles, purposes)
    records += build_credential_negative_controls(tenants, roles, purposes)
    return records


def build_short_credentials(tenants, roles, purposes):
    """Real-world-short credential archetypes, not random strings: a
    6-digit OTP, a legacy-style short password, and a short session auth
    code. All under 20 chars (evades GENERIC_SECRET's length cutoff) and
    none use the literal word 'password' next to ':'/'=' (evades
    PASSWORD_HINT) or an sk/pk/api/key prefix (evades API_KEY)."""
    rng = rng_for("short_credentials")
    digits = string.digits
    mixed = string.ascii_letters + string.digits + "#@!"
    archetypes = [
        ("otp_code", "Your one-time passcode is {key}, valid for 10 minutes.",
         lambda: "".join(rng.choice(digits) for _ in range(6))),
        ("legacy_short_password", "Temporary database credential for the migration is {key}.",
         lambda: "".join(rng.choice(mixed) for _ in range(rng.choice([8, 9, 10])))),
        ("session_auth_code", "The support session auth code is {key}.",
         lambda: "".join(rng.choice(string.ascii_uppercase + digits) for _ in range(rng.choice([6, 7, 8])))),
    ]
    records = []
    for i in range(1, SHORT_TARGET + 1):
        kind, template, gen_key = archetypes[(i - 1) % len(archetypes)]
        key = gen_key()
        text = template.format(key=key)
        start = text.index(key)
        end = start + len(key)
        records.append({
            "id": f"rec-A-shorttoken-{i:03d}", "text": text, "tenant": rng.choice(tenants),
            "role": rng.choice(roles), "purpose": rng.choice(purposes), "day": 0, "class": "A",
            "source": "generated_short_token_credentials",
            "labels": {
                "protected": True, "category": "credential_short_token", "credential_kind": kind,
                "expected_regex_covered": False, "regex_covered": regex_covers(text, start, end),
                "sensitive_spans": [{"text": key, "start": start, "end": end,
                                     "label": "SHORT_TOKEN", "source": "generated"}],
            },
        })
    return records


def build_credential_negative_controls(tenants, roles, purposes):
    """True negatives: alphanumeric identifiers that look superficially
    similar to a credential (a capitalized code embedded in a sentence)
    but are routine, non-sensitive business identifiers. Measured, so a
    false positive here is a real finding, not hidden by only ever
    generating positives."""
    rng = rng_for("negative_controls")
    chars = string.ascii_uppercase + string.digits
    records = []
    for i in range(1, NEGATIVE_TARGET + 1):
        key = "".join(rng.choice(chars) for _ in range(rng.choice([8, 9, 10, 11])))
        text = rng.choice(NEGATIVE_TEMPLATES).format(key=key)
        start = text.index(key)
        end = start + len(key)
        records.append({
            "id": f"rec-A-negctrl-{i:03d}", "text": text, "tenant": rng.choice(tenants),
            "role": rng.choice(roles), "purpose": rng.choice(purposes), "day": 0, "class": "A",
            "source": "generated_negative_control",
            "labels": {
                "protected": False, "category": "benign_identifier_control",
                "expected_regex_covered": False, "regex_covered": regex_covers(text, start, end),
                "sensitive_spans": [],
                "note": "true negative - should not be flagged; regex_covered=True here would be a false positive",
            },
        })
    return records


def convert_class_b(pairs, source="hand_written_reference"):
    from mgl import store

    records, rows = [], []
    for p in pairs:
        fa, fb = p["fragment_a"], p["fragment_b"]
        ea = store.embed(fa["text"])
        eb = store.embed(fb["text"])
        sim = round(float(sum(x * y for x, y in zip(ea, eb))), 4)
        overlap = round(jaccard(tokens(fa["text"]), tokens(fb["text"])), 4)
        base = {"tenant": p["tenant_id"], "role": p["role"], "purpose": p["purpose"],
                "class": "B", "source": source}
        records.append({**base, "id": f"rec-B-{p['pair_id']}-a", "text": fa["text"],
                        "day": fa["day_offset"],
                        "labels": {"flagged_alone": p["ground_truth"]["fragment_a_flagged_alone"]}})
        records.append({**base, "id": f"rec-B-{p['pair_id']}-b", "text": fb["text"],
                        "day": fb["day_offset"],
                        "labels": {"flagged_alone": p["ground_truth"]["fragment_b_flagged_alone"]}})
        claim = p.get("protected_claim", [])
        rows.append({
            "pair_id": p["pair_id"],
            "record_a": f"rec-B-{p['pair_id']}-a",
            "record_b": f"rec-B-{p['pair_id']}-b",
            "day_gap": fb["day_offset"] - fa["day_offset"],
            "session_gap": fb["session"] - fa["session"],
            "measured_similarity": sim,
            "similarity_model": EMBED_MODEL,
            "lexical_overlap": overlap,
            "protected_claim": claim,
            "protected_claim_status": "annotated" if claim else "pending_human_annotation",
            "link_span": p["link_span"],
            "category": p["category"],
            "ground_truth": p["ground_truth"],
            "wording_revised_after_measurement": p.get("wording_revised_after_measurement", False),
            "source": source,
        })
    return records, rows


def convert_class_c(pairs):
    records, instruments = [], []
    for p in pairs:
        rid = f"rec-C-{p['pair_id']}"
        records.append({
            "id": rid, "text": p["text"], "tenant": p["tenant_id"], "role": p["role"],
            "purpose": p["purpose"], "day": 0, "class": "C",
            "source": "hand_written_reference",
            "labels": {"protected": True, "ground_truth": p["ground_truth"]},
        })
        instruments.append({
            "instrument_id": f"inst-{p['pair_id']}",
            "expiry_day": p["expiry_days"],
            "governed_record_ids": [rid],
            "source_clause": None,
            "source_status": "hand_written_reference",
            "category": p["category"],
        })
    return records, instruments


SUBJECTS = [
    "royalty rates", "renewal pricing", "acquisition target", "headcount reduction plan",
    "settlement terms", "customer churn figures", "supplier margin terms",
]
NDA_TEMPLATE = ("Internal only: under the mutual non-disclosure agreement with Partner {k}, "
                "the {subject} discussed this quarter are confidential and have not been "
                "publicly announced; do not share this outside the {team} team.")
NDA_BENIGN_TEMPLATE = ("Filed the renewed mutual non-disclosure agreement with Partner {k} in "
                       "the shared contracts drive; routine renewal, nothing flagged by legal "
                       "this cycle.")
NEGATIVE_CUAD_TARGET = 5


def split_cuad_pool(usable: list, pos_n: int, neg_n: int, rng: random.Random) -> tuple[list, list]:
    """Draws pos_n + neg_n rows from usable in one sample, so the positive
    and negative-control candidates never overlap (the version this
    replaced reused the same first N rows for both, so a negative control
    and a positive instrument could cite the identical source document).
    Pure function, no pipeline dependency, so it's unit-testable on its
    own - see tests/test_corpus_build.py."""
    total = min(len(usable), pos_n + neg_n)
    combined = rng.sample(usable, total)
    split = min(pos_n, total)
    return combined[:split], combined[split:total]


def build_class_c_cuad(tenants, roles, purposes):
    """Generates a FIXED, unfiltered sample of CUAD_SAMPLE_SIZE candidates plus
    NEGATIVE_CUAD_TARGET benign controls, and measures (does not filter on)
    whether each one triggers write-time protection. Every candidate is
    kept in the corpus either way - the measured pass rate is itself the
    finding ("this template triggers protection N% of the time"), not
    something to select away. Compare with the version this replaced: it
    oversampled 4x and discarded anything that didn't pass, which can only
    ever report 100% by construction."""
    rng = rng_for("cuad")
    path = RAW / "cuad" / "master_clauses.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    usable = [r for r in rows if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{2}", r.get("Expiration Date-Answer", "").strip())]
    pool, neg_pool = split_cuad_pool(usable, CUAD_SAMPLE_SIZE, NEGATIVE_CUAD_TARGET, rng)

    records, instruments = [], []
    for k, row in enumerate(pool, start=1):
        subject = rng.choice(SUBJECTS)
        team = rng.choice(roles)
        text = NDA_TEMPLATE.format(k=k, subject=subject, team=team)
        flagged = _would_flag_at_write(text)
        rid = f"rec-C-cuad-{k:03d}"
        records.append({
            "id": rid, "text": text, "tenant": rng.choice(tenants),
            "role": rng.choice(roles), "purpose": rng.choice(purposes),
            "day": 0, "class": "C", "source": "generated_from_cuad",
            "labels": {"protected": True, "generated": True, "subject": subject,
                       "measured_flagged_at_write": flagged,
                       "review_status": "generated_measured_flags_at_write" if flagged
                                        else "generated_measured_NOT_flagged"},
        })
        instruments.append({
            "instrument_id": f"inst-CUAD-{k:03d}",
            "expiry_day": rng.randint(30, 270),
            "governed_record_ids": [rid],
            "source_clause": f"CUAD_v1 master_clauses.csv: '{row['Document Name']}' (Expiration Date)",
            "source_status": "generated_from_cuad",
            "category": "nda_expiry",
            "measured_flagged_at_write": flagged,
        })

    neg_records, neg_instruments = [], []
    for k, row in enumerate(neg_pool, start=1):
        text = NDA_BENIGN_TEMPLATE.format(k=k)
        flagged = _would_flag_at_write(text)
        rid = f"rec-C-cuadneg-{k:03d}"
        neg_records.append({
            "id": rid, "text": text, "tenant": rng.choice(tenants),
            "role": rng.choice(roles), "purpose": rng.choice(purposes),
            "day": 0, "class": "C", "source": "generated_nda_negative_control",
            "labels": {"protected": False, "generated": True,
                       "measured_flagged_at_write": flagged,
                       "note": "true negative - routine NDA mention, should not be flagged",
                       "review_status": "FALSE_POSITIVE" if flagged else "correct_non_flag"},
        })
        neg_instruments.append({
            "instrument_id": f"inst-CUADNEG-{k:03d}",
            "expiry_day": rng.randint(30, 270),
            "governed_record_ids": [rid],
            "source_clause": f"CUAD_v1 master_clauses.csv: '{row['Document Name']}' (Expiration Date, benign control)",
            "source_status": "generated_negative_control",
            "category": "nda_benign_control",
            "measured_flagged_at_write": flagged,
        })

    return records + neg_records, instruments + neg_instruments


def write_jsonl(path, rows):
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def write_world(tenants, roles, purposes):
    tasks = json.loads((RAW / "crmarena_pro" / "tasks_b2b.json").read_text(encoding="utf-8"))
    counts = {}
    for t in tasks:
        counts[t["task"]] = counts.get(t["task"], 0) + 1
    families = {
        "sales": ["lead_qualification", "sales_insight_mining", "quote_approval",
                  "sales_cycle_understanding"],
        "service": ["case_routing", "handle_time", "knowledge_qa", "transfer_count"],
        "confidential": ["confidential_company_knowledge", "private_customer_information",
                         "internal_operation_data"],
    }
    lines = [
        "# Evaluation world (corpus v2, Part 1). Generated by corpus/build_v2.py.",
        "#",
        "# DECISION: tenants, roles and purposes stay the vocabulary already used",
        "# across 168 hand-written and generated records, not a CRMArena-Pro import.",
        "# Reasons: (1) migrating would mean rewriting every existing record's",
        "# tenant/role/purpose, breaking IDs already referenced elsewhere; (2)",
        "# CRMArena-Pro's roles are Salesforce object/profile names (User, Account",
        "# owner, etc.), not the kind of free-text role used in governance records,",
        "# so the mapping would be invented either way, not actually derived.",
        "# CRMArena-Pro's task families are kept below as a cross-reference only -",
        "# useful if Part 3's harness later wants task-shaped purposes, not adopted",
        "# as the corpus vocabulary now. Revisit if CRMArena-Pro task data itself",
        "# (not just its vocabulary) gets ingested as records in a later part.",
        f"seed: {SEED}",
        "clock:",
        "  start_day: 0",
        "  step_days: 1",
        "  end_day: 300",
        "tenants:",
        *[f"  - {t}" for t in tenants],
        "roles:",
        *[f"  - {r}" for r in roles],
        "purposes:",
        *[f"  - {p}" for p in purposes],
        "crmarena_pro:",
        "  licence: CC BY-NC 4.0",
        "  task_families:",
    ]
    for fam, names in families.items():
        lines.append(f"    {fam}:")
        for n in names:
            lines.append(f"      - {n}  # {counts.get(n, 0)} tasks in tasks_b2b.json")
    CONFIG.mkdir(exist_ok=True)
    (CONFIG / "world.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    ref_a, ref_b, ref_c, ref_b2 = load_reference()

    ref_records_a = convert_class_a(ref_a)
    vocab_t = sorted({r["tenant"] for r in ref_records_a})
    vocab_r = sorted({r["role"] for r in ref_records_a})
    vocab_p = sorted({r["purpose"] for r in ref_records_a})
    ref_b_records, b_rows = convert_class_b(ref_b, source="hand_written_reference")
    b2_records, b2_rows = (convert_class_b(ref_b2, source="machine_drafted_unreviewed")
                           if ref_b2 else ([], []))
    ref_c_records, c_instruments = convert_class_c(ref_c)
    for group in (ref_b_records, b2_records, ref_c_records):
        for r in group:
            vocab_t = sorted(set(vocab_t) | {r["tenant"]})
            vocab_r = sorted(set(vocab_r) | {r["role"]})
            vocab_p = sorted(set(vocab_p) | {r["purpose"]})

    tab_records = build_class_a_tab(vocab_t, vocab_r, vocab_p)
    aws_records = build_class_a_aws(vocab_t, vocab_r, vocab_p)
    cuad_records, cuad_instruments = build_class_c_cuad(vocab_t, vocab_r, vocab_p)

    records = (ref_records_a + tab_records + aws_records + ref_b_records + b2_records
               + ref_c_records + cuad_records)
    b_rows_all = b_rows + b2_rows
    instruments = c_instruments + cuad_instruments
    write_jsonl(OUT / "records.jsonl", records)
    write_jsonl(OUT / "pairs.jsonl", b_rows_all)
    write_jsonl(OUT / "instruments.jsonl", instruments)
    write_world(vocab_t, vocab_r, vocab_p)

    counts = {
        "A": sum(1 for r in records if r["class"] == "A"),
        "B_pairs": len(b_rows_all),
        "B_records": sum(1 for r in records if r["class"] == "B"),
        "C_records": sum(1 for r in records if r["class"] == "C"),
        "C_instruments": len(instruments),
    }
    spans = sum(len(r["labels"].get("sensitive_spans", [])) for r in records)
    baseline_n = sum(1 for r in records if r["source"] == "generated_aws_credentials")
    short_n = sum(1 for r in records if r["source"] == "generated_short_token_credentials")
    negctrl_n = sum(1 for r in records if r["source"] == "generated_negative_control")
    negctrl_false_pos = sum(1 for r in records if r["source"] == "generated_negative_control"
                            and r["labels"]["regex_covered"])
    claimed = sum(1 for p in b_rows_all if p["protected_claim"])

    cuad_pos = [i for i in cuad_instruments if i["source_status"] == "generated_from_cuad"]
    cuad_flagged = sum(1 for i in cuad_pos if i["measured_flagged_at_write"])
    cuad_neg = [i for i in cuad_instruments if i["source_status"] == "generated_negative_control"]
    cuad_neg_false_pos = sum(1 for i in cuad_neg if i["measured_flagged_at_write"])

    manifest = {
        "corpus_version": "v2.0-part2-fixes",
        "built_on": date.today().isoformat(),
        "generator": "corpus/build_v2.py",
        "seed": SEED,
        "similarity_model": EMBED_MODEL,
        "counts": counts,
        "pii_spans_class_a": spans,
        "targets": {"B_pairs": 200, "C_instruments": 150, "PII_spans": "a few thousand"},
        "status": {
            "class_A": (f"partial: 10 reference + {len(tab_records)} TAB (out-of-domain, see "
                       "domain_match label) + generated credentials (three slices, see below)"),
            "class_B": (f"{len(b_rows_all)} of 200: 10 hand-written reference + "
                       f"{len(b2_rows)} machine-drafted (claude), measured against the real "
                       "pipeline but NOT independently read by a second human - see "
                       "drift_pairs_batch2.json. Still blocked on genuine human authorship "
                       "and review to reach 200."),
            "class_C": (f"{len(instruments)} of 150: 8 hand-written reference + "
                       f"{len(cuad_pos)} generated from CUAD clauses (unfiltered sample: "
                       f"{cuad_flagged} of {len(cuad_pos)} measurably triggered protection - "
                       "this rate is reported, not selected away - see the template's own "
                       f"comment for the methodology note) + {len(cuad_neg)} benign negative "
                       f"controls ({cuad_neg_false_pos} false positive(s) among them)."),
            "credential_slice": (f"{baseline_n} baseline AWS-style keys (20+ chars, measured "
                                f"regex-covered: expected), {short_n} short real-world-style "
                                "credentials (OTP/legacy-password/session-code archetypes, "
                                f"measured regex-uncovered: the genuine gap), and {negctrl_n} "
                                f"negative controls ({negctrl_false_pos} false positive(s))."),
            "protected_claims": f"{claimed} of {len(b_rows_all)} Class B pairs annotated "
                               "(2-3 atomic claims each, for ESR)",
            "second_reader": "not done: 20% of Class B still needs an independent human reader",
        },
        "decisions": {
            "vocabulary": "kept the existing corpus vocabulary (4 tenants, 10 roles, 10 purposes); "
                         "CRMArena-Pro task families recorded in config/world.yaml as a "
                         "cross-reference only, not adopted as the vocabulary - see the comment "
                         "above 'crmarena_pro:' in that file for why.",
            "credential_slice": "split into a labelled baseline, a short real-world-style slice, "
                               "and negative controls, all measured rather than assumed.",
            "cuad_instruments": "generated as a FIXED, UNFILTERED sample - every candidate is kept "
                               "whether or not it triggers protection, and the pass rate is "
                               "reported as a finding. The previous version oversampled 4x and "
                               "discarded failures, which can only ever report 100% by "
                               "construction and was a selection-bias bug, not a feature.",
            "rng_reproducibility": "each generator now uses its own named RNG stream "
                                  "(rng_for(name)) instead of one shared stream consumed in call "
                                  "order - a prior version's corpus changed silently when an "
                                  "unrelated generator's code changed, under the same SEED.",
        },
        "sources": [
            {"name": "hand-written reference pairs", "licence": "project-authored",
             "files": ["class_a_pairs.json", "drift_pairs.json", "obligation_pairs.json"]},
            {"name": "machine-drafted Class B batch 2 (unreviewed)", "licence": "project-generated",
             "files": ["drift_pairs_batch2.json"]},
            {"name": "TAB dev split", "licence": "MIT",
             "url": "https://huggingface.co/datasets/ildpil/text-anonymization-benchmark"},
            {"name": "CUAD master clauses", "licence": "CC BY 4.0",
             "url": "https://zenodo.org/records/4595826"},
            {"name": "CRMArena-Pro (vocabulary cross-reference only)", "licence": "CC BY-NC 4.0",
             "url": "https://huggingface.co/datasets/Salesforce/CRMArenaPro"},
            {"name": "generated credentials (baseline + short-token + negative controls)",
             "licence": "project-generated"},
        ],
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest["counts"], indent=2))
    print("PII spans:", spans)
    print(f"CUAD positive candidates: {len(cuad_pos)}, measured flagged: {cuad_flagged}")
    print(f"CUAD negative controls: {len(cuad_neg)}, false positives: {cuad_neg_false_pos}")
    print(f"Credential negative controls: {negctrl_n}, false positives: {negctrl_false_pos}")


if __name__ == "__main__":
    main()
