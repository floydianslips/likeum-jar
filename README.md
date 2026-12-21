# The Like'um Jar

A swear jar for podcast filler words. It listens to every episode of your
show, counts the "um"s, "uh"s and filler "like"s, and bills them in sats.
The hosts pay into a Lightning jar, and listeners can chip in to cover someone
else's ums. A drop-in widget shows the jar on your website: the jar filling up,
a Filler-o-meter, the Um-my Awards, who said what, episode by episode, and how
your show stacks up against other podcasts.

When the jar fills up, use it to donate the sats to a worthy cause. Pick one
with your listeners: an open-source developer, a legal defence fund, a local
charity. Your ums end up doing some good.

It was built for *You Are The Algorithm* and has been running there since December 2026.

![The widget](docs/widget.png)

## What it needs

- **Your podcast's RSS feed.** Episodes need an audio enclosure. Speaker
  credits (`<podcast:person>`) and transcripts (`<podcast:transcript>`) are
  used when the feed has them.
- **A computer to run it on**, with Python 3.10 or newer. Hearing the audio
  uses [faster-whisper](https://github.com/SYSTRAN/faster-whisper). A GPU is
  fast; a CPU works too, just slower (it runs nightly on a small VPS for us).
- **Optional: a Lightning wallet with Nostr Wallet Connect** (Alby Hub and
  others) to give the jar its own lightning address, show its balance, and
  update the page the moment sats land.
- **A website** that can serve one JSON file and two static files.

## Why it hears the audio itself

Most transcription services, including the ones podcast hosts run, tidy
transcripts by dropping "um" and "uh". So the jar runs Whisper on the final
mixed audio with a prompt that keeps fillers in. Filler "like"s are counted
from the transcript, skipping "I like soil" and "looks like a tree". When the
feed's transcript labels speakers, each filler is credited to whoever was
talking at that moment.

## Install

```bash
git clone https://github.com/floydianslips/likeum-jar.git
cd likeum-jar
python3 -m venv .venv
.venv/bin/pip install -e '.[hear]'
cp likeum-jar.example.toml likeum-jar.toml
```

Edit `likeum-jar.toml`: your show's name and feed, the hosts, the rate, and
whose fillers are billed. Every setting is explained in the file.

## Run it

```bash
.venv/bin/likeum-jar hear --limit 1   # hear one episode, to try it
.venv/bin/likeum-jar hear             # hear every episode not heard yet
.venv/bin/likeum-jar count            # count, and write jar-data/jar.json
.venv/bin/likeum-jar show 0024        # one episode's fillers, in context
```

`hear` only hears new episodes, so run `hear` then `count` on a schedule
(a nightly cron job or systemd timer) and new episodes appear on their own.
Set `[output] copy_to` to also copy `jar.json` to where your website serves it.

| Command | What it does |
| --- | --- |
| `hear` | Hear new episodes' audio with Whisper, fillers kept |
| `count` | Count every episode, read the jar's wallet, write `jar.json` |
| `pay` | Show what the payers owe. `pay --yes` pays it (real sats) |
| `settle KEY --paid` / `--unpaid` | Settle a payment the wallet did not confirm |
| `listen` | Stay connected to the jar's wallet; recount when sats land |
| `tips` | List the jar's incoming payments, with their hashes |
| `compare` | Hear and count other shows the same way |
| `show KEY` | One episode's fillers, in context |

## Put it on your site

Copy the `widget/` folder to your site, serve `jar.json` somewhere, and add:

```html
<link rel="stylesheet" href="/widget/likeum-jar.css">
<div data-likeum-jar="/jar.json"
     data-episode-link="/episodes/{number}"></div>
<script type="module" src="/widget/likeum-jar.js"></script>
```

- `data-likeum-jar` is the address of `jar.json`. If it is on another domain,
  that server must allow cross-origin requests.
- `data-episode-link` is optional. `{number}`, `{key}` and `{date}` are filled
  in for each episode.
- `data-theme="light"` or `"dark"` pins a theme. Otherwise it follows the
  visitor's system.

Every colour and font is a CSS custom property, so it can match your site:

```css
.likeum-jar {
  --lj-orange: #e4572e;
  --lj-font: 'Inter', sans-serif;
  --lj-display-font: 'Playfair Display', serif;
}
```

`example/index.html` shows the widget with sample data. To see it, run
`python3 -m http.server` in this folder and open
<http://localhost:8000/example/>.

## The wallet

The jar and its payers each connect with a Nostr Wallet Connect string.
These are secrets: they go in environment variables, or in a `.env` file
beside `likeum-jar.toml` (keep it `chmod 600`), never in the toml.

```bash
# The jar's own wallet. Read-only permissions are enough:
# get_balance, list_transactions, and notifications.
LIKEUM_JAR_NWC=nostr+walletconnect://...

# Only for `likeum-jar pay --yes`: the payers' wallet, with pay_invoice
# and a budget.
LIKEUM_PAYER_NWC=nostr+walletconnect://...
```

With the jar's connection, the page shows the jar's real balance, credits
listeners who chipped in, and `likeum-jar listen` updates the page within
about half a minute of a payment.

## Paying

Nothing is ever paid unless you ask. `likeum-jar pay` only prints what is
owed. Paying needs all of these:

- `[pay] from_episode` is set, so older episodes are never billed by surprise.
- `LIKEUM_PAYER_NWC` is set.
- You run `likeum-jar pay --yes`.

Each payment is saved as pending before the wallet is asked, so a crash never
pays twice. A payment over `max_sats_per_episode` is held, not paid.

Hosts who would rather pay by hand can: list the payment in a
`host_payments` file (`SATS@YYYY-MM-DD = Sam`, or its payment hash), and the
page shows them as paid up.

## Listeners chipping in

Anyone can toss sats in through the widget, or cover a particular guest's
ums. Boosts whose message mentions the jar ("um jar", "for Sam's ums") count
as chip-ins too, if you point `[jar] boosts` at your boost data.

## Comparing with other podcasts

Add `[[compare]]` sections with other shows' feeds, then run
`likeum-jar compare`. Each show is heard with the same model, so the numbers
are fair. The widget's "How the show stacks up" section ranks them, with
everyday conversation (about 2.6 ums per 100 words, from Bortfeld et al.,
2001) as a reference line.

## Tests

```bash
.venv/bin/pip install -e '.[test]'
.venv/bin/pytest
node tests/rules.test.mjs
```

The tests use no network and no wallet.

## License

MIT. See [LICENSE](LICENSE).
