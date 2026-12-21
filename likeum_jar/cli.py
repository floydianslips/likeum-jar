"""likeum-jar: a swear jar for podcast filler words.

  likeum-jar hear            hear new episodes' audio with Whisper (fillers kept)
  likeum-jar count           count, read the jar, write jar.json for the widget
  likeum-jar pay             show what the payers owe; --yes pays it (REAL SATS)
  likeum-jar settle KEY      settle a payment the wallet did not confirm
  likeum-jar listen          stay connected; recount when sats land in the jar
  likeum-jar tips            list the jar's incoming payments, with their hashes
  likeum-jar compare         hear and count other shows the same way
  likeum-jar show KEY        one episode's fillers, in context
"""

import argparse
import json
import sys
from datetime import datetime, timezone

from . import chipins, compare, config, counting, feed, jar, net, wallet


def _episodes(cfg):
    print(f"{cfg.show_name}: reading {cfg.feed}", flush=True)
    return feed.parse_feed(net.get_text(cfg.feed, feed.FEED_MAX_BYTES))


def _counts(cfg, episodes, verbose=True):
    counts = {}
    aliases = counting.parse_aliases(",".join(f"{k}={v}" for k, v in cfg.aliases.items()))
    for ep in episodes:
        segs, source = feed.load_episode_transcript(ep, net.get_text, cfg.heard_dir, cfg.transcripts_dir)
        if segs is None:
            continue
        c = counting.tally(segs, cfg.hosts, ep.get("credits") or None, aliases, cfg.payers)
        c["source"] = source
        counts[ep["key"]] = c
        if verbose:
            who = "; ".join(f"{k} {jar.describe(v)}" for k, v in c["by_speaker"].items()) or "no one named"
            print(f"  {ep['key']}: {c['ums']:4d} ums {c['likes']:4d} likes ({who}) [{source}]")
    return counts


def cmd_hear(cfg, args):
    episodes = _episodes(cfg)
    if args.episode:
        todo = [e for e in episodes if e["key"] == args.episode]
    else:
        todo = [e for e in reversed(episodes) if not (cfg.heard_dir / f"{e['key']}.vtt").exists()]
    todo = [e for e in todo if e.get("audio")]
    if args.limit:
        todo = todo[: args.limit]
    if not todo:
        print("  nothing new to hear")
        return 0
    from .hear import hear_episode, load_model
    model = load_model(cfg.model, args.device or cfg.device, args.compute_type or cfg.compute_type)
    for ep in todo:
        print(f"  {ep['key']} {ep['title'][:60]}: downloading…", flush=True)
        segs = hear_episode(model, ep["audio"], cfg.heard_dir / f"{ep['key']}.vtt")
        ums = sum(counting.count_ums(t) for _, _, t in segs)
        print(f"  {ep['key']}: heard {ums} ums")
    return 0


def refresh(cfg, dry_run=False, verbose=True):
    """Count every episode, read the jar, and write jar.json. Never pays."""
    with jar.run_lock(cfg.data_dir):
        state = jar.load_state(cfg.state_file)
        episodes = _episodes(cfg)
        counts = _counts(cfg, episodes, verbose)
        balance = wallet.balance_sats(cfg.jar_nwc)
        rows = chipins.load_boost_rows(cfg.boosts, net.get_text)
        txs = wallet.incoming(cfg.jar_nwc)
        chipped, host_paid = None, {}
        if rows is not None or txs is not None:
            names = list(dict.fromkeys((cfg.payers or []) + [n for c in counts.values() for n in c["by_speaker"]]))
            own = [p.get("payment_hash") for p in state.get("payments", {}).values() if p.get("payment_hash")]
            found = (chipins.boost_chip_ins(rows, chipins.load_jar_boost_picks(cfg.boost_picks))
                     + chipins.jar_tip_chip_ins(txs, own))
            found, host_paid = chipins.split_host_payments(found, chipins.load_host_payment_picks(cfg.host_payments))
            chipped = chipins.summarize_chip_ins(found, names, list(cfg.aliases.items()))
        out = jar.build_output(cfg, episodes, counts, state, balance, chipped, host_paid,
                               compare.load(cfg.compare_file))
        t = out["totals"]
        print(f"  jar: {t['ums']} ums, {t['likes']} likes over {t['episodes']} episodes; "
              f"balance {'unknown' if balance is None else f'{balance} sats'}")
        if dry_run:
            print("  [dry run] jar.json not written")
            return out
        text = json.dumps(out, indent=1, ensure_ascii=False) + "\n"
        for dest in [cfg.out_file] + ([cfg.copy_to] if cfg.copy_to else []):
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".tmp")
            tmp.write_text(text)
            tmp.replace(dest)
            print(f"  wrote {dest}")
        return out


def cmd_count(cfg, args):
    refresh(cfg, dry_run=args.dry_run)
    return 0


def cmd_pay(cfg, args):
    with jar.run_lock(cfg.data_dir):
        state = jar.load_state(cfg.state_file)
        episodes = _episodes(cfg)
        counts = _counts(cfg, episodes, verbose=False)
        plan = jar.plan_payments(cfg, episodes, counts, state)
        if plan is None:
            print("  nothing is billed until [pay] from_episode is set")
            return 0
        pending = [k for k, p in state.get("payments", {}).items() if p.get("status") == "pending"]
        if pending:
            print(f"  [PENDING] unconfirmed payment(s) for {', '.join(pending)}: check the payer wallet, "
                  f"then `likeum-jar settle KEY --paid` or `--unpaid`. Nothing more is paid until then.")
            return 1
        if not plan:
            print("  nothing owed")
            return 0
        for key, got, sats in plan[: args.limit]:
            print(f"    {key}: {jar.describe(got)} = {sats} sats")
        if len(plan) > args.limit:
            print(f"    … {len(plan) - args.limit} more on later runs")
        if not args.yes:
            print("  (not paid: run again with --yes to pay these, in real sats)")
            return 0
        for key, got, sats in plan[: args.limit]:
            if not jar.pay_episode(cfg, key, got, sats, state, net.get_json):
                break
    refresh(cfg, verbose=False)
    return 0


def cmd_settle(cfg, args):
    if args.paid == args.unpaid:
        raise SystemExit("say --paid (it went through) or --unpaid (it did not)")
    with jar.run_lock(cfg.data_dir):
        state = jar.load_state(cfg.state_file)
        rec = state.get("payments", {}).get(args.key)
        if not rec or rec.get("status") != "pending":
            raise SystemExit(f"{args.key} has no pending payment")
        if args.paid:
            rec.update(status="paid", paid_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
            rec.pop("invoice", None)
        else:
            del state["payments"][args.key]
        jar.save_state(cfg.state_file, state)
    print(f"{args.key}: {'marked paid' if args.paid else 'pending cleared'}")
    return 0


def cmd_listen(cfg, args):
    from . import listen
    if not cfg.jar_nwc:
        raise SystemExit(f"{config.ENV_JAR_NWC} is not set")

    def run():
        listen.log("refreshing the jar")
        try:
            refresh(cfg, verbose=False)
        except Exception as e:
            listen.log(f"  refresh failed: {e}")
    listen.listen(cfg.jar_nwc, listen.Refresher(run))
    return 0


def cmd_tips(cfg, args):
    txs = wallet.incoming(cfg.jar_nwc)
    if txs is None:
        raise SystemExit(f"could not list the jar's payments ({config.ENV_JAR_NWC} with transaction history?)")
    for t in chipins.jar_tip_chip_ins(txs):
        print(f"  {t['date']}  {t['sats']:>8,} sats  {(t['id'] or '')[:16]}  {t['name'] or '-'}: {t['message'][:70]}")
    return 0


def cmd_compare(cfg, args):
    if not cfg.compare:
        raise SystemExit("add [[compare]] shows to the config first")
    model = []

    def get_model():
        if not model:
            from .hear import load_model
            model.append(load_model(cfg.model, args.device or cfg.device, args.compute_type or cfg.compute_type))
        return model[0]
    compare.run(cfg, args.per_show, net.get_text, get_model, args.count_only)
    return 0


def cmd_show(cfg, args):
    episodes = [e for e in _episodes(cfg) if e["key"] == args.key]
    if not episodes:
        raise SystemExit(f"no episode {args.key}")
    segs, source = feed.load_episode_transcript(episodes[0], net.get_text, cfg.heard_dir, cfg.transcripts_dir)
    if segs is None:
        raise SystemExit("no transcript, and not heard yet")
    print(f"  [{source}]")
    for s in segs:
        got = counting.count_words(s.text)
        if got[s.only] if s.only else sum(got.values()):
            at = f"{int(s.start // 60):02d}:{int(s.start % 60):02d}" if s.start is not None else "--:--"
            print(f"     {at} {s.speaker or '?'}: {s.text[:120]}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="likeum-jar", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("-c", "--config", default="likeum-jar.toml", help="the config file (default: likeum-jar.toml)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("hear", help="hear new episodes with Whisper")
    p.add_argument("--limit", type=int, default=0, help="at most this many episodes")
    p.add_argument("--episode", help="this episode (its key) only, even if heard before")
    p.add_argument("--device", choices=["auto", "cuda", "cpu"])
    p.add_argument("--compute-type")
    p = sub.add_parser("count", help="count and write jar.json")
    p.add_argument("--dry-run", action="store_true", help="print only")
    p = sub.add_parser("pay", help="what the payers owe; --yes pays it")
    p.add_argument("--yes", action="store_true", help="pay it (REAL SATS)")
    p.add_argument("--limit", type=int, default=5, help="most payments this run")
    p = sub.add_parser("settle", help="settle a pending payment")
    p.add_argument("key")
    p.add_argument("--paid", action="store_true")
    p.add_argument("--unpaid", action="store_true")
    sub.add_parser("listen", help="recount when sats land in the jar")
    sub.add_parser("tips", help="list the jar's incoming payments")
    p = sub.add_parser("compare", help="hear and count other shows")
    p.add_argument("--per-show", type=int, default=3)
    p.add_argument("--count-only", action="store_true")
    p.add_argument("--device", choices=["auto", "cuda", "cpu"])
    p.add_argument("--compute-type")
    p = sub.add_parser("show", help="one episode's fillers in context")
    p.add_argument("key")
    args = ap.parse_args(argv)
    cfg = config.load(args.config)
    return globals()[f"cmd_{args.cmd}"](cfg, args)


if __name__ == "__main__":
    sys.exit(main())
