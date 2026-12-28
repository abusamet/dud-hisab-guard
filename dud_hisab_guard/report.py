# SPDX-License-Identifier: MIT
"""Text / JSON / CSV rendering for dud-hisab-guard audits."""
from __future__ import annotations

import csv
import io
import json

from .core import AuditResult, money, statement_drafts


def render_text(result: AuditResult, include_drafts: bool = True) -> str:
    s = result.summary
    lines = [
        "Dud Hisab Guard — milk collection audit",
        f"As of: {s['as_of']}  Farmers: {s['farmers']}",
        f"Accepted: {s['litres_accepted']} L  Rejected: {s['litres_rejected']} L "
        f"({s['rejection_rate_pct']}%)  Weighted fat: {s['weighted_fat_pct']}%",
        f"Gross earned by farmers: Tk {s['gross_earned']}  "
        f"Due to farmers: Tk {s['balance_due_to_farmers']}  "
        f"Overpaid: Tk {s['overpaid_to_farmers']}",
    ]
    if s["dispatch"]:
        d = s["dispatch"]
        lines.append(
            f"Dispatch: sent {d['litres_sent']} L, plant accepted {d['litres_accepted_by_plant']} L, "
            f"shrinkage {d['shrinkage_litres']} L ({d['shrinkage_pct']}%), "
            f"margin before costs Tk {d['collector_margin_before_costs']}")
    lines += ["", "Farmer ledgers:"]
    for ledger in sorted(result.ledgers.values(), key=lambda l: l.farmer_id):
        lines.append(
            f"  {ledger.farmer_id} {ledger.name} ({ledger.phone_masked}) "
            f"{ledger.litres_accepted} L fat {ledger.weighted_fat}% "
            f"earned Tk {money(ledger.gross_earned)} balance Tk {ledger.balance_due}")
    lines += ["", f"Findings ({len(result.findings)}):"]
    if not result.findings:
        lines.append("  none — registers reconcile")
    for f in result.findings:
        amount = f" [Tk {f.amount}]" if f.amount is not None else ""
        lines.append(f"  [{f.severity.upper()}] {f.code} {f.subject}: {f.detail}{amount}")
    if include_drafts:
        lines += ["", "Statement drafts (review before sending):"]
        for draft in statement_drafts(result):
            lines.append(f"  {draft['farmer_id']} {draft['name']} ({draft['phone_masked']}): {draft['en']}")
            lines.append(f"    BN: {draft['bn']}")
    return "\n".join(lines) + "\n"


def render_json(result: AuditResult) -> str:
    payload = {
        "summary": result.summary,
        "farmers": [l.as_dict() for l in sorted(result.ledgers.values(), key=lambda x: x.farmer_id)],
        "findings": [f.as_dict() for f in result.findings],
        "statement_drafts": statement_drafts(result),
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def render_findings_csv(result: AuditResult) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["severity", "code", "subject", "detail", "amount"])
    for f in result.findings:
        writer.writerow([f.severity, f.code, f.subject, f.detail,
                         str(f.amount) if f.amount is not None else ""])
    return buffer.getvalue()
