# TradingBOT audit repairs · 30 December 2026

Based on main at `9971def730830325f85006b3e5cc480b0d463943`. Research and paper simulations only. No account connection, order submission, deployment, automatic sale of existing assets or real allocation change. Three-asset accumulation and five-market paper practice remain separate simulations.

## Offline verification

| Linux suite | Discovered | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: | ---: |
| Before, Python 3.12.16 | 1,249 | 1,118 | 4 | 127 |
| After, Python 3.12.16 | 1,263 | 1,136 | 0 | 127 |
| After, Python 3.13.5 | 1,263 | 1,136 | 0 | 127 |

Both final runs used isolated environments with outbound connections blocked. The repository safety check passed on both interpreters with 286 files scanned. The 127 skips per run comprise 109 Tk display checks, eight Windows checks, nine live network tests and one private market database replay. Python 3.11 was unavailable. Safety checks enforce selected code boundaries. They cannot certify an external account or past copies of the repository.

Run offline from the project root with live tests disabled.

```sh
python -m unittest discover -s tests -t . -v
python -m crypto_research safety-check
python -m scripts.rebuild_studies
```

## Findings and evidence

IDs follow the implementation brief. The regression suite in `tests/test_repair_contracts.py` supplements the existing module tests.

| ID | Previous failure | Change and verification |
| --- | --- | --- |
| A01 | Public handoff exposed personal context | Removed personal notes and machine paths from the handoff and report. Extended private file exclusions. Checked tracked handoff paths. Previous commits and external copies remain exposed. |
| A02 | Deep inputs could reach the decoder | The shared HTTP policy bounds JSON nesting at 128 outside strings. Provider, account and public transports retain typed errors. Boundary, escaping, 3,000-level and line-isolation tests pass. |
| A03 | Windows-only import path conversion | The isolated account boundary test derives dotted names from path components and keeps its negative control. Linux passed. Windows remains untested. |
| A04 | Locked cash funded purchases | Account TOML separates free balances, locked reserves and paper spending allowances. Portfolio valuation includes reserves once. The round-trip test includes a holding, zero allowance, a capped allowance, locked-only cash and a separately timed contribution. |
| A05 | Missing rates appeared as measured zero | The account client rejects incomplete pair fees and supports balances with unknown account rates. CLI and profile validation protect measured exports. Explicit zero remains valid. Rates are fractions. Partial profiles list assumed symbols separately. |
| A06 | A prior download could fill a gap | Each download has its own database, manifest and stable row digest. Incomplete attempts cannot replace successful snapshots. Reused and fresh directories both yield 3,599 rows, 719 BTC bars and 73 skipped 24-hour windows. The earlier 3,600 rows remain readable. |
| A07 | Validation could see test prices | Both training and validation outcomes must mature strictly before the next boundary. Diagnostics exclude the reserved period. Future price mutation leaves validation unchanged. Registry release tests cover repeat access. |
| A08 | An early quote could score a forecast | Pending forecasts require a fresh arrival from due through expiry, no later than processing. Tests cover a quote 45 seconds early followed by an opposite result, restart and duplicate processing at 1, 4 and 24 hours. Receipt lag is recorded. |
| A09 | A bad step could hang evaluation | Positive integer validation runs before fold construction. Tests include booleans, zero, negatives, fractions and infinity. Sparse grids skip empty blocks. |
| A10 | Missing liquidity and stale spreads supported fills | Volume participation is shared across orders on a bar. Missing and zero volume withhold capped fills. Spread age is independent of price. Swing replays withhold unsupported folds and mark open positions without a forced final sale. Tests retain lot, minimum, partial fill and duplicate controls. |
| A11 | Mismatched fill policies passed as fair pairs | Plan construction, tick and report paths compare fill descriptions, funding, decision grids and costs. Reuse requires matching data, code and rules. Dynamic end dates still resolve together. A full versus fractional plan fails before registration. |
| A12 | Latest rules and selected windows biased historical results | Dated rule history is selected at decision and submission. Missing snapshots cannot authorize orders. Sweeps record exclusions. Reconstructed scripts cover fixed baskets, prior volume and six dip variants. Synthetic rule changes and reconstructions passed. Original history remains unavailable. |
| A13 | Spread documentation used the wrong units | Full bid/ask bps are explicit in configs, cost descriptions and documentation. Five bps is 0.05% total and 0.025% per side. Observed half-spreads pass through once. Tests cover configured and observed values. |
| A14 | Qualification could replace a reference | The rule learner and advisory models queue evidence. Drift raises an alert. Explicit local review records and updates state atomically. Tests cover qualification, adverse cases, approval, rejection, stale tokens, rollback and restart. Swing practice keeps its fixed reference. |

Older tests expected optimistic missing-volume fills, boundary-touching labels, identical download IDs, forced end sales or automatic model changes. They now check the corrected behavior. Validation cutoffs and the import allowlist remain intact.

## Compatibility and limits

- **Account exports.** Fresh exports have an empty spending budget. For a synthetic example, use `initial_cash = { USD = "20" }`, `locked_cash = { USD = "80" }` and `spending_budget = { USD = "10" }` as separate portfolio lines. The remaining 90 stays in valuation. Existing synthetic plans with only initial cash retain their explicit pool. Old balance exports cannot identify the free portion reliably. Do not reuse them as spending instructions. Stablecoin valuation requires prices or disclosed assumptions. A snapshot never establishes an historical fee schedule.
- **Legacy records.** Preserve old caches, reports, study folders and wallet databases with their original version. Previous downloads and advisory labels lack the new guarantees. A separate study directory and fresh paper database isolate corrected research. An incompatible forecast history displays a compatibility message. No automatic conversion or relabeling occurs. Old automatic selections have no inferred human approval.
- **Comparisons.** Recompute prior results before drawing conclusions. Explicit static rule books represent scenarios. Receipt-dated rules cannot reconstruct unobserved listing changes. Desktop reference assets are historical illustrations. Full fills and normalized swing indices are hypothetical. Swing uses prior observations for entry, treats stop and target ambiguity conservatively, and marks remaining inventory net of estimated exit costs. Hourly bars cannot establish queue priority or executable depth. Forward simulations use displayed size where supplied. These checks do not establish live execution readiness.
- **Holdouts.** Record diagnostics with `run_and_record(registry, spec, inputs)`. Release only after the study is frozen by passing its returned `result["freeze_id"]` as the `release` keyword. Overlapping repeated access for the same market in that registry is exploratory. Keep the access database with the registry. A different registry cannot detect outside access. Historical bar timing uses modeled visibility. Preserve the distinction between observed and estimated event receipts.
- **Human selection.** Inspect a local paper copy with `python -m paper_trading.review local/practice.sqlite rule inspect`. The other tracks are `1h` and the scoped swing forecast identifiers. After reviewing the reference, evidence and costs, the owner can replace `inspect` with `approve`, `reject` or `rollback` and supply `--token`, `--actor` and `--reason`. A stale token fails. Rollback requires a previous reference. The review table is versioned and local. Actor names are self-reported. Qualification uses forward scores, not an independent investment recommendation.
- **Recovery.** Review this branch against its parent. Keep pending local edits and private databases backed up separately. Integrate by normal Git review in a separate checkout. No history rewrite is required. Making the repository private and addressing earlier public copies require separate owner action.

## Reproduction limits

Two temporary, flat-price zero-cost fixtures compared staged and dip-weighted spending. Run IDs were `20261230T205641-6941ef19` and `20261230T205641-c1ecd1a9`. Both ended at 100 with 90 uninvested, 10% turnover, about 8.33% time-weighted exposure, zero drawdown, fees, slippage and rejections. Neither provides evidence of profitability. The separate forecast fixtures test timing and scoring, with too few independent outcomes to establish calibration.

CSV arithmetic confirms 27 of 60 weekly wins over immediate deployment at 12 months, 22 of 48 at 24 months and 19 to 26 of 60 dip wins over weekly deployment. Windows overlap. The original market database and complete delisting history were unavailable. Use `python -m scripts.rebuild_studies --database local/market-copy.sqlite` on an offline copy for a new reconstruction. The script opens the database read-only and writes a unique manifest under `local/`. The synthetic run exercised eight prior-volume strategies and two fixed-basket benchmarks. The reconstruction cannot certify a reproduction of the original study.
