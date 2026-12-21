"""Chipped in: listeners' sats for the fillers.

Two ways in: a boost to the show whose message names the jar (read from a
boosts file you already keep, see load_boost_rows), and a payment to the
jar's own lightning address (read over its NWC connection when that
connection may list transactions; it stays read-only).
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from .counting import _norm_name

# Two ways in: a boost to the show whose message names the jar, and a
# payment to the jar's own lightning address (read over its NWC connection
# when that connection may list_transactions; it stays read-only).

JAR_MENTION_RE = re.compile(
    r"#?\b(?:um+|uh+|like[\s'’-]*um+|filler|swear)[\s'’-]*jar\b"  # um jar, like'um jar, umjar, swear jar
    r"|\bum+[\s-]*tax\b"
    r"|\blike\s*(?:&|and|/|\+)\s*um+\b"  # "Destroying their Like & Um count", "the like/um jar"
    r"|\bfor\s+(?:the|my|your|his|her|their|[a-z]+(?:'s|’s|s'))\s+(?:ums|uhs|umms|fillers|likes)\b",
    re.IGNORECASE,
)
# The bot's own payments into the jar (pay_episode's comment): the hosts
# paying their tab, not a listener chipping in.
OWN_PAYMENT_RE = re.compile(r"^Fillers, episode \S+: ")


def mentions_jar(message):
    return bool(JAR_MENTION_RE.search(message or ""))


def covered_names(message, names, aliases=None):
    """Who a chip-in is for: each known speaker the message names, by full
    name or by any word of it ("Sam's ums" -> Sam Jones). [] means the jar
    in general."""
    text = (message or "").lower()
    found = []
    pool = [(n, n) for n in names] + [(a, b) for a, b in (aliases or ()) if b in names]
    for said, shown in pool:
        words = [w for w in re.findall(r"[a-z0-9]+", said.lower()) if len(w) >= 3]
        if any(re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", text) for w in words) \
                or (_norm_name(said) and _norm_name(said) in _norm_name(text)):
            if shown not in found:
                found.append(shown)
    return found


# Boosts you count as paid into the jar, or not, whatever their message
# says (the boost-picks file): one payment hash (or its first 12+
# characters) a line, "-" in front to leave one out, "#" for a note.


def load_jar_boost_picks(path):
    """(include, exclude): payment-hash prefixes."""
    inc, exc = [], []
    if path and Path(path).exists():
        for line in Path(path).read_text().splitlines():
            line = line.split("#", 1)[0].strip().lower()
            if not line:
                continue
            (exc if line.startswith("-") else inc).append(line.lstrip("-").strip())
    return [h for h in inc if len(h) >= 12], [h for h in exc if len(h) >= 12]


def boost_chip_ins(rows, picks=((), ())):
    """[{name, npub, sats, date, message, via}] from boost rows: boosts whose
    message names the jar, plus the ones picked by hand, less the ones left
    out by hand (the boost-picks file).

    A row: {"message", "total_sats", "sender_name", "sender_npub",
    "settled_at", "payment_hash", "kind": "boost"}; anything else is skipped."""
    inc, exc = picks
    out = []
    for r in rows or ():
        if not isinstance(r, dict) or (r.get("kind") or "boost") != "boost":
            continue
        msg = str(r.get("message") or "").replace("\\n", " ")
        h = str(r.get("payment_hash") or "").lower()
        if h and any(h.startswith(x) for x in exc):
            continue
        if not (mentions_jar(msg) or (h and any(h.startswith(x) for x in inc))):
            continue
        try:
            sats = int(float(r.get("total_sats") or 0))
        except (TypeError, ValueError):
            continue
        if sats <= 0:
            continue
        out.append({"name": (str(r.get("sender_name") or "").strip() or None),
                    "npub": (str(r.get("sender_npub") or "").strip() or None),
                    "sats": sats, "date": str(r.get("settled_at") or "")[:10] or None,
                    "message": msg[:280], "via": "boost", "id": r.get("payment_hash") or None})
    return out


def jar_tip_chip_ins(txs, own_hashes=()):
    """[{name, sats, date, via}] from the jar wallet's incoming payments,
    leaving out the bot's own payments. A tip's comment is read for whom it
    covers but not shown: the payer wrote it to the wallet, not the page."""
    out = []
    own = set(own_hashes)
    for t in txs or ():
        if not isinstance(t, dict) or t.get("type", "incoming") != "incoming":
            continue
        desc = str(t.get("description") or "")
        if t.get("payment_hash") in own or OWN_PAYMENT_RE.match(desc):
            continue
        meta = t.get("metadata") if isinstance(t.get("metadata"), dict) else {}
        comment = str(meta.get("comment") or desc)
        payer = meta.get("payer_data") if isinstance(meta.get("payer_data"), dict) else {}
        sats = int(t.get("amount") or 0) // 1000
        if sats <= 0:
            continue
        when = t.get("settled_at") or t.get("created_at")
        date = datetime.fromtimestamp(int(when), timezone.utc).strftime("%Y-%m-%d") if isinstance(when, (int, float)) else None
        out.append({"name": (str(payer.get("name") or "").strip()[:60] or None), "npub": None,
                    "sats": sats, "date": date, "message": comment[:280], "via": "tip",
                    "id": t.get("payment_hash") or None, "private": True})
    return out


# A payer paying their own tab is not a listener chipping in. The payments
# file lists those: "MATCH = Name" a line.


def load_host_payment_picks(path):
    """[(match, name)]: match is a payment-hash prefix (12+ characters) or
    'SATS@YYYY-MM-DD' (that amount on that day)."""
    out = []
    if path and Path(path).exists():
        for line in Path(path).read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            if "=" not in line:
                continue
            match, name = (x.strip() for x in line.split("=", 1))
            match = match.lower()
            if name and (re.fullmatch(r"\d+@\d{4}-\d{2}-\d{2}", match) or re.fullmatch(r"[0-9a-f]{12,64}", match)):
                out.append((match, name))
    return out


def split_host_payments(items, picks):
    """(chip_ins, {name: sats}): the jar payments listed in the payments file
    are the payers paying their tab; the rest stay listeners' chip-ins."""
    keep, paid = [], {}
    for it in items:
        h = str(it.get("id") or "").lower()
        day = f"{it.get('sats')}@{it.get('date')}"
        who = next((n for m, n in picks if (h and h.startswith(m)) or m == day), None)
        if who:
            paid[who] = paid.get(who, 0) + it["sats"]
        else:
            keep.append(it)
    return keep, paid


def summarize_chip_ins(items, names, aliases=None, recent=20):
    """The page's `chipped_in`: total, each person's sats, who they covered."""
    people, for_whom, seen = {}, {}, set()
    for it in items:
        if it.get("id"):
            if it["id"] in seen:
                continue
            seen.add(it["id"])
        it["for"] = covered_names(it.get("message"), names, aliases)
        who = it.get("npub") or (it.get("name") or "").lower() or "anonymous"
        p = people.setdefault(who, {"name": it.get("name"), "npub": it.get("npub"), "sats": 0, "count": 0, "for": []})
        p["name"] = p["name"] or it.get("name")
        p["sats"] += it["sats"]
        p["count"] += 1
        for n in it["for"]:
            if n not in p["for"]:
                p["for"].append(n)
            for_whom[n] = for_whom.get(n, 0) + it["sats"] // len(it["for"])
    items = sorted(items, key=lambda i: i.get("date") or "", reverse=True)
    return {
        "total_sats": sum(p["sats"] for p in people.values()),
        "count": sum(p["count"] for p in people.values()),
        "people": sorted(people.values(), key=lambda p: -p["sats"]),
        "for": for_whom,  # speaker -> sats listeners put toward their fillers
        "recent": [{k: v for k, v in i.items() if k not in ("id", "private") and not (k == "message" and i.get("private"))}
                   for i in items[:recent]],
    }


def load_boost_rows(source, fetch=None, max_bytes=16 * 1024 * 1024):
    """Boost rows from a JSON file or https URL: {"rows": [...]} or a bare
    list. None when there is no source or it can't be read."""
    if not source:
        return None
    try:
        if str(source).startswith("https://"):
            data = json.loads(fetch(source, max_bytes))
        else:
            data = json.loads(Path(source).read_text())
    except Exception as e:
        print(f"  [warn] boosts unavailable: {e}")
        return None
    rows = data.get("rows") if isinstance(data, dict) else data
    return rows if isinstance(rows, list) else None
