"""Wiring: config, and one cycle of poll -> letter -> ring.

This is the only module that knows all the pieces exist. Each piece keeps its
own privilege; this one just hands the output of the untrusted poller to the
notifier, and nothing else.
"""
import json
import os
import pathlib
import stat
import subprocess
import time

from alb.letter import store
from alb.notifier import ring
from alb.poller import loop
from alb.ring_outcome import Classification, classify as classify_ring

# ALB_SURFACE is deliberately NOT required. Running without a multiplexer is a
# supported way to use this: mail lands durably and nothing pings, and the
# operator finds it by looking. Requiring a surface would mean the docs promise
# a mode the code refuses to start in.
REQUIRED = ("ALB_TOKEN",)

# Every setting this tool reads. An unknown key is refused rather than ignored:
# a dogfood install set ALB_NOTIFIER=tmux, nothing read it, and the bridge
# reported success - so the operator believed they had selected a notifier that
# did not exist, and their deployment diverged from their config in silence. A
# key that looks like it did something is worse than one that errors.
KNOWN = ("ALB_TOKEN", "ALB_SURFACE", "ALB_FROM", "ALB_TO", "ALB_NOTIFIER",
         "ALB_MAIL_ROOT", "ALB_PLATFORM", "ALB_APP_TOKEN",
         "ALB_BUS_BINARY", "ALB_HERDR_SOCKET", "ALB_REX_SERVER")

# Transports that exist. Naming one that does not is refused rather than
# defaulted, because defaulting is what let a deployment believe it had
# selected tmux for days while nothing read the setting.
NOTIFIERS = ("cmux", "tmux", "herdr", "rex")

# Platforms that exist. Absent means telegram, the only one this file used to
# know. Naming one that does not is refused rather than defaulted.
PLATFORMS = ("telegram", "slack", "discord")

# Surface values that are an unfinished edit rather than a pane. This build ran
# for days on ALB_SURFACE=PLACEHOLDER: every ring failed, and because ring
# failures are swallowed on purpose so a dead notifier never costs a letter,
# nothing anywhere said so. Not having a surface is supported and reports
# itself; having a surface that was never real is the one value that produces
# no signal at all.
#
# A NAMED LIST, deliberately, not a heuristic. A pane id is an opaque string
# from someone else's multiplexer, so anything cleverer would eventually refuse
# a real one - and a false refusal at install costs the same trust as a false
# accept. Values here are the placeholders our own docs and examples contain.
PLACEHOLDER_SURFACES = frozenset({
    "placeholder", "changeme", "change-me", "todo", "tbd", "xxx",
    "the-id-from-above", "your-pane-id", "<your-pane-id>",
    "pane-id", "<pane-id>", "surface-id", "<surface-id>",
})


class ConfigError(Exception):
    """Refuse loudly at startup rather than fail obscurely at 3am."""


def load_config(path):
    """Read the operator's env file, refusing anything unsafe or incomplete."""
    path = pathlib.Path(path)
    try:
        mode = path.stat().st_mode
    except OSError:
        raise ConfigError(f"no config at {path}") from None

    # The file holds a bot token. Starting with a credential any local process
    # can read is worse than not starting.
    if mode & (stat.S_IRGRP | stat.S_IROTH):
        raise ConfigError(
            f"refusing to load {path}: permissions allow group or other to "
            f"read a file containing a token. Run: chmod 600 {path}"
        )

    config = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        config[key.strip()] = value.strip()

    # Name what is missing, never what is present: an error message that
    # helpfully echoed the config would print the token.
    missing = [key for key in REQUIRED if not config.get(key)]
    if missing:
        raise ConfigError(f"missing required settings: {', '.join(missing)}")

    notifier = config.get("ALB_NOTIFIER", "cmux")
    if notifier not in NOTIFIERS:
        raise ConfigError(
            f"unsupported ALB_NOTIFIER {notifier!r}. Available: "
            f"{', '.join(NOTIFIERS)}."
        )

    # Compared case-folded and stripped of the angle brackets a doc placeholder
    # is usually written in. Empty is NOT here: it is falsy everywhere
    # downstream and already reports the ring as disabled with a reason, which
    # is honest. This refusal is for values that look like a pane and are not.
    surface = config.get("ALB_SURFACE", "").strip()
    if surface and surface.lower().strip("<>") in PLACEHOLDER_SURFACES:
        raise ConfigError(
            f"ALB_SURFACE is set to {surface!r}, which is a placeholder from the "
            f"documentation rather than a pane id. Ring failures are swallowed "
            f"so that a dead notifier never costs a letter, which means this "
            f"value would fail silently forever. Either pin a real pane id, or "
            f"leave ALB_SURFACE unset - unset is supported, and reports the "
            f"ring as disabled instead of pretending to have one."
        )

    unknown = [key for key in config if key not in KNOWN]
    if unknown:
        raise ConfigError(
            f"unknown settings: {', '.join(sorted(unknown))}. "
            f"This tool reads only: {', '.join(KNOWN)}. "
            f"Refusing rather than ignoring them, so a setting never appears to "
            f"take effect when nothing read it."
        )
    _check_platform(config)
    return config


def platform_of(config):
    """Which platform this bridge talks to. Absent means telegram."""
    return config.get("ALB_PLATFORM", "telegram")


def make_poller(config, root):
    """The inbound adapter this config names. Telegram is built exactly as it
    always was; Slack gets both tokens, and Slack and Discord their state and
    the allowlist they catch up from."""
    root = pathlib.Path(root)
    if platform_of(config) == "discord":
        from alb.adapters.discord import api as discord_api
        return discord_api.Discord(config["ALB_TOKEN"], state=root / "state",
                                   allowlist_path=root / "allowlist.json")
    if platform_of(config) == "slack":
        from alb.adapters.slack import api as slack_api
        return slack_api.Slack(config["ALB_TOKEN"], config["ALB_APP_TOKEN"],
                               state=root / "state",
                               allowlist_path=root / "allowlist.json")
    from alb.adapters.telegram import api as telegram_api
    return telegram_api.Telegram(config["ALB_TOKEN"],
                                 offset_path=root / "state" / "offset.json")


def make_sender(config):
    """The outbound adapter this config names. Slack's holds the bot token
    only: sending never needs the app-level token."""
    if platform_of(config) == "discord":
        from alb.adapters.discord import outbound as discord_out
        return discord_out.Sender(config["ALB_TOKEN"])
    if platform_of(config) == "slack":
        from alb.adapters.slack import outbound as slack_out
        return slack_out.Sender(config["ALB_TOKEN"])
    from alb.adapters.telegram import api as telegram_api
    return telegram_api.Telegram(config["ALB_TOKEN"])


def _other_platform_token(token):
    """Slack and Telegram tokens have a shape. The value is never returned."""
    text = str(token)
    if text.startswith("xox") or text.startswith("xapp-"):
        return "slack"
    head, sep, _rest = text.partition(":")
    if sep and head.isdigit() and head:
        return "telegram"
    return ""


def _check_platform(config):
    """Refuse a platform the process would not actually run.

    An app token on a telegram bridge is the same failure as an unknown key:
    nothing would read it, and the operator would believe it had taken effect.
    Slack prefixes are checked here so a swapped pair of tokens fails at
    startup. The message names the key and the expected prefix, never the value.
    """
    platform = platform_of(config)
    if platform not in PLATFORMS:
        raise ConfigError(
            f"unsupported ALB_PLATFORM {platform!r}. Available: "
            f"{', '.join(PLATFORMS)}."
        )
    app_token = config.get("ALB_APP_TOKEN", "")
    if platform == "discord":
        if app_token:
            raise ConfigError(
                "ALB_APP_TOKEN is set on a discord bridge, where nothing "
                "reads it. Remove it."
            )
        kind = _other_platform_token(config.get("ALB_TOKEN", ""))
        if kind:
            raise ConfigError(
                f"ALB_TOKEN on a discord bridge has the shape of a {kind} token."
            )
        return
    if platform != "slack":
        if app_token:
            raise ConfigError(
                "ALB_APP_TOKEN is set on a telegram bridge, where nothing "
                "reads it. Remove it, or set ALB_PLATFORM=slack."
            )
        return
    if not app_token:
        raise ConfigError("missing required settings: ALB_APP_TOKEN")
    if not str(config.get("ALB_TOKEN", "")).startswith("xoxb-"):
        raise ConfigError("ALB_TOKEN on a slack bridge must start with xoxb-.")
    if not str(app_token).startswith("xapp-"):
        raise ConfigError(
            "ALB_APP_TOKEN on a slack bridge must start with xapp-."
        )


# Private by default, not private if the operator remembers. The state
# directory holds a canary log naming the chats you messaged, an offset file
# describing your traffic, and dead letters quoting failures. Letters were
# already 0600; everything AROUND them was being created world-listable,
# because a directory made with the default umask is 0755 and nobody notices
# until they look.
# The letterbox helper, overridable because this is not everyone's path.
BUS_BINARY = os.environ.get("ALB_BUS_BINARY", "letterbox")

DIR_MODE = 0o700
FILE_MODE = 0o600


def migrate_receipts_permissions(root):
    """Only our legacy state/receipts directory, exactly 0755 -> 0700.

    Open each component without following symlinks; chmod the checked inode,
    never a subsequently re-resolved pathname. No recursive migration.
    """
    root = pathlib.Path(root)  # prepare_root supplies the resolved startup path.
    descriptors = []
    checked_path = root
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        for component in (os.fspath(root), "state", "receipts"):
            if descriptors:
                checked_path = checked_path / component
            try:
                fd = os.open(component, flags,
                             dir_fd=descriptors[-1] if descriptors else None)
            except FileNotFoundError:
                return False  # Fresh root/state/receipts: nothing to migrate.
            descriptors.append(fd)
            info = os.fstat(fd)
            if info.st_uid != os.getuid():
                raise ConfigError(f"receipt migration refused at {checked_path}: directory has another owner")
        mode = stat.S_IMODE(info.st_mode)
        if mode == 0o700:
            return False
        if mode != 0o755:
            print(f"alb: skipped state/receipts permission migration (mode {mode:04o}); "
                  "polling/reply may continue; auto-filing needs no group or other access")
            return False
        os.fchmod(fd, 0o700)
        print("alb: migrated own state/receipts permissions 0755 -> 0700")
        return True
    except OSError as exc:
        raise ConfigError(f"receipt migration refused at {checked_path}: unsafe or inaccessible directory") from exc
    finally:
        for fd in reversed(descriptors):
            os.close(fd)


def prepare_root(root):
    """Create the state layout with private permissions from the first run."""
    try:
        root = pathlib.Path(root).resolve()
    except (OSError, RuntimeError) as exc:
        raise ConfigError(f"cannot resolve bridge root {root}") from exc
    migrate_receipts_permissions(root)
    for path in (root, root / "inbox", root / "processed", root / "outbox", root / "state"):
        path.mkdir(parents=True, exist_ok=True)
        try:
            path.chmod(DIR_MODE)
        except OSError:
            # A filesystem that cannot express this is a lost guarantee, not a
            # reason to refuse to run.
            pass
    return root


def write_private(path, text):
    """Write a state file that nobody else can read.

    Created before writing rather than chmod'd after, so the contents are never
    briefly world-readable on disk.
    """
    path = pathlib.Path(path)
    tmp = pathlib.Path(f"{path}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


class RingNotDelivered(Exception):
    """The helper ran without submitting a ring.

    Not fatal - letters are authoritative - but it must be recorded as a
    failure rather than swallowed into a success.
    """

    def __init__(self, classification):
        if isinstance(classification, Classification):
            self.classification = classification
            super().__init__(classification.reason or classification.status)
        else:
            self.classification = None
            super().__init__(classification)


def prepare_mail_root(mail_root, recipient):
    """Create ONLY what letters need, in a directory that may not be ours.

    Deliberately not prepare_root. That function chmods the root, inbox,
    processed and state to 0700, which is right for a directory this bridge
    owns and wrong for a shared mailbox: it would write our umask onto identity
    and surface files belonging to something else, and create private state
    beside mail that must not carry it.

    So: inbox and processed if missing, nothing else, and the parent's
    permissions are left exactly as found.

    AND THE MAILBOX ITSELF MUST ALREADY EXIST. A mailbox is by definition a
    directory that belongs to some agent; one that does not exist is nobody's,
    so a missing path here is a typo, not a request to create it. Inventing it
    would put every letter into a tree no agent sweeps while the doorbell sends
    the real agent to an inbox that stays empty - "ring lands, agent finds
    nothing", built out of one wrong character, with no error anywhere.

    AND IT MUST BE THE RECIPIENT'S. A letterbox keeps each agent's mail at
    <letterbox>/<agent>. Given the letterbox itself, letters went to
    <letterbox>/inbox, which no agent sweeps, and the ring could not find them.
    """
    mail_root = pathlib.Path(mail_root)
    if not mail_root.is_dir():
        raise ConfigError(
            f"mail root {mail_root} does not exist. A mailbox belongs to an "
            f"agent that already has one, so this is refused rather than "
            f"created - letters written into an invented directory would land "
            f"where nothing sweeps, silently. Check the path, or remove "
            f"--mail-root / ALB_MAIL_ROOT to run standalone."
        )
    if mail_root.name != recipient:
        raise ConfigError(
            f"mail root {mail_root} is not {recipient}'s mailbox. A letterbox "
            f"keeps each agent's mail in a folder named after it, so for "
            f"ALB_TO={recipient} this is usually {mail_root / recipient}. "
            f"Set ALB_MAIL_ROOT (or --mail-root) to that mailbox."
        )
    for name in ("inbox", "processed", "outbox"):
        (mail_root / name).mkdir(exist_ok=True)
    return mail_root


# A ring that cannot finish can stop the bridge. Pi's allowance analysis:
# while any notifier call is unbounded, no finite liveness allowance is
# provable, because the number would describe a path with no ceiling - and a
# bridge stuck in a subprocess looks exactly like the death a supervisor
# exists to detect. A bounded ring can fail; an unbounded one can hang.
# Letterbox's ring wrapper allows 4 x step + 5s + its pause before Enter
# (LETTERBOX_DOORBELL_ENTER_DELAY, 0-5s, default 2): 11s at the defaults and
# 14s at the largest pause. The ring must not be cut off before that.
RING_TIMEOUT = 15
RING_ATTEMPTS = 3
RING_RETRY_SLEEP = 0.05


def _decode_captured(blob):
    if blob is None:
        return ""
    if isinstance(blob, bytes):
        return blob.decode("utf-8", "replace")
    return blob


def _ring_failure_reason(exc):
    """Ring-health reason from the v=1 classification, never a substring hunt."""
    cls = getattr(exc, "classification", None)
    if cls is not None:
        return cls.reason or cls.status
    if isinstance(exc, subprocess.TimeoutExpired):
        return "unconfirmed"
    if isinstance(exc, FileNotFoundError):
        return "adapter_unavailable"
    return f"{type(exc).__name__}: {exc}"


def _bus_ring(recipient, kind, letter_id, binary=None):
    """Ring through the letterbox's own helper rather than imitating it.

    An inter-agent doorbell has an exact grammar, including a token the helper
    derives from the letter id. A line assembled here would either be rejected
    by the recipient's matcher or send them to look up the wrong token - so the
    helper that owns those bytes is the thing that must emit them.

    Integrated mode may assume the helper exists: it is only reachable by
    pointing at a letterbox, which implies one is installed.
    """
    last = None
    argv = [binary or BUS_BINARY, "ring", recipient, kind, letter_id]
    for attempt in range(RING_ATTEMPTS):
        try:
            result = subprocess.run(
                argv, capture_output=True, text=True, timeout=RING_TIMEOUT)
        except FileNotFoundError as exc:
            raise RingNotDelivered(classify_ring(
                "", "", missing_executable=True)) from exc
        except subprocess.TimeoutExpired as exc:
            cls = classify_ring(
                _decode_captured(exc.stdout), _decode_captured(exc.stderr),
                timed_out=True)
            last = RingNotDelivered(cls)
            if attempt + 1 < RING_ATTEMPTS and cls.retry:
                time.sleep(RING_RETRY_SLEEP)
                continue
            raise last from exc
        # THE EXIT CODE IS NOT THE OUTCOME. Tokens on stdout are. stderr is
        # never merged. Retry only a proven pre-inject helper_timeout.
        cls = classify_ring(
            result.stdout or "", result.stderr or "",
            exit_code=result.returncode)
        if cls.health == "ok":
            return
        last = RingNotDelivered(cls)
        if attempt + 1 < RING_ATTEMPTS and cls.retry:
            time.sleep(RING_RETRY_SLEEP)
            continue
        raise last
    raise last


def _record_ring(root, state, reason):
    """Ring outcome, written where the operator and the watchdog can read it."""
    path = pathlib.Path(root) / "state" / "ring-health.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    write_private(path, json.dumps(
        {"state": state, "reason": reason, "at": time.time()}))


HELD_RING = "ring-held.json"


def _held_path(root):
    return pathlib.Path(root) / "state" / HELD_RING


def _write_hold(root, letters, attempting=False):
    """Every letter needs a bell. A ring refused because the agent was at a
    question typed nothing, so its letters are kept here and the bell is tried
    again each cycle. Every such letter is kept: if only the newest is read,
    an older one still needs the bell.

    attempting is written BEFORE a ring that covers held letters. If the
    bridge dies during that ring, the line may already be in the pane, so a
    restart finding it set reports the ring unconfirmed and never repeats it.
    """
    path = _held_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_private(path, json.dumps({"letters": letters, "attempting": attempting}))


def _release_held(root):
    try:
        _held_path(root).unlink()
    except FileNotFoundError:
        pass


UNREADABLE_HOLD = "held ring state unreadable; dropped, not rung"
UNCONFIRMED_HOLD = "unconfirmed: the bridge stopped during a held ring; not rung again"


def _read_hold(root):
    """(held letter ids, oldest first; a problem to report, or None).

    A hold that was under way when the bridge stopped, or that is not exactly
    the shape written here, is dropped and its letters are never rung again
    nor carried into a new hold: its line may already be in the pane, and a
    ring is never repeated on a guess. The report is written BEFORE the hold
    is removed, so a bridge killed in between reports it again on restart."""
    try:
        held = json.loads(_held_path(root).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], None
    except (ValueError, OSError):
        held = None
    if not isinstance(held, dict):
        held = {}
    letters, attempting = held.get("letters"), held.get("attempting")
    if (not isinstance(letters, list) or not letters
            or not all(isinstance(i, str) and i for i in letters)
            or not isinstance(attempting, bool)):
        problem = UNREADABLE_HOLD
    elif attempting:
        problem = UNCONFIRMED_HOLD
    else:
        return letters, None
    _record_ring(root, "failing", problem)
    _release_held(root)
    return [], problem


def _with_earlier(reason, problem):
    return f"{reason} (earlier: {problem})" if problem else reason


def _ring_held(transport, surface, root, mail):
    """Try a held ring again. Rings once, as soon as the agent is past its
    question, for the newest held letter still waiting in the inbox."""
    if not surface:
        return
    letters, _ = _read_hold(root)
    if not letters:
        return
    _write_hold(root, letters, attempting=True)
    gone = []
    for letter_id in reversed(letters):
        try:
            ring.notify(transport, surface, mail / "inbox", letter_id)
        except store.NoSuchLetter:
            gone.append(letter_id)  # already read or filed; try an older one
            continue
        except Exception as exc:
            if ring.held_for_the_agent(exc):
                # Still at the question: nothing was typed. Keep holding.
                _write_hold(root, [i for i in letters if i not in gone])
                return
            # Anything else is not proven harmless to repeat. Stop here.
            _release_held(root)
            _record_ring(root, "failing", _ring_failure_reason(exc))
            return
        _release_held(root)
        _record_ring(root, "ok", "typed into the agent's pane after its question")
        return
    _release_held(root)
    _record_ring(root, "ok", "held letters were all read before the ring")


def run_once(platform, transport, surface, root,
             sender="telegram-bridge", recipient="agent", mail_root=None,
             bus_binary=None):
    """One cycle. Returns the letters published.

    A conflict propagates: the caller exits cleanly so the token's holder keeps
    running. Note that a clean exit under a restart-on-crash-only service policy
    stays down by design - that is intended, and must be documented wherever
    this is deployed.
    """
    root = pathlib.Path(root)

    # Letters may live somewhere this bridge does not own. State never does.
    integrated = mail_root is not None and pathlib.Path(mail_root) != root
    mail = prepare_mail_root(mail_root, recipient) if integrated else root

    published = loop.Cycle()
    try:
        _poll(platform, mail, root, sender, recipient, published)
    except Exception:
        # A later item failed (a photo host returning 502, a full disk). The
        # letters before it are already on disk, and the next cycle dedupes
        # them to published=[], so a ring skipped now is never made.
        try:
            _ring_new(published, transport, surface, root, mail, integrated,
                      recipient, bus_binary)
        except Exception:  # noqa: BLE001 - the poll failure is the one to report
            pass
        raise

    _ring_new(published, transport, surface, root, mail, integrated,
              recipient, bus_binary)
    if not published and not integrated:
        _ring_held(transport, surface, root, mail)

    # Tell the platform only now: every letter in this batch is durably on
    # disk, so it is safe for the platform to forget them. Acking internally
    # was never consumption - a cycle that ends without this re-reads
    # everything on the next poll.
    confirm = getattr(platform, "confirm", None)
    if confirm is not None:
        confirm()

    # Only now: fetched, letters durable, notify attempted if there was new
    # mail, and the platform told. A cycle that raised before this point
    # leaves the previous heartbeat, which is the honest signal.
    loop._write_heartbeat(root / "state" / "health.json")
    # A Discord cycle that missed the gateway heartbeat is not idle-live.
    expired = getattr(platform, "heartbeat_expired", None)
    if callable(expired) and expired():
        loop._write_heartbeat(
            root / "state" / "health.json", state="degraded", reason="network",
        )

    return published


def _poll(platform, mail, root, sender, recipient, published):
    loop.poll_once(
        platform,
        mail / "inbox",
        # Under state/, with the other ledgers. It sat at the root while the
        # operations guidance told operators to preserve "the state ledgers" on
        # a machine move - so the one file that prevents republishing every
        # letter was the one the instruction missed.
        root / "state" / "delivered.json",
        root / "allowlist.json",
        # NOT here. The heartbeat is what a supervisor reads as "this process
        # is working", and a poll is not a completed cycle: consumption is only
        # transmitted afterwards. Writing it here meant a confirm failure left
        # a fresh heartbeat behind, so a bridge that had consumed nothing
        # looked healthy. The cycle claims liveness, below, once it is done.
        health_path=None,
        processed=mail / "processed",
        sender=sender,
        recipient=recipient,
        into=published,
    )


def _ring_new(published, transport, surface, root, mail, integrated,
              recipient, bus_binary):
    # Newly durable mail gets its one bounded notify now, before confirm.
    # Confirm can still fail the network after the letter is on disk; waiting
    # for it left that letter silent forever (dedupe makes the next cycle
    # published=[]). Replay of the same ids is not a new batch, so it does
    # not ring again. Empty/denied batches still skip notify.
    if published:
        if not surface and not integrated:
            _record_ring(root, "disabled",
                         "no ALB_SURFACE configured; mail lands, nothing rings")
        else:
            # Letters still held from an earlier question: this ring covers
            # them too, since it sends the agent to the whole inbox. Mark them
            # under way first, so a crash after this ring cannot replay them.
            held, problem = ([], None) if integrated else _read_hold(root)
            if held:
                _write_hold(root, held, attempting=True)
            try:
                if integrated:
                    _bus_ring(recipient, "info", published[-1], binary=bus_binary)
                else:
                    ring.notify(transport, surface, mail / "inbox", published[-1])
            except Exception as exc:
                reason = _ring_failure_reason(exc)
                if not integrated and ring.held_for_the_agent(exc):
                    _write_hold(root, held + [i for i in published if i not in held])
                    reason += "; will ring again when the agent is past its question"
                else:
                    _release_held(root)
                _record_ring(root, "failing", _with_earlier(reason, problem))
            else:
                # What the helper can know: the doorbell was typed into the agent's
                # pane. Not that the agent's app submitted it, or that anyone read it.
                _release_held(root)
                _record_ring(root, "ok",
                             _with_earlier("typed into the agent's pane", problem))
