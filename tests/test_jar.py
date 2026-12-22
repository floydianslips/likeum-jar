"""Settings, paying and the page's JSON. No network, no wallet."""

import json
from pathlib import Path

import pytest

from likeum_jar import compare, config, jar

TOML = """
[show]
name = "Test Show"
feed = "https://example.com/feed.xml"
hosts = ["Sam"]

[jar]
sats_per_um = 20
payers = ["Sam"]
lightning_address = "jar@example.com"

[pay]
from_episode = 3
max_sats_per_episode = 500

[[compare]]
name = "Other"
feed = "https://example.com/other.xml"
episodes = "all"
"""


def make_cfg(tmp_path, text=TOML, env=None):
    p = tmp_path / "likeum-jar.toml"
    p.write_text(text)
    return config.load(p, env={} if env is None else env)


def test_config_reads_the_toml_and_keeps_secrets_out(tmp_path):
    (tmp_path / ".env").write_text("LIKEUM_PAYER_NWC=nostr+walletconnect://x?relay=wss://r&secret=" + "1" * 64 + "\n")
    cfg = make_cfg(tmp_path)
    assert cfg.show_name == "Test Show" and cfg.hosts == ["Sam"] and cfg.payers == ["Sam"]
    assert cfg.like_rate == 20 and cfg.pay_from == "3" and cfg.max_sats_per_episode == 500
    assert cfg.compare[0].episodes == 0  # "all"
    assert cfg.data_dir == tmp_path / "jar-data"
    assert cfg.payer_nwc.startswith("nostr+walletconnect://") and cfg.jar_nwc is None


@pytest.mark.parametrize("bad", [
    TOML.replace("https://example.com/feed.xml", "http://example.com/feed.xml"),
    TOML.replace("jar@example.com", "not an address"),
    TOML.replace("from_episode = 3", 'from_episode = "soon"'),
    TOML.replace("sats_per_um = 20", "sats_per_um = -1"),
])
def test_config_refuses_bad_values(tmp_path, bad):
    with pytest.raises(SystemExit):
        make_cfg(tmp_path, bad)


def counts_for(ums, likes=0):
    return {"ums": ums, "uhs": 0, "likes": likes, "words": 1000, "billed": {"ums": ums, "likes": likes},
            "by_speaker": {}, "unnamed": {"ums": 0, "uhs": 0, "likes": 0, "words": 0}, "roles": {},
            "minutes": [], "speakers": True, "source": "audio"}


EPISODES = [{"key": f"{n:04d}", "num": n, "date": f"2026-0{n}-01", "title": f"Ep {n}"} for n in (2, 3, 4, 5)]


def test_plan_bills_from_the_start_episode_skips_paid_and_holds_big_ones(tmp_path):
    cfg = make_cfg(tmp_path)
    counts = {"0002": counts_for(3), "0003": counts_for(4), "0004": counts_for(1), "0005": counts_for(40)}
    state = {"payments": {"0004": {"status": "paid"}}}
    assert jar.plan_payments(cfg, EPISODES, counts, state) == [("0003", {"ums": 4, "likes": 0}, 80)]
    cfg.pay_from = None
    assert jar.plan_payments(cfg, EPISODES, counts, state) is None
    cfg.pay_from = "2026-04-01"
    assert [k for k, *_ in jar.plan_payments(cfg, EPISODES, counts, {})] == ["0004"]


def fake_lnurl(url):
    if "/.well-known/lnurlp/" in url:
        return {"tag": "payRequest", "callback": "https://example.com/cb", "minSendable": 1000,
                "maxSendable": 10 ** 9, "commentAllowed": 200}
    return {"pr": "lnbc800n1fake"}


def test_pay_records_pending_before_paying_then_paid(tmp_path, monkeypatch):
    cfg = make_cfg(tmp_path, env={"LIKEUM_PAYER_NWC": "nwc"})
    cfg.data_dir.mkdir()
    monkeypatch.setattr(jar, "lnaddress_invoice", lambda addr, sats, comment, get_json: "lnbc800n1fake")
    seen = {}

    def nwc(uri, method, params):
        seen["on_disk"] = json.loads(cfg.state_file.read_text())["payments"]["0003"]["status"]
        return {"preimage": "00" * 32}
    state = {}
    assert jar.pay_episode(cfg, "0003", {"ums": 4, "likes": 0}, 80, state, fake_lnurl, nwc)
    assert seen["on_disk"] == "pending"
    rec = state["payments"]["0003"]
    assert rec["status"] == "paid" and rec["sats"] == 80 and "invoice" not in rec and len(rec["payment_hash"]) == 64


def test_a_wallet_error_leaves_the_payment_pending(tmp_path, monkeypatch):
    cfg = make_cfg(tmp_path, env={"LIKEUM_PAYER_NWC": "nwc"})
    cfg.data_dir.mkdir()
    monkeypatch.setattr(jar, "lnaddress_invoice", lambda *a: "lnbc800n1fake")

    def nwc(*a):
        raise TimeoutError("no answer")
    state = {}
    assert not jar.pay_episode(cfg, "0003", {"ums": 4, "likes": 0}, 80, state, fake_lnurl, nwc)
    assert state["payments"]["0003"]["status"] == "pending"
    assert json.loads(cfg.state_file.read_text())["payments"]["0003"]["invoice"] == "lnbc800n1fake"


def test_build_output_shape(tmp_path):
    cfg = make_cfg(tmp_path)
    c = counts_for(4, 2)
    c["by_speaker"] = {"Sam": {"ums": 4, "uhs": 0, "likes": 2, "words": 900}}
    c["roles"] = {"Sam": "Host"}
    out = jar.build_output(cfg, EPISODES, {"0003": c}, {"payments": {"0003": {"status": "paid", "sats": 120}}},
                           1234, None, None, None)
    json.dumps(out)
    assert out["show"] == "Test Show" and out["sats_per_um"] == 20
    assert out["balance_sats"] == 1234
    ep = out["episodes"][0]
    assert ep["episode"] == "0003" and ep["number"] == 3 and ep["ums"] == 4 and ep["likes"] == 2
    assert out["hosts"][0]["name"] == "Sam"


def test_compare_load_skips_empty_shows(tmp_path):
    p = tmp_path / "compare.json"
    p.write_text(json.dumps({"generated_at": "x", "model": "m", "shows": [
        {"name": "A", "words": 100, "ums": 1}, {"name": "B", "words": 0}, {"words": 5}]}))
    assert [s["name"] for s in compare.load(p)["shows"]] == ["A"]
    assert compare.load(tmp_path / "missing.json") is None
    s = compare.summarize("A", [{"ums": 2, "uhs": 1, "likes": 3, "words": 200}])
    assert s["ums_per_100"] == 1.0 and s["fillers_per_100"] == 2.5


def test_a_show_not_counted_this_run_keeps_its_last_numbers(tmp_path):
    p = tmp_path / "compare.json"
    p.write_text(json.dumps({"shows": [{"name": "Other", "ums_per_100": 0.2}, {"name": "Gone", "ums_per_100": 1},
                                        {"name": "Mine", "ums_per_100": 1.2}]}))
    new = [{"name": "Mine", "ums_per_100": 1.25}]
    got = compare.keep_earlier(new, ["Mine", "Other"], p)
    assert [s["name"] for s in got] == ["Mine", "Other"] and got[0]["ums_per_100"] == 1.25
    assert compare.keep_earlier(new, ["Mine"], tmp_path / "missing.json") == new
