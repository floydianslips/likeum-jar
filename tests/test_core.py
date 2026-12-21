"""Counting, transcripts, feeds, Lightning and chip-ins. No network, no wallet.
Run: python -m pytest"""

import json
from pathlib import Path
from types import SimpleNamespace

from likeum_jar import chipins, counting, feed, jar, wallet

uj = SimpleNamespace(**{k: v for m in (counting, feed, wallet, chipins, jar) for k, v in vars(m).items()})
DEFAULT_ALIASES = "Captain C=Cass Reyes"
CAST_VTT = (
    "WEBVTT\n\n"
    "00:00.000 --> 00:02.000\n<v Ada>Um, hello there</v>\n\n"
    "00:02.000 --> 00:04.000\n<v Ben>um um yes</v>\n\n"
    "00:04.000 --> 00:06.000\n<v Cass Reyes>uh so, like, biochar</v>\n\n"
    "00:06.000 --> 00:08.000\n<v Unknown>um okay</v>\n"
)


def test_counts_um_family_only():
    text = "Um, so. UMM yeah. uhm. ummmm! um-um. Uh, uhh hmm, umbrella, drum, yum, mum, um's, huh, uh-huh, uh-oh"
    # Um, UMM, uhm, ummmm, um, um (the hyphenated pair), Uh, uhh = 8; um's is a
    # word of its own, and uh-huh / uh-oh are not fillers
    assert uj.count_ums(text) == 8


def test_srt_with_labels_carries_speaker_and_counts_hosts_only():
    srt = (
        "1\n00:00:01,000 --> 00:00:04,000\nAda: Um, welcome back.\n\n"
        "2\n00:00:04,000 --> 00:00:08,000\nso, um, today\n\n"
        "3\n00:01:10,500 --> 00:01:12,000\nGuest Person: Umm, thanks for having me\n\n"
        "4\n00:01:12,000 --> 00:01:15,000\num yeah\n"
    )
    segs = uj.parse_transcript(srt, "srt")
    t = uj.tally(segs, ["Ada"])
    assert t["speakers"] is True
    assert t["ums"] == 2 and t["by_speaker"] == {"Ada": {"ums": 2, "uhs": 0, "likes": 0, "words": 6}}
    assert t["minutes"] == [0, 0] and t["words"] == 6  # the guest's words are left out


def test_srt_without_labels_counts_everyone():
    srt = "1\n00:00:01,000 --> 00:00:04,000\nUm, hi.\n\n2\n00:02:00,000 --> 00:02:03,000\num um\n"
    t = uj.tally(uj.parse_transcript(srt, "srt"), ["Ada"])
    assert t["speakers"] is False and t["ums"] == 3 and t["by_speaker"] == {}
    assert uj._per_minute(t["minutes"]) == {"minute": 2, "fillers": 2}


def test_vtt_voice_tags():
    vtt = (
        "WEBVTT\n\nNOTE a note, um, not counted\n\n"
        "00:00.000 --> 00:02.000\n<v Ada>Um, hello</v>\n\n"
        "00:02.000 --> 00:04.000\n<v Ben>um um</v>\n\n"
        "00:04.000 --> 00:06.000\n<v Ada>so &amp; um</v>\n"
    )
    t = uj.tally(uj.parse_transcript(vtt, "vtt"), ["ada"])
    assert t["ums"] == 2 and t["by_speaker"] == {"Ada": {"ums": 2, "uhs": 0, "likes": 0, "words": 4}}


def test_json_transcript():
    data = {"version": "1.0.0", "segments": [
        {"speaker": "Ada", "startTime": 61.2, "endTime": 62, "body": "Um"},
        {"speaker": "Guest", "startTime": 63, "endTime": 64, "body": "um"},
        {"speaker": "ADA", "startTime": 125, "endTime": 126, "body": "uhm, umm"},
    ]}
    t = uj.tally(uj.parse_transcript(json.dumps(data), "json"), ["Ada"])
    assert t["ums"] == 3 and t["minutes"] == [1, 2, 2]


def test_html_transcript():
    h = ("<cite>Ada:</cite><time>0:00</time><p>Um, hi there</p>"
         "<cite>Guest:</cite><time>0:05</time><p>um, hello</p>")
    t = uj.tally(uj.parse_transcript(h, "html"), ["Ada"])
    assert t["ums"] == 1 and t["by_speaker"] == {"Ada": {"ums": 1, "uhs": 0, "likes": 0, "words": 3}}


def test_filler_likes():
    cases = {
        "It was, like, huge": 1,
        "Like, what even is that?": 1,
        "he was like, no way": 1,
        "it's like um the thing": 1,
        "uh like whatever": 1,
        "like like seriously": 1,
        "something like — fifty sats": 1,
        "I like mushrooms": 0,
        "I like, um, mushrooms": 0,
        "I'd like, uh, a coffee": 0,
        "I don’t like, honestly": 0,
        "It looks like a tree": 0,
        "what's it like?": 0,
        "things like soil and sats": 0,
        "she likes it, likely": 0,
        "We would like to thank": 0,
    }
    for text, n in cases.items():
        assert uj.count_likes(text) == n, text


def test_tally_counts_both_words_per_speaker():
    vtt = ("WEBVTT\n\n00:00.000 --> 00:02.000\n<v Ada>Um, it was, like, huge</v>\n\n"
           "00:02.000 --> 00:04.000\n<v Guest>like, um, yeah</v>\n")
    t = uj.tally(uj.parse_transcript(vtt, "vtt"), ["Ada"])
    assert (t["ums"], t["likes"]) == (1, 1)
    assert t["by_speaker"] == {"Ada": {"ums": 1, "uhs": 0, "likes": 1, "words": 5}}
    assert t["minutes"] == [0, 0]


def test_gencass_labels_count_as_unnamed():
    vtt = ("WEBVTT\n\n00:00.000 --> 00:02.000\n<v Unknown> Hi, um, welcome\n\n"
           "00:02.000 --> 00:04.000\nso, like, today\n\n"
           "00:04.000 --> 00:06.000\n<v Cass Reyes> um um, like, yes\n\n"
           "00:06.000 --> 00:08.000\n<v Ada> um\n\n"
           "00:08.000 --> 00:09.000\n<v Speaker 2> um\n")
    t = uj.tally(uj.parse_transcript(vtt, "vtt"), ["Ada"])
    assert t["speakers"] is True
    assert t["by_speaker"] == {"Ada": {"ums": 1, "uhs": 0, "likes": 0, "words": 1}}
    assert t["unnamed"] == {"ums": 2, "uhs": 0, "likes": 1, "words": 7}
    assert (t["ums"], t["likes"]) == (3, 1)


def test_parse_feed_keeps_the_audio():
    rss = '<item><title>Ep 7</title><enclosure url="https://op3.dev/e/x.mp3" length="1" type="audio/mpeg" /></item>'
    assert uj.parse_feed(rss)[0]["audio"] == "https://op3.dev/e/x.mp3"


def test_labels_are_not_sentences():
    assert uj._split_label("Note: um this") == (None, "Note: um this")
    assert uj._split_label("So what I was saying is this: um") == (None, "So what I was saying is this: um")
    assert uj._split_label("[Ada] : um") == ("Ada", "um")
    assert uj._split_label("https://example.com um")[0] is None


FEED = """<rss><channel>
<item><title>Show Ep 24: Mushrooms</title><guid>g24</guid><pubDate>Tue, 15 Dec 2026 12:00:00 GMT</pubDate>
<podcast:episode>24</podcast:episode>
<podcast:transcript url="https://cdn.example.com/24.srt" type="application/srt"/>
<podcast:transcript url="https://cdn.example.com/24.json" type="application/json"/>
</item>
<item><title><![CDATA[023. Soil & Sats]]></title><guid>g23</guid>
<podcast:transcript url="https://cdn.example.com/23.vtt" type="text/vtt" />
</item>
<item><title>A trailer</title><guid>t</guid></item>
</channel></rss>"""


def test_parse_feed_numbers_and_ranks_transcripts():
    eps = uj.parse_feed(FEED)
    assert [e["num"] for e in eps] == [23, 24]
    assert eps[1]["transcripts"][0] == ("json", "https://cdn.example.com/24.json")
    assert eps[1]["date"] == "2026-12-15"
    assert eps[0]["title"] == "023. Soil & Sats"


def test_bolt11_amounts():
    assert uj.bolt11_msat("lnbc210n1pxyz") == 21_000
    assert uj.bolt11_msat("lnbc2u1pxyz") == 200_000
    assert uj.bolt11_msat("lnbc1m1pxyz") == 100_000_000
    assert uj.bolt11_msat("lnbc1pvjluezpp5") is None  # an open amount
    assert uj.bolt11_msat("nope") is None


def _get_json_factory(pr="lnbc210n1fake", comment_allowed=100):
    calls = []

    def get_json(url, host):
        calls.append((url, host))
        if "/.well-known/lnurlp/" in url:
            return {"tag": "payRequest", "callback": "https://getalby.com/lnurlp/umjar/callback",
                    "minSendable": 1000, "maxSendable": 10**10, "commentAllowed": comment_allowed}
        return {"pr": pr}
    return get_json, calls


def test_lnaddress_invoice_checks_amount():
    gj, calls = _get_json_factory()
    assert uj.lnaddress_invoice("umjar@getalby.com", 21, "Show ep024", gj) == "lnbc210n1fake"
    assert calls[0] == ("https://getalby.com/.well-known/lnurlp/umjar", "getalby.com")
    assert "amount=21000" in calls[1][0] and "comment=Show%20ep024" in calls[1][0]
    gj, _ = _get_json_factory(pr="lnbc1u1fake")  # 100 sats, not 21
    try:
        uj.lnaddress_invoice("umjar@getalby.com", 21, "", gj)
        assert False, "should refuse a wrong amount"
    except ValueError:
        pass


def test_parse_nwc():
    w, s = "a" * 64, "b" * 64
    assert uj.parse_nwc(f"nostr+walletconnect://{w}?relay=wss%3A%2F%2Frelay.getalby.com%2Fv1&secret={s}") == \
        (w, ["wss://relay.getalby.com/v1"], s)
    for bad in ("", "https://x", f"nostr+walletconnect://{w}?secret={s}"):
        try:
            uj.parse_nwc(bad)
            assert False
        except ValueError:
            pass


def _counts():
    return {23: {"ums": 10, "likes": 2, "words": 2000, "speakers": True,
                 "by_speaker": {"Ada": {"ums": 10, "likes": 2, "words": 2000}},
                 "unnamed": {"ums": 0, "likes": 0, "words": 0}, "minutes": [], "source": "vtt"},
            24: {"ums": 3, "likes": 0, "words": 300, "speakers": False, "by_speaker": {},
                 "unnamed": {"ums": 3, "likes": 0, "words": 300}, "minutes": [5, 5, 7], "source": "json"}}


def test_nwc_roundtrip_encryption():
    """The request/reply encryption pynostr gives us is symmetric between the
    two keys (what nwc_request relies on). Skipped without pynostr."""
    try:
        from pynostr.key import PrivateKey
    except Exception:
        return
    a, b = PrivateKey(), PrivateKey()
    c = a.encrypt_message('{"method":"get_balance"}', b.public_key.hex())
    assert b.decrypt_message(c, a.public_key.hex()) == '{"method":"get_balance"}'


def test_credits_decide_who_counts():
    segs = uj.parse_transcript(CAST_VTT, "vtt")
    aliases = uj.parse_aliases(DEFAULT_ALIASES)
    # Ben isn't credited: left out. "Captain C" is Cass Reyes, a guest host.
    t = uj.tally(segs, ["Ada"], [("Ada", "Host"), ("Captain C", "Guest Host")], aliases)
    assert set(t["by_speaker"]) == {"Ada", "Cass Reyes"}
    assert t["by_speaker"]["Cass Reyes"]["ums"] == 1 and t["by_speaker"]["Cass Reyes"]["likes"] == 1
    assert t["roles"] == {"Ada": "Host", "Cass Reyes": "Guest Host"}
    assert t["unnamed"]["ums"] == 1  # both credited people are named, so Unknown stays unnamed
    # Credited Ben counts; a guest counts too.
    t = uj.tally(segs, ["Ada"], [("Ada", "Host"), ("Ben", "Host"), ("Cass Reyes", "Guest")])
    assert t["by_speaker"]["Ben"]["ums"] == 2 and t["roles"]["Cass Reyes"] == "Guest"


def test_unknown_goes_to_the_one_unnamed_credit():
    vtt = "WEBVTT\n\n00:00.000 --> 00:02.000\n<v Unknown>um hi</v>\n"
    t = uj.tally(uj.parse_transcript(vtt, "vtt"), ["Ada"], [("Ada", "Host")])
    assert t["by_speaker"] == {"Ada": {"ums": 1, "uhs": 0, "likes": 0, "words": 2}} and t["unnamed"]["ums"] == 0
    t = uj.tally(uj.parse_transcript(vtt, "vtt"), ["Ada"], [("Ada", "Host"), ("Ben", "Host")])
    assert t["by_speaker"] == {} and t["unnamed"]["ums"] == 1


def test_feed_credits():
    rss = ('<rss><channel><item><title>Ep 3</title><podcast:episode>3</podcast:episode>'
           '<podcast:person role="Host" group="Cast">Ada</podcast:person>'
           '<podcast:person role="Guest">Kade &amp; Co</podcast:person>'
           '<enclosure url="https://example.com/3.mp3" type="audio/mpeg"/></item></channel></rss>')
    assert uj.parse_feed(rss)[0]["credits"] == [("Ada", "Host"), ("Kade & Co", "Guest")]


def test_uhs_counted_apart_inside_ums():
    assert uj.count_uhs("uh, um, uhh, uhm, umm, uh-huh") == 2
    vtt = "WEBVTT\n\n00:00.000 --> 00:02.000\n<v Ada>uh so um, uhh, like, yes</v>\n"
    t = uj.tally(uj.parse_transcript(vtt, "vtt"), ["Ada"])
    assert t["ums"] == 3 and t["uhs"] == 2 and t["by_speaker"]["Ada"]["uhs"] == 2


def test_only_payers_are_billed():
    segs = uj.parse_transcript(CAST_VTT, "vtt")
    credits = [("Ada", "Host"), ("Ben", "Host"), ("Cass Reyes", "Guest")]
    t = uj.tally(segs, ["Ada"], credits, None, ["Ada", "Ben"])
    # Ada 1 um + Ben 2 ums billed; Cass's um and like and the unnamed um are not
    assert t["billed"]["ums"] == 3 and t["billed"]["likes"] == 0 and t["ums"] == 5
    assert uj.cost(t, SimpleNamespace(sats_per_um=20, like_rate=20)) == 60
    # When everyone credited pays, the unnamed lines are theirs: billed
    t = uj.tally(segs, ["Ada"], credits[:2], None, ["Ada", "Ben"])
    assert t["billed"]["ums"] == 4


def test_chip_ins_from_boosts():
    rows = [
        {"kind": "boost", "sender_name": "Kade", "sender_npub": "npub1kade", "total_sats": 2000,
         "settled_at": "2026-12-19T10:00:00Z", "message": "For Cass's ums! Into the um jar", "payment_hash": "a"},
        {"kind": "boost", "sender_name": "Sam", "total_sats": 500, "settled_at": "2026-12-18T10:00:00Z",
         "message": "like'um jar for everyone", "payment_hash": "b"},
        {"kind": "boost", "sender_name": "Kade", "sender_npub": "npub1kade", "total_sats": 100,
         "settled_at": "2026-12-17T10:00:00Z", "message": "#umjar for the Captain", "payment_hash": "c"},
        {"kind": "boost", "sender_name": "Lee", "total_sats": 999, "message": "I like um... soil", "payment_hash": "d"},
        {"kind": "stream", "sender_name": "Lee", "total_sats": 10, "message": "um jar"},
        {"kind": "boost", "sender_name": "Kade", "total_sats": 2000, "message": "For Cass's ums! Into the um jar", "payment_hash": "a"},
    ]
    got = uj.boost_chip_ins(rows)
    assert [g["sats"] for g in got] == [2000, 500, 100, 2000]
    s = uj.summarize_chip_ins(got, ["Ada", "Ben", "Cass Reyes"], uj.alias_pairs(DEFAULT_ALIASES))
    assert s["total_sats"] == 2600 and s["count"] == 3  # the repeated payment hash counts once
    assert s["people"][0] == {"name": "Kade", "npub": "npub1kade", "sats": 2100, "count": 2, "for": ["Cass Reyes"]}
    assert s["for"] == {"Cass Reyes": 2100}
    assert s["recent"][0]["message"].startswith("For Cass")


def test_jar_tips_skip_own_payments_and_hide_comments():
    txs = [
        {"type": "incoming", "amount": 210000, "description": "Fillers, episode 025: 10 ums", "payment_hash": "x"},
        {"type": "incoming", "amount": 300000, "description": "for ben's ums", "settled_at": 1797800000,
         "metadata": {"payer_data": {"name": "Pat"}}, "payment_hash": "y"},
        {"type": "outgoing", "amount": 5000, "description": "out"},
    ]
    got = uj.jar_tip_chip_ins(txs)
    assert len(got) == 1 and got[0]["sats"] == 300 and got[0]["name"] == "Pat"
    s = uj.summarize_chip_ins(got, ["Ada", "Ben"])
    assert s["for"] == {"Ben": 300} and "message" not in s["recent"][0]


def test_mentions_jar():
    for m in ("into the um jar", "Like'um Jar!", "#umjar", "um tax", "for Ben's ums", "for the fillers", "uh jar",
              "Is the like/um jar still filling up", "Destroying their Like & Um count"):
        assert uj.mentions_jar(m), m
    for m in ("I like um soil", "great episode", "jar of pickles"):
        assert not uj.mentions_jar(m), m


def test_jar_boost_picks(tmp_path):
    f = tmp_path / "picks.txt"
    f.write_text("# notes\n0123456789ab   # counts\n-aaaaaaaaaaaa\nshort\n")
    picks = uj.load_jar_boost_picks(f)
    assert picks == (["0123456789ab"], ["aaaaaaaaaaaa"])
    rows = [{"kind": "boost", "total_sats": 50, "message": "nice show", "payment_hash": "0123456789abcdef"},
            {"kind": "boost", "total_sats": 60, "message": "um jar!", "payment_hash": "aaaaaaaaaaaaffff"}]
    assert [g["sats"] for g in uj.boost_chip_ins(rows, picks)] == [50]
