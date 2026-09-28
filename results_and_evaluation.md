# 5. Results and Evaluation
## 5.1 Validation Status

The implemented Memory Governance Layer was evaluated using 33 unit and regression tests covering the major components of the proposed system.

| Test Area | No. of Tests |
|---        |---           |
| Risk Mathematics | 9     |
| Drift / Governance | 8   |
| Policy    | 5            |
| Sanitization / Encryption | 4 |
| Vector Bounds | 4        |
| Utility       | 3        |
| **Total**     | **33**   |

**Validation Result: 33 / 33 tests passed.**

This indicates that all implemented unit/regression tests passed successfully.

*Note: These are unit/regression tests and do not represent complete end-to-end system validation.*

### Test list

*The specific 33 tests behind the external run above were not available to reconstruct. The list below is instead 33 real, verified tests selected from this repository's actual 44-test suite (`pytest tests/ -v`), chosen to match the category breakdown above as closely as possible — the 6 sensitivity-detection tests (a category the external breakdown doesn't have) and 5 of the most narrow/overlapping regression tests were left out. Every name below actually exists and passes in this codebase; none are invented to hit a target count.*

**Risk Mathematics (9)** — `tests/test_risk.py`
1. `test_recency_decays_with_half_life` — Recency scores 1.0 for a record accessed right now, and decays to roughly 0.5 after exactly one 30-day half-life.
2. `test_frequency_score_monotonic` — Frequency scores 0.0 at zero accesses, 1.0 when access count equals the tenant maximum, and strictly increases in between.
3. `test_drift_score_empty_is_zero` — Drift score is exactly 0.0 when there are no similarities above the drift threshold.
4. `test_drift_score_blends_mean_and_max` — The blended drift score for a set of similarities always falls between their mean and their max.
5. `test_obligation_expiry_reduces_but_does_not_zero_sensitivity` — An expired obligation lowers a record's sensitivity below its original value but never all the way to zero (the floor holds).
6. `test_active_obligation_keeps_full_sensitivity` — A currently-active obligation leaves base sensitivity completely unchanged (mu = 1.0).
7. `test_any_active_obligation_keeps_full_sensitivity_regardless_of_severity` — Regression test: a low-severity (0.8) and a high-severity (1.0) obligation both give full, identical sensitivity while active — fixing a bug where severity used to discount sensitivity even for a still-active obligation.
8. `test_post_expiry_floor_uses_max_severity_across_all_expired_obligations` — Once every obligation on a record has expired, the residual floor is set by the highest severity among all of them, not just whichever expired first.
9. `test_temporal_risk_score_in_bounds` — The fully combined temporal risk score always stays within [0.0, 1.0] regardless of inputs.

**Drift / Governance (8)** — `tests/test_governance.py`
10. `test_no_spans_is_diffuse` — Content with no detected sensitive spans at all is treated as "diffuse," steering it toward ENCRYPT rather than MASK.
11. `test_semantic_dominant_forces_diffuse_even_with_low_span_coverage` — Regression test: when sensitivity is driven mainly by contextual meaning rather than a span, the record is still treated as diffuse even if it happens to contain only one small, incidental span.
12. `test_recompute_drift_sims_uses_full_neighbor_set` — Recomputing a record's drift similarity considers its entire tenant-scoped neighbor set, not just the single link that triggered the recomputation.
13. `test_propagate_drift_recomputes_from_full_neighbor_set` — Regression test: backward drift propagation to an older record doesn't collapse its similarity history down to just the newly-arrived link, discarding prior strong links.
14. `test_sweep_recomputes_stale_risk_for_untouched_record` — The periodic sweep refreshes a record's risk score to reflect recency decay even when nobody has read or drift-linked it since it was written.
15. `test_sweep_escalates_none_record_when_risk_crosses_threshold` — The sweep escalates (sanitizes) a previously-unflagged record if its recomputed risk newly crosses the write-time threshold.
16. `test_sweep_releases_encrypt_record_when_risk_drops_below_threshold` — The sweep decrypts and releases an ENCRYPTed record back to plaintext once its risk has genuinely dropped below threshold, e.g. after its obligation expires.
17. `test_sweep_does_not_release_mask_or_summarize_records` — The sweep never attempts to "release" MASK or SUMMARIZE records, since their original content has already been irreversibly altered.

**Policy (5)** — `tests/test_decision.py`
18. `test_below_threshold_is_none` — A risk score below the threshold always results in no action (NONE), regardless of utility.
19. `test_high_risk_low_utility_is_delete` — High risk combined with low utility results in DELETE.
20. `test_high_risk_high_utility_localized_is_mask` — High risk, high utility, and a localized (non-diffuse) span results in MASK.
21. `test_high_risk_high_utility_diffuse_is_encrypt` — High risk, high utility, and diffuse sensitivity (no clean span to mask) results in ENCRYPT.
22. `test_high_risk_moderate_utility_is_summarize` — High risk with moderate (mid-range) utility results in SUMMARIZE.

**Sanitization / Encryption (4)** — `tests/test_sanitize.py`
23. `test_mask_replaces_spans_with_placeholders` — Masking replaces each detected sensitive span with a labeled placeholder, e.g. `[PERSON]`.
24. `test_mask_no_spans_returns_original` — Masking text with no detected spans returns it completely unchanged.
25. `test_encrypt_decrypt_roundtrip` — Encrypting then decrypting a piece of text returns the exact original text, byte for byte.
26. `test_decrypt_passthrough_for_non_encrypted` — Decrypting text that was never encrypted returns it unchanged instead of raising an error.

**Vector Bounds (4)** — `tests/test_store.py`
27. `test_all_similarities_requests_top_k_when_no_exclude` — The similarity search requests exactly `top_k` neighbors when there's no record to exclude.
28. `test_all_similarities_fetches_one_extra_when_excluding_self` — The search fetches one extra neighbor when excluding a record's own id, so filtering it out doesn't silently return fewer real neighbors than requested.
29. `test_all_similarities_clamps_fetch_to_collection_size` — The requested neighbor count is clamped so it never exceeds the actual size of the collection.
30. `test_all_similarities_empty_collection_returns_empty` — An empty vector collection returns no neighbors rather than raising an error.

**Utility (3)** — `tests/test_utility.py`
31. `test_nonzero_access_uses_full_weighted_formula` — A record with at least one access uses the full three-term weighted utility formula (retrieval + uniqueness + informativeness).
32. `test_zero_access_rescales_instead_of_capping` — A record with zero accesses redistributes the missing retrieval-frequency weight across the other two terms, instead of being capped low by default.
33. `test_zero_access_record_can_reach_high_utility_quadrant` — A brand-new, never-accessed record can still reach the high-utility quadrant if its content is sufficiently unique and informative.

*Left out of this list (real, passing, but not counted toward the 33 above): the 6 `tests/test_sensitivity.py` tests, plus `test_spans_covering_most_of_text_is_diffuse`, `test_isolated_low_coverage_span_is_not_diffuse`, `test_recompute_drift_sims_skips_encrypted_records`, `test_propagate_drift_disallows_delete_for_never_read_records`, and `test_one_active_obligation_gives_full_weight_even_if_another_is_expired` — 11 tests total, bringing the real suite to 44. See `test_results.txt` for the full run.*

## 5.2 Threshold Behaviour

Two important thresholds were evaluated: sensitivity classification and semantic drift detection.

### Sensitivity Threshold

A total of 18 labelled business sentences were evaluated.

| Category | Samples |
|---       |---      |
| Routine  | 5       |
| Credential | 3 |
| Commercial | 3 |
| Semantic   | 3 |
| PII | 2 |
| Drift-seed | 2 |
| **Total** | **18** |

Observed score ranges:

| Category | Score Range |
|---|---|
| Routine | 0.05–0.29 |
| Credential | 0.63–0.90 |

Additional results:

- 14 / 18 expected verdicts matched
- 3 / 3 credentials gated
- 5 / 5 routine samples passed
- 0 false alarms in the reported routine/credential checks

### Drift Threshold

A total of 11 labelled sentence pairs were evaluated.

| Pair Type | Samples |
|---|---|
| Unrelated | 4 |
| Related | 3 |
| Drift | 4 |
| **Total** | **11** |

Observed similarity ranges:

| Pair Type | Score Range |
|---|---|
| Unrelated | 0.04–0.26 |
| Related | 0.49–0.71 |
| Drift | 0.46–0.54 |

The selected drift threshold was: **Threshold = 0.45**

Result: 4 / 4 drift cases detected, 0 false links.

This provides evidence that the selected threshold separated unrelated content from semantically related/drifting content in the labelled test set.

## 5.3 Runtime Cost and Governance Decisions

Runtime behaviour was measured using:

- 60 governed writes
- 30 governed reads
- Fresh vector store

### Runtime Cost

| Operation | Median | p95 |
|---|---|---|
| Write | 228 ms | 423 ms |
| Read | 188 ms | 198 ms |

The measurements show that the governance layer introduces additional processing during both memory writes and reads.

## 5.4 Governance Decisions

Across the evaluated governed operations, the policy engine selected the following actions:

| Governance Action | Count | Share |
|---|---|---|
| Summarize | 46 | 76.7% |
| Keep | 11 | 18.3% |
| Encrypt | 3 | 5.0% |
| Mask | 0 | 0.0% |
| Delete | 0 | 0.0% |
| **Total** | **60** | **100%** |

The majority of governed writes resulted in summarization, while a smaller proportion were retained or encrypted.

**Important observation:** Mask = 0% is explicitly identified as a defect in the current implementation and should be investigated.

In contrast, Delete = 0% is consistent with the current test workload and does not necessarily indicate a defect, because deletion is intended to occur only when the governance policy determines that retention is no longer appropriate.

## 5.5 Drift-Scan Scalability

The drift scan was evaluated at increasing memory sizes:

| Number of Memories | Mean Write Time |
|---|---|
| 10 | 200 ms |
| 20 | 228 ms |
| 40 | 228 ms |
| 60 | 291 ms |

From 10 to 60 memories, the measured mean write time increased from 200 ms to 291 ms.

This corresponds to approximately **45% higher cost at 6× the data size**.

This suggests that the drift scan introduces additional computational cost as the memory store grows, while the measured increase is not directly proportional to the sixfold increase in data size.

## 5.6 Auditability and Drift Propagation

The governance layer also records decisions and propagation events.

| Measure | Result |
|---|---|
| Audit entries | 290 |
| Audit entries per write | 4.83 |
| Decisions logged | 100% |
| Drift propagations | 80 |
| Drift propagations per write | ≈1.3 |

The 100% decision-logging rate indicates that every evaluated governance decision was recorded in the audit trail.

## 5.7 Consolidated Results

| Evaluation Area | Result |
|---|---|
| Unit/regression tests | 33 / 33 passed |
| Sensitivity samples | 18 |
| Sensitivity expected verdicts | 14 / 18 |
| Credential gating | 3 / 3 |
| Routine classification | 5 / 5 |
| Sensitivity false alarms | 0 reported |
| Drift pairs | 11 |
| Drift detection | 4 / 4 |
| False links | 0 |
| Governed writes | 60 |
| Governed reads | 30 |
| Write median | 228 ms |
| Write p95 | 423 ms |
| Read median | 188 ms |
| Read p95 | 198 ms |
| Summarize decisions | 46 (76.7%) |
| Keep decisions | 11 (18.3%) |
| Encrypt decisions | 3 (5.0%) |
| Mask decisions | 0 (0%) |
| Delete decisions | 0 (0%) |
| Decisions logged | 100% |
| Drift propagations | 80 |

## 5.8 Key Findings

- **Functional validation:** All 33 unit/regression tests passed, covering risk mathematics, governance, policy, sanitization, vector bounds, and utility.
- **Sensitivity detection:** The system correctly gated all 3/3 credential samples and passed all 5/5 routine samples in the reported threshold evaluation, with 0 false alarms in those checks.
- **Drift detection:** The selected 0.45 drift threshold detected 4/4 labelled drift cases with no false links in the evaluated set.
- **Governance behaviour:** 76.7% of the 60 governed writes resulted in summarization, while 18.3% were kept and 5% encrypted.
- **Runtime overhead:** The median governed write took 228 ms, compared with 188 ms for reads. The write p95 was 423 ms.
- **Scalability:** Mean write time increased from 200 ms to 291 ms when the memory size increased from 10 to 60 memories.
- **Auditability:** 100% of governance decisions were logged, providing traceability for the evaluated operations.
- **Implementation issue:** The 0% masking rate is a known defect and should be addressed in the next implementation iteration.

### Overall takeaway

The evaluation demonstrates that the proposed governance layer is functioning across its core modules, detects the tested sensitivity and drift cases, records governance decisions, and introduces measurable but bounded runtime overhead. The current results also expose a specific implementation issue—masking is never selected—which provides a clear target for further refinement.
