"""Without any database: the Java vectors replay on the Python conversion, the data-model comparison holds, the
claims file reads from a report, and the service answers."""
import json

import mongomock
from fastapi.testclient import TestClient

from mph.lab.contract import evaluate, get
from mph.modern.payments import Modern
from mph.paths import ROOT
from mph.world import Estate


def test_python_conversion_reproduces_every_legacy_vector():
    doc = json.loads((ROOT / "java/src/test/resources/vectors.json").read_text(encoding="utf-8"))
    e = doc["estate"]
    E = Estate.__new__(Estate)
    E.accounts, E.fx_rates, E.fee_tiers, E.sanctions = e["accounts"], e["fx_rates"], e["fee_tiers"], e["sanctions"]
    M = Modern(mongomock.MongoClient(), "v")
    for v in doc["vectors"]:
        M.load(E)
        for s in v["setup"]:
            if "edit" in s:
                M.db.accounts.update_one({"_id": s["account"]}, {"$set": {"holder_name": s["value"]}})
            else:
                M.call(s["proc"], tuple(s["args"]))
        assert M.call(v["proc"], tuple(v["args"])) == v["expected"], v["id"]
        bal = {a["_id"]: a["balance_minor"] for a in M.db.accounts.find()}
        assert {k: bal[k] for k in v["balances"]} == v["balances"], v["id"]


def test_over_embedding_hits_the_document_limit():
    from mph.modern.modelling import measure

    r = measure()
    mo = r["models"]
    assert mo["embed"]["docs_per_posting"] < mo["reference"]["docs_per_posting"]
    assert mo["over_embed"]["days_to_16mb"] < 365
    assert mo["embed"]["largest_doc_bytes"] < 16 * 1024 * 1024 / 1000


def test_contract_paths_and_ratios():
    rep = {"a": {"b.c": {"mean": 2.0}}, "x": {"mean": 4.0}}
    assert get(rep, "a.b.c.mean") == 2.0
    out = evaluate(rep, {"checks": [{"id": "r", "owner": "t", "claim": "", "metric": "x.mean",
                                     "ratio_to": "a.b.c.mean", "op": "ge", "value": 2}]})
    assert out[0]["passed"]


def test_service_refuses_writes_and_analyses_sql():
    from mph.service.app import app

    c = TestClient(app)
    assert c.post("/call", json={"proc": "post_payment", "args": []}).status_code == 403
    assert c.post("/call", json={"proc": "calc_fee", "args": [100000, "EUR", "SEPA"]}).status_code == 200
    r = c.post("/analyze", json={"sql": "create or replace function f() returns int language sql as $$ select 1 $$;"})
    assert r.json()["functions"][0]["name"] == "f"
