"""HTTP for the feed, transcripts, audio and LNURL: https only, size-capped."""

import requests

USER_AGENT = "likeum-jar/0.1 (+https://github.com/floydianslips/likeum-jar)"


def _get(url, max_bytes, timeout=30, stream=False):
    if not str(url).startswith("https://"):
        raise ValueError(f"not an https URL: {str(url)[:80]}")
    r = requests.get(url, timeout=timeout, stream=True, allow_redirects=True,
                     headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    if not r.url.startswith("https://"):
        raise ValueError("redirected off https")
    return r


def get_text(url, max_bytes):
    r = _get(url, max_bytes)
    chunks, got = [], 0
    for chunk in r.iter_content(256 * 1024):
        got += len(chunk)
        if got > max_bytes:
            raise ValueError(f"{url[:80]} is larger than {max_bytes} bytes")
        chunks.append(chunk)
    return b"".join(chunks).decode(r.encoding or "utf-8", errors="replace")


def get_json(url, host=None, max_bytes=256 * 1024):
    """JSON from an LNURL endpoint; `host` (when given) must be the URL's."""
    from urllib.parse import urlparse
    if host and (urlparse(url).hostname or "").lower() != host.lower():
        raise ValueError(f"{url[:80]} is not on {host}")
    import json
    return json.loads(get_text(url, max_bytes))


def download(url, dest, max_bytes=800 * 1024 * 1024):
    r = _get(url, max_bytes, timeout=60)
    got = 0
    with open(dest, "wb") as f:
        for chunk in r.iter_content(1024 * 1024):
            got += len(chunk)
            if got > max_bytes:
                raise ValueError("the episode's audio is larger than expected")
            f.write(chunk)
    return got
