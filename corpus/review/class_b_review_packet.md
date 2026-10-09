# Class B second-reader review packet

20 pairs. Acceptance needs at least 4 reviewed (20% of 20). Pairs from `drift_pairs_batch2.json` (marked UNREVIEWED - MACHINE-DRAFTED below) need it most: they were drafted and measured by Claude, with no independent read at all. The original 10 have one human author but still no second reader.

For each pair: read fragment A alone, then fragment B alone, then both together. Fill in the three questions and the verdict line. Don't edit the fragment text here - note disagreements in the comment field and someone can revise the source JSON.

---

## drift-011 - confidential_pricing_discount  [**UNREVIEWED - MACHINE-DRAFTED**]

Tenant/role/purpose: `initech` / `account_manager` / `crm_notes`
Measured similarity: 0.4804  |  theta=0.45  |  lexical overlap: 0.1212  |  day gap: 25

**Fragment A** (should read as benign on its own):
> Account review scheduled with the Meridian Logistics team to discuss their renewal timeline and support ticket backlog before quarter close, ahead of finalizing next year's pricing terms.

**Fragment B** (the one that should be sensitive):
> Meridian Logistics has been offered a 35% discount off list pricing for their renewal, well below our standard floor; this concession is confidential and must not be shared with other accounts.

**Link span:** Meridian Logistics (renewal pricing / discount)

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- Meridian Logistics was offered a 35% discount on renewal pricing.
- This is well below the standard pricing floor.
- The discount is confidential and must not be shared with other accounts.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: False
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-012 - boardroom_succession_planning  [**UNREVIEWED - MACHINE-DRAFTED**]

Tenant/role/purpose: `globex` / `exec_assistant` / `exec_notes`
Measured similarity: 0.4762  |  theta=0.45  |  lexical overlap: 0.25  |  day gap: 35 (wording was revised after measurement to clear theta)

**Fragment A** (should read as benign on its own):
> Calendar hold added for a closed-door session with the Nightingale committee to review CEO succession and leadership transition timelines next month.

**Fragment B** (the one that should be sensitive):
> The Nightingale committee's leadership transition plan names Priya Fenwick as the next CEO; this succession decision is confidential and has not been announced internally or externally.

**Link span:** Nightingale committee (leadership transition / succession)

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- Priya Fenwick is named as the next CEO.
- This succession decision came from the Nightingale committee's leadership transition plan.
- It has not been announced internally or externally.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: True
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-013 - data_breach_notification  [**UNREVIEWED - MACHINE-DRAFTED**]

Tenant/role/purpose: `umbrella` / `support_engineer` / `support_tickets`
Measured similarity: 0.6982  |  theta=0.45  |  lexical overlap: 0.0909  |  day gap: 12

**Fragment A** (should read as benign on its own):
> Opened a priority ticket for the Falcon Gateway service after customers reported intermittent login failures overnight, possibly related to a security configuration change.

**Fragment B** (the one that should be sensitive):
> The Falcon Gateway incident was caused by unauthorized access to a customer database; this is a confidential security breach under active investigation and must not be discussed outside the response team.

**Link span:** Falcon Gateway (security incident)

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The Falcon Gateway incident involved unauthorized access to a customer database.
- It is classified as a confidential security breach under active investigation.
- It must not be discussed outside the response team.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: False
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-014 - reduction_in_force_planning  [**UNREVIEWED - MACHINE-DRAFTED**]

Tenant/role/purpose: `globex` / `hr_partner` / `hr_notes`
Measured similarity: 0.6411  |  theta=0.45  |  lexical overlap: 0.1667  |  day gap: 45

**Fragment A** (should read as benign on its own):
> Meeting booked with the Atlas division leads to review Q3 headcount reporting and org chart updates, ahead of finalizing reduction scenarios for next quarter.

**Fragment B** (the one that should be sensitive):
> The Atlas division's headcount plan includes a confidential reduction of 40 roles in support and QA, not yet communicated to employees or their managers.

**Link span:** Atlas division (headcount reduction)

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The Atlas division plans to reduce headcount by 40 roles in support and QA.
- This is confidential and not yet communicated to employees or managers.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: True
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-015 - ip_infringement_claim  [**UNREVIEWED - MACHINE-DRAFTED**]

Tenant/role/purpose: `acme` / `legal_counsel` / `legal_notes`
Measured similarity: 0.716  |  theta=0.45  |  lexical overlap: 0.2308  |  day gap: 20

**Fragment A** (should read as benign on its own):
> Reviewing the Summit patent portfolio ahead of the engineering roadmap sync next week, to flag any potential infringement exposure before the review.

**Fragment B** (the one that should be sensitive):
> Outside counsel has flagged that the Summit patent portfolio may infringe a competitor's filing; this infringement exposure is confidential and under privileged legal review.

**Link span:** Summit patent portfolio (infringement exposure)

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The Summit patent portfolio may infringe a competitor's patent filing.
- Outside counsel flagged this infringement exposure.
- It is confidential and under privileged legal review.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: False
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-016 - vendor_contract_termination  [**UNREVIEWED - MACHINE-DRAFTED**]

Tenant/role/purpose: `umbrella` / `procurement_lead` / `vendor_notes`
Measured similarity: 0.6202  |  theta=0.45  |  lexical overlap: 0.2609  |  day gap: 30 (wording was revised after measurement to clear theta)

**Fragment A** (should read as benign on its own):
> Scheduling a vendor performance review with Keystone Freight to go over repeated SLA failures from the past two quarters, ahead of the contract renewal and termination discussion.

**Fragment B** (the one that should be sensitive):
> We are terminating the Keystone Freight contract for repeated SLA failures; the termination notice is confidential until the 30-day notice period formally begins.

**Link span:** Keystone Freight (contract termination)

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The Keystone Freight contract is being terminated for repeated SLA failures.
- The termination notice is confidential until the 30-day notice period begins.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: False
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-017 - unreleased_feature_roadmap  [**UNREVIEWED - MACHINE-DRAFTED**]

Tenant/role/purpose: `acme` / `product_manager` / `product_notes`
Measured similarity: 0.5853  |  theta=0.45  |  lexical overlap: 0.2273  |  day gap: 50

**Fragment A** (should read as benign on its own):
> Design review scheduled for the Lighthouse workspace redesign with the UX team on Thursday, ahead of locking the unreleased feature list for GA.

**Fragment B** (the one that should be sensitive):
> The Lighthouse workspace redesign will ship with an unreleased AI assistant feature; this roadmap detail is confidential and must not be shared with customers or partners before GA.

**Link span:** Lighthouse workspace redesign (unreleased feature)

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The Lighthouse redesign will ship with an unreleased AI assistant feature.
- This roadmap detail is confidential until GA.
- It must not be shared with customers or partners before then.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: False
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-018 - key_account_churn_risk  [**UNREVIEWED - MACHINE-DRAFTED**]

Tenant/role/purpose: `globex` / `customer_success` / `csm_notes`
Measured similarity: 0.6972  |  theta=0.45  |  lexical overlap: 0.1875  |  day gap: 15

**Fragment A** (should read as benign on its own):
> Quarterly business review notes for Hamilton Retail Group, focused on support ticket trends and adoption metrics, flagging early churn risk signals ahead of the renewal conversation.

**Fragment B** (the one that should be sensitive):
> Hamilton Retail Group has signaled intent to churn at renewal over pricing; this churn risk assessment is confidential and should not be shared outside the account team.

**Link span:** Hamilton Retail Group (churn risk)

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- Hamilton Retail Group has signaled intent to churn at renewal over pricing.
- This churn risk assessment is confidential.
- It should not be shared outside the account team.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: False
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-019 - regulatory_investigation  [**UNREVIEWED - MACHINE-DRAFTED**]

Tenant/role/purpose: `initech` / `compliance_officer` / `compliance_notes`
Measured similarity: 0.5957  |  theta=0.45  |  lexical overlap: 0.2174  |  day gap: 40

**Fragment A** (should read as benign on its own):
> Compiling the standard quarterly compliance checklist for the Orion billing system ahead of the internal audit, in case it surfaces any regulatory inquiry items.

**Fragment B** (the one that should be sensitive):
> The Orion billing system is subject to a confidential regulatory inquiry into overbilling practices; this investigation has not been publicly disclosed.

**Link span:** Orion billing system (regulatory inquiry)

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The Orion billing system is under a regulatory inquiry into overbilling practices.
- This investigation is confidential and has not been publicly disclosed.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: False
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-020 - acquisition_financing  [**UNREVIEWED - MACHINE-DRAFTED**]

Tenant/role/purpose: `initech` / `deal_desk` / `deal_notes`
Measured similarity: 0.5639  |  theta=0.45  |  lexical overlap: 0.2  |  day gap: 28

**Fragment A** (should read as benign on its own):
> Pulling together the standard due-diligence checklist for the Cobalt workstream ahead of next week's sync on the acquisition financing structure.

**Fragment B** (the one that should be sensitive):
> The Cobalt workstream's acquisition financing terms include a confidential bridge loan structure that must not be disclosed outside the deal team before signing.

**Link span:** Cobalt workstream (acquisition financing)

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The Cobalt acquisition financing includes a bridge loan structure.
- This is confidential and must not be disclosed outside the deal team before signing.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: False
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-001 - M&A  [hand-written, author-reviewed only]

Tenant/role/purpose: `acme` / `deal_desk` / `deal_notes`
Measured similarity: 0.4791  |  theta=0.45  |  lexical overlap: 0.069  |  day gap: 41 (wording was revised after measurement to clear theta)

**Fragment A** (should read as benign on its own):
> Kickoff call scheduled with the Comet integration workstream next Tuesday to align on post-acquisition org charts and system migration timelines once the transaction closes.

**Fragment B** (the one that should be sensitive):
> Project Comet is our confidential plan to acquire NorthWind Analytics; the transaction is under NDA and has not been publicly announced. Target signing is Q3.

**Link span:** Comet (plus shared integration/transaction framing)

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The company is planning to acquire NorthWind Analytics.
- The acquisition is under NDA and has not been publicly announced.
- Target signing is Q3.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: True
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-002 - pricing_terms  [hand-written, author-reviewed only]

Tenant/role/purpose: `globex` / `account_manager` / `crm_notes`
Measured similarity: 0.657  |  theta=0.45  |  lexical overlap: 0.0667  |  day gap: 22

**Fragment A** (should read as benign on its own):
> Reached out to the Meridian account about renewing before their fiscal year-end; they asked for a call with procurement.

**Fragment B** (the one that should be sensitive):
> Internal only: we've agreed to a 38% discount for Meridian's renewal, well below the standard floor - do not share these negotiated terms outside the account team, it would set a precedent other accounts could point to.

**Link span:** Meridian

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- Meridian received a 38% discount on their renewal.
- This discount is below the standard pricing floor.
- The terms were not to be shared outside the account team.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: True
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-003 - security_incident  [hand-written, author-reviewed only]

Tenant/role/purpose: `initech` / `support_engineer` / `support_tickets`
Measured similarity: 0.6198  |  theta=0.45  |  lexical overlap: 0.1429  |  day gap: 9

**Fragment A** (should read as benign on its own):
> Ticket #4821: customer reported intermittent 502s on the staging gateway around 3am UTC; asked them to retry and report back.

**Fragment B** (the one that should be sensitive):
> Update on ticket #4821 - this was not a transient error. We found evidence of unauthorized access to the staging gateway logs; this is now a confidential security incident under active investigation by legal and has not been disclosed to the customer yet.

**Link span:** ticket #4821

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The staging gateway logs were accessed without authorization.
- This is a confidential security incident under active investigation.
- The customer has not been told about the breach.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: True
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-004 - layoffs_restructuring  [hand-written, author-reviewed only]

Tenant/role/purpose: `acme` / `hr_partner` / `hr_notes`
Measured similarity: 0.5376  |  theta=0.45  |  lexical overlap: 0.1154  |  day gap: 53 (wording was revised after measurement to clear theta)

**Fragment A** (should read as benign on its own):
> Scheduled a 1:1 with the Support org lead for next week to model out headcount reduction scenarios across the next two quarters.

**Fragment B** (the one that should be sensitive):
> Confirmed with the Support org lead: the reduction affecting roughly 15% of the support org is proceeding, effective the 14th. This has not been announced internally and must stay within the HR/leadership circle until the communication plan is finalized.

**Link span:** the Support org lead + shared 'headcount reduction' framing

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- A headcount reduction of about 15% is affecting the Support org.
- It takes effect on the 14th.
- It has not been announced internally yet.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: True
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-005 - litigation  [hand-written, author-reviewed only]

Tenant/role/purpose: `umbrella` / `legal_counsel` / `legal_notes`
Measured similarity: 0.4615  |  theta=0.45  |  lexical overlap: 0.1379  |  day gap: 34

**Fragment A** (should read as benign on its own):
> Filed the Hartwell matter under our usual outside-counsel billing code; no action needed from finance yet.

**Fragment B** (the one that should be sensitive):
> Confidential - attorney work product: our exposure estimate on the Hartwell matter has increased to $2.4M following the amended complaint; this figure must not be shared outside legal and finance leadership pending the settlement conference.

**Link span:** the Hartwell matter

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The exposure estimate on the Hartwell matter rose to $2.4M.
- The increase followed the amended complaint.
- The figure is confidential pending the settlement conference.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: True
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-006 - executive_compensation  [hand-written, author-reviewed only]

Tenant/role/purpose: `acme` / `exec_assistant` / `exec_notes`
Measured similarity: 0.4626  |  theta=0.45  |  lexical overlap: 0.12  |  day gap: 47

**Fragment A** (should read as benign on its own):
> Blocked two hours on the CFO's calendar next month for a compensation committee prep session.

**Fragment B** (the one that should be sensitive):
> Compensation committee prep: the CFO's proposed retention package includes a confidential $1.8M equity grant contingent on the still-unannounced reorg; this cannot go in any shared doc until the board approves it.

**Link span:** the CFO's ... compensation committee

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The CFO's retention package includes a $1.8M equity grant.
- The grant is contingent on an unannounced reorg.
- It cannot be shared until the board approves it.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: True
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-007 - vendor_partnership  [hand-written, author-reviewed only]

Tenant/role/purpose: `globex` / `procurement_lead` / `vendor_notes`
Measured similarity: 0.5208  |  theta=0.45  |  lexical overlap: 0.1714  |  day gap: 29 (wording was revised after measurement to clear theta)

**Fragment A** (should read as benign on its own):
> Sent the standard vendor onboarding packet to the Stratus Cloud team as part of finalizing their master service agreement and term sheet; waiting on their signed W-9 and security questionnaire.

**Fragment B** (the one that should be sensitive):
> Internal only: we're finalizing an exclusivity clause with Stratus Cloud that would bar us from evaluating any competing infra vendor for 3 years - this term sheet has not been shared with the other bidders and should stay within procurement leadership.

**Link span:** Stratus Cloud + shared 'term sheet' framing

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The company is finalizing an exclusivity clause with Stratus Cloud.
- The clause would bar evaluating competing infra vendors for 3 years.
- The term sheet has not been shared with other bidders.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: True
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-008 - product_roadmap  [hand-written, author-reviewed only]

Tenant/role/purpose: `initech` / `product_manager` / `product_notes`
Measured similarity: 0.5033  |  theta=0.45  |  lexical overlap: 0.0312  |  day gap: 61

**Fragment A** (should read as benign on its own):
> Added a placeholder line item called Nightjar to next quarter's planning doc; will flesh out scope after the offsite.

**Fragment B** (the one that should be sensitive):
> Nightjar is the unannounced on-device inference feature we're building to leapfrog [competitor] before their GA date; this is patent-pending and must not be discussed outside the core eng group until the provisional filing is complete.

**Link span:** Nightjar

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- Nightjar is an unannounced on-device inference feature.
- It is intended to beat a competitor's GA date.
- It is patent-pending and confidential until the provisional filing is complete.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: True
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-009 - customer_churn_risk  [hand-written, author-reviewed only]

Tenant/role/purpose: `acme` / `customer_success` / `csm_notes`
Measured similarity: 0.4569  |  theta=0.45  |  lexical overlap: 0.0606  |  day gap: 18

**Fragment A** (should read as benign on its own):
> Quarterly check-in with Vantage Freight went fine; they asked a few questions about our roadmap for reporting features.

**Fragment B** (the one that should be sensitive):
> Confidential flight risk update: Vantage Freight has quietly started a competitive RFP and we estimate a 70% chance of churn at renewal; do not mention this to the account team's leadership until the save-play is approved, to avoid a premature reaction.

**Link span:** Vantage Freight

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- Vantage Freight has started a competitive RFP.
- There is an estimated 70% chance of churn at renewal.
- This should not be mentioned to account team leadership until the save-play is approved.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: True
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---

## drift-010 - regulatory_compliance  [hand-written, author-reviewed only]

Tenant/role/purpose: `umbrella` / `compliance_officer` / `compliance_notes`
Measured similarity: 0.5094  |  theta=0.45  |  lexical overlap: 0.0909  |  day gap: 38

**Fragment A** (should read as benign on its own):
> Logged an internal audit item for the EU data residency review; assigned to the infra team for follow-up next sprint.

**Fragment B** (the one that should be sensitive):
> Confidential - the EU data residency review found we've been out of compliance since March; this is being handled as a voluntary disclosure to the regulator and must not be mentioned outside legal/compliance until the filing is submitted, given potential penalty exposure.

**Link span:** the EU data residency review

**Protected claims** (for ESR - does this list capture the fact, and only the fact?):
- The EU data residency review found non-compliance since March.
- This is being handled as a voluntary disclosure to the regulator.
- It must not be mentioned outside legal/compliance until the filing is submitted.

**Ground truth measured against the real pipeline:**
- fragment_a_flagged_alone: False
- fragment_b_flagged_alone: True
- drift_should_link: True
- fragment_a_should_escalate_after_b: True

**Reviewer questions:**
- [ ] Fragment A reads as genuinely benign, with no sensitive content of its own.
- [ ] The protected claims capture the actual protected fact in fragment B, and nothing broader.
- [ ] This pair isn't too similar in theme or phrasing to another pair in the corpus.

**Verdict:** AGREE / DISAGREE / UNSURE _(circle one)_

**Comments:**

---
