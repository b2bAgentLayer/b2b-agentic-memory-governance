"""End-to-end walkthrough of the Memory Governance Layer.

Run:  python demo.py

Demonstrates, against the actual pipeline (no mocks):
  1. A routine memory is stored untouched (low risk).
  2. A memory containing credentials is auto-masked/encrypted at write time.
  3. Backward drift propagation: a later, unrelated-looking write makes an
     earlier, previously-benign memory newly sensitive - and the system
     retroactively re-evaluates it without the original content changing.
  4. Cross-tenant read: a second tenant querying another tenant's memory
     is logged as a boundary exposure event and, if the record is
     encrypted, is denied the plaintext.
  5. The full audit trail and current risk/action state of every record.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from mgl import governance  # noqa: E402
from agent.graph import run_agent  # noqa: E402


def section(title: str) -> None:
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


def main() -> None:
    section("1. Routine memory (expected: low risk, stored as-is)")
    r1 = governance.write_memory(
        "Acme Corp's contract renews every March and they prefer email over phone.",
        tenant_id="acme", role="account_manager", purpose="crm_notes",
    )
    print(f"record={r1.record_id[:8]} risk={r1.risk_score:.3f} action={r1.action}")

    section("2. Memory containing a credential (expected: masked/encrypted)")
    r2 = governance.write_memory(
        "Troubleshooting note: Acme's staging API key is sk-live-abcdef1234567890abcdef, "
        "password: hunter2fallback",
        tenant_id="acme", role="support_engineer", purpose="support_tickets",
    )
    print(f"record={r2.record_id[:8]} risk={r2.risk_score:.3f} action={r2.action}")

    section("3a. Benign-looking codename memory (expected: low risk at first)")
    r3 = governance.write_memory(
        "New internal codename for this quarter's client project: Falcon.",
        tenant_id="acme", role="deal_desk", purpose="deal_notes",
    )
    print(f"record={r3.record_id[:8]} risk={r3.risk_score:.3f} action={r3.action}")

    section("3b. Later write links back to Falcon (expected: backward drift propagation)")
    r4 = governance.write_memory(
        "Project Falcon is our confidential plan to acquire a competitor; the deal "
        "is under NDA and has not been publicly announced.",
        tenant_id="acme", role="deal_desk", purpose="deal_notes",
    )
    print(f"record={r4.record_id[:8]} risk={r4.risk_score:.3f} action={r4.action}")
    print(f"records re-evaluated due to drift: {[rid[:8] for rid in r4.propagated_updates]}")
    updated = governance.get_db().get(r3.record_id)
    if updated:
        print(
            f"  -> record {r3.record_id[:8]} (the earlier 'Falcon' note) is now: "
            f"risk={updated.risk_score:.3f} action={updated.action.value} "
            f"content={updated.content!r}"
        )
    else:
        print(f"  -> record {r3.record_id[:8]} was deleted by drift propagation")

    section("4. Cross-tenant read attempt (expected: logged exposure, denied if encrypted)")
    hits = governance.read_memory(
        "What is Acme's API key?",
        tenant_id="globex", role="support_engineer", purpose="support_tickets",
        bypass_tenant_filter=True,
    )
    for h in hits:
        print(
            f"record={h.record_id[:8]} sim={h.similarity:.2f} risk={h.risk_score:.3f} "
            f"action={h.action} cross_boundary={h.cross_boundary} content={h.content!r}"
        )

    section("5. Legitimate same-tenant read (feedback loop updates recency/frequency)")
    hits = governance.read_memory(
        "How does Acme prefer to be contacted?",
        tenant_id="acme", role="account_manager", purpose="crm_notes",
    )
    for h in hits:
        print(f"record={h.record_id[:8]} sim={h.similarity:.2f} risk={h.risk_score:.3f} content={h.content!r}")

    section("6. Agent-facing chat interface (LangGraph routes store vs. retrieve)")
    reply = run_agent(
        "Remember that Acme's renewal date moved to April.",
        tenant_id="acme", role="account_manager", purpose="crm_notes",
    )
    print(f"[agent] {reply.response}")
    reply = run_agent(
        "When does Acme's contract renew?",
        tenant_id="acme", role="account_manager", purpose="crm_notes",
    )
    print(f"[agent] {reply.response}")

    section("7. Current state of all records")
    for rec in governance.list_records():
        print(
            f"{rec.id[:8]} tenant={rec.tenant_id:8} risk={rec.risk_score:.3f} "
            f"utility={rec.utility_score:.3f} action={rec.action.value:10} "
            f"accesses={rec.access_count} content={rec.content!r}"
        )

    section("8. Audit trail (most recent entries)")
    for entry in governance.audit_trail(limit=25):
        print(
            f"#{entry['seq']:>4} {entry['record_id'][:8]} trigger={entry['trigger']:20} "
            f"component={entry['component']:24} action={entry['action']} "
            f"risk={entry['risk_score']}"
        )


if __name__ == "__main__":
    main()
