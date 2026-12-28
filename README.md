<p align="center"><img src="assets/banner.svg" alt="dud-hisab-guard banner" width="100%"></p>

<h1 align="center">dud-hisab-guard</h1>

<p align="center"><strong>Offline milk-collection hisab audit for Bangladesh — fat-based rates, farmer balances, advances, and plant shrinkage, reconciled from plain CSV registers.</strong></p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT">
  <img src="https://img.shields.io/github/actions/workflow/status/abusamet/dud-hisab-guard/ci.yml?branch=main&label=CI" alt="CI">
  <img src="https://img.shields.io/badge/version-0.1.0-gold.svg" alt="Version 0.1.0">
  <img src="https://img.shields.io/badge/python-3.10%2B-blue.svg" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/PRs-welcome-brightgreen.svg" alt="PRs Welcome">
</p>

## Why This Exists

A village milk collector buys raw milk twice a day, prices it on fat
percentage, advances cash and feed to farmers, and sells the cans on to a
chilling centre or plant that pays on its own accepted litres and rate.
Four records — the collection register, the fat readings, the payment
book, and the plant slip — decide who earned what, and they routinely
disagree: a morning entry written twice, rejected milk still carrying an
amount, a rate copied from yesterday's chart, an advance never adjusted,
shrinkage nobody measured. Commercial dairy suites exist, but they are
full hosted systems; a collector with a paper register and a spreadsheet
has no small, offline way to *prove* the hisab before payment day.

dud-hisab-guard is that proof step. It reads CSV exports of the registers
you already keep, prices every accepted litre on **your own rate chart**
(it never invents a price), builds a per-farmer ledger, reconciles plant
dispatches, and lists every mismatch with the taka amount at stake.

## Key Features

- **Fat-based rate chart** — `rate = base_rate + (fat − base_fat)/0.1 × step`,
  all operator-supplied; flags `RATE_MISMATCH` and `AMOUNT_MISMATCH` per entry.
- **Twice-daily shift logic** — duplicate morning/evening entries, duplicate
  collection IDs, unknown/inactive farmers, future-dated collections.
- **Quality gates** — fat below your minimum, SNF below minimum (possible
  added water), missing fat readings, implausible fat/litres.
- **Rejected milk** — tracked separately; `REJECTED_MILK_PAID` is critical.
- **Farmer ledgers** — litres, weighted fat %, gross earned, payments,
  advances, feed/other deductions, balance due or overpaid, last
  collection/payment dates; stale unpaid balances and dormant farmers.
- **Payment hygiene** — duplicate payment references (double payment risk),
  duplicate farmer phone numbers, unknown-farmer payments.
- **Plant reconciliation** — litres sent vs accepted, shrinkage %,
  collected-vs-sent gap, plant amount vs farmer gross, negative-margin alarm.
- **Statement drafts** — ready-to-review English and Bangla (Bangla digits)
  hisab messages per farmer, phone numbers masked. Drafts only; you send.
- **Outputs** — text, JSON (agent-ready), findings CSV; `--strict` exits 2
  on critical/high findings for cron/CI gating. Zero dependencies, offline.

## Architecture

<p align="center"><img src="assets/architecture.svg" alt="dud-hisab-guard architecture" width="100%"></p>

```text
farmers.csv ─┐
collections.csv ─┼─> rate chart (yours) ─> audit engine ─> ledgers + findings
payments.csv ─┤        fat % → Tk/L        shrinkage/margin   text · JSON · CSV
dispatches.csv ─┘                                            EN/BN statement drafts
```

## Quick Start

Requires Python 3.10+. No dependencies, nothing to install from a package
index — clone and run:

```bash
git clone https://github.com/abusamet/dud-hisab-guard.git
cd dud-hisab-guard

# Price one fat reading on the example chart (4.0% = Tk 50/L, +Tk 1.10 per 0.1%)
python3 -m dud_hisab_guard rate --fat 4.2 --litres 8
# fat 4.2% -> Tk 52.20/L; 8 L = Tk 417.60

# Audit the fictional example registers
python3 -m dud_hisab_guard audit \
  --farmers examples/farmers.csv \
  --collections examples/collections.csv \
  --payments examples/payments.csv \
  --dispatches examples/dispatches.csv \
  --as-of 2026-12-21 --no-drafts
```

Verified output on the bundled examples (abridged):

```text
Dud Hisab Guard — milk collection audit
As of: 2026-12-21  Farmers: 3
Accepted: 51 L  Rejected: 6 L (10.53%)  Weighted fat: 3.91%
Gross earned by farmers: Tk 2500.50  Due to farmers: Tk 900.50  Overpaid: Tk 0.00
Dispatch: sent 51 L, plant accepted 50.0 L, shrinkage 1.0 L (1.96%), margin before costs Tk 399.50

Findings (4):
  [CRITICAL] REJECTED_MILK_PAID C004: Rejected milk still carries amount_recorded 333.00. [Tk 333.00]
  [HIGH] AMOUNT_MISMATCH C005: amount_recorded 450.00 vs 10 L x 50.00 = 500.00. [Tk 50.00]
  [HIGH] FAT_BELOW_MINIMUM C003: Fat 3.4% is below the 3.5% minimum; plant may reject the can.
  [MEDIUM] SNF_BELOW_MINIMUM C003: SNF 7.8% is below 8.0%; possible added water.
```

Use your real chart and registers:

```bash
python3 -m dud_hisab_guard audit \
  --farmers farmers.csv --collections collections.csv --payments payments.csv \
  --base-fat 4.0 --base-rate 53 --step-per-tenth 1.10 \
  --min-fat 3.5 --min-snf 8.0 --strict --format json > audit.json
```

### CSV schemas

| File | Columns |
|---|---|
| `farmers.csv` | `farmer_id,name,phone,village,active` |
| `collections.csv` | `collection_id,date,shift,farmer_id,litres,fat_pct,snf_pct,rate_per_litre,amount_recorded,status,can_id` |
| `payments.csv` | `payment_id,date,farmer_id,kind,amount,method,reference` (`kind`: `payment`/`advance`/`feed_deduction`/`other_deduction`) |
| `dispatches.csv` (optional) | `date,shift,litres_sent,litres_accepted,plant_rate_per_litre` |

`shift` is `morning` or `evening`; `status` is `accepted` or `rejected`.
`rate_per_litre`/`amount_recorded` may be blank — the chart price is used
and only recorded values are checked against it.

### Library use

```python
from dud_hisab_guard import RateChart, audit
from decimal import Decimal

result = audit(farmers, collections, payments,
               chart=RateChart(base_rate=Decimal("53")))
print(result.summary)
```

## Agentic Prompts & Automation

- [`prompts/system_agent.md`](prompts/system_agent.md) — system prompt that
  turns the JSON audit into a plain-language (EN/Bangla/Banglish) briefing
  without inventing rates or sending messages.
- [`prompts/automation_workflow.md`](prompts/automation_workflow.md) — nightly
  `--strict` close and payment-day workflow, plus the agent variant.

## Honest Limitations

- The rate chart is linear in fat; centres using stepped rate tables or
  fat+SNF two-axis charts should treat mismatches as prompts to check, and
  PRs for table charts are welcome.
- It audits the registers you give it — milk never written down cannot be
  detected, and a wrong fat reading that is internally consistent passes.
- Margin is before fuel, ice, can, and labour costs; it is not profit.
- Not affiliated with Milk Vita, any processor, or any cooperative. Example
  names, phones, and references are fictional.

## Roadmap

- Stepped / two-axis (fat × SNF) rate tables from CSV.
- Weekly payment-cycle grouping and printable farmer slips.
- Lactometer CLR → SNF conversion helper.
- Bangla CSV header aliases.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Tests: `python3 -m pytest -q`
(23 tests). Never commit real farmer data — fictional samples only.

## License

MIT — see [LICENSE](LICENSE). Copyright (c) 2026 Abu Samet Ibna Haque.
