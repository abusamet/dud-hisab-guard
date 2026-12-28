# Changelog

## v0.1.0 — 2026-12-28

- Initial release: offline CSV audit of farmers, twice-daily collections,
  payments/advances/deductions, and optional plant dispatches.
- Fat-based linear rate chart supplied by the operator; rate and amount
  mismatch detection, rejected-milk-paid, duplicate shift/payment-reference,
  low fat/SNF, overpaid, stale-balance and dormant-farmer findings.
- Dispatch shrinkage and collector-margin reconciliation.
- Text/JSON/CSV reports, `--strict` exit code, EN/BN statement drafts with
  masked phone numbers.
