"""Settings: likeum-jar.toml for everything public, the environment (or a
.env file beside the config) for the two wallet connection strings."""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib  # type: ignore

DEFAULT_SATS_PER_UM = 20
DEFAULT_MAX_SATS_PER_EPISODE = 10_000
DEFAULT_MODEL = "large-v3-turbo"

# Secrets never go in the TOML: it is meant to be committed.
ENV_JAR_NWC = "LIKEUM_JAR_NWC"      # the jar's own connection: read balance + transaction history (+ notifications)
ENV_PAYER_NWC = "LIKEUM_PAYER_NWC"  # who pays in: pay_invoice, with a budget. Only for `likeum-jar pay`.


@dataclass
class CompareShow:
    name: str
    feed: str
    episodes: int | None = None  # None: --per-show; 0: all


@dataclass
class Config:
    path: Path
    show_name: str
    feed: str
    hosts: list = field(default_factory=list)
    aliases: dict = field(default_factory=dict)        # credit name -> transcript name
    payers: list | None = None                         # None: everyone counted pays
    sats_per_um: int = DEFAULT_SATS_PER_UM
    sats_per_like: int | None = None                   # None: same as an um
    lightning_address: str | None = None
    boosts: str | None = None                          # boost rows: a JSON file or https URL
    boost_picks: Path | None = None
    host_payments: Path | None = None
    pay_from: str | None = None                        # an episode number, or a date YYYY-MM-DD
    max_sats_per_episode: int = DEFAULT_MAX_SATS_PER_EPISODE
    model: str = DEFAULT_MODEL
    device: str = "auto"
    compute_type: str = "auto"
    data_dir: Path = Path("jar-data")
    copy_to: Path | None = None
    compare: list = field(default_factory=list)
    jar_nwc: str | None = None
    payer_nwc: str | None = None

    @property
    def like_rate(self):
        return self.sats_per_um if self.sats_per_like is None else self.sats_per_like

    @property
    def heard_dir(self):
        return self.data_dir / "heard"

    @property
    def transcripts_dir(self):
        return self.data_dir / "transcripts"

    @property
    def state_file(self):
        return self.data_dir / "state.json"

    @property
    def out_file(self):
        return self.data_dir / "jar.json"

    @property
    def compare_dir(self):
        return self.data_dir / "compare"

    @property
    def compare_file(self):
        return self.data_dir / "compare.json"


def read_env_file(path):
    """KEY=VALUE lines ('#' comments, optional quotes)."""
    out = {}
    if path and Path(path).exists():
        for line in Path(path).read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _whole(v, what, default=None, minimum=0):
    if v is None:
        return default
    if isinstance(v, bool) or not isinstance(v, int) or v < minimum:
        raise SystemExit(f"{what} must be a whole number of at least {minimum}")
    return v


def load(path="likeum-jar.toml", env=None):
    path = Path(path).resolve()
    if not path.exists():
        raise SystemExit(f"no {path.name}: copy likeum-jar.example.toml to {path.name} and fill it in")
    raw = tomllib.loads(path.read_text())
    base = path.parent

    def rel(p):
        return None if not p else (Path(p) if Path(p).is_absolute() else base / p)

    show, jar, pay, hear, out = (raw.get(k) or {} for k in ("show", "jar", "pay", "hear", "output"))
    feed = str(show.get("feed") or "")
    if not feed.startswith("https://"):
        raise SystemExit("[show] feed must be the podcast's https RSS feed")
    address = jar.get("lightning_address")
    if address and not re.fullmatch(r"[a-z0-9._+-]{1,64}@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}", address, re.I):
        raise SystemExit(f"[jar] lightning_address is not a lightning address: {address!r}")
    pay_from = pay.get("from_episode")
    if pay_from is not None:
        pay_from = str(pay_from)
        if not re.fullmatch(r"\d+|\d{4}-\d{2}-\d{2}", pay_from):
            raise SystemExit("[pay] from_episode must be an episode number or a date YYYY-MM-DD")
    compare = []
    for c in raw.get("compare") or ():
        if not isinstance(c, dict) or not c.get("name") or not str(c.get("feed", "")).startswith("https://"):
            raise SystemExit("each [[compare]] needs a name and an https feed")
        n = c.get("episodes")
        compare.append(CompareShow(str(c["name"]), str(c["feed"]),
                                   0 if n == "all" else _whole(n, f"[[compare]] {c['name']} episodes", None, 1)))
    env_all = {**read_env_file(base / ".env"), **(os.environ if env is None else env)}
    payers = jar.get("payers")
    return Config(
        path=path,
        show_name=str(show.get("name") or "the show"),
        feed=feed,
        hosts=[str(h) for h in show.get("hosts") or []],
        aliases={str(k): str(v) for k, v in (show.get("aliases") or {}).items()},
        payers=None if payers is None else [str(p) for p in payers],
        sats_per_um=_whole(jar.get("sats_per_um"), "[jar] sats_per_um", DEFAULT_SATS_PER_UM),
        sats_per_like=_whole(jar.get("sats_per_like"), "[jar] sats_per_like"),
        lightning_address=address or None,
        boosts=(jar.get("boosts") if str(jar.get("boosts") or "").startswith("https://") else rel(jar.get("boosts"))),
        boost_picks=rel(jar.get("boost_picks")),
        host_payments=rel(jar.get("host_payments")),
        pay_from=pay_from,
        max_sats_per_episode=_whole(pay.get("max_sats_per_episode"), "[pay] max_sats_per_episode",
                                    DEFAULT_MAX_SATS_PER_EPISODE, 1),
        model=str(hear.get("model") or DEFAULT_MODEL),
        device=str(hear.get("device") or "auto"),
        compute_type=str(hear.get("compute_type") or "auto"),
        data_dir=rel(out.get("dir") or "jar-data"),
        copy_to=rel(out.get("copy_to")),
        compare=compare,
        jar_nwc=env_all.get(ENV_JAR_NWC) or None,
        payer_nwc=env_all.get(ENV_PAYER_NWC) or None,
    )
