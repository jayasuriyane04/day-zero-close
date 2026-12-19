# Build choices

- Use dispatch partition dates and gross invoice value including shipping. Store credit is a separate non-cash leg. Returns have their own audit path. A disagreement puts the invoice amount into exceptions.
- The normalized order cache uses SQLite for an offline fallback. Recompute all bank and partner evidence on each run. Source files are read-only.
- PayU and Plural refund rows with omitted fee fields require explicit negative net equal to the full refund. The implied fee is derived from the two populated values.
- Use observed posting lags for missing statements. Pine Labs, Plural and CRED normally post one bank working day after settlement. No amount-only gateway matching.
- All agent work stays local. No external calls or credentials required.
- The DuckDB graph drives dashboard aggregates. A sealed SQLite snapshot provides indexed local order and action lookups. The committed code contains only authored test examples.
- A gross vendor payment is checked separately from the commission estimate. Vendor plus period disambiguates similar reference prefixes. Insurance timing assumes the next working day on or after the 15th of the following month.
- Missing statements, delayed provider reports and uncertain cash collections do not justify a bank posting. The blind score includes failures of the reason label even when payment was blocked.
- Quarantine bad input at the smallest unit that is safe: a field, then a row, then a file. A partly read bank statement proves nothing, so the whole file is dropped.
- A settlement reference can only reach bank lines of its own route. A gateway row that names a courier, terminal or cash deposit is refused. A courier credit with a matching debit nearby is held, because the bank may have taken it back.
- A payment attempt the gateway reports as failed is ignored. It never counts towards the order total.
- A clean checkout ran 19 tests and produced byte-identical daily totals in a 46.937-second cold run. The graph contained 1,326,248 nodes and 2,415,430 edges. Measured local reads took 4 ms for initialization, 68 ms for a monthly overview, 14 ms for the queue, 3 ms for an order, 152 ms for proof and 197 ms for the file list. These are backend timings on one machine.
- Rubric evidence is self-assessed. P1 has full-pack and injected-case evidence but no independent judge runs. P2 has graph traversal and scoped review memory. P3 has repeated evaluation, case replay and monitoring. P4 has independent deterministic guards and sandboxed approvals. P5 has measured local timings and a projection. No model-based guard, production-scale test or realized savings are claimed.
