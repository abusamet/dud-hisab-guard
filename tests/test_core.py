# SPDX-License-Identifier: MIT
import json
from datetime import date
from decimal import Decimal

from dud_hisab_guard.cli import main
from dud_hisab_guard.core import RateChart, audit, bn_number, mask_phone, statement_drafts
from dud_hisab_guard.report import render_findings_csv, render_json, render_text

FARMERS = [
    {"farmer_id": "F01", "name": "Rahim (fictional)", "phone": "01710000001", "village": "Charpara", "active": "yes"},
    {"farmer_id": "F02", "name": "Selina (fictional)", "phone": "01710000002", "village": "Charpara", "active": "yes"},
]


def coll(cid="C1", fid="F01", litres="10", fat="4.0", snf="8.5", rate="50.00",
         amount="500.00", status="accepted", when="2026-12-20", shift="morning"):
    return {"collection_id": cid, "date": when, "shift": shift, "farmer_id": fid,
            "litres": litres, "fat_pct": fat, "snf_pct": snf, "rate_per_litre": rate,
            "amount_recorded": amount, "status": status}


def pay(pid="P1", fid="F01", kind="payment", amount="500", ref="R1", when="2026-12-21"):
    return {"payment_id": pid, "date": when, "farmer_id": fid, "kind": kind,
            "amount": amount, "method": "cash", "reference": ref}


def codes(result):
    return [f.code for f in result.findings]


def test_rate_chart_linear():
    chart = RateChart()
    assert chart.rate_for(Decimal("4.0")) == Decimal("50.00")
    assert chart.rate_for(Decimal("4.2")) == Decimal("52.20")
    assert chart.rate_for(Decimal("3.8")) == Decimal("47.80")


def test_clean_audit_settles():
    r = audit(FARMERS, [coll()], [pay()], as_of=date(2026, 12, 21))
    assert r.ledgers["F01"].balance_due == Decimal("0.00")
    assert "AMOUNT_MISMATCH" not in codes(r)


def test_amount_mismatch_flagged_with_gap():
    r = audit(FARMERS, [coll(amount="450")], [], as_of=date(2026, 12, 21))
    f = [x for x in r.findings if x.code == "AMOUNT_MISMATCH"][0]
    assert f.amount == Decimal("50.00")


def test_rate_mismatch_flagged():
    r = audit(FARMERS, [coll(rate="48", amount="480")], [], as_of=date(2026, 12, 21))
    assert "RATE_MISMATCH" in codes(r)


def test_rejected_milk_paid_is_critical():
    r = audit(FARMERS, [coll(status="rejected")], [], as_of=date(2026, 12, 21))
    assert "REJECTED_MILK_PAID" in codes(r)
    assert r.ledgers["F01"].gross_earned == 0
    assert r.ledgers["F01"].litres_rejected == Decimal("10")


def test_duplicate_shift_and_collection_id():
    r = audit(FARMERS, [coll(), coll()], [], as_of=date(2026, 12, 21))
    assert "DUPLICATE_COLLECTION_ID" in codes(r)
    assert "DUPLICATE_SHIFT_ENTRY" in codes(r)


def test_unknown_farmer_and_payment():
    r = audit(FARMERS, [coll(fid="F99")], [pay(fid="F98")], as_of=date(2026, 12, 21))
    assert "UNKNOWN_FARMER" in codes(r)
    assert "PAYMENT_UNKNOWN_FARMER" in codes(r)


def test_low_fat_and_snf():
    r = audit(FARMERS, [coll(fat="3.2", snf="7.5", rate="41.20", amount="412")], [],
              as_of=date(2026, 12, 21))
    assert "FAT_BELOW_MINIMUM" in codes(r)
    assert "SNF_BELOW_MINIMUM" in codes(r)


def test_missing_fat_cannot_price():
    r = audit(FARMERS, [coll(fat="", rate="", amount="480")], [], as_of=date(2026, 12, 21))
    assert "MISSING_FAT" in codes(r)
    assert r.ledgers["F01"].gross_earned == Decimal("480")


def test_advance_and_deduction_balance():
    payments = [pay(amount="300"), pay(pid="P2", kind="advance", amount="150", ref="R2"),
                pay(pid="P3", kind="feed_deduction", amount="50", ref="R3")]
    r = audit(FARMERS, [coll()], payments, as_of=date(2026, 12, 21))
    assert r.ledgers["F01"].balance_due == Decimal("0.00")


def test_overpaid_flagged():
    r = audit(FARMERS, [coll()], [pay(amount="700")], as_of=date(2026, 12, 21))
    assert "FARMER_OVERPAID" in codes(r)
    assert r.summary["overpaid_to_farmers"] == "200.00"


def test_duplicate_payment_reference():
    r = audit(FARMERS, [coll()], [pay(), pay(pid="P2")], as_of=date(2026, 12, 21))
    assert "DUPLICATE_PAYMENT_REFERENCE" in codes(r)


def test_stale_unpaid_balance():
    r = audit(FARMERS, [coll(when="2026-12-01")], [], as_of=date(2026, 12, 21), stale_days=10)
    assert "STALE_UNPAID_BALANCE" in codes(r)


def test_dormant_farmer():
    r = audit(FARMERS, [coll(when="2026-12-01")], [pay(when="2026-12-02")],
              as_of=date(2026, 12, 21), dormant_days=7)
    assert "FARMER_DORMANT" in codes(r)


def test_dispatch_shrinkage_and_margin():
    dispatches = [{"date": "2026-12-20", "shift": "morning", "litres_sent": "10",
                   "litres_accepted": "9", "plant_rate_per_litre": "58"}]
    r = audit(FARMERS, [coll()], [pay()], dispatches=dispatches, as_of=date(2026, 12, 21))
    assert "HIGH_SHRINKAGE" in codes(r)
    assert r.dispatch_summary["collector_margin_before_costs"] == "22.00"


def test_negative_margin():
    dispatches = [{"date": "2026-12-20", "shift": "morning", "litres_sent": "10",
                   "litres_accepted": "10", "plant_rate_per_litre": "45"}]
    r = audit(FARMERS, [coll()], [], dispatches=dispatches, as_of=date(2026, 12, 21))
    assert "NEGATIVE_MARGIN" in codes(r)


def test_weighted_fat():
    rows = [coll(), coll(cid="C2", shift="evening", fat="5.0", rate="61.00", amount="610")]
    r = audit(FARMERS, rows, [], as_of=date(2026, 12, 21))
    assert r.ledgers["F01"].weighted_fat == Decimal("4.50")


def test_duplicate_phone_and_inactive():
    farmers = FARMERS + [{"farmer_id": "F03", "name": "X", "phone": "01710000001",
                          "village": "", "active": "no"}]
    r = audit(farmers, [coll(fid="F03")], [], as_of=date(2026, 12, 21))
    assert "DUPLICATE_PHONE" in codes(r)
    assert "INACTIVE_FARMER_COLLECTION" in codes(r)


def test_mask_and_bn_digits():
    assert mask_phone("01710000001") == "0171***001"
    assert bn_number("2026") == "২০২৬"


def test_statement_drafts_en_bn():
    r = audit(FARMERS, [coll()], [], as_of=date(2026, 12, 21))
    drafts = statement_drafts(r)
    f01 = [d for d in drafts if d["farmer_id"] == "F01"][0]
    assert "Balance due to you: Tk 500.00" in f01["en"]
    assert "৫০০.০০" in f01["bn"]
    assert "01710000001" not in f01["en"]


def test_reports_render():
    r = audit(FARMERS, [coll(amount="450")], [], as_of=date(2026, 12, 21))
    assert "AMOUNT_MISMATCH" in render_text(r)
    payload = json.loads(render_json(r))
    assert payload["summary"]["farmers"] == 2
    assert render_findings_csv(r).startswith("severity,code,subject")


def test_cli_rate(capsys):
    assert main(["rate", "--fat", "4.2", "--litres", "8"]) == 0
    assert "Tk 52.20/L" in capsys.readouterr().out


def test_cli_audit_strict(tmp_path, capsys):
    (tmp_path / "f.csv").write_text("farmer_id,name,phone,village,active\nF01,A,01710000001,V,yes\n")
    (tmp_path / "c.csv").write_text(
        "collection_id,date,shift,farmer_id,litres,fat_pct,snf_pct,rate_per_litre,amount_recorded,status\n"
        "C1,2026-12-20,morning,F01,10,4.0,8.5,50,450,accepted\n")
    (tmp_path / "p.csv").write_text("payment_id,date,farmer_id,kind,amount,method,reference\n")
    rc = main(["audit", "--farmers", str(tmp_path / "f.csv"), "--collections", str(tmp_path / "c.csv"),
               "--payments", str(tmp_path / "p.csv"), "--strict", "--no-drafts"])
    assert rc == 2
    assert "AMOUNT_MISMATCH" in capsys.readouterr().out
