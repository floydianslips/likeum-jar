"""The wallet listener. No network, no wallet."""

import json

from likeum_jar import listen

WALLET, ME = "a" * 64, "b" * 64


def ev(kind=23196, pubkey=WALLET, p=ME, content="x"):
    return {"id": "e1", "kind": kind, "pubkey": pubkey, "tags": [["p", p]], "content": content,
            "created_at": 1, "sig": "s"}


def ok(_):
    return True


def test_only_signed_notifications_from_the_wallet_to_us_count():
    assert listen.is_wallet_notification(ev(), WALLET, ME, ok)
    assert listen.is_wallet_notification(ev(kind=23197), WALLET, ME, ok)
    assert not listen.is_wallet_notification(ev(kind=23195), WALLET, ME, ok)   # a reply, not a notification
    assert not listen.is_wallet_notification(ev(pubkey="c" * 64), WALLET, ME, ok)
    assert not listen.is_wallet_notification(ev(p="c" * 64), WALLET, ME, ok)
    assert not listen.is_wallet_notification(ev(), WALLET, ME, lambda e: False)  # bad signature

    def boom(_):
        raise ValueError("bad sig")
    assert not listen.is_wallet_notification(ev(), WALLET, ME, boom)


def test_describe_reads_received_payments_and_skips_the_rest():
    got = {"notification_type": "payment_received", "notification": {"amount": 1_000_000}}
    sent = {"notification_type": "payment_sent", "notification": {"amount": 5000}}
    assert listen.describe_notification(ev(), lambda c: json.dumps(got)) == "payment_received 1,000 sats"
    assert listen.describe_notification(ev(), lambda c: json.dumps(sent)) is None
    # NIP-44 (or unreadable) still means "go look"
    assert listen.describe_notification(ev(kind=23197), lambda c: "") == ""
    assert listen.describe_notification(ev(), lambda c: "not json") == ""


def test_filter_asks_for_both_notification_kinds_to_this_connection():
    f = listen.notify_filter(WALLET, ME, 100)
    assert f == {"kinds": [23196, 23197], "authors": [WALLET], "#p": [ME], "since": 100}


def test_refresher_waits_for_quiet_and_spaces_runs():
    clock = [0.0]
    runs = []
    r = listen.Refresher(lambda: runs.append(clock[0]), now=lambda: clock[0])
    assert not r.tick()                      # nothing poked
    r.poke()
    clock[0] = listen.DEBOUNCE - 1
    assert not r.tick()                      # still in the burst
    r.poke()                                 # another payment: wait again
    clock[0] = listen.DEBOUNCE + 5
    assert not r.tick()
    clock[0] = 2 * listen.DEBOUNCE
    assert r.tick() and runs == [2 * listen.DEBOUNCE]
    assert not r.tick()                      # one run per burst
    r.poke()
    clock[0] += listen.DEBOUNCE                  # quiet again, but too soon after the last run
    assert not r.tick()
    clock[0] = runs[0] + listen.MIN_GAP
    assert r.tick() and len(runs) == 2


