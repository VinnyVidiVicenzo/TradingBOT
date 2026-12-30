"""Reconstructed methods. Run as python -m scripts.rebuild_studies on an offline copy."""
import argparse
from contextlib import closing
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
import uuid

from crypto_research.backtest.metrics import compute_metrics
from crypto_research.provenance import rule_identity, source_identity
from . import risk_profile as risk

FIXED = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]


def arithmetic(root=Path("results")):
    checks = {}
    for name in ("start_date_sweep_12m", "start_date_sweep_24m", "honest_selection_12m", "dip_buying_12m"):
        path = root / (name + ".csv")
        with path.open(encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        base = "steady" if "steady" in rows[0] else "all_at_once"
        cols = [k for k in rows[0] if k.startswith("dip_") or k == "spread_12_weekly"]
        checks[name] = {"rows": len(rows), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "wins": {k: sum(risk.dec(row[k]) > risk.dec(row[base]) for row in rows) for k in cols}}
    return checks


def replay(db, universe, starts, horizons=(12, 24), *, fixed=FIXED):
    volumes = risk.volume_history(risk.BarRepository(db), universe)
    rules = risk.SymbolRuleBook.from_repository(risk.RuleSnapshotRepository(db), set(universe) | set(fixed))
    windows = []
    report = {"id": uuid.uuid4().hex, "method": "reconstruction-v1", "seed": 0,
              "warning": "Selected universe may omit delisted assets. Fixed basket uses hindsight. Windows overlap.",
              "source": "local Binance.US 1d bars, modeled receipt at close", "symbols": universe,
              "code": source_identity(), "drivers": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                                     for p in (Path(__file__), Path(risk.__file__))},
              "rules": rule_identity(rules), "windows": windows, "costs": risk.COSTS.describe(),
              "ranking": "90 complete prior days, descending quote volume, alphabetical ties",
              "ranking_sha256": hashlib.sha256(json.dumps(volumes, sort_keys=True, default=str).encode()).hexdigest(),
              "capital_USDT": str(risk.STAKE), "fills": "hypothetical full, venue rules at receipt time"}
    for start in starts:
        for months in horizons:
            end = risk.add_months(start, months)
            if end > risk.parse_time(risk.DATA_END):
                continue
            for kind in (("fixed", "prior_volume") if months == 12 else ("fixed",)):
                symbols = list(fixed) if kind == "fixed" else risk.pick_top(volumes, start)
                row = {"start": risk.to_iso(start), "end": risk.to_iso(end), "symbols": symbols,
                       "selection": kind, "stage": "selection", "results": {}}
                windows.append(row)
                try:
                    if len(symbols) != 3:
                        raise ValueError("need three eligible symbols")
                    row["stage"] = "rules"
                    if any(s not in rules.as_of(start) for s in symbols):
                        raise ValueError("no contemporaneous rule snapshot")
                    row["stage"] = "bars"
                    dataset = risk.load_dataset(db, symbols, "1d", start_time=start, end_time=end - 1)
                    row["dataset"] = dataset.version.sha256
                    for s in symbols:
                        bars = dataset.bars_by_symbol[s]
                        if [b.open_time for b in bars] != list(range(start, end, risk.DAY_MS)):
                            raise ValueError("missing daily bars for " + s)
                    config = risk.BacktestConfig(start_time=start, end_time=end - 1, valuation_asset="USDT",
                                                 initial_cash={"USDT": risk.STAKE}, costs=risk.COSTS)
                    row["stage"] = "simulation"
                    variants = {"immediate": {"tranche_count": 1}, "weekly": {"tranche_count": 12}}
                    if kind == "prior_volume":
                        for days in (30, 90):
                            for k in (1, 2, 4):
                                variants[f"dip_lb{days}_k{k}"] = {"lookback_days": days, "tilt_strength": k,
                                                                  "tranche_count": 12}
                    for label, params in variants.items():
                        method = "dip_weighted_deployment" if "lookback_days" in params else "benchmark1_staged_deployment"
                        strategy = risk.build_strategy(method, {**params, "symbols": symbols,
                                                                "quote_asset": "USDT", "cadence_days": 7})
                        result = risk.Backtester(dataset=dataset, rule_book=rules, config=config).run(strategy)
                        row["results"][label] = compute_metrics(result).to_dict()
                    row.update(stage="included", included=True)
                except (ValueError, risk.ConfigError, ArithmeticError) as exc:
                    row.update(included=False, reason=str(exc))
    count = sum(r["included"] for r in windows)
    report.update(attempted=len(windows), included=count, excluded=len(windows) - count)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path)
    args = parser.parse_args()
    checks = arithmetic()
    print(json.dumps(checks, indent=2))
    if args.database:
        starts = [risk.add_months(risk.parse_time(risk.DATA_START), n) for n in range(60)]
        with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN")
            report = replay(SimpleNamespace(connection=connection), risk.load_universe(), starts)
        dest = Path("local") / (report["id"] + ".json")
        dest.parent.mkdir(exist_ok=True)
        with dest.open("x", encoding="utf-8") as handle:
            json.dump({**report, "csv_checks": checks}, handle, default=str, indent=2)
        print(dest)


if __name__ == "__main__":
    main()
