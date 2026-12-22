"""How your show compares with others, heard and counted the same way.

Each [[compare]] show gets exactly your show's treatment: its latest full
episodes' final audio, the same Whisper model and prompt, the same counting
rules. Shows' own published transcripts are not used: most are cleaned up.
"""

from datetime import datetime, timezone

from . import counting
from .feed import FEED_MAX_BYTES, parse_feed

MIN_MINUTES = 20  # trailers and clips are not a fair sample


def pick_episodes(rss, n, min_minutes=MIN_MINUTES):
    """The n newest (n=0: all) episodes with audio and at least min_minutes
    (when the feed says how long), newest first."""
    eps = [e for e in parse_feed(rss) if e["audio"] and (e["minutes"] is None or e["minutes"] >= min_minutes)]
    eps.reverse()
    return eps[:n] if n else eps


def count_vtt(vtt):
    """Everyone's fillers in one heard episode (the whole show)."""
    got = {"ums": 0, "uhs": 0, "likes": 0, "words": 0}
    for s in counting.parse_cues(vtt):
        got["ums"] += counting.count_ums(s.text)
        got["uhs"] += counting.count_uhs(s.text)
        got["likes"] += counting.count_likes(s.text)
        got["words"] += counting.count_spoken_words(s.text)
    return got


def per100(n, words):
    return round(n / words * 100, 2) if words else None


def summarize(name, episodes):
    tot = {k: sum(e[k] for e in episodes) for k in ("ums", "uhs", "likes", "words")}
    return {
        "name": name,
        **tot,
        "episodes": len(episodes),
        "ums_per_100": per100(tot["ums"], tot["words"]),
        "fillers_per_100": per100(tot["ums"] + tot["likes"], tot["words"]),
    }


def keep_earlier(shows, listed, path):
    """A listed show this run could not count (its feed was down, a download
    failed, --count-only with nothing heard) keeps its last numbers instead of
    dropping off the page. A show taken out of the config goes."""
    import json
    try:
        before = json.loads(path.read_text(encoding="utf-8")).get("shows") or []
    except (OSError, ValueError):
        return shows
    have = {s["name"] for s in shows}
    kept = [s for s in before if isinstance(s, dict) and s.get("name") in listed and s["name"] not in have]
    for s in kept:
        print(f"{s['name']}: not counted this run, keeping its last numbers")
    return shows + kept


def run(cfg, per_show, fetch_text, get_model, count_only=False):
    """Hear what is new, count everything heard, write compare.json."""
    import json
    import re
    from .hear import hear_episode
    shows = []
    for show in cfg.compare:
        print(f"{show.name}: reading the feed", flush=True)
        try:
            rss = fetch_text(show.feed, FEED_MAX_BYTES)
        except Exception as e:
            print(f"  [skip] feed unavailable: {e}")
            continue
        folder = cfg.compare_dir / re.sub(r"[^a-z0-9]+", "-", show.name.lower()).strip("-")
        heard = []
        for ep in pick_episodes(rss, per_show if show.episodes is None else show.episodes):
            vtt = folder / f"{ep['key']}.vtt"
            if not vtt.exists():
                if count_only:
                    continue
                print(f"  {ep['date']} {ep['title'][:60]}: downloading…", flush=True)
                try:
                    hear_episode(get_model(), ep["audio"], vtt)
                except Exception as e:
                    print(f"    [skip] {e}")
                    continue
            got = count_vtt(vtt.read_text(encoding="utf-8"))
            print(f"  {ep['date']} {ep['title'][:60]}: {got['ums']} ums ({got['uhs']} uhs), "
                  f"{got['likes']} likes, {got['words']} words", flush=True)
            heard.append(got)
        if heard:
            s = summarize(show.name, heard)
            print(f"  -> {s['ums_per_100']} ums per 100 words over {len(heard)} episodes")
            shows.append(s)
    shows = keep_earlier(shows, [c.name for c in cfg.compare], cfg.compare_file)
    out = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "model": cfg.model, "shows": sorted(shows, key=lambda s: s["ums_per_100"] or 0)}
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    cfg.compare_file.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {cfg.compare_file}")
    return out


def load(path):
    """compare.json for the page, or None."""
    import json
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    shows = [s for s in data.get("shows") or () if isinstance(s, dict) and s.get("name") and s.get("words")]
    return {"generated_at": data.get("generated_at"), "model": data.get("model"), "shows": shows} if shows else None
