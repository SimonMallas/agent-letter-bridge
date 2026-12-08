"""Agent Letter Bridge - message the CLI agents on your machine from your phone.

Every message becomes part of their memory: a durable, deduplicated, enveloped
letter on disk before the platform is even acknowledged.

A message from your chat app becomes a durable file on disk BEFORE it is
acknowledged and BEFORE any agent is notified. The file is the source of truth;
the notification only makes it faster.

SET IT UP
  alb --init --root ~/.alb    creates the state directory, a mode-600 config
                              and a DENY-ALL allowlist, then asks for what no
                              program can derive. Never invents an allowlist
                              entry, never overwrites a file, and never reaches
                              the platform unless you ask it to.
  alb --init --token-file PATH  same, but reads a mode-600 token file and
                              deletes it. For when no terminal can take the
                              paste. The token never appears in argv.

RUN IT
  alb --config bridge.env --root ~/.alb        both flags are required
  The env file must be mode 600 and set ALB_TOKEN. ALB_SURFACE is optional:
  without it, mail lands and nothing rings.

WHEN SOMETHING IS WRONG
  alb --status   should I worry? reads files only, no token, no network
  alb --doctor   what is my environment doing? no token, no platform calls
  alb --grandfather-media   one-time: mark pre-0.3.0 photos ready
                 (stop the bridge first; run once per seat after upgrade)
  alb --canary   is the send path alive? sends to your own chat, then you
                 confirm it arrived - nothing here can prove that for you

REPLY TO A STORED LETTER
  alb --reply-to <letter-id> --text "..."    finds the bridge that holds it;
                 or pass --config and --root as for any command
  alb --reply-to <letter-id> --photo <path> [--text "..."]

SEND FIRST (operator grant + label; never a raw chat id)
  alb --grant-create --as owner --platform telegram --chat-id <id>
  alb --send --to owner --id <intent-id> --text "..." --reason "..."

The bridge exits 0 on a platform conflict: that is a deliberate yield so the
token's holder keeps running, not a failure. Under restart-on-crash-only
supervision it will stay stopped, which is intended. See docs/operations.md.
"""
import argparse
import contextlib
import json
import math
import os
import pathlib
import signal
import stat
import sys
import time

from alb.adapters.cmux import transport as cmux_transport
from alb.adapters.herdr import transport as herdr_transport
from alb.adapters.rex import transport as rex_transport
from alb.adapters.tmux import transport as tmux_transport
from alb.adapters.telegram import api
from alb.bridge import run, singleton
from alb.letter import store
from alb.poller import loop
from alb import registry
from alb.send import reply


@contextlib.contextmanager
def lock_guard(lock):
    """Release the singleton lock on any exit path.

    The kernel would release it anyway when the process dies; this removes the
    question rather than relying on that.
    """
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


def _version():
    """The installed distribution's version, or the source tree's marker.

    importlib.metadata answers for an installed package; a source checkout
    that was never installed still deserves an answer rather than a stack
    trace, so that path degrades to "source"."""
    try:
        from importlib.metadata import version
        return version("agent-letter-bridge")
    except Exception:  # noqa: BLE001 - any failure means "not installed"
        return "source"


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="alb", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version",
                        version=f"agent-letter-bridge {_version()}")
    parser.add_argument("--config", default="", help="path to the env file (mode 600)")
    parser.add_argument("--root", help="private state directory (required, "
                        "except --reply-to may find it from the reply registry)")
    parser.add_argument("--mail-root", default=None,
                        help="publish letters here instead (integrated mode); "
                             "private state always stays under --root")
    parser.add_argument("--init", action="store_true",
                        help="create the state directory, a mode-600 config and a "
                             "deny-all allowlist, asking for what cannot be derived")
    parser.add_argument("--start", action="store_true",
                        help="start the bridge in a shared cmux workspace, or print the foreground command")
    parser.add_argument("--seat", default="", help="name for the resident pane")
    parser.add_argument("--workspace-name", default="", help="shared cmux workspace name")
    parser.add_argument("--pane-title", default="", help="resident pane title")
    parser.add_argument("--workspace-color", default="", help="color for a newly created workspace")
    parser.add_argument("--token-file", metavar="PATH",
                        help="with --init: read a mode-600 token file, then delete it")
    parser.add_argument("--app-token-file", metavar="PATH",
                        help="with --init --platform slack: read a mode-600 "
                             "app-level token file, then delete it")
    parser.add_argument("--once", action="store_true", help="one cycle, then exit")
    parser.add_argument("--canary", action="store_true",
                        help="prove the send path is alive; sends to your own chat")
    parser.add_argument("--status", action="store_true",
                        help="report bridge and ring health; reads only")
    parser.add_argument("--health", action="store_true",
                        help="report bounded bridge health for an explicit root; reads only")
    parser.add_argument("--json", action="store_true",
                        help="with --health, emit machine-readable health")
    parser.add_argument("--stop", action="store_true",
                        help="request the bridge on this root to stand down; "
                             "signals nothing, starts nothing")
    parser.add_argument("--check", action="store_true",
                        help="what a waking agent should DO about its relay; "
                             "exit 0 nothing, 2 restart it, 3 investigate")
    parser.add_argument("--doctor", action="store_true",
                        help="local diagnostics; makes no platform call. Reads each bridge's config to compare bot ids, keeping the id and discarding the secret")
    parser.add_argument("--grandfather-media", action="store_true",
                        help="one-time: mark pre-0.3.0 media ready; stop the bridge first")
    parser.add_argument("--list", action="store_true",
                        help="the correspondence, both directions; reads only")
    parser.add_argument("--show", metavar="LETTER_ID",
                        help="one letter, envelope and body; reads only")
    parser.add_argument("--search", metavar="TEXT",
                        help="exact substring over bodies and envelopes; reads only")
    parser.add_argument("--thread", metavar="LETTER_ID",
                        help="a whole thread by any member letter; reads only")
    parser.add_argument("--export", metavar="LETTER_ID",
                        help="tar a thread's letters and receipts (with --out)")
    parser.add_argument("--out", metavar="PATH",
                        help="destination for --export")
    parser.add_argument("--reply-to", metavar="LETTER_ID",
                        help="reply to a stored letter instead of polling")
    parser.add_argument("--text", help="body, with --reply-to or --send")
    parser.add_argument("--send", action="store_true",
                        help="originate a message to a labelled grant")
    parser.add_argument("--to", dest="to_label", metavar="LABEL",
                        help="destination label (never a chat id)")
    parser.add_argument("--id", dest="intent_id", metavar="INTENT",
                        help="stable intent id for --send (idempotent)")
    parser.add_argument("--reason", help="audit reason for --send; does not authorize")
    parser.add_argument("--grant-create", action="store_true",
                        help="explicit operator grant; never minted on use")
    parser.add_argument("--grant-list", action="store_true",
                        help="list labelled grants; reads only")
    parser.add_argument("--grant-limits", action="store_true",
                        help="set --per-hour and/or --per-day on the grant bound to --as")
    parser.add_argument("--per-hour", dest="per_hour", type=int,
                        help="hourly originate limit for --grant-limits")
    parser.add_argument("--per-day", dest="per_day", type=int,
                        help="daily originate limit for --grant-limits")
    parser.add_argument("--grant-disable", action="store_true",
                        help="disable the grant bound to --as")
    parser.add_argument("--as", dest="as_label", metavar="LABEL",
                        help="label to bind or disable")
    parser.add_argument("--platform", default=None,
                        help="telegram, slack or discord: what --init sets up, and the "
                             "grant platform for --grant-create (default: the "
                             "bridge's own)")
    parser.add_argument("--chat-id", dest="chat_id",
                        help="exact chat binding (grant-create only)")
    parser.add_argument("--photo", metavar="PATH",
                        help="image for --send or --reply-to; path must sit under "
                             "a root listed in <root>/state/attach-roots.json")
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument("command", nargs="?", choices=["file"],
                        help="file a standalone root's own letter locally")
    parser.add_argument("letter_id", nargs="?")
    args = parser.parse_args(argv)
    if args.command or args.letter_id:
        if args.command != "file" or not args.letter_id or not args.root:
            parser.error("usage: alb file <id> --root ROOT [--config PATH]")
        from alb import filing
        try:
            filed = filing.file_letter(args.root, args.letter_id,
                                       args.config, args.mail_root)
        except (filing.FilingError, run.ConfigError, OSError,
                store.UnsafeIdentifier, store.NoSuchLetter,
                store.MalformedLetter, UnicodeError) as exc:
            print(f"alb: refused: {exc}", file=sys.stderr)
            return 2
        print(f"alb: filed {filed}")
        return 0

    if args.send and args.reply_to:
        print("alb: --send and --reply-to cannot be combined", file=sys.stderr)
        return 2
    if args.token_file and not args.init:
        print("alb: --token-file is only valid with --init", file=sys.stderr)
        return 2
    if args.app_token_file and not args.init:
        print("alb: --app-token-file is only valid with --init", file=sys.stderr)
        return 2
    if args.platform is not None and args.platform not in run.PLATFORMS:
        print(f"alb: unsupported --platform {args.platform!r}. Available: "
              f"{', '.join(run.PLATFORMS)}.", file=sys.stderr)
        return 2
    if not args.root:
        if not args.reply_to or args.config or args.mail_root:
            parser.error("the following arguments are required: --root")
        # An agent knows the letter id, not where its bridge lives. The
        # running bridge recorded that; nothing here comes from the letter.
        try:
            entry = registry.resolve(args.reply_to)
        except (registry.RegistryError, store.UnsafeIdentifier) as exc:
            print(f"alb: {exc}", file=sys.stderr)
            return 2
        args.root, args.config = entry["root"], entry["config"]
        args.mail_root = entry["mail_root"]

    # Setup runs before there is a config to load, which is the whole point:
    # it is what creates one. It never reads a token from anywhere, and never
    # reaches the platform unless the operator asks it to in that moment.
    if args.start:
        other = (args.init or args.stop or args.once or args.canary or args.status or args.health
                 or args.check or args.doctor or args.grandfather_media or args.reply_to or args.send
                 or args.list or args.show or args.search or args.thread or args.export or args.command
                 or args.grant_create or args.grant_list or args.grant_limits or args.grant_disable)
        if other or not args.config:
            parser.error('--start requires --root and --config and cannot be combined with another action')
        from alb.bridge import start as resident
        from alb.setup import wizard
        if not wizard._same_installation(wizard._origin_for(sys.executable)):
            print('alb: this installation cannot be safely launched in a new shell; install it in a venv first', file=sys.stderr)
            return 1
        root_name = pathlib.Path(args.root).expanduser().name.removeprefix('.alb-')
        code, messages = resident.start(
            args.root, args.config, sys.executable, seat=args.seat or root_name,
            mail_root=args.mail_root, workspace=args.workspace_name or resident.DEFAULT_WORKSPACE,
            title=args.pane_title or None, color=args.workspace_color or resident.DEFAULT_COLOR,
            in_cmux=wizard._cmux_born())
        for message in messages:
            print(message)
        return code

    if args.init:
        return _init(args)

    # Stopping is a signal to a process this product owns. It deliberately
    # knows nothing about panes: STARTING is a pane act and belongs to whoever
    # owns the multiplexer, but ending a process we started is ours, and
    # leaving it to each seat is how one agent ended up signalling a pid it
    # had found by hand.
    if args.stop:
        # Nothing is signalled. A failed lock proves someone held it at that
        # instant, not at the instant of a kill - the holder can exit and have
        # its pid reused in between, and we would signal a stranger with the
        # confidence of having proved they were ours. So the request is left
        # for the process that owns the work, and the lock going free is the
        # only thing accepted as proof it was honoured.
        # Keep the generation request_stop returned. Re-reading it from disk
        # opens the seam it was meant to close: the holder can exit between
        # the two calls, the re-read comes back None, and the unhonoured
        # request is then neither recognised nor cleared. Codex found me
        # going back to disk for a value I already had in my hand.
        requested_at = time.time()
        asked = singleton.request_stop(args.root)
        if asked is None:
            # Nothing is running, so no request is written - one now would be a
            # trap for whichever bridge starts next. And any request already
            # here belongs to a run that has ended: harmless, because a
            # generation cannot match a later run, but litter that reads like
            # a pending instruction to the next person who looks.
            if (pathlib.Path(args.root) / "state" /
                    singleton.STOP_REQUEST).exists():
                singleton.clear_stop_request(args.root)
                print("nothing to stop: no bridge holds this root. Cleared a "
                      "stop request left by a run that has already ended.")
                return 0
            print("nothing to stop: no bridge holds this root")
            return 0
        # How long to wait for the holder to honour the request. Overridable
        # so tests do not each pay a real thirty seconds - a slow test is a
        # tax on every gate run, and the harness runs this module many times.
        deadline = float(os.environ.get("ALB_STOP_WAIT_SECONDS", "30"))
        for _ in range(max(1, int(deadline / 0.2))):
            if singleton.running_pid(args.root) is None:
                # The lock going free proves the holder is GONE. It does not
                # prove the holder read the request - it may have crashed, hit
                # a fatal fetch, or yielded a contested token in the same
                # window. Codex reproduced exactly that, so the two outcomes
                # are reported as the different things they are.
                if singleton.stop_requested(args.root, asked):
                    singleton.clear_stop_request(args.root)
                    print("the bridge is gone, but it never read the request - "
                          "it stopped for another reason. Request cleared so it "
                          "cannot reach the next one.")
                    return 0
                # The request being ABSENT is not evidence that the bridge
                # consumed it: something else could have cleared it after the
                # bridge died for its own reasons, and an inference from
                # absence cannot tell those apart. So the claim rests on what
                # the bridge RECORDED - a requested stand-down, written after
                # we asked. Positive evidence, or no claim.
                if _recorded_stand_down(args.root, requested_at, asked):
                    print("stopped")
                    return 0
                # "No receipt" does not establish WHY. The bridge may have
                # ended for its own reasons, or stood down and failed to
                # record it. Naming the first would be claiming a cause the
                # absence cannot support - the same error as reading the
                # request's disappearance as proof it was honoured.
                print("the bridge is gone; consumption unconfirmed. It did not "
                      "record standing down for our request, which may mean it "
                      "ended for another reason or that the record did not "
                      "survive. Check alb.log before starting another.")
                return 0
            time.sleep(0.2)
        print("stop requested; the bridge is still running. It checks at its "
              "own loop boundary, so a long poll can delay this - the request "
              "stays on disk and will be honoured. Do not start a second one.")
        return 1

    # This intentionally accepts only an explicit root. Callers that need a
    # relay's location must configure both the alb executable and root; probing
    # home directories would turn a read-only health check into path guessing.
    if args.health:
        if not args.json:
            parser.error("--health requires --json")
        from alb.watchdog import health

        root = pathlib.Path(args.root)
        path = root / "state" / "health.json"
        if not root.is_dir() or not path.parent.is_dir():
            state, age = "not_installed", None
        else:
            try:
                # Health is a tiny atomically-replaced JSON record. Refuse
                # pipes/devices (which can block) and cap a corrupt file.
                info = path.stat()
                if not stat.S_ISREG(info.st_mode) or info.st_size > 16384:
                    raise ValueError("health record is not a small regular file")
                data = json.loads(path.read_text(encoding="utf-8"))
                heartbeat = float(data["heartbeat"])
                if not math.isfinite(heartbeat):
                    raise ValueError("non-finite heartbeat")
                age = max(0, int(time.time() - heartbeat))
                verdict = health.verdict(path)
                state = "running" if verdict.action == "none" else (
                    "down" if verdict.action == "restart" else "unknown")
            except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
                state, age = "unknown", None
        print(json.dumps({"schema": "alb.health.v1", "state": state,
                          "heartbeat_age_seconds": age}, sort_keys=True))
        return 0

    # The wake-check. Deliberately separate from --status: status describes,
    # this one DECIDES, and the exit code carries the decision so a standing
    # instruction can branch on it without parsing prose. Reads one file, holds
    # no token and makes no platform call - the moment an agent most needs this
    # answer is when the platform is already refusing it.
    if args.check:
        from alb.watchdog import health

        v = health.verdict(pathlib.Path(args.root) / "state" / "health.json")
        print(f"{v.state}: {v.reason}")
        ring = health.ring_report(
            pathlib.Path(args.root) / "state" / "ring-health.json")
        print(f"ring: {ring}")
        from alb.doctor import checks as _checks
        for line in _checks.slack_advisories(pathlib.Path(args.root)):
            print(f"slack: {line}")
        for line in _checks.discord_advisories(pathlib.Path(args.root)):
            print(f"discord: {line}")
        if v.action == "restart":
            # Names only what exists today. The first version of this line
            # recommended an alb flag that had not been built, so obeying the
            # verdict failed at the moment of obedience.
            print("action: restart the bridge in its own pane. Stop the "
                  "running one first with `alb --stop --root <your root>`, "
                  "then start it in that SAME pane. Never start a second one: "
                  "two pollers on one token is a conflict, not a backup.")
            return 2
        if v.action == "investigate":
            if v.state == "yielded":
                # It wrote its own stand-down, so it certainly ran here.
                print("action: investigate.")
            else:
                print("action: investigate. Absence is not death - this "
                      "bridge may never have run here.")
            return 3
        print("action: none")
        return 0

    # Status reads local files only, never the network. The unfiled count
    # loads the private config to identify the mailbox and its own seat.
    if args.status:
        from alb.doctor import checks as _checks
        from alb.watchdog import health

        delivery = _checks.deliverability(pathlib.Path(args.root))
        if not delivery["can_deliver"]:
            print(f"DELIVERY: NOTHING WILL BE DELIVERED - {delivery['reason']}")
        state = pathlib.Path(args.root) / "state"
        bridge = health.status(state / "health.json", max_age=120)
        # Which install is running, as the bridge itself recorded it: the alb
        # answering this command may be a different one.
        try:
            beat = json.loads((state / "health.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            beat = {}
        running = beat.get("version") if isinstance(beat, dict) else None
        ran = "last ran" if bridge.state == "stopped" else "running"
        where = f" ({ran} {running} from {beat.get('python')})" if running else ""
        print(f"bridge : {bridge.state} - {bridge.reason}{where}")
        if running and running != _version():
            which = ("the stopped bridge was" if bridge.state == "stopped"
                     else "the running bridge is")
            print(f"note   : this alb is {_version()}; {which} {running}")
        # The canary is the only evidence the OUTBOUND path is alive, and its
        # last run is already a file. Without this line, --status answers
        # "should I worry" for inbound and the ring but not for sending.
        canary_log = state / "canary.log"
        if canary_log.is_file():
            lines = [l for l in canary_log.read_text(encoding="utf-8").splitlines() if l]
            print(f"canary : {lines[-1] if lines else 'log is empty'}")
        else:
            # A reply the platform accepted proves the send path as well as a
            # canary does; saying "unproven" after one confused an agent.
            sent = health.last_sent_report(state / "receipts")
            print("canary : never run - " + (
                f"but a reply was accepted by the platform {sent} ago" if sent
                else "the send path is unproven"))

        print(f"ring   : {health.ring_report(state / 'ring-health.json')}")
        from alb import filing
        try:
            print(filing.unfiled(args.root, args.config, args.mail_root))
        except (filing.FilingError, run.ConfigError, OSError,
                store.UnsafeIdentifier, store.NoSuchLetter,
                store.MalformedLetter, UnicodeError):
            print("unfiled: unknown (mailbox/config unreadable or unsafe)")
        for line in _checks.slack_advisories(pathlib.Path(args.root)):
            print(f"slack  : {line}")
        for line in _checks.discord_advisories(pathlib.Path(args.root)):
            print(f"discord: {line}")
        # A bridge that cannot deliver is not ok, however fresh its heartbeat.
        return 0 if (bridge.state == "ok" and delivery["can_deliver"]) else 1

    # Doctor runs BEFORE the config is loaded and never reads the token: it is
    # the tool you reach for when the bridge will not start.
    if args.doctor:
        import subprocess
        from alb.doctor import checks
        listing = subprocess.run(["ps", "-Ao", "uid,pid,command"],
                                 capture_output=True, text=True).stdout.splitlines()
        print(checks.summary(listing, os.getpid(), pathlib.Path(args.root), dict(os.environ)))
        return 0

    if args.grandfather_media:
        from alb.media import store as media_store
        root = pathlib.Path(args.root)
        try:
            with singleton.hold(root):
                marked, skipped, failed = media_store.grandfather_ready(
                    root / "state")
        except singleton.AlreadyRunning:
            pid = singleton.running_pid(root)
            who = (f"pid {pid}" if isinstance(pid, int) and pid > 0
                   else "unknown pid")
            print(f"alb: refuse grandfather-media: another bridge is running "
                  f"({who}) on {root}", file=sys.stderr)
            return 1
        print(f"alb: media grandfather marked={marked} skipped={skipped} failed={failed}")
        print("alb: run once per seat after 0.3.0, with the bridge stopped")
        return 1 if failed else 0

    # W4 retrieval: read-only, no token, no config - the same standing as
    # --status. The mail root comes from the flag or defaults to --root.
    if args.list or args.show or args.search or args.thread or args.export:
        from alb import retrieval
        mail = pathlib.Path(args.mail_root) if args.mail_root else pathlib.Path(args.root)
        dirs = [mail / "inbox", mail / "processed", mail / "outbox"]
        try:
            if args.show:
                got = retrieval.show(dirs, args.show)
                print(pathlib.Path(got["where"]).read_text(encoding="utf-8"),
                      end="")
                return 0
            if args.export:
                if not args.out:
                    print("alb: --export needs --out PATH", file=sys.stderr)
                    return 2
                dest = retrieval.export_thread(
                    dirs, pathlib.Path(args.root) / "state", args.export,
                    args.out)
                print(f"alb: exported to {dest}")
                return 0
            rows = (retrieval.thread(dirs, args.thread) if args.thread
                    else retrieval.search(dirs, args.search) if args.search
                    else retrieval.list_letters(dirs))
            for r in rows:
                arrow = "->" if r["direction"] == "out" else "<-"
                print(f"{r['id']}  {arrow}  {r['from']} to {r['to']}  "
                      f"[{r['type']}]  thread {r['thread']}")
            if not rows:
                print("alb: no letters")
            return 0
        except retrieval.NoSuchLetter as exc:
            print(f"alb: {exc}", file=sys.stderr)
            return 1

    if not args.config:
        print("alb: --config is required", file=sys.stderr)
        return 2

    try:
        config = run.load_config(args.config)
    except run.ConfigError as exc:
        print(f"alb: {exc}", file=sys.stderr)
        return 2

    # Private from the first run: 0700 directories, not whatever the umask
    # happens to be.
    try:
        root = run.prepare_root(args.root)
    except run.ConfigError as exc:
        print(f"alb: {exc}", file=sys.stderr)
        return 2

    if args.canary:
        from alb.canary import probe
        try:
            rid = probe.run(run.make_sender(config), root)
        except probe.NoCanaryTarget as exc:
            print(f"alb: {exc}", file=sys.stderr)
            return 2
        except reply.AmbiguousOutcome as exc:
            print(f"alb: canary AMBIGUOUS, dead-lettered, NOT retried: {exc}",
                  file=sys.stderr)
            return 3
        except Exception as exc:
            print(f"alb: canary failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        print(f"alb: canary sent {rid} - now CONFIRM IT ARRIVED in your chat. "
              f"This proves the send path was accepted, not that it landed.")
        return 0

    # Replying is on the binary the operator starts, not a Python import they
    # have to reconstruct at 3am.
    # Where letters actually live, for every subcommand that reads one.
    mail = pathlib.Path(args.mail_root or config.get("ALB_MAIL_ROOT") or root)
    state = root / "state"

    if (args.grant_create or args.grant_list or args.grant_disable
            or args.grant_limits):
        return _grant_admin(args, state, config)

    if args.send:
        return _send_initiated(args, config, root, mail, state)

    if args.reply_to:
        if not args.text and not args.photo:
            print("alb: --reply-to needs --text or --photo", file=sys.stderr)
            return 2
        try:
            rid = _reply_or_resume(
                run.make_sender(config), root / "inbox", root / "state",
                root / "allowlist.json", args.reply_to, args.text or "",
                # The SAME mailbox the poller writes to, including processed,
                # because a letter is filed there before anyone replies. In
                # integrated mode the letter is not under --root at all, and
                # searching only there refuses a reply to a letter that plainly
                # exists - the dogfood send bug in a new place.
                searched=[mail / "inbox", mail / "processed"],
                # v0.2: the reply becomes a durable outbound LETTER in the
                # mail root's outbox before the platform hears anything, and
                # its creation is the claim.
                outbox=mail / "outbox",
                agent=config.get("ALB_TO", "agent"),
                photo_path=args.photo)
        except reply.AmbiguousOutcome as exc:
            print(f"alb: AMBIGUOUS - dead-lettered for a human, NOT retried: {exc}",
                  file=sys.stderr)
            return 3
        except reply.Throttled as exc:
            # Not a refusal, and saying "refused" here would undo the whole
            # point of the outcome: nothing was delivered, nothing was lost,
            # and the letter is still claimed and waiting.
            wait = getattr(exc, "retry_after", None)
            when = f" for {wait}s" if wait else ""
            print(f"alb: DEFERRED - the platform asked us to wait{when}. "
                  f"The reply is composed and still claimed; nothing was sent "
                  f"and nothing was lost: {exc}\n"
                  f"alb: run the same --reply-to again to finish it. A reply "
                  f"that already went is still refused, never re-sent.",
                  file=sys.stderr)
            return 4
        except Exception as exc:
            print(f"alb: refused: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        from alb import filing
        try:
            filing.file_sent_reply(root, args.reply_to, rid, args.config, mail)
        except (filing.FilingError, run.ConfigError, OSError, ValueError,
                store.UnsafeIdentifier, store.NoSuchLetter,
                store.MalformedLetter) as exc:
            # The reply is already sent: a tidy failure must never be
            # represented as a failed send or trigger an automatic resend.
            print(f"alb: sent {rid}; source not auto-filed: {exc}")
        else:
            print(f"alb: sent {rid}; alb: filed {args.reply_to}")
        return 0

    platform = run.make_poller(config, root)
    # Selection is honoured, not merely accepted. load_config has already
    # refused any value that is not a transport we ship.
    if config.get("ALB_NOTIFIER", "cmux") == "tmux":
        transport = tmux_transport.Tmux()
    elif config.get("ALB_NOTIFIER") == "herdr":
        transport = herdr_transport.Herdr(
            socket=config.get("ALB_HERDR_SOCKET", ""))
    elif config.get("ALB_NOTIFIER") == "rex":
        transport = rex_transport.Rex(
            server=config.get("ALB_REX_SERVER", ""))
    else:
        transport = cmux_transport.Cmux()
    surface = config.get("ALB_SURFACE", "")

    try:
        lock = singleton.hold(root)
        generation = lock.__enter__()
    except singleton.AlreadyRunning as exc:
        # Refuse locally rather than race until the platform notices.
        print(f"alb: {exc}", file=sys.stderr)
        return 4

    with lock_guard(lock):
        _register(args, config, root)
        try:
            return _poll_forever(platform, transport, surface, root, args,
                                 config, generation=generation)
        finally:
            # A Slack bridge holds a live socket. Telegram has nothing to close.
            close = getattr(platform, "close", None)
            if close is not None:
                close()


class Console:
    """Questions to a person at a terminal.

    ask_secret is a separate method rather than a flag on ask, so that the
    no-echo path is a different call and cannot be reached by accident with the
    wrong argument.
    """

    def say(self, text=""):
        print(text)

    def ask(self, question, default=""):
        answer = input(f"{question}: " if not question.endswith(": ") else question)
        return answer if answer.strip() else default

    def ask_secret(self, question):
        import getpass
        return getpass.getpass(question)


def _init(args):
    """alb --init. Interactive by definition."""
    from alb.setup import discover, wizard

    if not sys.stdin.isatty():
        # Refuse rather than consume a pipe. Every question here has a
        # consequence a script cannot consent to on someone's behalf, and the
        # token prompt would silently read whatever was piped in.
        print("alb: --init asks questions and needs a terminal", file=sys.stderr)
        return 2

    try:
        summary = wizard.init(
            args.root, Console(),
            chat_id_reader=discover.read_chat_ids,
            panes=discover.list_all_panes(),
            token_file=args.token_file,
            platform=args.platform or "telegram",
            app_token_file=args.app_token_file,
            letterbox_dir=os.environ.get("LETTERBOX_DIR") or "",
            letterbox_agent=os.environ.get("LETTERBOX_AGENT") or "",
            recorded_dir=wizard.recorded_letterbox_dir,
            helper_install=wizard.installed_letterbox,
        )
    except wizard.SetupError as exc:
        print(f"alb: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        # Ctrl-C during setup must not leave a token half-written.
        print("\nalb: setup cancelled", file=sys.stderr)
        return 1
    return _init_status(summary)


from alb.setup.wizard import RINGS as _RINGS

def _init_status(summary):
    """Exit status for agents. Prose is for humans; this is for docs/agent-install.md.

    A summary always exists, so `return 0 if summary else 1` reported success
    for a bell-less install. Incomplete (no ring) must be non-zero.

    The set of ringing states is imported, never restated. This function kept
    its own copy of that judgement, so when the wizard learned that integrated
    mode rings through the letterbox helper, this did not: a correct install
    completed and then exited 1 with nothing wrong.

    A saved token is required as well. A ring with no token is the paste the
    platform refused, and an installing agent would otherwise take that as
    success. An empty allowlist is still success when the token is saved.
    """
    if not summary:
        return 1
    if summary.get("ring") not in _RINGS:
        return 1
    if summary.get("resident") == "incomplete":
        return 1
    if not summary.get("has_token"):
        return 1
    return 0


# A log that grows without bound becomes the disk problem it was meant to
# diagnose. One rotation keeps the previous window - enough to cover a failure
# that began before anyone noticed, which is the whole point.
LOG_MAX_BYTES = 1 << 20


def log(root, message):
    """Print to the terminal AND record it under --root, timestamped.

    The record has to be the product's job. A relay died and the only trace
    was pane scrollback nobody kept: the alb.log beside it was shell
    redirection, so a restart without the redirect ended the record silently
    and the failure had to be reconstructed from a heartbeat and a memory.

    Never raises. A logging failure that stops the bridge is the same defect
    as dying on a rate limit - ending a process over something incidental -
    and it would arrive precisely when the platform is already failing, which
    is when the bridge is most worth keeping alive.
    """
    print(f"alb: {message}", file=sys.stderr)
    try:
        path = pathlib.Path(root) / "alb.log"
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            path.replace(path.with_suffix(".log.1"))
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{stamp} {message}\n")
    except Exception:  # noqa: BLE001 - see docstring; never fail while failing
        pass


def _recorded_stand_down(root, since, generation):
    """Did the bridge WRITE that it stood down for a request, after we asked?

    Positive evidence for a claim that was previously inferred from the
    request file disappearing - which something else could have done. A record
    older than our own request belongs to a previous run and proves nothing
    about this one.
    """
    try:
        data = json.loads((pathlib.Path(root) / "state" / "health.json")
                          .read_text(encoding="utf-8"))
        return (data.get("state") == "yielded"
                and data.get("reason") == "requested"
                and data.get("generation") == generation
                and float(data["heartbeat"]) >= since)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _grant_admin(args, state, config):
    from alb.grant import store as grants
    from alb.initiate import destinations, ids

    try:
        if args.grant_list:
            labels = destinations.list_labels(state)
            if not labels:
                print("alb: no labelled grants")
                return 0
            for label, grant_id in sorted(labels.items()):
                try:
                    rec = grants.load(state, grant_id)
                    enabled = rec.get("enabled") is True
                except grants.PolicyError:
                    enabled = False
                if enabled:
                    hour = grants.effective(rec, "per_hour")
                    day = grants.effective(rec, "per_day")
                    print(f"{label} {grant_id} enabled per_hour={hour} per_day={day}")
                else:
                    print(f"{label} {grant_id} disabled")
            return 0
        if args.grant_limits:
            if not args.as_label or (args.per_hour is None and args.per_day is None):
                print("alb: --grant-limits needs --as and --per-hour or --per-day",
                      file=sys.stderr)
                return 2
            grant_id = destinations.resolve(state, args.as_label)
            grants.set_limits(state, grant_id, per_hour=args.per_hour,
                              per_day=args.per_day)
            rec = grants.load(state, grant_id)
            print(f"alb: grant limits {args.as_label} "
                  f"per_hour={grants.effective(rec, 'per_hour')} "
                  f"per_day={grants.effective(rec, 'per_day')}")
            return 0
        if args.grant_create:
            if not args.as_label or not args.chat_id:
                print("alb: --grant-create needs --as and --chat-id", file=sys.stderr)
                return 2
            ids.check_label(args.as_label)
            rec = grants.create(state, args.platform or run.platform_of(config),
                                args.chat_id)
            destinations.bind(state, args.as_label, rec["grant_id"])
            print(f"alb: grant created as {args.as_label} {rec['grant_id']}")
            return 0
        if args.grant_disable:
            if not args.as_label:
                print("alb: --grant-disable needs --as", file=sys.stderr)
                return 2
            grant_id = destinations.resolve(state, args.as_label)
            grants.disable(state, grant_id)
            print(f"alb: grant disabled {args.as_label}")
            return 0
    except (grants.PolicyError, ids.UsageError, destinations.UnknownLabel) as exc:
        print(f"alb: {exc}", file=sys.stderr)
        return 1
    print("alb: nothing to do", file=sys.stderr)
    return 2


def _send_initiated(args, config, root, mail, state):
    from alb.initiate import budget, destinations, ids
    from alb.initiate import send as initiate
    from alb.grant import store as grants
    from alb.media.inspect import MediaError

    if not args.to_label or not args.intent_id or not args.reason:
        print("alb: --send needs --to, --id and --reason", file=sys.stderr)
        return 2
    if not args.text and not args.photo:
        print("alb: --send needs --text or --photo", file=sys.stderr)
        return 2
    seat = config.get("ALB_FROM") or config.get("ALB_TO") or "agent"
    try:
        grant_id = destinations.resolve(state, args.to_label)
        rec = grants.load(state, grant_id)
        if rec.get("platform") != run.platform_of(config):
            print("alb: platform not supported", file=sys.stderr)
            return 1
        oid = initiate.send_initiated(
            run.make_sender(config),
            state, mail / "outbox", root / "allowlist.json",
            label=args.to_label, intent_id=args.intent_id,
            text=args.text or "", reason=args.reason, seat=seat,
            photo_path=args.photo)
    except ids.UsageError as exc:
        print(f"alb: {exc}", file=sys.stderr)
        return 2
    except MediaError:
        print("alb: photo refused", file=sys.stderr)
        return 2
    except destinations.UnknownLabel as exc:
        print(f"alb: {exc}", file=sys.stderr)
        return 2
    except budget.CapacityRefused as exc:
        print(f"alb: {exc}", file=sys.stderr)
        return 1
    except reply.AmbiguousOutcome as exc:
        print(f"alb: AMBIGUOUS - dead-lettered for a human, NOT retried: {exc}",
              file=sys.stderr)
        return 3
    except reply.Throttled as exc:
        wait = getattr(exc, "retry_after", None)
        when = f" for {wait}s" if wait else ""
        print(f"alb: DEFERRED - the platform asked us to wait{when}. "
              f"The letter is composed and still claimed; nothing was sent "
              f"and nothing was lost: {exc}\n"
              f"alb: run the same --send again to finish it.",
              file=sys.stderr)
        return 4
    except initiate.TerminalExists:
        print("alb: this intent is already closed; pass a new --id",
              file=sys.stderr)
        return 1
    except (grants.PolicyError, initiate.AuthorityRefused,
            reply.NotPermitted, reply.DefiniteRefusal,
            reply.AlreadyClaimed) as exc:
        print(f"alb: refused: {type(exc).__name__}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"alb: refused: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"alb: sent {oid}")
    return 0


def _reply_or_resume(sender, inbox, state, allowlist_path, letter_id, text,
                     searched=None, outbox=None, agent="agent", photo_path=None):
    """Send the reply - or finish the one a throttle interrupted.

    The operator's way back from a deferred send is the gesture they already
    make: type the same reply again. Explicit and human, never an automatic
    retry, and safe because resume refuses anything that is not actually
    waiting - a delivered reply still meets AlreadyClaimed and is never
    re-sent.

    This lives in the CLI rather than in send_reply so the library keeps its
    strict one-reply-per-source semantics: it is the human repeating the
    command that authorises the second attempt, not the code deciding to.
    """
    from alb.outbound import store as outbound

    try:
        return reply.send_reply(
            sender, inbox, state, allowlist_path, letter_id, text,
            searched=searched, outbox=outbox, agent=agent,
            photo_path=photo_path)
    except outbound.AlreadyClaimed:
        out_id = f"reply-{letter_id}"
        if outbound.reconcile(state).get(out_id) != "throttled":
            raise
        # The text goes with it: retyping is the gesture, so the operator may
        # retype something different, and resume refuses rather than sending
        # the original body under a new instruction.
        return reply.resume_throttled(
            sender, inbox, state, allowlist_path, out_id, outbox=outbox,
            searched=searched, text=text)


def _report(cycle, once):
    """What the cycle did, for the operator standing at the terminal.

    A denied sender is told nothing - that is the security property and it is
    untouched. But the operator sees the same nothing whether the gate is
    working or the bridge is dead, and the only lever that looks relevant to
    them is the allowlist. This is the difference between an operator who can
    see the deny working and one who widens it to find out.

    Counts only. A denied chat id printed here would be a log of everyone who
    messaged the bot: not asked for by the operator, not consented to by the
    sender.
    """
    fetched = getattr(cycle, "fetched", len(cycle))
    denied = getattr(cycle, "denied", 0)
    duplicate = getattr(cycle, "duplicate", 0)

    parts = [f"fetched {fetched}", f"published {len(cycle)}"]
    if denied:
        # Named, because "denied 1" alone sends an operator looking for a
        # network fault. The allowlist is the cause and saying so is what stops
        # it being dismantled.
        parts.append(f"denied {denied} (allowlist)")
    if duplicate:
        # Deliberately distinct from a deny. Both publish nothing; only one of
        # them is the gate, and an operator sent to the allowlist to explain a
        # duplicate will widen it for no reason.
        parts.append(f"duplicate {duplicate} (already delivered)")
    lost = getattr(cycle, "media_lost", 0)
    if lost:
        # Said plainly: these letters name a photo or file that is not there,
        # and only the person can send it again.
        parts.append(f"file not saved {lost} (ask for it again)")

    # A quiet cycle prints on --once and stays quiet when running as a daemon:
    # a service that logs a line per idle long-poll buries the cycles that
    # matter. --once is a person asking a question and deserves an answer even
    # when the answer is nothing.
    if once or fetched:
        print("alb: " + " · ".join(parts))


def _transient_reason(exc):
    """Map a transient to a health reason.

    'network' is already in the vocabulary. Blaming every non-429 on
    upstream_5xx made a wifi drop look like Telegram's gateway.
    Prefix match on 'network:' so an HTTP 502 body containing the word
    network cannot steal the code.
    """
    text = str(exc)
    if "429" in text:
        return "throttled_429"
    if text.startswith("network:"):
        return "network"
    return "upstream_5xx"


def _register(args, config, root):
    """Record where this bridge lives, so `alb --reply-to <id>` finds it.

    Never fatal: mail still flows without it. The reason is logged, and an
    agent can still reply with explicit --config and --root.
    """
    platform = run.platform_of(config)
    try:
        registry.register(root, args.config,
                          args.mail_root or config.get("ALB_MAIL_ROOT") or root,
                          platform, config.get("ALB_FROM", f"{platform}-bridge"),
                          config.get("ALB_TO", "agent"))
    except (registry.RegistryError, OSError) as exc:
        log(root, f"reply registry not updated: {exc}")
        print(f"alb: reply registry not updated ({exc}); agents must pass "
              f"--config and --root to reply", file=sys.stderr)


def _poll_forever(platform, transport, surface, root, args, config,
                  generation=None):
    # First act on rising: reconcile outbound letters left in flight by a
    # crash - each dead-letters for a human, once, before any new work.
    from alb.outbound import store as outbound
    # Before the first blocking poll. Until this line existed, a freshly
    # restarted bridge presented the PREVIOUS process's timestamp for as long
    # as its first long poll blocked - so the healthiest moment in the
    # process's life read as its deadest.
    from alb.poller import loop as _loop
    _loop._write_heartbeat(root / "state" / "health.json",
                           state="starting", reason="starting")
    flagged = outbound.reconcile_at_startup(root / "state")
    for letter_id in flagged:
        log(root, f"reconciled in-flight outbound {letter_id} -> dead-letter")
    from alb.media import store as media_store
    pending = media_store.count_pre_marker(root / "state")
    if pending is None:
        log(root, "media root unreadable; cannot count pre-marker assets")
    elif pending:
        log(root, f"{pending} pre-marker media asset(s); "
            f"run alb --grandfather-media --root {root} with the bridge stopped")
    while True:
        # Checked before reaching for the platform, so a stop is honoured
        # without one more round trip - and before anything can fail in a way
        # that would obscure why we are leaving.
        if generation is not None and singleton.stop_requested(root, generation):
            singleton.clear_stop_request(root)
            log(root, "stop requested; standing down")
            # Its own reason. A requested stop and a token conflict are both
            # deliberate stand-downs, but an operator arriving later needs to
            # know WHICH - one means somebody asked, the other means somebody
            # else is holding the token.
            _loop._write_heartbeat(root / "state" / "health.json",
                                   state="yielded", reason="requested",
                                   generation=generation)
            return 0
        try:
            published = run.run_once(
                platform, transport, surface, root,
                sender=config.get("ALB_FROM",
                                  f"{run.platform_of(config)}-bridge"),
                recipient=config.get("ALB_TO", "agent"),
                mail_root=args.mail_root or config.get("ALB_MAIL_ROOT") or None,
                bus_binary=config.get("ALB_BUS_BINARY") or None,
            )
        except loop.PlatformConflict as exc:
            # A conflict is a YIELD, not an error: exit 0 so the token's holder
            # keeps running. Under a restart-on-crash-only policy this stays
            # down by design - that is the intended behaviour, not a failure.
            log(root, f"yielding, {exc}")
            # Record the stand-down before leaving. Without this the last
            # word in the health file is whatever we were doing before, it
            # goes stale, and a wake-check reads a deliberate yield as a
            # death - restarting a bridge to fight for a token it refused to
            # fight for. The conflict rule undone from outside.
            _loop._write_heartbeat(root / "state" / "health.json",
                                   state="yielded", reason="conflict")
            return 0
        except api.TransientFailure as exc:
            # Ordinary on a long poll. Wait it out rather than dying: the
            # bridge exists to survive exactly this.
            # The platform's own number is a FLOOR, not a suggestion: sleeping
            # our default 10s against a stated 17s just earns the next 429, and
            # capping at 30 silently violates any longer wait it asks for. Our
            # backoff applies on top, because a server naming a time for us has
            # not told us how many others it named it for.
            backoff = min(args.interval * 5, 30)
            floor = getattr(exc, "retry_after", None) or 0
            log(root, f"transient, retrying: {exc}")
            # Still going round. No cycle will complete for as long as we
            # correctly wait, and without this the bridge would look
            # progressively deader the longer it behaved correctly.
            _loop._write_heartbeat(
                root / "state" / "health.json", state="degraded",
                reason=_transient_reason(exc))
            time.sleep(max(backoff, floor))
            continue
        except api.FetchFailed as exc:
            # NOT a conflict. Do not send an operator hunting a second poller.
            log(root, f"fetch failed: {exc}")
            return 1

        _report(published, args.once)
        if args.once:
            return 0
        # NO SLEEP ON SUCCESS. getUpdates already blocked for up to the poll
        # timeout waiting for a message, so a sleep here adds latency to every
        # quiet cycle and buys nothing. The wait is the long poll. --interval
        # is only the backoff after a transient failure.


