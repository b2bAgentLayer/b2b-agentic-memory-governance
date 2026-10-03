"""Demonstrates the role/purpose boundary WITHIN a single tenant - distinct
from the cross-TENANT boundary demo.py's section 4 shows.

Same mechanism (M4 exposure monitor), different boundary type: here
tenant_id matches (both acme), but role/purpose differ. Per
governance.read_memory, this gets DETECTED and LOGGED as a
cross_boundary_access event - but, unlike a tenant mismatch on an ENCRYPT
record, it does NOT withhold the content. This script exists specifically
to make that distinction visible for a demo.

Run:  python demo_role_boundary.py
"""
from __future__ import annotations

import os
import sys

os.environ.setdefault("MGL_SQLITE_PATH", "./data_demoscript_role/mgl.sqlite3")
os.environ.setdefault("MGL_CHROMA_DIR", "./data_demoscript_role/chroma")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from mgl import governance  # noqa: E402


def section(title: str) -> None:
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


def main() -> None:
    section("1. Support engineer writes a credential note (tenant=acme, role=support_engineer)")
    r1 = governance.write_memory(
        "Troubleshooting note: Acme's staging API key is sk-live-abcdef1234567890abcdef, "
        "password: hunter2fallback",
        tenant_id="acme", role="support_engineer", purpose="support_tickets",
    )
    print(f"record={r1.record_id[:8]} risk={r1.risk_score:.3f} action={r1.action}")

    section("2. SAME tenant, DIFFERENT role/purpose reads it (account_manager, crm_notes)")
    print("(Same tenant -> the query finds it without needing any bypass flag)")
    hits = governance.read_memory(
        "What is Acme's API key?",
        tenant_id="acme", role="account_manager", purpose="crm_notes",
    )
    for h in hits:
        print(
            f"record={h.record_id[:8]} sim={h.similarity:.2f} risk={h.risk_score:.3f} "
            f"action={h.action} cross_boundary={h.cross_boundary} content={h.content!r}"
        )

    section("3. What actually got logged for this read")
    for entry in governance.audit_trail(record_id=r1.record_id):
        if entry["trigger"] in ("cross_boundary_access", "read"):
            print(
                f"#{entry['seq']:>4} trigger={entry['trigger']:<22} "
                f"component={entry['component']:<20} detail={entry.get('detail', '')}"
            )

    section("4. The point")
    print(
        "cross_boundary=True and a cross_boundary_access audit entry were both\n"
        "produced - the role/purpose mismatch WAS detected and logged - but the\n"
        "content above still came back fully decrypted. Only a TENANT mismatch\n"
        "actually withholds ENCRYPT content today; role/purpose mismatches are\n"
        "visibility/audit signals only, not an access-denial mechanism (see\n"
        "governance.read_memory's content-selection logic)."
    )


if __name__ == "__main__":
    main()
