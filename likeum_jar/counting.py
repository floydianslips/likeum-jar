"""Counting fillers: ums and uhs, filler likes, and words, by speaker.

Pure functions, no network. The rules are deliberately conservative, so a
count is a floor: a filler the transcript does not show is never guessed at.
"""

import html
import json
import re


# um, umm, ummmm, uhm, uhmm, and uh, uhh — a whole word only, so "umbrella", "drum", "yum" and "huh" never
# count, nor "hmm", nor the "uh" of "uh-huh" / "uh-oh" (a yes and an oops, not
# fillers). A hyphenated "um-" (a cut-off um) counts once.
UM_RE = re.compile(r"(?<![\w'’])(?:u+h?m+|u+h+)(?![\w'’]|-(?:huh|oh)\b)", re.IGNORECASE)


def count_ums(text):
    return len(UM_RE.findall(text or ""))


def count_uhs(text):
    """How many of count_ums's matches are an uh (uh, uhh; no m). They are
    in the ums count already; this is so the page can show them apart."""
    return sum(1 for m in UM_RE.finditer(text or "") if "m" not in m.group(0).lower())


# "like" as a filler, when it is out of context. Telling it from the verb ("I like
# soil") and the comparison ("looks like a tree") needs grammar we do not
# have, so the rule only counts the likes a transcript marks as filler:
#
#   - set off by a comma or dash after it: "it was, like, huge", "Like, why?",
#     "he was like, no way", "something like, fifty sats";
#   - next to another filler: "like um", "uh like";
#   - said twice: "like like" counts the second;
#
# and never one after a subject, modal or "to" ("I like, um, coffee", "I'd
# like", "don't like", "to like"), which is the verb. A like the transcript
# does not punctuate goes uncounted, so the count is a floor, as for ums.
_TOKEN_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*|\.{3}|[,.;:!?…—–-]")
_VERB_BEFORE_LIKE = {
    "i", "you", "we", "they", "would", "i'd", "you'd", "we'd", "they'd", "he'd", "she'd",
    "i'll", "you'll", "we'll", "they'll", "do", "does", "did", "don't", "doesn't", "didn't",
    "to", "really", "might", "may", "should", "could", "will", "wouldn't", "not", "also",
    "definitely", "kinda", "gonna",
}
_FILLER_NEIGHBOURS = {"uh", "uhh", "er", "erm", "ah"}
_SETS_OFF = {",", "…", "...", "—", "–", "-"}


def _is_um(tok):
    return bool(UM_RE.fullmatch(tok))


def count_likes(text):
    toks = [t.lower().replace("’", "'") for t in _TOKEN_RE.findall(text or "")]
    n = 0
    for i, tok in enumerate(toks):
        if tok != "like":
            continue
        prev = toks[i - 1] if i else None
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        if prev in _VERB_BEFORE_LIKE:
            continue
        if (nxt in _SETS_OFF or prev == "like"
                or (nxt and (_is_um(nxt) or nxt in _FILLER_NEIGHBOURS))
                or (prev and (_is_um(prev) or prev in _FILLER_NEIGHBOURS))):
            n += 1
    return n


WORDS = ("ums", "likes")


def count_words(text):
    return {"ums": count_ums(text), "likes": count_likes(text)}


class Segment:
    """One stretch of speech. `only` limits what it may count ("ums" or
    "likes"): with an audio pass the ums come from the audio and the likes
    from the feed's transcript, never both from one."""
    __slots__ = ("speaker", "text", "start", "only")

    def __init__(self, speaker, text, start=None, only=None):
        self.speaker, self.text, self.start, self.only = speaker, text, start, only

    def __repr__(self):
        return f"Segment({self.speaker!r}, {self.text!r}, {self.start!r})"


def _ts_seconds(ts):
    """'01:02:03,456' / '02:03.4' / '3.5' → seconds, or None."""
    if ts is None:
        return None
    if isinstance(ts, (int, float)):
        return float(ts)
    m = re.match(r"^\s*(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[.,](\d+))?\s*$", str(ts))
    if not m:
        try:
            return float(ts)
        except (TypeError, ValueError):
            return None
    h, mi, s, frac = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(s) + (float("0." + frac) if frac else 0.0)


# "Sam: well, um" / "[Sam] um" / ">> SAM: um" at a line's start.
# A label is a short name, not a sentence: at most four words, no digits-only.
_LABEL_RE = re.compile(r"^\s*(?:>>\s*)?(?:\[([^\]\n]{1,40})\]|([A-Za-z][\w .'’-]{0,39}?))\s*:\s+(.*)$")
_NOT_LABELS = {"note", "edit", "update", "ps", "p.s", "http", "https", "warning", "music", "intro", "outro"}


def _split_label(line):
    """('Speaker', rest) when the line opens with a speaker label, else (None, line)."""
    m = _LABEL_RE.match(line)
    if not m:
        return None, line
    label = (m.group(1) or m.group(2) or "").strip()
    if not label or len(label.split()) > 4 or label.lower() in _NOT_LABELS:
        return None, line
    return label, m.group(3)


def _labelled_lines(lines, start=None, speaker=None):
    """Segments from lines that may carry speaker labels; an unlabelled line
    belongs to the last speaker named (transcripts label a change of speaker,
    not every line). Returns (segments, last_speaker)."""
    segs = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        label, rest = _split_label(line)
        if label:
            speaker = label
        segs.append(Segment(speaker, rest, start))
    return segs, speaker


def parse_json_transcript(text):
    """Podcasting 2.0 JSON: {"segments": [{"speaker", "startTime", "body"}]}."""
    data = json.loads(text)
    rows = data.get("segments") if isinstance(data, dict) else data
    segs = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        body = row.get("body") or row.get("text") or ""
        segs.append(Segment((row.get("speaker") or None), str(body), _ts_seconds(row.get("startTime"))))
    return segs


_CUE_TIME_RE = re.compile(r"^\s*([\d:.,]+)\s*-->\s*([\d:.,]+)")
_VOICE_RE = re.compile(r"<v(?:\.[^ >]*)?\s+([^>]+)>")
_TAG_RE = re.compile(r"<[^>]+>")


def parse_cues(text):
    """WebVTT or SRT. A VTT <v Name> voice names the speaker; otherwise a
    'Name:' label at a line's start does, carried to the following cues."""
    segs, speaker = [], None
    for block in re.split(r"\r?\n\s*\r?\n", text.replace("\ufeff", "")):
        lines = block.strip().splitlines()
        start, body = None, []
        for i, line in enumerate(lines):
            m = _CUE_TIME_RE.match(line)
            if m:
                start = _ts_seconds(m.group(1))
                body = lines[i + 1:]
                break
        if start is None:
            continue  # WEBVTT header, NOTE, STYLE, or a stray block
        for line in body:
            v = _VOICE_RE.search(line)
            if v:
                speaker = v.group(1).strip()
                line = _VOICE_RE.sub("", line)
            line = html.unescape(_TAG_RE.sub("", line))
            got, speaker = _labelled_lines([line], start, speaker)
            segs.extend(got)
    return segs


def parse_html_transcript(text):
    """Podcasting 2.0 HTML: <cite>Speaker:</cite> <time>..</time> <p>text</p>."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", text)
    text = re.sub(r"(?is)<cite[^>]*>\s*(.*?)\s*</cite>", lambda m: "\n" + _TAG_RE.sub("", m.group(1)).rstrip(":") + ": ", text)
    text = re.sub(r"(?is)<time[^>]*>.*?</time>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", text)
    text = html.unescape(_TAG_RE.sub("", text))
    # A <cite> line followed by its paragraph on the next line: join them.
    text = re.sub(r"(?m)^([^\n:]{1,40}):\s*\n+", r"\1: ", text)
    return _labelled_lines(text.splitlines())[0]


def parse_text_transcript(text):
    return _labelled_lines(text.splitlines())[0]


def parse_transcript(text, kind):
    """kind: 'json' | 'vtt' | 'srt' | 'html' | 'text'."""
    if kind == "json":
        return parse_json_transcript(text)
    if kind in ("vtt", "srt"):
        return parse_cues(text)
    if kind == "html":
        return parse_html_transcript(text)
    return parse_text_transcript(text)


def _norm_name(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


# Labels that name no one: some hosts label a whole solo episode "Unknown".
_GENERIC_SPEAKER_RE = re.compile(r"^(unknown|unidentified|speaker|spk)?[\s_-]*\d*$", re.IGNORECASE)


def _named(speaker):
    """The speaker's name, or None for no label or a generic one."""
    s = (speaker or "").strip()
    return None if not s or _GENERIC_SPEAKER_RE.fullmatch(s) else s


_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z]+)*")


def count_spoken_words(text):
    return len(_WORD_RE.findall(text or ""))


def alias_pairs(text):
    """'A=B,C=D' -> [('A', 'B'), ...], spelled as written."""
    return [tuple(x.strip() for x in pair.split("=", 1)) for pair in (text or "").split(",")
            if "=" in pair and all(x.strip() for x in pair.split("=", 1))]


def parse_aliases(text):
    """'A=B,C=D' -> {norm(A): 'B', ...}: credit names to the transcript's."""
    out = {}
    for pair in (text or "").split(","):
        if "=" in pair:
            a, b = (x.strip() for x in pair.split("=", 1))
            if _norm_name(a) and b:
                out[_norm_name(a)] = b
    return out


ROLE_RANK = {"host": 0, "guest host": 1, "co-host": 1, "cohost": 1, "guest": 2}


def cast_for(hosts, credits, aliases=None):
    """{norm name: (display name, role)} of who counts on one episode: the
    always-counted hosts, plus each person the episode credits."""
    aliases = aliases or {}
    cast = {}
    for h in hosts:
        if _norm_name(h):
            cast[_norm_name(h)] = (h, "Host")
    for name, role in credits or ():
        shown = aliases.get(_norm_name(name), name)
        k = _norm_name(shown)
        if not k:
            continue
        if k in cast:  # keep the always-counted host's own spelling
            cast[k] = (cast[k][0], cast[k][1] if k in {_norm_name(h) for h in hosts} else role)
        else:
            cast[k] = (shown, role or "Guest")
    return cast


def tally(segments, hosts, credits=None, aliases=None, payers=None):
    """Count one episode. Returns {'ums', 'uhs', 'likes', 'words', 'speakers',
    'by_speaker': {name: {'ums', 'uhs', 'likes', 'words'}}, 'unnamed': {…},
    'minutes', 'roles', 'billed'}.

    hosts: names counted on every episode. credits: [(name, role)] the feed
    gives this episode (<podcast:person>); those people count on it too, and
    a named speaker the episode doesn't credit is left out.

    speakers: True when the transcript names anyone. A line with no label, or
    a generic one ("Unknown", "Speaker 2"), counts in the `unnamed` bucket,
    unless exactly one credited person is never named in the transcript: then
    those lines are theirs.

    words: everything the counted people said, fillers included. When the
    ums come from the audio and the likes from a transcript (Segment.only),
    only the audio's words count, so nothing is counted twice.

    minutes: the start minute of each counted filler's segment, when known.

    billed: the part of the count that is billed: the fillers of `payers`
    (default: everyone counted), plus the unnamed lines when everyone the
    episode credits is a payer (so they can only be a payer's)."""
    cast = cast_for(hosts, credits, aliases)
    named = any(_named(s.speaker) for s in segments)
    by_speaker, minutes, roles = {}, [], {}
    fresh = lambda: {"ums": 0, "uhs": 0, "likes": 0, "words": 0}  # noqa: E731
    total, unnamed = fresh(), fresh()
    heard = {_norm_name(_named(s.speaker)) for s in segments if _named(s.speaker)}
    left = [k for k in cast if k not in heard]
    unknown_to = cast[left[0]] if credits and len(left) == 1 else None
    for s in segments:
        who = _named(s.speaker)
        if who is None and unknown_to:
            who = unknown_to[0]
        if who is None:
            bucket = unnamed
        elif _norm_name(who) in cast:
            role = cast[_norm_name(who)][1]
            shown = who  # the transcript's spelling
            bucket = by_speaker.setdefault(shown, fresh())
            roles[shown] = role
        else:
            continue  # not credited on this episode
        if s.only != "likes":  # beside heard audio, the transcript's words would count twice
            n_words = count_spoken_words(s.text)
            bucket["words"] += n_words
            total["words"] += n_words
        got = count_words(s.text)
        if s.only:
            got = {w: (got[w] if w == s.only else 0) for w in WORDS}
        n = sum(got.values())
        if not n:
            continue
        for w in WORDS:
            bucket[w] += got[w]
            total[w] += got[w]
        if got["ums"]:
            uhs = count_uhs(s.text)
            bucket["uhs"] += uhs
            total["uhs"] += uhs
        if s.start is not None:
            minutes.extend([int(s.start // 60)] * n)
    payer_keys = None if payers is None else {_norm_name(p) for p in payers if _norm_name(p)}
    billed = fresh()
    for name, got in by_speaker.items():
        if payer_keys is None or _norm_name(name) in payer_keys:
            for w in billed:
                billed[w] += got[w]
    if payer_keys is None or all(k in payer_keys for k in cast):
        for w in billed:
            billed[w] += unnamed[w]
    return {**total, "speakers": named, "by_speaker": by_speaker, "unnamed": unnamed,
            "minutes": minutes, "roles": roles, "billed": billed}

