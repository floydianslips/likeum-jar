"""The jar: what each episode owes, the page's JSON, and (only when asked)
paying the payers' fillers into the jar."""

import fcntl
import hashlib
import json
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .counting import WORDS, _norm_name
from .wallet import lnaddress_invoice, nwc_request

SCHEMA = 1


@contextmanager
def run_lock(data_dir):
    """One run at a time per jar: a refresh waits for a long run to finish."""
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    with open(Path(data_dir) / ".run.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def load_state(path):
    if Path(path).exists():
        return json.loads(Path(path).read_text())
    return {"payments": {}}


def save_state(path, state):
    tmp = Path(path).with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True))
    tmp.replace(path)


def cost(c, cfg):
    """What the jar bills for a count: its `billed` part when it has one."""
    b = c.get("billed", c)
    return b["ums"] * cfg.sats_per_um + b["likes"] * cfg.like_rate


def describe(got):
    """'3 ums, 1 like'."""
    parts = []
    for w, one in (("ums", "um"), ("likes", "like")):
        n = got.get(w, 0)
        if n:
            parts.append(f"{n} {one}{'' if n == 1 else 's'}")
    return ", ".join(parts) or "nothing"


def _per_minute(minutes):
    """The busiest minute: {'minute', 'fillers'} or None."""
    if not minutes:
        return None
    best = max(set(minutes), key=lambda m: (minutes.count(m), -m))
    return {"minute": best, "fillers": minutes.count(best)}


def _rank(role):
    return {"host": 0, "guest host": 1, "co-host": 1, "cohost": 1, "guest": 2}.get((role or "").lower(), 3)


def build_output(cfg, episodes, counts, state, balance, chipped=None, host_paid=None,
                 compare=None, now=None):
    """The JSON the widget draws. counts: {episode key: tally(...) + source}."""
    um_rate, like_rate = cfg.sats_per_um, cfg.like_rate
    pays = state.get("payments", {})
    keys = WORDS + ("uhs", "words")
    rows, hosts, roles, unnamed = [], {}, {}, {w: 0 for w in keys}
    for ep in episodes:
        c = counts.get(ep["key"])
        if not c:
            continue
        paid = pays.get(ep["key"]) or {}
        is_paid = paid.get("status") == "paid"
        rows.append({
            "episode": ep["key"],
            "number": ep.get("num"),
            "title": ep["title"],
            "date": ep["date"],
            "ums": c["ums"],          # uhs included: both pay the um rate
            "uhs": c.get("uhs", 0),
            "likes": c["likes"],
            "billed": {w: c.get("billed", c).get(w, 0) for w in ("ums", "uhs", "likes")},
            "words": c.get("words", 0),
            "speakers": c["speakers"],
            "by_speaker": c["by_speaker"],
            "roles": c.get("roles", {}),
            "per_minute": _per_minute(c["minutes"]),
            "owed_sats": cost(c, cfg),
            "paid_sats": paid.get("sats", 0) if is_paid else 0,
            "paid_at": paid.get("paid_at") if is_paid else None,
            "source": c["source"],
        })
        for name, got in c["by_speaker"].items():
            role = c.get("roles", {}).get(name, "Host")
            if _rank(role) < _rank(roles.get(name, "~")):
                roles[name] = role
            mine = hosts.setdefault(name, {w: 0 for w in keys})
            for w in keys:
                mine[w] += got.get(w, 0)
        for w in keys:
            unnamed[w] += c.get("unnamed", {}).get(w, 0)
    host_paid = {_norm_name(k): v for k, v in (host_paid or {}).items()}
    paid_total = (sum(p.get("sats", 0) for p in pays.values() if p.get("status") == "paid")
                  + sum(host_paid.values()))
    payers = cfg.payers if cfg.payers is not None else sorted(hosts)
    payer_keys = {_norm_name(p) for p in payers}
    billed = {w: sum(r["billed"][w] for r in rows) for w in ("ums", "uhs", "likes")}
    return {
        "schema": SCHEMA,
        "generated_at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "show": cfg.show_name,
        "sats_per_um": um_rate,
        "sats_per_like": like_rate,
        "lightning_address": cfg.lightning_address,
        "balance_sats": balance,
        "totals": {
            "ums": sum(r["ums"] for r in rows),
            "uhs": sum(r["uhs"] for r in rows),
            "likes": sum(r["likes"] for r in rows),
            "words": sum(r["words"] for r in rows),
            "episodes": len(rows),
            "owed_sats": sum(r["owed_sats"] for r in rows),
            "paid_sats": paid_total,
            "billed": {**billed, "sats": billed["ums"] * um_rate + billed["likes"] * like_rate},
        },
        "payers": list(payers),
        "chipped_in": chipped,
        # Each speaker's fillers and what they cost; a None name is the lines
        # a transcript gives to no one.
        "hosts": [{"name": k, "role": roles.get(k, "Host"), "pays": _norm_name(k) in payer_keys, **v,
                   "paid_in": host_paid.get(_norm_name(k), 0), "sats": v["ums"] * um_rate + v["likes"] * like_rate}
                  for k, v in sorted(hosts.items(), key=lambda kv: -(kv[1]["ums"] + kv[1]["likes"]))]
                 + ([{"name": None, **unnamed, "sats": unnamed["ums"] * um_rate + unnamed["likes"] * like_rate}]
                    if unnamed["ums"] + unnamed["likes"] else []),
        "compare": compare,
        "episodes": sorted(rows, key=lambda r: (r["date"] or "", r["number"] or 0), reverse=True),
    }


def _billable(ep, pay_from):
    if pay_from is None:
        return False
    if re.fullmatch(r"\d+", pay_from):
        return ep.get("num") is not None and ep["num"] >= int(pay_from)
    return (ep.get("date") or "") >= pay_from


def plan_payments(cfg, episodes, counts, state):
    """[(key, counts, sats)] the jar is owed and not yet paid, oldest first;
    None when [pay] from_episode is not set (nothing is ever billed then)."""
    if cfg.pay_from is None:
        return None
    out = []
    for ep in episodes:
        c = counts.get(ep["key"])
        b = (c or {}).get("billed", c)
        if not _billable(ep, cfg.pay_from) or not c or not (b["ums"] or b["likes"]):
            continue
        if ep["key"] in state.get("payments", {}):
            continue
        sats = cost(c, cfg)
        got = {"ums": b["ums"], "likes": b["likes"]}
        if sats > cfg.max_sats_per_episode:
            print(f"  [hold] {ep['key']}: {describe(got)} = {sats} sats is over max_sats_per_episode "
                  f"({cfg.max_sats_per_episode}); not paid")
            continue
        out.append((ep["key"], got, sats))
    return out


def pay_episode(cfg, key, got, sats, state, get_json, nwc=nwc_request):
    """Pay one episode's fillers into the jar. The state is saved as
    `pending` with the invoice before the wallet is asked, so a crash never
    pays twice: a pending payment is never retried, a person settles it."""
    if not cfg.lightning_address or not cfg.payer_nwc:
        raise SystemExit("paying needs [jar] lightning_address and LIKEUM_PAYER_NWC")
    comment = f"Fillers, episode {key}: {describe(got)}"
    invoice = lnaddress_invoice(cfg.lightning_address, sats, comment, get_json)
    state.setdefault("payments", {})[key] = {
        "status": "pending", "sats": sats, **got, "invoice": invoice,
        "started_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    save_state(cfg.state_file, state)
    try:
        res = nwc(cfg.payer_nwc, "pay_invoice", {"invoice": invoice})
    except Exception as e:
        print(f"  [PENDING] {key}: {sats} sats, the wallet did not confirm ({e}). Check the payer wallet, "
              f"then: likeum-jar settle {key} --paid  (or --unpaid)")
        return False
    preimage = res.get("preimage") or ""
    rec = state["payments"][key]
    rec.update(status="paid", paid_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               payment_hash=hashlib.sha256(bytes.fromhex(preimage)).hexdigest()
               if re.fullmatch(r"[0-9a-f]{64}", preimage) else None)
    rec.pop("invoice", None)
    save_state(cfg.state_file, state)
    print(f"  [paid] {key}: {describe(got)} -> {sats} sats into {cfg.lightning_address}")
    return True
