"""Reading a podcast's RSS feed and each episode's transcript."""

import hashlib
import html
import re
from datetime import timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse

from .counting import parse_cues, parse_transcript

TRANSCRIPT_MAX_BYTES = 8 * 1024 * 1024
FEED_MAX_BYTES = 40 * 1024 * 1024

_TYPE_RANK = [
    ("json", ("application/json",)),
    ("vtt", ("text/vtt",)),
    ("srt", ("application/srt", "application/x-subrip", "text/srt")),
    ("html", ("text/html",)),
    ("text", ("text/plain",)),
]


def _kind_of(mime, url):
    mime = (mime or "").lower().split(";")[0].strip()
    for kind, mimes in _TYPE_RANK:
        if mime in mimes:
            return kind
    path = urlparse(url or "").path.lower()
    for ext, kind in ((".json", "json"), (".vtt", "vtt"), (".srt", "srt"), (".html", "html"), (".txt", "text")):
        if path.endswith(ext):
            return kind
    return None


def _attr(tag, name):
    m = re.search(r'\b' + name + r'\s*=\s*"([^"]*)"', tag) or re.search(r"\b" + name + r"\s*=\s*'([^']*)'", tag)
    return html.unescape(m.group(1)) if m else None


def _text_of(item_xml, tag):
    m = re.search(r"<" + tag + r"\b[^>]*>([\s\S]*?)</" + tag + r">", item_xml)
    if not m:
        return ""
    v = m.group(1).strip()
    c = re.match(r"^<!\[CDATA\[([\s\S]*)\]\]>$", v)
    return (c.group(1) if c else html.unescape(v)).strip()


_EP_TITLE_RES = (
    re.compile(r"\bep(?:isode)?\.?\s*#?\s*(\d{1,4})\b", re.IGNORECASE),
    re.compile(r"(?<!\d)(\d{1,4})\.\s+\S"),
    re.compile(r"#(\d{1,4})\b"),
)


def episode_number(item_xml, title):
    m = re.search(r"<podcast:episode\b[^>]*>\s*(\d+)(?:\.\d+)?\s*</podcast:episode>", item_xml)
    if m:
        return int(m.group(1))
    for rx in _EP_TITLE_RES:
        m = rx.search(title or "")
        if m:
            return int(m.group(1))
    return None


def duration_minutes(text):
    """itunes:duration as minutes: '1:02:11', '45:10' or '2710' (seconds)."""
    text = (text or "").strip()
    if not text:
        return None
    try:
        parts = [float(p) for p in text.split(":")]
    except ValueError:
        return None
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return secs / 60


def episode_key(num, guid, audio):
    """A short, stable name for an episode: its number ('024') when the feed
    numbers it, else a hash of its guid (or audio URL)."""
    if num is not None:
        return f"{num:03d}"
    return hashlib.sha1((guid or audio or "").encode()).hexdigest()[:10]


def parse_feed(rss):
    """[{key, num, title, guid, date, audio, minutes, transcripts: [(kind,
    url)] best first, credits: [(name, role)]}], oldest first."""
    eps = []
    for item in re.findall(r"<item\b[^>]*>([\s\S]*?)</item>", rss):
        title = _text_of(item, "title")
        num = episode_number(item, title)
        found = []
        for tag in re.findall(r"<podcast:transcript\b[^>]*/?>", item):
            url, kind = _attr(tag, "url"), _kind_of(_attr(tag, "type"), _attr(tag, "url"))
            if url and kind:
                found.append((kind, url))
        order = [k for k, _ in _TYPE_RANK]
        found.sort(key=lambda kv: order.index(kv[0]))
        date = None
        pub = _text_of(item, "pubDate")
        if pub:
            try:
                date = parsedate_to_datetime(pub).astimezone(timezone.utc).strftime("%Y-%m-%d")
            except Exception:
                date = None
        enc = re.search(r"<enclosure\b[^>]*>", item)
        audio = _attr(enc.group(0), "url") if enc else None
        if not audio and not found:
            continue
        guid = _text_of(item, "guid")
        credits = [(html.unescape(n.strip()), _attr(a, "role") or "Guest")
                   for a, n in re.findall(r"<podcast:person\b([^>]*)>([^<]*)</podcast:person>", item) if n.strip()]
        eps.append({"key": episode_key(num, guid, audio), "num": num, "title": title, "guid": guid,
                    "date": date, "audio": audio, "minutes": duration_minutes(_text_of(item, "itunes:duration")),
                    "transcripts": found, "credits": credits})
    eps.sort(key=lambda e: (e["date"] or "", e["num"] or 0))
    return eps


def label_by_time(audio_segs, labelled_segs):
    """Give each audio segment the speaker the labelled transcript has at
    that moment (Whisper cannot tell voices apart; a published transcript often can)."""
    marks = sorted((s.start, s.speaker) for s in labelled_segs if s.start is not None)
    if not marks:
        return audio_segs
    starts = [m[0] for m in marks]
    import bisect
    for a in audio_segs:
        if a.start is None:
            continue
        i = bisect.bisect_right(starts, a.start + 0.5) - 1
        a.speaker = marks[max(i, 0)][1]
    return audio_segs


def load_episode_transcript(ep, fetch, heard_dir=None, transcripts_dir=None):
    """(segments, source) for one episode, or (None, None) when it has none.

    Published transcripts are usually cleaned up: most leave the ums out but
    keep the filler likes. So when the episode has been heard
    (heard_dir/<key>.vtt, written by `likeum-jar hear`), its ums count, each
    given the speaker the published transcript has at that moment, and the
    likes still come from the published transcript."""
    segs, source = _load_text_transcript(ep, fetch, transcripts_dir)
    heard = Path(heard_dir) / f"{ep['key']}.vtt" if heard_dir else None
    if heard is None or not heard.exists():
        return segs, source
    audio = parse_cues(heard.read_text(encoding="utf-8", errors="replace"))
    if segs is None:
        return audio, "audio"
    for s in segs:
        s.only = "likes"
    for a in label_by_time(audio, segs):
        a.only = "ums"
    return segs + audio, f"{source}+audio"


def _load_text_transcript(ep, fetch, transcripts_dir=None):
    """Your own transcript (transcripts_dir/<key>.txt) wins over the feed's."""
    local = Path(transcripts_dir) / f"{ep['key']}.txt" if transcripts_dir else None
    if local is not None and local.exists():
        return parse_transcript(local.read_text(encoding="utf-8", errors="replace"), "text"), f"file:{local.name}"
    for kind, url in ep["transcripts"]:
        try:
            text = fetch(url, TRANSCRIPT_MAX_BYTES)
        except Exception as e:
            print(f"  [warn] {ep['key']}: transcript {url[:80]} failed: {e}")
            continue
        try:
            return parse_transcript(text, kind), kind
        except Exception as e:
            print(f"  [warn] {ep['key']}: {kind} transcript did not parse: {e}")
    return None, None
