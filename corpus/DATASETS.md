# Third-party datasets: licences and status

Checked 2026-10-05 against the source pages. Raw files live in `corpus/raw/`,
which is git-ignored. Only this record is committed. No dataset is
redistributed.

## Downloaded

| Dataset | Files | Source | Licence (verified) | Restrictions | Attribution |
|---|---|---|---|---|---|
| CRMArena-Pro (B2B) | `tasks_b2b.json`, `tasks_b2b_interactive.json`, `b2b_schema.json`, `README.md` | https://huggingface.co/datasets/Salesforce/CRMArenaPro | CC BY-NC 4.0 (HF tag `cc-by-nc-4.0`, not gated) | Non-commercial only. Dataset card: "for research purposes only in support of an academic paper." | Cite CRMArena and CRMArena-Pro (both citations are on the dataset card) |
| CUAD master clauses | `cuad/master_clauses.csv` (extracted from `CUAD_v1.zip`) | https://zenodo.org/records/4595826 (mirror of https://www.atticusprojectai.org/cuad) | CC BY 4.0 | None beyond attribution | "The Atticus Project, Inc."; paper https://arxiv.org/abs/2103.06268 |
| TAB (Text Anonymization Benchmark) | `tab/echr_{train,dev,test}.zip`, `tab/LICENSE.txt` | https://huggingface.co/datasets/ildpil/text-anonymization-benchmark | MIT | Keep copyright and licence notice. Underlying ECHR texts are public court documents; the card gives no separate terms. | Keep the MIT notice |
| LongMemEval-S (cleaned) | `longmemeval/longmemeval_s_cleaned.json` | https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned (code: https://github.com/xiaowu0162/LongMemEval) | MIT (HF tag `mit`; repo MIT) | Keep notice | Cite the LongMemEval paper (see repo README) |
| LoCoMo | `locomo/locomo10.json`, `locomo/LICENSE.txt` | https://github.com/snap-research/locomo | CC BY-NC 4.0 (verified from the raw LICENSE.txt) | Non-commercial only | Cite LoCoMo (see repo README) |

Parsed checks: `tasks_b2b.json` has 2,140 entries; `locomo10.json` has 10
conversations; `longmemeval_s_cleaned.json` has 500 questions; the CUAD CSV has
510 contract rows and 83 columns.

## Held back

| Dataset | Reason | Next step |
|---|---|---|
| ai4privacy `pii-masking-300k` | Licence is `other`, with the text in `license.md`. The file could not be retrieved. The search summary says academic use is encouraged with citation, and commercial use needs a licence from licensing@ai4privacy.com. | Retrieve `license.md` from the HF repo and confirm academic terms before downloading. It is optional in the plan. |
| ContractNLI | Optional. Licence not verified in this pass (the earlier plan said CC BY 4.0). | Verify on the source page if Class C needs it. |
| Enron, TED, USAspending | Not in the base plan. | Excluded. |

## What the licences mean for this project

- The project is an academic capstone. Non-commercial data (CRMArena-Pro,
  LoCoMo) is fine for it. Any commercial use would need separate permission.
- CRMArena-Pro says it is for "research purposes only in support of an academic
  paper." A capstone report is probably within that, but confirm with the
  guide and record the answer here.
- Anything derived from these datasets (corpus files, generated pairs) must
  keep the source attribution. Generated corpus files that copy text from a
  source inherit that source's licence. Keep them in `corpus/raw/` or make
  sure they carry the same licence note.
- This record checks licence terms only. It does not establish that the
  university or team has institutional permission. Confirm that separately.
