# SPDX-License-Identifier: MIT
"""Offline audit engine for village milk-collection hisab (accounts).

A collector buys raw milk from farmers twice a day (morning/evening),
prices it on fat percentage, and sells it on to a chilling centre or
plant. The register, the fat readings, the advances and the plant's
accepted litres rarely agree. This module reconciles plain CSV exports
of those registers and reports every taka/litres mismatch it can prove
from the data itself. It never invents a rate: the rate chart is
supplied by the operator.
"""
from __future__ import annotations

import csv
import io
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")
BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def dec(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "")
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw).strip())
    except ValueError:
        return None


def mask_phone(phone: str) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) < 7:
        return "***" if digits else ""
    return f"{digits[:4]}***{digits[-3:]}"


def bn_number(value: object) -> str:
    return str(value).translate(BN_DIGITS)


@dataclass(frozen=True)
class RateChart:
    """Linear fat-based rate chart supplied by the operator.

    rate(fat) = base_rate + (fat - base_fat) / 0.1 * step_per_tenth
    """

    base_fat: Decimal = Decimal("4.0")
    base_rate: Decimal = Decimal("50")
    step_per_tenth: Decimal = Decimal("1.10")
    min_fat: Decimal = Decimal("3.5")
    min_snf: Decimal = Decimal("8.0")
    max_fat: Decimal = Decimal("6.5")
    max_litres_per_shift: Decimal = Decimal("100")

    def rate_for(self, fat: Decimal) -> Decimal:
        steps = (fat - self.base_fat) / Decimal("0.1")
        return money(self.base_rate + steps * self.step_per_tenth)


@dataclass
class Finding:
    severity: str  # critical | high | medium | low
    code: str
    subject: str
    detail: str
    amount: Decimal | None = None

    def as_dict(self) -> dict:
        return {
            "severity": self.severity,
            "code": self.code,
            "subject": self.subject,
            "detail": self.detail,
            "amount": str(self.amount) if self.amount is not None else None,
        }


@dataclass
class FarmerLedger:
    farmer_id: str
    name: str = ""
    phone_masked: str = ""
    village: str = ""
    active: bool = True
    litres_accepted: Decimal = Decimal("0")
    litres_rejected: Decimal = Decimal("0")
    collections: int = 0
    gross_earned: Decimal = Decimal("0")
    payments: Decimal = Decimal("0")
    advances: Decimal = Decimal("0")
    deductions: Decimal = Decimal("0")
    last_collection: date | None = None
    last_payment: date | None = None
    fat_litres: Decimal = Decimal("0")  # sum(fat * litres) for weighted avg

    @property
    def balance_due(self) -> Decimal:
        """Positive: collector still owes the farmer. Negative: overpaid."""
        return money(self.gross_earned - self.payments - self.advances - self.deductions)

    @property
    def weighted_fat(self) -> Decimal | None:
        if self.litres_accepted == 0:
            return None
        return (self.fat_litres / self.litres_accepted).quantize(Decimal("0.01"))

    def as_dict(self) -> dict:
        return {
            "farmer_id": self.farmer_id,
            "name": self.name,
            "phone_masked": self.phone_masked,
            "village": self.village,
            "active": self.active,
            "collections": self.collections,
            "litres_accepted": str(self.litres_accepted),
            "litres_rejected": str(self.litres_rejected),
            "weighted_fat_pct": str(self.weighted_fat) if self.weighted_fat is not None else None,
            "gross_earned": str(money(self.gross_earned)),
            "payments": str(money(self.payments)),
            "advances": str(money(self.advances)),
            "deductions": str(money(self.deductions)),
            "balance_due": str(self.balance_due),
            "last_collection": self.last_collection.isoformat() if self.last_collection else None,
            "last_payment": self.last_payment.isoformat() if self.last_payment else None,
        }


@dataclass
class AuditResult:
    as_of: date
    chart: RateChart
    ledgers: dict[str, FarmerLedger] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    dispatch_summary: dict = field(default_factory=dict)

    def add(self, severity: str, code: str, subject: str, detail: str,
            amount: Decimal | None = None) -> None:
        self.findings.append(Finding(severity, code, subject, detail, amount))

    @property
    def summary(self) -> dict:
        ledgers = list(self.ledgers.values())
        accepted = sum((l.litres_accepted for l in ledgers), Decimal("0"))
        rejected = sum((l.litres_rejected for l in ledgers), Decimal("0"))
        gross = sum((l.gross_earned for l in ledgers), Decimal("0"))
        due = sum((l.balance_due for l in ledgers if l.balance_due > 0), Decimal("0"))
        overpaid = sum((-l.balance_due for l in ledgers if l.balance_due < 0), Decimal("0"))
        fat_litres = sum((l.fat_litres for l in ledgers), Decimal("0"))
        by_severity: dict[str, int] = defaultdict(int)
        for f in self.findings:
            by_severity[f.severity] += 1
        return {
            "as_of": self.as_of.isoformat(),
            "farmers": len(ledgers),
            "litres_accepted": str(accepted),
            "litres_rejected": str(rejected),
            "rejection_rate_pct": str(money(rejected * 100 / (accepted + rejected)))
            if (accepted + rejected) > 0 else "0.00",
            "weighted_fat_pct": str((fat_litres / accepted).quantize(Decimal("0.01")))
            if accepted > 0 else None,
            "gross_earned": str(money(gross)),
            "balance_due_to_farmers": str(money(due)),
            "overpaid_to_farmers": str(money(overpaid)),
            "findings_by_severity": dict(sorted(by_severity.items())),
            "dispatch": self.dispatch_summary,
        }


def read_csv_text(text: str) -> list[dict]:
    rows = []
    for row in csv.DictReader(io.StringIO(text)):
        rows.append({(k or "").strip().lower(): (v.strip() if isinstance(v, str) else v)
                     for k, v in row.items() if k})
    return rows


def audit(farmers: list[dict], collections: list[dict], payments: list[dict],
          dispatches: list[dict] | None = None, chart: RateChart | None = None,
          as_of: date | None = None, tolerance: Decimal = Decimal("1.00"),
          stale_days: int = 10, dormant_days: int = 7) -> AuditResult:
    chart = chart or RateChart()
    dates = [parse_date(r.get("date")) for r in collections + payments]
    dates = [d for d in dates if d]
    result = AuditResult(as_of=as_of or (max(dates) if dates else date.today()), chart=chart)

    # --- farmers ---------------------------------------------------------
    phones: dict[str, str] = {}
    for row in farmers:
        fid = (row.get("farmer_id") or "").strip()
        if not fid:
            result.add("medium", "FARMER_MISSING_ID", "farmers.csv", "Row without farmer_id skipped.")
            continue
        if fid in result.ledgers:
            result.add("high", "DUPLICATE_FARMER_ID", fid, "farmer_id appears more than once.")
            continue
        phone = row.get("phone") or ""
        digits = "".join(ch for ch in phone if ch.isdigit())
        if digits and digits in phones:
            result.add("medium", "DUPLICATE_PHONE", fid,
                       f"Phone also registered to {phones[digits]}; payments may go to the wrong farmer.")
        elif digits:
            phones[digits] = fid
        result.ledgers[fid] = FarmerLedger(
            farmer_id=fid, name=row.get("name") or "", phone_masked=mask_phone(phone),
            village=row.get("village") or "",
            active=(row.get("active") or "yes").strip().lower() not in ("no", "false", "0", "inactive"),
        )

    # --- collections -----------------------------------------------------
    seen_collection_ids: set[str] = set()
    seen_shift: set[tuple[str, str, str]] = set()
    for row in collections:
        cid = (row.get("collection_id") or "").strip()
        fid = (row.get("farmer_id") or "").strip()
        when = parse_date(row.get("date"))
        shift = (row.get("shift") or "").strip().lower()
        litres = dec(row.get("litres"))
        fat = dec(row.get("fat_pct"))
        snf = dec(row.get("snf_pct"))
        recorded_rate = dec(row.get("rate_per_litre"))
        recorded_amount = dec(row.get("amount_recorded"))
        status = (row.get("status") or "accepted").strip().lower()
        subject = cid or f"{fid}@{row.get('date')}/{shift}"

        if cid:
            if cid in seen_collection_ids:
                result.add("critical", "DUPLICATE_COLLECTION_ID", subject,
                           "collection_id repeated; the same milk may be paid twice.")
            seen_collection_ids.add(cid)
        shift_key = (fid, row.get("date") or "", shift)
        if fid and shift in ("morning", "evening"):
            if shift_key in seen_shift:
                result.add("high", "DUPLICATE_SHIFT_ENTRY", subject,
                           f"Farmer {fid} already has a {shift} entry on {row.get('date')}.")
            seen_shift.add(shift_key)
        elif shift not in ("morning", "evening"):
            result.add("low", "UNKNOWN_SHIFT", subject, f"Shift '{shift}' is not morning/evening.")

        ledger = result.ledgers.get(fid)
        if ledger is None:
            result.add("critical", "UNKNOWN_FARMER", subject,
                       f"Collection for farmer_id '{fid}' who is not in farmers.csv.")
            continue
        if when is None:
            result.add("medium", "BAD_DATE", subject, f"Unparseable date '{row.get('date')}'.")
            continue
        if when > result.as_of:
            result.add("medium", "FUTURE_COLLECTION", subject,
                       f"Collection dated {when} is after as-of {result.as_of}.")
        if not ledger.active:
            result.add("high", "INACTIVE_FARMER_COLLECTION", subject,
                       f"Farmer {fid} is marked inactive but milk was recorded.")
        if litres is None or litres <= 0:
            result.add("high", "BAD_LITRES", subject, f"Litres '{row.get('litres')}' is not positive.")
            continue
        if litres > chart.max_litres_per_shift:
            result.add("medium", "IMPLAUSIBLE_LITRES", subject,
                       f"{litres} L in one shift exceeds the {chart.max_litres_per_shift} L sanity cap.")

        ledger.collections += 1
        if ledger.last_collection is None or when > ledger.last_collection:
            ledger.last_collection = when

        if status == "rejected":
            ledger.litres_rejected += litres
            if recorded_amount is not None and recorded_amount > 0:
                result.add("critical", "REJECTED_MILK_PAID", subject,
                           f"Rejected milk still carries amount_recorded {money(recorded_amount)}.",
                           money(recorded_amount))
            continue

        ledger.litres_accepted += litres
        if fat is None:
            result.add("high", "MISSING_FAT", subject,
                       "Accepted milk without a fat reading cannot be priced on the chart.")
            earned = recorded_amount or Decimal("0")
        else:
            ledger.fat_litres += fat * litres
            if fat < chart.min_fat:
                result.add("high", "FAT_BELOW_MINIMUM", subject,
                           f"Fat {fat}% is below the {chart.min_fat}% minimum; plant may reject the can.")
            if fat > chart.max_fat:
                result.add("medium", "FAT_IMPLAUSIBLY_HIGH", subject,
                           f"Fat {fat}% exceeds {chart.max_fat}%; re-check the analyser/lactometer entry.")
            expected_rate = chart.rate_for(fat)
            earned = money(litres * expected_rate)
            if recorded_rate is not None and abs(recorded_rate - expected_rate) > Decimal("0.05"):
                result.add("high", "RATE_MISMATCH", subject,
                           f"Recorded rate {recorded_rate}/L but chart rate for {fat}% fat is "
                           f"{expected_rate}/L.", money(abs(recorded_rate - expected_rate) * litres))
            if recorded_amount is not None and abs(recorded_amount - earned) > tolerance:
                result.add("high", "AMOUNT_MISMATCH", subject,
                           f"amount_recorded {money(recorded_amount)} vs {litres} L x "
                           f"{expected_rate} = {earned}.", money(abs(recorded_amount - earned)))
        if snf is not None and snf < chart.min_snf:
            result.add("medium", "SNF_BELOW_MINIMUM", subject,
                       f"SNF {snf}% is below {chart.min_snf}%; possible added water.")
        ledger.gross_earned += earned

    # --- payments ----------------------------------------------------------
    seen_refs: dict[str, str] = {}
    for row in payments:
        pid = (row.get("payment_id") or "").strip()
        fid = (row.get("farmer_id") or "").strip()
        kind = (row.get("kind") or "payment").strip().lower()
        amount = dec(row.get("amount"))
        when = parse_date(row.get("date"))
        ref = (row.get("reference") or "").strip()
        subject = pid or f"{fid}@{row.get('date')}"
        ledger = result.ledgers.get(fid)
        if ledger is None:
            result.add("critical", "PAYMENT_UNKNOWN_FARMER", subject,
                       f"Payment for farmer_id '{fid}' who is not in farmers.csv.")
            continue
        if amount is None or amount <= 0:
            result.add("high", "BAD_PAYMENT_AMOUNT", subject, f"Amount '{row.get('amount')}' is not positive.")
            continue
        if ref:
            if ref in seen_refs:
                result.add("critical", "DUPLICATE_PAYMENT_REFERENCE", subject,
                           f"Reference '{ref}' already used by {seen_refs[ref]}; possible double payment.",
                           money(amount))
            seen_refs[ref] = subject
        if kind == "advance":
            ledger.advances += amount
        elif kind in ("feed_deduction", "other_deduction", "deduction"):
            ledger.deductions += amount
        elif kind == "payment":
            ledger.payments += amount
        else:
            result.add("low", "UNKNOWN_PAYMENT_KIND", subject,
                       f"Kind '{kind}' treated as a payment.")
            ledger.payments += amount
        if when and (ledger.last_payment is None or when > ledger.last_payment):
            ledger.last_payment = when

    # --- per-farmer balances -------------------------------------------------
    for ledger in result.ledgers.values():
        balance = ledger.balance_due
        if balance < -tolerance:
            result.add("high", "FARMER_OVERPAID", ledger.farmer_id,
                       f"Paid/advanced/deducted exceeds earned by {money(-balance)} "
                       f"(earned {money(ledger.gross_earned)}).", money(-balance))
        if balance > tolerance and ledger.last_collection is not None:
            anchor = ledger.last_payment or ledger.last_collection
            age = (result.as_of - anchor).days
            if age > stale_days:
                result.add("medium", "STALE_UNPAID_BALANCE", ledger.farmer_id,
                           f"{money(balance)} due and no payment for {age} days "
                           f"(cycle limit {stale_days}).", money(balance))
        if ledger.active and ledger.collections == 0:
            result.add("low", "FARMER_NO_COLLECTIONS", ledger.farmer_id,
                       "Active farmer with no collections in the period.")
        elif (ledger.active and ledger.last_collection is not None
              and (result.as_of - ledger.last_collection).days > dormant_days):
            result.add("low", "FARMER_DORMANT", ledger.farmer_id,
                       f"No milk for {(result.as_of - ledger.last_collection).days} days; "
                       "farmer may have switched collector.")

    # --- dispatch to plant -----------------------------------------------------
    if dispatches:
        sent = accepted = plant_amount = Decimal("0")
        for row in dispatches:
            when = parse_date(row.get("date"))
            litres_sent = dec(row.get("litres_sent")) or Decimal("0")
            litres_accepted = dec(row.get("litres_accepted"))
            rate = dec(row.get("plant_rate_per_litre"))
            subject = f"dispatch@{row.get('date')}/{(row.get('shift') or '').strip().lower()}"
            sent += litres_sent
            if litres_accepted is None:
                result.add("medium", "DISPATCH_ACCEPTED_MISSING", subject,
                           "Plant-accepted litres not recorded; shrinkage cannot be proven.")
                continue
            accepted += litres_accepted
            if litres_accepted > litres_sent:
                result.add("high", "PLANT_ACCEPTED_MORE_THAN_SENT", subject,
                           f"Plant accepted {litres_accepted} L but only {litres_sent} L was sent.")
            if rate is not None:
                plant_amount += money(litres_accepted * rate)
            if when is None:
                result.add("low", "DISPATCH_BAD_DATE", subject, "Unparseable dispatch date.")
        collected = sum((l.litres_accepted for l in result.ledgers.values()), Decimal("0"))
        gross = sum((l.gross_earned for l in result.ledgers.values()), Decimal("0"))
        shrinkage = sent - accepted
        result.dispatch_summary = {
            "litres_sent": str(sent),
            "litres_accepted_by_plant": str(accepted),
            "shrinkage_litres": str(shrinkage),
            "shrinkage_pct": str(money(shrinkage * 100 / sent)) if sent > 0 else "0.00",
            "collected_vs_sent_litres": str(collected - sent),
            "plant_amount": str(money(plant_amount)),
            "farmer_gross": str(money(gross)),
            "collector_margin_before_costs": str(money(plant_amount - gross)),
        }
        if sent > 0 and shrinkage * 100 / sent > Decimal("3"):
            result.add("high", "HIGH_SHRINKAGE", "dispatch",
                       f"Shrinkage {shrinkage} L ({money(shrinkage * 100 / sent)}%) exceeds 3%; "
                       "spoilage, spillage or short measure is eating the margin.")
        if abs(collected - sent) > Decimal("1"):
            result.add("medium", "COLLECTED_VS_SENT_GAP", "dispatch",
                       f"Accepted collections {collected} L vs dispatched {sent} L "
                       f"(gap {collected - sent} L).")
        if plant_amount > 0 and plant_amount < gross:
            result.add("high", "NEGATIVE_MARGIN", "dispatch",
                       f"Plant pays {money(plant_amount)} but farmers earned {money(gross)}; "
                       "the rate chart loses money before fuel/ice costs.",
                       money(gross - plant_amount))

    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    result.findings.sort(key=lambda f: (order.get(f.severity, 9), f.code, f.subject))
    return result


def statement_drafts(result: AuditResult) -> list[dict]:
    """Ready-to-send EN/BN payment statements; drafts only, never sent."""
    drafts = []
    for ledger in sorted(result.ledgers.values(), key=lambda l: l.farmer_id):
        balance = ledger.balance_due
        if balance == 0 and ledger.collections == 0:
            continue
        name = ledger.name or ledger.farmer_id
        if balance > 0:
            en = (f"Assalamu alaikum {name}, your milk hisab up to {result.as_of}: "
                  f"{ledger.litres_accepted} L accepted, earned Tk {money(ledger.gross_earned)}, "
                  f"paid/advanced Tk {money(ledger.payments + ledger.advances)}, "
                  f"deductions Tk {money(ledger.deductions)}. Balance due to you: Tk {balance}.")
            bn = (f"আসসালামু আলাইকুম {name}, {bn_number(result.as_of)} পর্যন্ত আপনার দুধের হিসাব: "
                  f"গৃহীত {bn_number(ledger.litres_accepted)} লিটার, মোট পাওনা {bn_number(money(ledger.gross_earned))} টাকা, "
                  f"পরিশোধ/অগ্রিম {bn_number(money(ledger.payments + ledger.advances))} টাকা, "
                  f"কর্তন {bn_number(money(ledger.deductions))} টাকা। আপনার বকেয়া পাওনা: {bn_number(balance)} টাকা।")
        elif balance < 0:
            en = (f"Assalamu alaikum {name}, your milk hisab up to {result.as_of}: "
                  f"earned Tk {money(ledger.gross_earned)} against payments/advances of "
                  f"Tk {money(ledger.payments + ledger.advances + ledger.deductions)}. "
                  f"Advance outstanding: Tk {money(-balance)}, to be adjusted against future milk.")
            bn = (f"আসসালামু আলাইকুম {name}, {bn_number(result.as_of)} পর্যন্ত আপনার দুধের হিসাব: "
                  f"পাওনা {bn_number(money(ledger.gross_earned))} টাকা, পরিশোধ/অগ্রিম "
                  f"{bn_number(money(ledger.payments + ledger.advances + ledger.deductions))} টাকা। "
                  f"অগ্রিম বাকি: {bn_number(money(-balance))} টাকা, পরবর্তী দুধের সঙ্গে সমন্বয় হবে।")
        else:
            en = f"Assalamu alaikum {name}, your milk hisab up to {result.as_of} is fully settled. Thank you."
            bn = f"আসসালামু আলাইকুম {name}, {bn_number(result.as_of)} পর্যন্ত আপনার দুধের হিসাব সম্পূর্ণ পরিশোধিত। ধন্যবাদ।"
        drafts.append({"farmer_id": ledger.farmer_id, "name": name,
                       "phone_masked": ledger.phone_masked, "balance_due": str(balance),
                       "en": en, "bn": bn})
    return drafts
