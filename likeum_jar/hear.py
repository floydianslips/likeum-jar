"""Hearing an episode's final audio with Whisper, fillers kept.

Published transcripts are usually cleaned up (the ums edited out), so the
honest count comes from the audio itself. faster-whisper with a prompt full
of fillers keeps them. Use one model for every episode: smaller ones (medium,
small) drop most ums, so mixing models makes episodes incomparable.
large-v3-turbo keeps them about as well as large-v3 at a fraction of the
memory and time.
"""

import tempfile
from pathlib import Path

from .net import download

# Whisper writes what its prompt looks like. A prompt full of fillers makes it
# keep them instead of tidying them away (the known trick for verbatim output).
FILLER_PROMPT = (
    "Umm, let me think like, hmm... Okay, here's what I'm, like, thinking. "
    "Uh, so, um, I mean, you know, it's like, um, yeah."
)


def _vtt_time(t):
    h, rem = divmod(max(t, 0.0), 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"


def to_vtt(segments):
    """WebVTT from (start, end, text) triples."""
    out = ["WEBVTT", "", "NOTE", "Heard by likeum-jar (Whisper, fillers kept)", ""]
    for i, (start, end, text) in enumerate(segments, 1):
        text = " ".join((text or "").split())
        if not text:
            continue
        out += [str(i), f"{_vtt_time(start)} --> {_vtt_time(end)}", text, ""]
    return "\n".join(out)


def load_model(name, device, compute_type):
    from faster_whisper import WhisperModel
    if device == "auto":
        try:
            import ctranslate2
            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:
            device = "cpu"
    if compute_type == "auto":
        compute_type = "float16" if device == "cuda" else "int8"
    print(f"  model {name} on {device} ({compute_type})")
    return WhisperModel(name, device=device, compute_type=compute_type)


def decode(path, sr=16000):
    """The MP3 as 16 kHz mono float32, which is what Whisper takes. Done here
    and not by faster-whisper: its own decoder passes PyAV an argument that
    PyAV 15+ refuses (`metadata_errors`)."""
    import av
    import numpy as np
    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=sr)
    chunks = []
    with av.open(str(path), mode="r") as c:
        for frame in c.decode(audio=0):
            frame.pts = None
            for f in resampler.resample(frame):
                chunks.append(f.to_ndarray())
        for f in resampler.resample(None):
            chunks.append(f.to_ndarray())
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks, axis=1).flatten().astype(np.float32) / 32768.0


def hear(model, audio_path, decoder=decode):
    segments, _info = model.transcribe(
        decoder(audio_path),
        language="en",
        initial_prompt=FILLER_PROMPT,
        # Each window is prompted afresh: conditioning on the previous text
        # lets the output drift back to tidy prose and drop the fillers.
        condition_on_previous_text=False,
        vad_filter=True,
    )
    return [(s.start, s.end, s.text) for s in segments]




def hear_episode(model, audio_url, out_path):
    """Download one episode, hear it, write its WebVTT. Returns the segments."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        mp3 = Path(tmp) / "episode.audio"
        size = download(audio_url, mp3)
        print(f"    {size / 1e6:.0f} MB, listening…", flush=True)
        segs = hear(model, mp3)
    tmp_out = out_path.with_suffix(".vtt.tmp")
    tmp_out.write_text(to_vtt(segs), encoding="utf-8")
    tmp_out.replace(out_path)
    return segs
