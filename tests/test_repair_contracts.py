"""Offline audit contracts. No credentials, external services or existing databases."""
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile
import tomllib
import unittest

from account_tools.client import BinanceUSAccountClient
from account_tools.reporting import render_holdings_block, render_fee_block
from crypto_research.backtest.costs import FixedSpreadModel
from crypto_research.backtest.execution import VolumeCapFillModel, FixedFractionFillModel
from crypto_research.backtest.market import MarketState
from crypto_research.binanceus.filters import SymbolRuleBook
from crypto_research.config import parse_config
from crypto_research.decimals import dec
from crypto_research.experiments.registry import ExperimentRegistry
from crypto_research.experiments.runner import run_experiment
from crypto_research.http_policy import bounded_json_loads, MAX_DEPTH
from crypto_research.models import MarketQuote, EXCHANGE_BINANCE_US
from crypto_research.storage.database import open_database
from crypto_research.storage.repositories import BarRepository, RuleSnapshotRepository
from external_intelligence.research.splits import HoldoutSpec, WalkForwardSpec, holdout_folds, walk_forward_folds
from paper_trading import historical, prediction, research_costs, review, swing_backtest
from paper_trading.errors import PlanMismatchError
from paper_trading.plan import build_plan
from paper_trading.practice import initial_state
from scripts import rebuild_studies
from . import helpers as h
from .test_account_tools import FakeResponse, transport_with
from .test_execution import make_simulator, StubMarket, buy
from .test_experiment_registry import CONFIG_TEXT
from .test_learning_foundation import END, START, HistoryClient
from .test_opportunity_prediction import observation


def account(payload):
    return BinanceUSAccountClient(transport_with([FakeResponse(payload)])[0])


class Contracts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_handoff_uses_relative_paths(self):
        root = Path(__file__).resolve().parents[1]
        for path in ("CONTEXT_FOR_CLAUDE.md", "results/FINAL_REPORT.md"):
            text = (root / path).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"[A-Za-z]:\\|/home/[^/]+/|/Users/[^/]+/")
            self.assertNotIn("About the person you are helping", text)

    def test_json_boundary_and_strings(self):
        literal = json.dumps('["\\]' * 3000)
        bounded_json_loads("[" * MAX_DEPTH + literal + "]" * MAX_DEPTH)
        with self.assertRaises(ValueError):
            bounded_json_loads('{"x":' * (MAX_DEPTH + 1) + '0' + '}' * (MAX_DEPTH + 1))

    def test_budget_and_reserves_through_registry(self):
        path = self.root / "test.sqlite"
        with open_database(path) as db:
            BarRepository(db).upsert_many(h.make_bars("BTCUSD", ["100"] * 10))
            RuleSnapshotRepository(db).upsert_many([h.default_rule_book().get("BTCUSD").snapshot])
        registry = ExperimentRegistry(self.root / "runs")
        for free, locked, budget, expected in [(20, 80, None, 0), (20, 80, 10, 10), (0, 100, 10, 0)]:
            snap = account({"balances": [{"asset": "USD", "free": str(free), "locked": str(locked)},
                                         {"asset": "BTC", "free": "1", "locked": "0"}]}).account()
            block = render_holdings_block(snap, observed_iso="2024-01-01")
            data = tomllib.loads(CONFIG_TEXT.format(db=path.as_posix()))
            portfolio = data["portfolio"] = tomllib.loads(block)["portfolio"]
            self.assertEqual(portfolio["initial_cash"]["USD"], str(free))
            self.assertEqual(portfolio["locked_cash"]["USD"], str(locked))
            if budget:
                portfolio["spending_budget"]["USD"] = str(budget)
            portfolio["external_contributions"] = [dict(asset="USD", amount="7", availability_time="2024-01-07",
                                                          contribution_type="RECURRING_DEPOSIT")]
            config = parse_config(data)
            record, run, metrics = run_experiment(config, registry=registry)
            self.assertIsNotNone(metrics, record.error)
            self.assertEqual(metrics.total_purchased_capital, expected)
            self.assertEqual(metrics.starting_portfolio_value, 200)
            self.assertEqual(metrics.uninvested_cash_value, 107 - expected)
            self.assertEqual(metrics.ending_portfolio_value, 207)
            self.assertEqual(registry.load(record.run_id)["metrics"], metrics.to_dict())
            again, _, other = run_experiment(config, registry=registry)
            self.assertNotEqual(record.run_id, again.run_id)
            self.assertEqual(other.to_dict(), metrics.to_dict())

    def test_unknown_and_explicit_zero_fees(self):
        for value in (None, -1, "NaN", "0.11", True, ""):
            snapshot = account({"commissionRates": {"maker": "0", "taker": value}}).account()
            with self.assertRaises(ValueError):
                render_fee_block(snapshot, {}, observed_iso="2024-01-01")
            with self.assertRaises(ValueError):
                account([{"symbol": "BTCUSD", "maker": value, "taker": "0"}]).trade_fees()
        with self.assertRaises(ValueError):
            account([{"symbol": "BTCUSD"}]).trade_fees()
        snapshot = account({"commissionRates": {"maker": "0", "taker": "0"}}).account()
        self.assertTrue(snapshot.commission.is_zero)
        with self.assertRaises(ValueError):
            account({"balances": [{"asset": "USD", "locked": "0"}]}).account()

    def test_repeated_snapshot_never_repairs_missing_hour(self):
        class Hole(HistoryClient):
            def iter_klines(self, *args, **kwargs):
                for bar in super().iter_klines(*args, **kwargs):
                    if bar.symbol != "BTCUSD" or bar.open_time != START + 200 * historical.HOUR:
                        yield bar

        original = historical.download(self.root, days=30, at=END, client=HistoryClient())
        changed = historical.download(self.root, days=30, at=END, client=Hole())
        fresh = historical.download(self.root / "clean", days=30, at=END, client=Hole())
        self.assertEqual(fresh["content_sha256"], changed["content_sha256"])
        self.assertEqual(len(historical.load_rows(self.root, original)), 3600)
        rows = historical.load_rows(self.root)
        self.assertEqual(len(rows), 3599)
        self.assertEqual(sum(r["symbol"] == "BTCUSD" for r in rows), 719)
        _, coverage = historical.examples(rows, 24, research_costs.load(self.root / "absent"))
        self.assertIn(73, coverage["BTCUSD"].values())
        empty = [dict(r, volume="0") for r in rows]
        for benchmark in (True, False):
            output = swing_backtest.simulate(empty, {}, END - historical.HOUR, END, buy_hold=benchmark)
            self.assertEqual(output["status"], "withheld_liquidity")
            self.assertFalse(output["trade_ledger"])

    def test_strict_maturity_and_nonadvancing_specs(self):
        validation, test = holdout_folds(range(100), 7, HoldoutSpec(40, 70))
        self.assertEqual(max(validation.test), 62)
        self.assertEqual(max(test.train), 62)
        for value in (0, -1, True, 0.5, float("inf")):
            for a, b, c in ((value, 1, 1), (1, value, 1), (1, 1, value)):
                with self.assertRaises(ValueError):
                    walk_forward_folds([], c, WalkForwardSpec(a, b))

    def test_receipt_time_and_unique_scoring_after_restart(self):
        for hours in (1, 4, 24):
            path = self.root / str(hours)
            horizon = hours * prediction.HOUR
            due = START + horizon
            db = sqlite3.connect(path)
            with db:
                prediction.initialize(db, horizon=horizon)
                for now, q in [(START, observation(START)), (due, observation(due - 45000, price="120"))]:
                    prediction.advance(db, [q], now, [], fee=dec(0), slippage=dec(0), horizon=horizon)
            self.assertEqual(prediction.summary(db)["labels"], 0)
            db.close()
            db = sqlite3.connect(path)
            self.addCleanup(db.close)
            for _ in range(2):
                prediction.advance(db, [observation(due, price="80")], due, [], fee=dec(0), slippage=dec(0), horizon=horizon)
            self.assertEqual(prediction.summary(db)["labels"], 1)
            row = json.loads(db.execute("SELECT body FROM opportunities WHERE status='resolved'").fetchone()[0])
            self.assertEqual((row["lag_ms"], row["outcome"]), (0, 0))

    def test_shared_volume_and_spread(self):
        sim, _ = make_simulator(fill_model=VolumeCapFillModel())
        for i, volume in enumerate(("0", "1", "1")):
            order = sim.execute(buy(str(i)), decision_time=0, submit_time=0, market=StubMarket(quote_volume=volume))
            self.assertLessEqual(order.filled_quote_quantity, dec("0.01") if i == 1 else 0)
        market = MarketState()
        market.ingest_quote(MarketQuote(EXCHANGE_BINANCE_US, "BTCUSD", dec("99.98"), dec("100.02")))
        spread = FixedSpreadModel(per_symbol_bps={"ETHUSD": dec(10)})
        observed = market.observed_half_spread_fraction("BTCUSD", 0)
        self.assertEqual(spread.half_spread_fraction("BTCUSD", observed=observed), dec(".0002"))
        self.assertIsNone(market.observed_half_spread_fraction("BTCUSD", h.DAY_MS))
        self.assertEqual(spread.half_spread_fraction("BTCUSD", observed=None), dec(".00025"))
        self.assertEqual(spread.half_spread_fraction("ETHUSD", observed=None), dec(".0005"))

    def test_fill_mismatch_and_dated_rules(self):
        config = parse_config(tomllib.loads(CONFIG_TEXT.format(db="fixture")))
        with self.assertRaises(PlanMismatchError):
            build_plan(config, replace(config, fill_model=FixedFractionFillModel((dec(".1"),))))
        first = h.default_rule_book(10).get("BTCUSD").snapshot
        rules = SymbolRuleBook([replace(first, source_received_at=20, status="BREAK"), first], dated=True)
        self.assertIsNone(rules.as_of(9).maybe("BTCUSD"))
        self.assertIn("BTCUSD", rules.as_of(19).tradable())
        self.assertNotIn("BTCUSD", rules.as_of(20).tradable())

    def test_reconstructed_sweep(self):
        symbols = rebuild_studies.FIXED
        with open_database(self.root / "test.sqlite") as db:
            for s in symbols:
                entry = h.make_rule_entry(s, base=s[:-4], quote="USDT")
                RuleSnapshotRepository(db).upsert_many([h.make_rules([entry]).get(s).snapshot])
                BarRepository(db).upsert_many(h.make_bars(s, ["100"] * 456, start_time=START - 90 * h.DAY_MS))
            report = rebuild_studies.replay(db, symbols, [START], (12,))
        self.assertEqual(report["included"], 2, report["windows"][0].get("reason"))
        self.assertEqual(len(report["windows"][1]["results"]), 8)

    def test_review_survives_restart_and_rejects_stale_tokens(self):
        path = self.root / "paper.sqlite"
        db = sqlite3.connect(path)
        wallet = initial_state()
        learner = wallet["learning"]
        learner["pending_review"] = review.proposal("standard", "selective", 1, {"forward": {"exits": 10}})
        with db:
            db.execute("CREATE TABLE wallet(id INTEGER PRIMARY KEY, body TEXT)")
            db.execute("INSERT INTO wallet VALUES(1,?)", (json.dumps(wallet),))
        first = review.inspect(db, "rule")["token"]
        review.decide(db, "rule", "approve", first, "tester", "synthetic")
        db.close()
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        view = review.inspect(db, "rule")
        self.assertEqual(view["reference"], "selective")
        with self.assertRaises(ValueError):
            review.decide(db, "rule", "rollback", first, "tester", "stale")
        review.decide(db, "rule", "rollback", view["token"], "tester", "restore")
        self.assertEqual(review.inspect(db, "rule")["reference"], "standard")
        self.assertEqual(db.execute("SELECT count(*) FROM reference_reviews_v1").fetchone()[0], 2)

    def test_forecast_review_and_rejection(self):
        db = sqlite3.connect(self.root / "forecast.sqlite")
        self.addCleanup(db.close)
        with db:
            prediction.initialize(db)
        for action in ("reject", "approve"):
            state = prediction._load(db)
            state["labels"] = state["next_freeze"]
            with db:
                prediction._checkpoint(db, state, START)
                state["trial"].update(n=100, model=5, champion=25, baseline=24, signals=10, net=1)
                prediction._checkpoint(db, state, START + prediction.VALIDATION_TIME)
                db.execute("UPDATE prediction_state SET body=?", (json.dumps(state),))
            view = review.inspect(db, "1h")
            self.assertEqual(view["reference"]["id"], "baseline-0")
            approved = view["pending"]["candidate"]["id"]
            review.decide(db, "1h", action, view["token"], "tester", "fixture")
            after = review.inspect(db, "1h")
            self.assertIsNone(after["pending"])
            self.assertEqual(after["reference"]["id"], approved if action == "approve" else "baseline-0")
        review.decide(db, "1h", "rollback", after["token"], "tester", "restore")
        self.assertEqual(prediction._load(db)["champion"]["id"], "baseline-0")

    def test_interrupted_download_retains_preceding_complete_snapshot(self):
        class Duplicate(HistoryClient):
            def iter_klines(self, *args, **kwargs):
                first = next(super().iter_klines(*args, **kwargs))
                yield first
                yield first

        original = historical.download(self.root, days=7, at=END, client=HistoryClient())
        with self.assertRaisesRegex(ValueError, "duplicate"):
            historical.download(self.root, days=7, at=END, client=Duplicate())
        current = json.loads((self.root / "download.json").read_text())
        self.assertEqual(current, original)
        self.assertEqual(len(list(self.root.glob("snapshots/*/manifest.json"))), 2)

    def test_distinct_cash_assets_and_invalid_fee_profiles(self):
        snap = account({"balances": [dict(asset=a, free="1", locked="3") for a in ("USD", "USDC", "USDT")]}).account()
        data = tomllib.loads(render_holdings_block(snap, observed_iso="2024-01-01"))["portfolio"]
        self.assertEqual(data["initial_cash"], {"USD": "1", "USDC": "1", "USDT": "1"})
        self.assertEqual(data["locked_cash"], {"USD": "3", "USDC": "3", "USDT": "3"})
        self.assertEqual(data["spending_budget"], {})
        with self.assertRaises(ValueError):
            research_costs.validate({"version": 1, "fees": {"BTCUSD": {}, "ETHUSD": {}}})
