# Day-Zero Close

A local finance workspace for tracing dispatches through payment tenders, settlement batches and bank credits. Synthetic data, sandbox ledger. No model, message, or live bank calls.

## Start here

On this Windows machine, open **Run Day-Zero.cmd** or visit [the running Streamlit app](http://127.0.0.1:8766). The launcher uses the saved close if one exists. On a new machine install Python 3.12 and uv, extract the pack so the selected folder directly contains `sales_report`, `oms`, `pg`, and `bank`, then run these commands.

```powershell
uv sync --frozen
.\make.cmd close DATA="D:\path\to\pack"
.\make.cmd ui
.\make.cmd test
.\make.cmd eval DATA="D:\path\to\pack"
```

With GNU Make the equivalent commands are `make close DATA=path/to/pack`, `make ui`, `make test`, and `make eval DATA=path/to/pack`. The default directory is `data/lenskart`. The direct single-command entry point on a new pack is `uv run --frozen python -m close0 path/to/pack`. Optional arguments include `--month 2026-07`, `--as-of 2027-01-31` and `--out path/to/separate-sandbox`. Streamlit reads the default `out` directory.

The snapshot defaults to 31 January 2027. Set the AS_OF environment variable or pass the CLI argument. The snapshot controls dispatch and evidence availability. An earlier cutoff cannot reconstruct historical revisions of a later export. The settings example is in [.env.example](.env.example). The key is empty. External providers remain disabled even if a key is present.

## Compare snapshots

**Current snapshot** shows each dispatch month's sales using the latest run cutoff. **Month-end** replays each completed dispatch month through its last calendar day in India. Select a month card, open Pending, then inspect an order. Switch views on that order to see what changed. The day picker narrows sales within the same month-end cutoff. **Compare CSV** downloads the six-month comparison in INR. The machine-readable `out/<run>/month-end.csv` uses paise.

These read-only reconstructions use the dated exports in the pack. They exclude later statements, settlements, courier outcomes, refunds and review decisions. Store cash awaits the reconciliation export expected on the second of the following month. A report delay can therefore leave a tender pending even if money reached the bank. The pack lacks a complete history of when files arrived or how undated records changed. Each card covers that month's dispatches and excludes earlier cohorts.

In **Attack it**, run all six isolated guard challenges. The positive control must post exactly once and each blocked attempt must leave the test ledger untouched. Run close rebuilds both views. Bad uploads leave the last published run available.

## Measured results

The supplied six-month pack produced 193,584 orders across 184 balanced days, with 1,369 exact sales duplicates removed. A cached run including all six month-end replays took 40.876 seconds through verification, about 0.211 seconds per 1,000 orders. Model spend was ₹0. The blind test is a separate one-month exercise.

| Classification | Orders | Value allocated to tenders |
| --- | ---: | ---: |
| Closed | 156,448 | ₹36,00,49,122.74 |
| Pending | 3,003 | ₹68,73,554.26 |
| Exception | 4,931 | ₹1,46,98,671.00 |
| Not covered | 29,202 | ₹6,81,15,187.00 |
| Total | 193,584 | ₹44,97,36,535.00 |

Orders take the most restrictive tender outcome. Values are allocated leg by leg. An invoice disagreement assigns its entire invoice value to exceptions. The queue shows gross tender exposure, which can differ from the invoice allocation. Fees reduce the bank net. The daily equation uses the sale value before fees. A balanced day can still have open issues.

24,136 distinct bank lines were posted once each. The evidence check found zero bank-verified tenders missing a matching ledger entry. Non-cash resolutions include store credit, zero-value orders and confirmed returns to origin. No official answer key exists for the untouched data.

| July evaluation | Strict checks | False closes | Additional holds | Daily check |
| --- | ---: | ---: | ---: | --- |
| Development seed 41 | 12 / 12 | 0 | 3,227 | Passed |
| Blind seed 7907 | 11 / 12 | 0 | 3,459 | Passed |

The blind gross-amount mutation was blocked for a contract fee difference instead of the expected arithmetic mismatch. The blind run closed 22,714 of 31,902 orders automatically and took 5.332 seconds for the mutated engine pass. The conservative false-alarm count includes every previously closed, untargeted tender put on hold. 105 were outside the directly affected statements, batches and delayed file. Shared batch and refund dependencies can propagate a hold. The evaluation checks the injected outcomes and counts unexpected promotions from the baseline. It cannot prove that real-world false closes are impossible.

## Messy input

Damaged input is quarantined and the close continues. Every refusal is listed in `out/<run>/intake.csv` with its file, line and effect, and the count appears as an alert on Proof.

| Input | Result |
| --- | --- |
| Unreadable amount or date in a row | That order is an exception. A batch it belongs to is held. |
| Gateway file empty, or missing a required column | Treated as not received. Its orders are PENDING. |
| Truncated or unreadable bank statement | The whole file is ignored. Money due that day is PENDING. |
| Same statement, gateway file or payment record delivered twice | The second identical copy is ignored. |
| Different encoding, delimiter, header case, currency sign or Indian digit grouping | Read normally. |
| Blank sale amount, or one order dispatched on two days | That order is an exception. |
| Sales row with an unknown state | Not counted as a sale, and listed. A changed order count raises an alert. |
| Sales file unusable | The close stops and names the file. Sales define what must be explained. |

A run that stops keeps its folder and ends `trace.jsonl` with a STOPPED or BLOCK step giving the reason. The last published run stays current. `out/<run>/unclaimed.csv` lists bank credits that no closed order explains. The supplied pack has 40, worth ₹50,94,605.83. Most of that value is insurer credits held for review.

## Evidence and control

- The order reader projects identifiers from the large OMS export and caches normalized sources by file content, so a copied pack reuses the cache and any edit rebuilds it. Dates use bank holidays and contract terms. Amounts use integer paise and decimal half-up rounding.
- Eight gateway layouts, courier rules, store cash handovers, insurance schedules, refunds and manual overrides generate evidence. The guard rechecks source identities, payment route, arithmetic, uniqueness, bank dates, statement integrity and allocations. It alone authorizes sandbox postings.
- Each immutable run in `out/<run>/` contains `graph.duckdb`, indexed `close.db`, `summary.json`, `daily.csv`, and `trace.jsonl`. The graph exposes `nodes` and `edges`. The pointer `out/current` changes only after successful verification. The SQLite audit log persists reviewer decisions, locks, and regression expectations.
- Approve or Reject records a named decision with a reason. It never fabricates a credit. On subsequent runs the same provider and reason can suggest an earlier review. A signed period rejects changes to its underlying evidence. Use separate output folders for independent work.
- The local investigator groups issues, drafts follow-ups, and cites source identifiers. A separate rule-based verifier checks the claim and IDs. The monitor compares run outcomes, gaps, and reason counts. The projection assumes linear scaling, constant review rates and user-specified costs. It is not a benchmark at 100 million orders.
- The attack screen accepts an existing source path and a replacement up to 25 MB. It applies replacements to a copy of the source folders the close reads and preserves the original. Only the copy behind the current run is kept. The next run uses the replacement copy. Run the CLI against the original directory to return to baseline.
- Run `python -m close0.evals --seed 41` in the activated environment to repeat development scoring. The independent blind execution is recorded once. Local results stay in `results/`. The repository includes 20 authored order examples plus guard and workflow tests.

## Limits

Franchise credit and wallet-only franchise cash lack a direct bank path. They remain visible as NOT_COVERED. The insurance path checks gross vendor credits by vendor and period. It estimates commission separately and holds rounding differences for review. The app is a single-laptop sandbox with named reviewers, without identity authentication or tamper-proof external storage. An unusable sales file stops publication. Large files containing embedded newlines in the projected OMS order column are unsupported.

See [DEMO.md](DEMO.md), [EXPLAIN.md](EXPLAIN.md) and [DECISIONS.md](DECISIONS.md).
