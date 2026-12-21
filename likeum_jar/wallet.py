"""Lightning: the jar's address (LNURL-pay) and Nostr Wallet Connect (NIP-47)."""

import json
import re
import time
from urllib.parse import parse_qs, quote, urlparse

_BOLT11_AMT_RE = re.compile(r"^ln(?:bc|tb|bcrt|tbs)(\d+)([munp]?)1", re.IGNORECASE)


def bolt11_msat(invoice):
    """The amount a BOLT11 invoice asks for, in msat; None for an open amount."""
    m = _BOLT11_AMT_RE.match((invoice or "").strip())
    if not m:
        return None
    n, mult = int(m.group(1)), m.group(2).lower()
    per_btc_msat = 100_000_000_000
    return {"": n * per_btc_msat, "m": n * per_btc_msat // 1000, "u": n * per_btc_msat // 1_000_000,
            "n": n * per_btc_msat // 1_000_000_000, "p": n * per_btc_msat // 1_000_000_000_000}[mult]


def lnaddress_invoice(address, sats, comment, get_json):
    """A BOLT11 for `sats` from a lightning address (LUD-16 → LUD-06), checked
    to ask for exactly that amount."""
    user, _, domain = (address or "").strip().partition("@")
    if not user or not domain or "/" in domain:
        raise ValueError(f"not a lightning address: {address!r}")
    meta = get_json(f"https://{domain}/.well-known/lnurlp/{quote(user)}", domain)
    if meta.get("tag") != "payRequest" or not meta.get("callback"):
        raise ValueError(f"{address} is not a pay request")
    msat = sats * 1000
    if not (int(meta.get("minSendable", 0)) <= msat <= int(meta.get("maxSendable", 0))):
        raise ValueError(f"{sats} sats is outside what {address} accepts")
    cb = meta["callback"]
    sep = "&" if "?" in cb else "?"
    url = f"{cb}{sep}amount={msat}"
    if comment and int(meta.get("commentAllowed") or 0) > 0:
        url += "&comment=" + quote(comment[: int(meta["commentAllowed"])])
    cb_host = (urlparse(cb).hostname or "").lower()
    res = get_json(url, cb_host)
    pr = res.get("pr")
    if not pr:
        raise ValueError(f"{address} returned no invoice: {res.get('reason') or res}")
    if bolt11_msat(pr) != msat:
        raise ValueError(f"{address} returned an invoice for {bolt11_msat(pr)} msat, not {msat}")
    return pr


def parse_nwc(uri):
    """(wallet_pubkey, relays, secret_hex) from a nostr+walletconnect:// URI."""
    if not uri:
        raise ValueError("no NWC connection string")
    u = urlparse(uri.strip())
    if u.scheme not in ("nostr+walletconnect", "nostrwalletconnect"):
        raise ValueError("not a nostr+walletconnect:// string")
    wallet = (u.netloc or u.path.lstrip("/")).lower()
    q = parse_qs(u.query)
    relays, secret = q.get("relay", []), (q.get("secret") or [""])[0].lower()
    if not re.fullmatch(r"[0-9a-f]{64}", wallet) or not re.fullmatch(r"[0-9a-f]{64}", secret) or not relays:
        raise ValueError("NWC string is missing its wallet pubkey, relay or secret")
    return wallet, relays, secret


def nwc_request(uri, method, params, timeout=60):
    """One NIP-47 request over the connection's first relay (NIP-04 content,
    which Alby Hub accepts). Returns the result dict or raises."""
    import websocket
    from pynostr.event import Event
    from pynostr.key import PrivateKey

    wallet, relays, secret = parse_nwc(uri)
    key = PrivateKey(bytes.fromhex(secret))
    content = key.encrypt_message(json.dumps({"method": method, "params": params}), wallet)
    ev = Event(kind=23194, content=content, tags=[["p", wallet]], pubkey=key.public_key.hex())
    ev.sign(key.hex())
    sub = "likeum" + ev.id[:8]
    ws = websocket.create_connection(relays[0], timeout=timeout)
    try:
        ws.send(json.dumps(["REQ", sub, {"kinds": [23195], "authors": [wallet], "#e": [ev.id]}]))
        ws.send(ev.to_message())
        deadline = time.time() + timeout
        while time.time() < deadline:
            ws.settimeout(max(1, deadline - time.time()))
            msg = json.loads(ws.recv())
            if msg[:1] == ["OK"] and len(msg) > 2 and msg[1] == ev.id and msg[2] is False:
                raise RuntimeError(f"relay refused the request: {msg[3] if len(msg) > 3 else ''}")
            if msg[:2] == ["EVENT", sub]:
                reply = msg[2]
                if reply.get("pubkey") != wallet:
                    continue
                body = json.loads(key.decrypt_message(reply["content"], wallet))
                if body.get("error"):
                    err = body["error"]
                    raise RuntimeError(f"wallet error {err.get('code')}: {err.get('message')}")
                return body.get("result") or {}
        raise TimeoutError(f"no {method} reply in {timeout}s")
    finally:
        try:
            ws.close()
        except Exception:
            pass


def balance_sats(uri):
    """The jar's balance over its read-only connection, or None."""
    if not uri:
        return None
    try:
        res = nwc_request(uri, "get_balance", {})
        return int(res.get("balance", 0)) // 1000  # NIP-47: msat
    except Exception as e:
        print(f"  [warn] jar balance unavailable: {e}")
        return None


def incoming(uri, limit=500):
    """The jar's incoming payments, or None (no connection, or it may not
    list_transactions)."""
    if not uri:
        return None
    try:
        res = nwc_request(uri, "list_transactions", {"type": "incoming", "limit": limit})
        return res.get("transactions") or []
    except Exception as e:
        print(f"  [info] jar payments not listed ({e}); give the jar's connection transaction history to credit tips")
        return None
