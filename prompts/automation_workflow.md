# Automation workflow — weekly hisab close

1. Export/maintain four CSVs: `farmers.csv`, `collections.csv`,
   `payments.csv`, `dispatches.csv` (schemas in the README).
2. Every evening after the evening shift, run:

   ```bash
   python -m dud_hisab_guard audit --farmers farmers.csv \
     --collections collections.csv --payments payments.csv \
     --dispatches dispatches.csv --strict --format json > audit.json
   ```

3. If the exit code is 2, fix critical/high findings in the register
   (duplicate entries, rejected milk paid, amount mismatches) before
   any farmer payment goes out.
4. On payment day, run the text report, review each EN/BN statement
   draft, and send it yourself through your usual channel.
5. Archive `audit.json` with the week's register; never edit past
   findings away — correct the register and re-run.

## Agent variant

Give `audit.json` plus `prompts/system_agent.md` to your AI assistant
for a plain-language weekly summary. The CLI remains the source of
truth; the agent only explains it.
