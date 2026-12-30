"""Local paper reference decisions. No background process calls decide()."""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from crypto_research.experiments.runner import source_identity
from crypto_research.timeutil import now_ms


def digest(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True, allow_nan=False).encode()).hexdigest()


def proposal(reference, candidate, at, evidence):
    data = {"version": 1, "reference": reference, "candidate": candidate,
            "qualified_at": at, "code_sha256": source_identity(),
            "data_sha256": evidence.get("data_sha256") or digest(evidence["forward"]),
            "config_sha256": digest({k: v for k, v in evidence.items() if k in
                                      ("costs", "limits", "thresholds", "horizon")}),
            "evidence": evidence}
    return {**data, "id": digest(data)}


def _read(db, track):
    from . import prediction, swing, learning
    if track == "rule":
        wallet = json.loads(db.execute("SELECT body FROM wallet WHERE id=1").fetchone()[0])
        s = wallet["learning"]
        if s["version"] != 1 or s["active_rule"] not in learning.CANDIDATES:
            raise ValueError("Unknown paper rules")
        return db, wallet, s, "active_rule"
    study = db if track == "1h" else swing.ScopedDB(db, track)
    s = prediction._load(study)
    return study, None, s, "champion"


def inspect(db, track):
    _, _, state, key = _read(db, track)
    summary = {"track": track, "reference": state[key], "fallback": state.get("fallback"),
               "pending": state.get("pending_review"), "drift": state.get("drift_alert"),
               "revision": state.get("review_revision", 0), "code_sha256": source_identity(),
               "origin": state.get("origin", "legacy selection, approval unknown")}
    return {**summary, "token": digest(summary)}


def decide(db, track, action, token, actor, reason):
    if not actor.strip() or not reason.strip() or action not in ("approve", "reject", "rollback"):
        raise ValueError("Explicit decision, actor and reason required")
    with db:
        db.execute("BEGIN IMMEDIATE")
        view = inspect(db, track)
        if token != view["token"]:
            raise ValueError("Stale review. Inspect again.")
        study, wallet, state, key = _read(db, track)
        pending = view["pending"]
        if action == "rollback":
            if view["fallback"] is None:
                raise ValueError("No prior reference")
            state[key], state["fallback"] = view["fallback"], None
            state["rollbacks"] = state.get("rollbacks", 0) + 1
        else:
            if not pending or pending["reference"] != state[key]:
                raise ValueError("Missing or stale candidate")
            if pending["id"] != digest({k: v for k, v in pending.items() if k != "id"}):
                raise ValueError("Altered candidate")
            if action == "approve" and wallet is not None:
                from .learning import CANDIDATES
                if pending["candidate"] not in CANDIDATES:
                    raise ValueError("Unknown candidate rule")
            if action == "approve":
                if pending["code_sha256"] != view["code_sha256"] or view["drift"]:
                    raise ValueError("Code changed or drift detected")
                state["fallback"], state[key] = state[key], pending["candidate"]
                state["promotions"] += 1
        if action != "reject":
            state["origin"] = "human " + action
            if wallet is None:
                from .prediction import TRAIN_SAMPLES
                state.update(trial=None, drift=[], bad_blocks=0, drift_alert=None,
                             next_freeze=state["labels"] + TRAIN_SAMPLES)
            else:
                state.update(phase="discovery", hours=0, started_at=None, portfolios={}, challenger=None)
        state.update(pending_review=None, review_revision=view["revision"] + 1,
                     message="Human review recorded (" + action + ").")
        if wallet is None:
            study.execute("UPDATE prediction_state SET body=? WHERE id=1", (json.dumps(state),))
            from .prediction import _load
            _load(study)
        else:
            wallet["control_revision"] = wallet.get("control_revision", 0) + 1
            db.execute("UPDATE wallet SET body=? WHERE id=1", (json.dumps(wallet),))
        db.execute("CREATE TABLE IF NOT EXISTS reference_reviews_v1(id INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        record = {**view, "at": now_ms(), "actor": actor, "reason": reason,
                  "action": action, "selected": state[key]}
        db.execute("INSERT INTO reference_reviews_v1(body) VALUES(?)", (json.dumps(record),))
        return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("track", help="rule, 1h or swing_4h/24h followed by underscore and 12-char cost ID")
    parser.add_argument("action", choices=["inspect", "approve", "reject", "rollback"])
    for key in ("actor", "reason", "token"):
        parser.add_argument("--" + key, default="")
    args = parser.parse_args()
    reading = args.action == "inspect"
    uri = args.database.resolve().as_uri() + ("?mode=ro" if reading else "?mode=rw")
    with closing(sqlite3.connect(uri, uri=True)) as db:
        result = inspect(db, args.track) if reading else decide(
            db, args.track, args.action, args.token, args.actor, args.reason)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
