#!/usr/bin/env python3
"""Mutation gate: every invariant must have a test that fails when it is off.

A test that still passes with the invariant disabled is not a test of that
invariant - it is coverage without proof. This gate breaks each invariant in
turn and asserts the suite goes red.

Exit 0 = every invariant is genuinely pinned. Exit 1 = one is not.
"""
import os
import re
import pathlib
import shutil
import subprocess
import sys
import tempfile

# SOURCE_ROOT is the operator's tree. Mutations never write here.
# ROOT is rebound for EXTRA path construction at import; _run maps those
# paths into the isolated copy.
SOURCE_ROOT = pathlib.Path(__file__).resolve().parents[1]
ROOT = SOURCE_ROOT
SRC = ROOT / "src" / "alb" / "letter" / "store.py"
SEND = ROOT / "src" / "alb" / "send" / "reply.py"
MSGINDEX = ROOT / "src" / "alb" / "msgindex.py"
RETRIEVAL = ROOT / "src" / "alb" / "retrieval.py"
POLL = ROOT / "src" / "alb" / "poller" / "loop.py"
NOTIFY = ROOT / "src" / "alb" / "notifier" / "ring.py"
CLI = ROOT / "src" / "alb" / "cli.py"
OUTBOUND = ROOT / "src" / "alb" / "outbound" / "store.py"
ALLOW = ROOT / "src" / "alb" / "allowlist" / "gate.py"
TG = ROOT / "src" / "alb" / "adapters" / "telegram" / "api.py"
SLACK = ROOT / "src" / "alb" / "adapters" / "slack" / "api.py"
SOCKET = ROOT / "src" / "alb" / "adapters" / "websocket.py"
DISCORD_REST = ROOT / "src" / "alb" / "adapters" / "discord" / "rest.py"
DISCORD_EVENTS = ROOT / "src" / "alb" / "adapters" / "discord" / "events.py"
DISCORD_API = ROOT / "src" / "alb" / "adapters" / "discord" / "api.py"
MEDIA = ROOT / "src" / "alb" / "media" / "store.py"
SLACK_WEB = ROOT / "src" / "alb" / "adapters" / "slack" / "web.py"
CMUX = ROOT / "src" / "alb" / "adapters" / "cmux" / "transport.py"
HERDR = ROOT / "src" / "alb" / "adapters" / "herdr" / "transport.py"
REX = ROOT / "src" / "alb" / "adapters" / "rex" / "transport.py"
BRIDGE = ROOT / "src" / "alb" / "bridge" / "run.py"
RING_OUTCOME = ROOT / "src" / "alb" / "ring_outcome.py"
HELPER_PROBE = ROOT / "src" / "alb" / "helper_probe.py"
OUTBOUND = ROOT / "src" / "alb" / "outbound" / "store.py"
WIZARD = ROOT / "src" / "alb" / "setup" / "wizard.py"
DISCOVER = ROOT / "src" / "alb" / "setup" / "discover.py"
GRANT = ROOT / "src" / "alb" / "grant" / "store.py"
BUDGET = ROOT / "src" / "alb" / "initiate" / "budget.py"
ATTACH = ROOT / "src" / "alb" / "media" / "attach.py"
INITIATE_SEND = ROOT / "src" / "alb" / "initiate" / "send.py"
POLLER = ROOT / "src" / "alb" / "poller" / "loop.py"
INSPECT = ROOT / "src" / "alb" / "media" / "inspect.py"

# invariant -> (file, tests module, old, new)
EXTRA = {
    # --- Slack outbound -------------------------------------------------
    "slack ambiguous outcome is never a refusal": (
        ROOT / "src" / "alb" / "adapters" / "slack" / "outbound.py",
        "tests.test_slack_outbound",
        '        raise reply.AmbiguousOutcome(f"slack reported {error}")',
        '        raise reply.DefiniteRefusal(f"slack reported {error}")'),
    "slack text is escaped": (
        ROOT / "src" / "alb" / "adapters" / "slack" / "outbound.py",
        "tests.test_slack_outbound",
        '                .replace("<", "&lt;")',
        '                .replace("<", "<")'),
    "slack refuses text it would truncate": (
        ROOT / "src" / "alb" / "adapters" / "slack" / "outbound.py",
        "tests.test_slack_outbound",
        "    if len(body) > MAX_TEXT:",
        "    if False:"),
    "slack bytes go only to slack's file host": (
        ROOT / "src" / "alb" / "adapters" / "slack" / "outbound.py",
        "tests.test_slack_outbound",
        "            or not upload_url.startswith(_UPLOAD_PREFIX)\n",
        ""),
    "slack failure before sharing is definite": (
        ROOT / "src" / "alb" / "adapters" / "slack" / "outbound.py",
        "tests.test_slack_outbound",
        '        raise reply.DefiniteRefusal(f"upload not started: {exc}") from None',
        "        raise"),
    "correspondent resolves only for its own platform": (
        ROOT / "src" / "alb" / "outbound" / "store.py",
        "tests.test_slack_outbound",
        "    if origin_platform != platform or not sep or not chat:",
        "    if not sep or not chat:"),
    "slack checks length before the reply is claimed": (
        ROOT / "src" / "alb" / "adapters" / "slack" / "outbound.py",
        "tests.test_slack_outbound",
        '        _check_length(escape(text or ""))',
        "        pass"),
    "reply stays in the thread the letter names": (
        ROOT / "src" / "alb" / "send" / "reply.py",
        "tests.test_slack_outbound",
        '    return {"thread": thread} if thread else {}',
        "    return {}"),
    # --- Discord outbound -----------------------------------------------
    "discord agent text pings nobody": (
        ROOT / "src" / "alb" / "adapters" / "discord" / "outbound.py",
        "tests.test_discord_outbound",
        '        "allowed_mentions": {"parse": []},',
        '        "allowed_mentions": {"parse": ["everyone", "users", "roles"]},'),
    "discord refuses text over its limit": (
        ROOT / "src" / "alb" / "adapters" / "discord" / "outbound.py",
        "tests.test_discord_outbound",
        '    if len(text.encode("utf-16-le")) // 2 > MAX_TEXT:',
        "    if len(text) > MAX_TEXT + 1000:"),
    "discord checks length before the reply is claimed": (
        ROOT / "src" / "alb" / "adapters" / "discord" / "outbound.py",
        "tests.test_discord_outbound",
        '        _check_length(text or "")',
        "        pass"),
    "an over-long reply leaves the letter answerable": (
        ROOT / "src" / "alb" / "send" / "reply.py",
        "tests.test_discord_outbound",
        "    if check_text is not None:\n        check_text(text)",
        "    if False:\n        check_text(text)"),
    "discord 429 is throttled, not ambiguous": (
        ROOT / "src" / "alb" / "adapters" / "discord" / "outbound.py",
        "tests.test_discord_outbound",
        "        if status == 429:",
        "        if status == 4290:"),
    "discord server error is ambiguous": (
        ROOT / "src" / "alb" / "adapters" / "discord" / "outbound.py",
        "tests.test_discord_outbound",
        '            raise reply.AmbiguousOutcome(f"server error HTTP {status}") from None',
        '            raise reply.DefiniteRefusal(f"server error HTTP {status}") from None'),
    "discord reply goes where the letter was written": (
        ROOT / "src" / "alb" / "adapters" / "discord" / "outbound.py",
        "tests.test_discord_outbound",
        "    return post_in, message",
        "    return channel, message"),
    "discord destination must be a pair": (
        ROOT / "src" / "alb" / "adapters" / "discord" / "outbound.py",
        "tests.test_discord_outbound",
        "            or not _SNOWFLAKE.fullmatch(user)):",
        "            or False):"),
    # --- Slack through the binary ----------------------------------------
    "slack socket is closed when the bridge exits": (
        ROOT / "src" / "alb" / "cli.py", "tests.test_slack_cli",
        "            if close is not None:\n                close()",
        "            if close is not None:\n                pass"),
    "grant platform defaults to the bridge's own": (
        ROOT / "src" / "alb" / "cli.py", "tests.test_slack_cli",
        "            rec = grants.create(state, args.platform or run.platform_of(config),",
        '            rec = grants.create(state, args.platform or "telegram",'),
    "slack sender is built from the bot token only": (
        ROOT / "src" / "alb" / "bridge" / "run.py", "tests.test_slack_cli",
        '        return slack_out.Sender(config["ALB_TOKEN"])',
        '        return slack_out.Sender(config["ALB_APP_TOKEN"])'),
    # --- Slack in doctor, status and check -------------------------------
    "doctor makes no Slack call": (
        ROOT / "src" / "alb" / "doctor" / "checks.py", "tests.test_slack_ops",
        '        app = slack_app_id(config.get("ALB_APP_TOKEN", ""))',
        '        app = __import__("urllib.request").request.urlopen(\n'
        '            "https://slack.com/api/auth.test") and slack_app_id(\n'
        '            config.get("ALB_APP_TOKEN", ""))'),
    "bare Slack ids are flagged": (
        ROOT / "src" / "alb" / "doctor" / "checks.py", "tests.test_slack_ops",
        "            if isinstance(c, str) and _BARE_SLACK_ID.fullmatch(c)]",
        "            if False]"),
    "a second connection on the app is reported": (
        ROOT / "src" / "alb" / "doctor" / "checks.py", "tests.test_slack_ops",
        "    if count > 1:",
        "    if count > 99:"),
    "privacy scan catches Slack tokens": (
        ROOT / "scripts" / "privacy_scan.py", "tests.test_privacy_scan",
        '    (r"\\bxox" + r"[abprs]-[0-9]+-[0-9A-Za-z-]{20,}", "Slack-token-shaped string"),\n',
        ""),
    "privacy scan catches Discord tokens": (
        ROOT / "scripts" / "privacy_scan.py", "tests.test_privacy_scan",
        '    (r"\\b[MN][A-Za-z0-9_-]{23,27}"',
        '    (r"\\bNEVER[A-Za-z0-9_-]{23,27}"'),
    # --- Found by the live round trip ------------------------------------
    "a server ping returns control to the caller": (
        ROOT / "src" / "alb" / "adapters" / "websocket.py",
        "tests.test_slack_websocket",
        '                self._send(0xA, data)\n                return "ping", data',
        "                self._send(0xA, data)\n                continue"),
    "first-run oldest is a six-decimal Slack timestamp": (
        ROOT / "src" / "alb" / "adapters" / "slack" / "api.py",
        "tests.test_slack_catchup",
        '        return f"{self._clock() - self.FIRST_RUN_WINDOW:.6f}"',
        "        return self._clock() - self.FIRST_RUN_WINDOW"),
    "canary fixture names the sender's platform": (
        ROOT / "src" / "alb" / "canary" / "probe.py", "tests.test_slack_outbound",
        '    if platform != "telegram":\n        from alb.outbound import store as outbound',
        '    if False:\n        from alb.outbound import store as outbound'),
    # --- Found by the adversarial review ---------------------------------
    "an unconfirmed batch is carried into the next fetch": (
        ROOT / "src" / "alb" / "adapters" / "slack" / "api.py",
        "tests.test_slack_recovery",
        "        if not self._inflight:\n            return\n        carried, self._inflight",
        "        if True:\n            return\n        carried, self._inflight"),
    "a page cap is partial, never done": (
        ROOT / "src" / "alb" / "adapters" / "slack" / "api.py",
        "tests.test_slack_recovery",
        '        self._continuations[key] = (oldest, cursor)\n        return "partial", found',
        '        self._continuations[key] = (oldest, cursor)\n        return "done", found'),
    "marks wait until a conversation is caught up": (
        ROOT / "src" / "alb" / "adapters" / "slack" / "api.py",
        "tests.test_slack_recovery",
        '            if mark["conv"] in self._pending:\n                held.append(mark)',
        "            if False:\n                held.append(mark)"),
    "a stale partial frame is not liveness": (
        ROOT / "src" / "alb" / "adapters" / "slack" / "api.py",
        "tests.test_slack_websocket",
        "                        and received > received_at_start):",
        "                        and received >= received_at_start):"),
    # --- Discord through the binary, doctor and status ------------------
    "discord bridge is named by its application": (
        ROOT / "src" / "alb" / "doctor" / "checks.py",
        "tests.test_discord_cli",
        '        return f"discord:{app}" if app else None',
        "        return None"),
    "bare discord ids deny delivery": (
        ROOT / "src" / "alb" / "doctor" / "checks.py",
        "tests.test_discord_cli",
        "    if len(_bare_discord_ids(root)) == len(chats):",
        "    if False:"),
    "discord config builds the discord sender": (
        ROOT / "src" / "alb" / "bridge" / "run.py",
        "tests.test_discord_cli",
        "        return discord_out.Sender(config[\"ALB_TOKEN\"])",
        "        return None"),
    "discord init writes its platform": (
        ROOT / "src" / "alb" / "setup" / "wizard.py",
        "tests.test_discord_cli",
        '            lines = ["ALB_PLATFORM=discord\\n", f"ALB_TOKEN={token}\\n"]',
        '            lines = [f"ALB_TOKEN={token}\\n"]'),
    # --- Discord setup --------------------------------------------------
    "discord setup reads nothing unless asked": (
        ROOT / "src" / "alb" / "setup" / "discord_wizard.py",
        "tests.test_discord_setup",
        '    if choice != "read" or not bot_token:',
        "    if not bot_token:"),
    "discord allowlist only from an understood user id": (
        ROOT / "src" / "alb" / "setup" / "discord_wizard.py",
        "tests.test_discord_setup",
        "    if not _SNOWFLAKE.fullmatch(user):",
        "    if not user:"),
    "discord token shape is checked": (
        ROOT / "src" / "alb" / "setup" / "discord_wizard.py",
        "tests.test_discord_setup",
        "    if value and not invite.looks_like_a_token(value):",
        "    if False:"),
    "discord invite asks only for named permissions": (
        ROOT / "src" / "alb" / "adapters" / "discord" / "invite.py",
        "tests.test_discord_setup",
        "               | READ_MESSAGE_HISTORY | SEND_MESSAGES_IN_THREADS)",
        "               | READ_MESSAGE_HISTORY | SEND_MESSAGES_IN_THREADS | 8)"),
    # --- Slack setup ----------------------------------------------------
    "slack setup reads nothing unless asked": (
        ROOT / "src" / "alb" / "setup" / "slack_wizard.py",
        "tests.test_slack_setup",
        '    if choice != "read" or not (bot and app):',
        "    if not (bot and app):"),
    "slack token prefixes are checked": (
        ROOT / "src" / "alb" / "setup" / "slack_wizard.py",
        "tests.test_slack_setup",
        "    if token and not token.startswith(prefix):",
        "    if False:"),
    "slack allowlist only from an understood choice": (
        ROOT / "src" / "alb" / "setup" / "slack_wizard.py",
        "tests.test_slack_setup",
        "    if not picked.isdigit() or not 1 <= int(picked) <= len(found):",
        "    if not picked.isdigit():"),
    "slack bot is not shown online while stopped": (
        ROOT / "src" / "alb" / "adapters" / "slack" / "manifest.py",
        "tests.test_slack_setup",
        '            "display_name": "letterbox",\n',
        '            "display_name": "letterbox",\n            "always_online": True,\n'),
    "grant platform must match the sender": (
        ROOT / "src" / "alb" / "initiate" / "send.py",
        "tests.test_slack_outbound",
        '    if grant.get("platform") != getattr(sender, "name", "telegram"):',
        "    if False:"),
    "distribution rejects VCS members": (
        ROOT / "scripts" / "check_distribution.py", "tests.test_distribution",
        '        if any(p in (".git", ".hg", ".svn", ".venv", "__pycache__") for p in parts):',
        '        if False:'),
    "distribution enforces source allow-list": (
        ROOT / "scripts" / "check_distribution.py", "tests.test_distribution",
        '        if source and not source_root and (len(parts) < 2 or parts[1] not in allowed):',
        '        if False:'),
    "distribution scans actual member payloads": (
        ROOT / "scripts" / "check_distribution.py", "tests.test_distribution",
        '            if pattern.search(text):',
        '            if False:'),
    "distribution validates directories before skipping payloads": (
        ROOT / "scripts" / "check_distribution.py", "tests.test_distribution_metadata",
        '        entries += 1\n        scan(name, entries)',
        '        entries += 1\n        if directory:\n            return True\n        scan(name, entries)'),
    "distribution allows only supported ZIP file types": (
        ROOT / "scripts" / "check_distribution.py", "tests.test_distribution_metadata",
        '                    regular = not member.is_dir() and mode in (0, stat.S_IFREG)',
        '                    regular = not member.is_dir()'),
    "distribution validates wheel member roots": (
        ROOT / "scripts" / "check_distribution.py", "tests.test_distribution_metadata",
        '        if not source and parts[0] not in wheel_roots:',
        '        if False:'),
    "distribution scans raw container metadata": (
        ROOT / "scripts" / "check_distribution.py", "tests.test_distribution_metadata",
        '        scan(raw, 0)',
        '        pass'),
    "distribution scans consumed TAR metadata": (
        ROOT / "scripts" / "check_distribution.py", "tests.test_distribution_metadata",
        '            scan(raw_tar, 0)',
        '            pass'),
    "allowlist denies on a missing file": (
        ALLOW, "tests.test_allowlist", "    except OSError:\n        return False",
        "    except OSError:\n        return True"),
    "ack only after the letter lands": (
        POLL, "tests.test_poller",
        "            letter_id = store.publish_once(",
        '            platform.ack(item["update_id"])\n'
        "            letter_id = store.publish_once("),
    "denied sender produces no letter": (
        POLL, "tests.test_poller",
        "        if gate.allows(allowlist_path, chat_id):",
        "        if False:"),
    "reply destination resolves from private state, not the letter": (
        SEND, "tests.test_send",
        '    if "correspondent" in meta:',
        "    if False:"),
    "correspondent present but unresolved fails closed, never raw fallback": (
        SEND, "tests.test_send",
        "        return outbound.origin_chat_for(state, key, platform)",
        "        chat = outbound.origin_chat_for(state, key, platform)\n"
        "        if chat:\n            return chat"),
    "empty correspondent is present unresolved": (
        SEND, "tests.test_send",
        '    if "correspondent" in meta:',
        '    if meta.get("correspondent"):'),
    "incomplete salt is not used for derivation": (
        OUTBOUND, "tests.test_outbound",
        "    if len(salt) != SALT_BYTES:\n        raise SaltMalformed(\"correspondent salt unusable\")",
        "    if False:\n        raise SaltMalformed(\"correspondent salt unusable\")"),
    "corrupt correspondents map is not reset": (
        OUTBOUND, "tests.test_outbound",
        "    if not isinstance(rec, dict):\n        raise ValueError(\"correspondents map corrupt\")",
        "    if not isinstance(rec, dict):\n        rec = {}"),
    "non-telegram origin does not route telegram": (
        OUTBOUND, "tests.test_send",
        "    if origin_platform != platform or not sep or not chat:",
        "    if not sep or not chat:"),
    "retry only a proven pre-inject helper_timeout": (
        RING_OUTCOME, "tests.test_mail_root",
        '    retry = parsed.reason == "helper_timeout"',
        "    retry = True"),
    "probe recipient is the reserved literal": (
        HELPER_PROBE, "tests.test_helper_probe",
        'PROBE_RECIPIENT = "alb-doctor-probe"',
        'PROBE_RECIPIENT = "agent"'),
    "probe refuses any doorbell line on stdout": (
        HELPER_PROBE, "tests.test_helper_probe",
        "    if any(is_permitted_doorbell(line) for line in stdout.splitlines()):",
        "    if False:"),
    "probe refuses submitted or pasted for the dummy recipient": (
        HELPER_PROBE, "tests.test_helper_probe",
        '    if cls.outcome in ("submitted", "pasted_not_submitted"):',
        "    if False:"),
    "probe requires classify of the whole stdout": (
        HELPER_PROBE, "tests.test_helper_probe",
        "    cls = classify(stdout, stderr)",
        "    cls = classify((stdout.splitlines() or [\"\"])[0], \"\")"),
    "probe timeout bound is three seconds": (
        HELPER_PROBE, "tests.test_helper_probe",
        "PROBE_TIMEOUT = 3",
        "PROBE_TIMEOUT = None"),
    "probe always passes the timeout kwarg": (
        HELPER_PROBE, "tests.test_helper_probe",
        "            capture_output=True, text=True, timeout=PROBE_TIMEOUT,",
        "            capture_output=True, text=True,"),
    "a helper that hangs after a valid line is not compatible": (
        HELPER_PROBE, "tests.test_helper_probe",
        "    if hung:\n        return \"incompatible\", HUNG",
        "    if False:\n        return \"incompatible\", HUNG"),
    "resume destination uses private state": (
        SEND, "tests.test_send",
        "    chat_id = destination(source.meta, state, platform)",
        "    chat_id = destination(source.meta, platform=platform)"),
    "empty media content is missing": (
        ROOT / "src" / "alb" / "media" / "store.py", "tests.test_media",
        "    if st.st_size == 0:\n        raise MediaError(\"asset missing\")",
        "    if False:\n        raise MediaError(\"asset missing\")"),
    "ready marker dir is fsynced": (
        ROOT / "src" / "alb" / "media" / "store.py", "tests.test_media",
        "    except FileExistsError:\n        pass\n    durable.fsync_dir(dest_dir)",
        "    except FileExistsError:\n        return"),
    "media is unavailable until ready after dir fsync": (
        ROOT / "src" / "alb" / "media" / "store.py", "tests.test_media",
        "    ready = path.parent / \".ready\"",
        "    ready = path"),
    "discard_staging refuses path-shaped update ids": (
        ROOT / "src" / "alb" / "media" / "store.py", "tests.test_media",
        "    key = _safe_update_id(update_id)\n    src = media_root(state) / \"staging\" / key",
        "    key = str(update_id)\n    src = media_root(state) / \"staging\" / key"),
    "grandfather refuses while a bridge holds the root": (
        CLI, "tests.test_media",
        "            with singleton.hold(root):\n"
        "                marked, skipped, failed = media_store.grandfather_ready(\n"
        "                    root / \"state\")",
        "            marked, skipped, failed = media_store.grandfather_ready(\n"
        "                    root / \"state\")"),
    "grandfather names the holding pid": (
        CLI, "tests.test_media",
        "            pid = singleton.running_pid(root)\n"
        "            who = (f\"pid {pid}\" if isinstance(pid, int) and pid > 0\n"
        "                   else \"unknown pid\")",
        "            pid = None\n"
        "            who = \"unknown pid\""),
    "unreadable media root is not empty grandfather success": (
        ROOT / "src" / "alb" / "media" / "store.py", "tests.test_media",
        "        letters = list(root.iterdir())\n    except OSError:\n        return marked, skipped, 1",
        "        letters = list(root.iterdir())\n    except OSError:\n        return marked, skipped, failed"),
    "unreadable media root is not zero pending": (
        ROOT / "src" / "alb" / "media" / "store.py", "tests.test_media",
        "        letters = list(root.iterdir())\n    except OSError:\n        return None",
        "        letters = list(root.iterdir())\n    except OSError:\n        return 0"),
    "transient photo download is not fetch-failed": (
        POLLER, "tests.test_media",
        "            if isinstance(exc, TransientFailure):\n                raise",
        "            if type(exc).__name__ == \"TransientFailure\":\n                raise"),
    "allowlist refuses a non-list chats value": (
        ALLOW, "tests.test_allowlist",
        "if not isinstance(chats, list) or not chats:", "if False:"),
    "allowlist rechecked at send": (
        SEND, "tests.test_send",
        "    # Re-checked at send: the allowlist is enforced at BOTH ends.\n"
        "    if not gate.allows(allowlist_path, chat_id):",
        "    # Re-checked at send: the allowlist is enforced at BOTH ends.\n"
        "    if False:"),
    "claim before send blocks replay": (
        SEND, "tests.test_send",
        "        raise AlreadyClaimed(f\"{reply_id}: already attempted\")",
        "        return path"),
    "ambiguous outcome dead-letters": (
        SEND, "tests.test_send",
        "        _dead_letter(state, claim.stem, letter_id, str(exc))", "        pass"),
    "ring carries no content": (
        NOTIFY, "tests.test_notifier",
        "    transport.deliver(surface, DOORBELL_LINE)",
        "    transport.deliver(surface, DOORBELL_LINE + store.resolve(inbox, letter_id).body)"),
    "a placeholder surface is refused": (
        BRIDGE, "tests.test_bridge",
        "    if surface and surface.lower().strip(\"<>\") in PLACEHOLDER_SURFACES:",
        "    if False:"),
    "a deny is counted for the operator": (
        POLL, "tests.test_poller",
        "        else:\n            result.denied += 1",
        "        else:\n            pass"),
    "a duplicate is not counted as a deny": (
        POLL, "tests.test_poller",
        "                result.duplicate += 1",
        "                result.denied += 1"),
    "setup writes a deny-all allowlist": (
        WIZARD, "tests.test_setup",
        '        telegram_chats, token = _chat_ids(\n'
        '            console, token, chat_id_reader, ask_again)',
        '        telegram_chats, token = _chat_ids(\n'
        '            console, token, chat_id_reader, ask_again)\n'
        '        telegram_chats = ["111"]'),
    "setup never overwrites an existing file": (
        WIZARD, "tests.test_setup",
        "    if allow_path.exists():", "    if False:"),
    "setup does not reach the network unless asked": (
        WIZARD, "tests.test_setup",
        '    if choice != "read" or reader is None:', "    if False:"),
    "setup asks for the token without echo": (
        WIZARD, "tests.test_setup",
        '    token = console.ask_secret("  token (not echoed): ").strip()',
        '    token = console.ask("  token: ").strip()'),
    "setup lists rex panes": (
        DISCOVER, "tests.test_setup_discover",
        '    for notifier in ("cmux", "tmux", "rex"):', '    for notifier in ("cmux", "tmux"):'),
    "setup asks rex for its panes": (
        DISCOVER, "tests.test_setup_discover",
        '    if notifier == "rex":\n        return _rex_blocks()', '    if False:\n        return _rex_blocks()'),
    "listing rex panes never starts a server": (
        DISCOVER, "tests.test_setup_discover",
        '["rex", "--autostart=false", *rest]', '["rex", *rest]'),
    "setup offers only full rex block ids": (
        DISCOVER, "tests.test_setup_discover",
        '            if isinstance(block_id, str) and _REX_BLOCK.fullmatch(block_id):',
        '            if isinstance(block_id, str):'),
    "a rex block id must have the full uuid layout": (
        DISCOVER, "tests.test_setup_discover",
        '[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")',
        '[0-9A-Fa-f-]{36}")'),
    "a rex block id must match whole, with nothing after it": (
        DISCOVER, "tests.test_setup_discover",
        '_REX_BLOCK.fullmatch(block_id)', '_REX_BLOCK.match(block_id)'),
    "a rex block entry of the wrong shape offers no panes": (
        DISCOVER, "tests.test_setup_discover",
        '            if not isinstance(block, dict):\n                return []',
        '            if not isinstance(block, dict):\n                continue'),
    "a rex pane label says what runs there": (
        DISCOVER, "tests.test_setup_discover",
        '                if running:\n                    label += f", running {running}"',
        '                if False:\n                    label += f", running {running}"'),
    "setup marks the rex pane it runs in": (
        DISCOVER, "tests.test_setup_discover",
        '                if block_id == own:', '                if False:'),
    "an odd rex program name is not shown": (
        DISCOVER, "tests.test_setup_discover",
        '    if isinstance(app, str) and _REX_APP.fullmatch(app):', '    if isinstance(app, str):'),
    "a pasted list line is read by its first word": (
        WIZARD, "tests.test_setup",
        '        surface = pasted[0]', '        surface = " ".join(pasted)'),
    "a missed pane paste is told to paste the pane id": (
        WIZARD, "tests.test_setup",
        '        if summary.get("panes_offered"):', '        if False:'),
    "setup refuses its own rex pane": (
        WIZARD, "tests.test_setup",
        '            if entry.get("id") == surface and entry.get("own"):',
        '            if False:'),
    "the pane list names setup's own line": (
        WIZARD, "tests.test_setup",
        '        if any(entry.get("own") for entry in panes):', '        if False:'),
    "the pane list names setup's own line only when there is one": (
        WIZARD, "tests.test_setup",
        '        if any(entry.get("own") for entry in panes):', '        if True:'),
    "the pane list points at the agent's program": (
        WIZARD, "tests.test_setup",
        '        if any(", running " in entry.get("label", "") for entry in panes):',
        '        if False:'),
    "the pane list points at a program only when one is shown": (
        WIZARD, "tests.test_setup",
        '        if any(", running " in entry.get("label", "") for entry in panes):',
        '        if True:'),
    "the pane list shows an example id": (
        WIZARD, "tests.test_setup",
        '        if example:', '        if False:'),
    "what to paste stands apart from the pane list": (
        WIZARD, "tests.test_setup",
        "            console.say(_shown(f\"  {entry['id']}  {tag}{entry.get('label', '')}\".rstrip()))\n"
        "        console.say()\n",
        "            console.say(_shown(f\"  {entry['id']}  {tag}{entry.get('label', '')}\".rstrip()))\n"),
    "setup's real start command runs the bridge here": (
        WIZARD, "tests.test_setup",
        '    starts_here = _starts_in_this_terminal(summary, born)\n',
        "    starts_here = _starts_in_this_terminal(summary, born) and ' --start ' not in f' {command} '\n"),
    "the bridge run here is the foreground command": (
        WIZARD, "tests.test_setup",
        '                start_here(_foreground(command))', '                start_here(command)'),
    "a failed start here prints the command that runs the bridge": (
        WIZARD, "tests.test_setup",
        '                console.say(f"  {_foreground(command)}")',
        '                console.say(f"  {command}")'),
    "rex and herdr are not told to use cmux": (
        WIZARD, "tests.test_setup",
        '        elif (summary.get("notifier") or "").strip().lower() in ("rex", "herdr"):',
        '        elif False:'),
    "a kept token-less config stops setup before any question": (
        WIZARD, "tests.test_setup",
        '    if odd or (env_file.exists() and not _saved_has_token(env_file)):', '    if odd:'),
    "a linked or odd config leaf stops setup before any question": (
        WIZARD, "tests.test_setup",
        '    odd = [leaf for leaf in (env_file, root / "allowlist.json") if _not_a_plain_file(leaf)]',
        '    odd = []'),
    "a dangling link is not a plain file": (
        WIZARD, "tests.test_setup",
        '        return not stat.S_ISREG(os.lstat(path).st_mode)',
        '        return not stat.S_ISREG(os.stat(path).st_mode)'),
    "a private file is only ever created new": (
        WIZARD, "tests.test_setup",
        '    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)',
        '    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC'),
    "a private file's mode is stated, not inherited": (
        WIZARD, "tests.test_setup",
        '        os.fchmod(handle.fileno(), FILE_MODE)\n', ''),
    "a blank token paste is asked again": (
        WIZARD, "tests.test_setup",
        '            if blanks >= _BLANK_TOKEN_TRIES:', '            if True:'),
    "blank token pastes stop after three": (
        WIZARD, "tests.test_setup",
        '_BLANK_TOKEN_TRIES = 3', '_BLANK_TOKEN_TRIES = 4'),
    "a blank token paste never writes a config": (
        WIZARD, "tests.test_setup",
        '                raise SetupError("no token arrived, so nothing was saved. Run setup again.")',
        '                return ""'),
    "the token check says it is running": (
        WIZARD, "tests.test_setup",
        '            console.say("  Checking the token with Telegram...")', '            pass'),
    "discovery flags setup's own rex pane": (
        DISCOVER, "tests.test_setup_discover",
        '                    entry["own"] = True', '                    entry["own"] = False'),
    "a failed rex call offers no panes": (
        DISCOVER, "tests.test_setup_discover",
        '    if result.returncode != 0:\n        return None', '    if False:\n        return None'),
    "an unreadable rex session list offers no panes": (
        DISCOVER, "tests.test_setup_discover",
        '    if not isinstance(sessions, list):\n        return []', '    if False:\n        return []'),
    "the chat id lookup sends no offset": (
        DISCOVER, "tests.test_setup_discover",
        '{"timeout": 0}', '{"timeout": 0, "offset": 1}'),
    "the chat id lookup returns chat not from": (
        DISCOVER, "tests.test_setup_discover",
        '        chat = message.get("chat") or {}',
        '        chat = message.get("from") or {}'),
    "a blank name does not join a seat": (
        WIZARD, "tests.test_setup",
        "    if not typed or not _SEAT_NAME.fullmatch(typed):",
        "    if False and not _SEAT_NAME.fullmatch(typed):"),
    "a name that is not a seat does not join": (
        WIZARD, "tests.test_setup",
        "    if typed not in seats:",
        "    if False:"),
    "a missing helper does not join the seat": (
        WIZARD, "tests.test_setup",
        "        if not join:\n            integrated = False",
        "        if False:\n            integrated = False"),
    "the outbound letter create is the claim": (
        OUTBOUND, "tests.test_outbound",
        "    except FileExistsError:\n        raise AlreadyClaimed",
        "    except FileExistsError:\n        pass\n    if False:\n        raise AlreadyClaimed"),
    "delivery events never overwrite": (
        OUTBOUND, "tests.test_outbound",
        "    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)\n    with os.fdopen(fd, \"w\", encoding=\"utf-8\") as handle:\n        json.dump(payload, handle)",
        "    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)\n    with os.fdopen(fd, \"w\", encoding=\"utf-8\") as handle:\n        json.dump(payload, handle)"),
    "in-flight reconciles ambiguous, never clean": (
        OUTBOUND, "tests.test_outbound",
        '        verdicts[d.name] = "ambiguous" if "sending" in events else "unsent"',
        '        verdicts[d.name] = "unsent"'),
    "reconcile walks the outbox for orphan claims": (
        OUTBOUND, "tests.test_outbound",
        '                verdicts[f.stem] = "unsent"',
        '                pass'),
    "the correspondent store is authoritative over the derivation": (
        OUTBOUND, "tests.test_outbound",
        "        if origin not in table:",
        "        if True:"),
    "the reply path is letter-first, not legacy": (
        SEND, "tests.test_send",
        "    out_id = outbound.compose(",
        "    return _send_legacy(sender, state, letter_id, chat_id, text)\n    out_id = outbound.compose("),
    "the platform message id lands in the sent event": (
        SEND, "tests.test_send",
        '    outbound.record_event(state, out_id, "sent",\n'
        '                          platform_message_id=str(platform_id))\n'
        "    # Both directions in the index",
        '    outbound.record_event(state, out_id, "sent")\n'
        "    # Both directions in the index"),
    "ambiguous still dead-letters on the letter-first path": (
        SEND, "tests.test_send",
        '        outbound.record_event(state, out_id, "ambiguous", detail=str(exc))\n        _dead_letter(state, out_id, letter_id, str(exc))',
        '        outbound.record_event(state, out_id, "ambiguous", detail=str(exc))'),
    "startup reconciliation dead-letters, once": (
        OUTBOUND, "tests.test_outbound",
        '        record_event(state, letter_id, "dead", detail="reconciled at restart")',
        '        pass'),
    "the index key is the full triple, never the bare id": (
        MSGINDEX, "tests.test_w2_identity_threading",
        '    return f"{platform}|{origin}|{message_id}"',
        '    return f"{platform}|{message_id}"'),
    "reply-to joins only a resolved stored target": (
        POLL, "tests.test_w2_identity_threading",
        "                if target_thread is not None:",
        "                if False:"),
    "ordinary messages root themselves, including slash-new": (
        POLL, "tests.test_w2_identity_threading",
        '                              extra["thread"] if reply_target else letter_id)',
        '                              extra["thread"])'),
    "search is exact substring, never everything": (
        RETRIEVAL, "tests.test_retrieval",
        "        if any(text in h for h in haystacks):",
        "        if True:"),
    "show refuses on anything but the exact id": (
        RETRIEVAL, "tests.test_retrieval",
        '        if r["id"] == letter_id:',
        '        if r["id"].startswith(letter_id[:8]):'),
    "the archive lists in publish order": (
        RETRIEVAL, "tests.test_retrieval",
        '    rows.sort(key=lambda r: (r["mtime"], r["id"]))',
        '    rows.sort(key=lambda r: r["id"], reverse=True)'),
    "deny still consumes the update": (
        POLL, "tests.test_poller",
        '        platform.ack(item["update_id"])\n\n    # Only after a poll',
        '        if result:\n            platform.ack(item["update_id"])\n\n    # Only after a poll'),
    "every completed poll writes a heartbeat": (
        POLL, "tests.test_poller",
        "    if health_path is not None:\n        _write_heartbeat(health_path)",
        "    if False:\n        _write_heartbeat(health_path)"),
    "unclassified failure dead-letters": (
        SEND, "tests.test_send",
        "        _dead_letter(state, claim.stem, letter_id,\n"
        '                     f"unclassified {type(exc).__name__}: {exc}")',
        "        pass"),
    "conflict maps to a yield": (
        TG, "tests.test_telegram_adapter",
        "                # Another consumer holds this token. Yield; never fight for it.\n"
        '                raise loop.PlatformConflict("another consumer holds this token") from None',
        "                # Another consumer holds this token. Yield; never fight for it.\n"
        "                pass"),
    "server error is ambiguous, not refused": (
        TG, "tests.test_telegram_adapter",
        "            if exc.code >= 500:", "            if False:"),
    "network failure is ambiguous": (
        TG, "tests.test_telegram_adapter",
        '            raise reply.AmbiguousOutcome(f"network failure: {exc}") from None',
        '            raise reply.DefiniteRefusal("network") from None'),
    "offset sent is last-acked plus one": (
        TG, "tests.test_telegram_adapter",
        'params["offset"] = self._acked + 1', 'params["offset"] = self._acked'),
    "ring payload must be a single line": (
        CMUX, "tests.test_cmux_adapter",
        'if "\\n" in line or "\\r" in line:', "if False:"),
    "ring addresses an explicit surface": (
        CMUX, "tests.test_cmux_adapter",
        '        if not surface:\n            raise ring.NoTargetSurface("no surface; refusing to guess a pane")',
        "        if False:\n            pass"),
    "config refuses a readable-by-others token file": (
        BRIDGE, "tests.test_bridge",
        "    if mode & (stat.S_IRGRP | stat.S_IROTH):", "    if False:"),
    "config refuses when a required setting is missing": (
        BRIDGE, "tests.test_bridge",
        "    if missing:", "    if False:"),
    "a batch rings once, not once per letter": (
        BRIDGE, "tests.test_bridge",
        "                    ring.notify(transport, surface, mail / \"inbox\", published[-1])",
        "                    for _p in published:\n                        ring.notify(transport, surface, mail / \"inbox\", _p)"),
    "a dead notifier never costs a letter": (
        BRIDGE, "tests.test_bridge",
        "            except Exception as exc:\n                reason = _ring_failure_reason(exc)",
        "            except ZeroDivisionError as exc:\n                reason = _ring_failure_reason(exc)"),
    "a single ring timeout does not latch failing": (
        BRIDGE, "tests.test_mail_root",
        "RING_ATTEMPTS = 3",
        "RING_ATTEMPTS = 1"),
    "caller timeout is unconfirmed, not surface-not-found": (
        BRIDGE, "tests.test_mail_root",
        "        return cls.reason or cls.status",
        '        return "surface not found"'),
    "the offset survives a restart": (
        TG, "tests.test_telegram_adapter",
        "            self._save_offset()", "            pass"),
    "a cycle transmits consumption to the platform": (
        BRIDGE, "tests.test_bridge",
        "    if confirm is not None:\n        confirm()", "    if False:\n        confirm()"),
    "non-message updates are consumed, not dropped": (
        TG, "tests.test_telegram_adapter",
        '"chat_id": str(message.get("chat", {}).get("id", "")) if message else "",',
        '"chat_id": str(message["chat"]["id"]),'),
    "ring failure is recorded, not merely swallowed": (
        BRIDGE, "tests.test_bridge",
        '                _record_ring(root, "failing", _with_earlier(reason, problem))',
        "                pass"),
    "a held ring that then fails is recorded": (
        BRIDGE, "tests.test_held_ring",
        '            _release_held(root)\n            _record_ring(root, "failing", _ring_failure_reason(exc))',
        '            _release_held(root)\n            pass'),
    "offset persists only after the platform accepts": (
        TG, "tests.test_telegram_adapter",
        "            self._save_offset()\n        except urllib.error.HTTPError as exc:",
        "        except urllib.error.HTTPError as exc:"),
    "a transient network failure is not fatal": (
        TG, "tests.test_telegram_adapter",
        "            raise FetchFailed(f\"getUpdates failed: HTTP {exc.code}\") from None\n"
        "        except OSError as exc:",
        "            raise FetchFailed(f\"getUpdates failed: HTTP {exc.code}\") from None\n"
        "        except ZeroDivisionError as exc:"),
    "one bridge per state directory": (
        ROOT / "src" / "alb" / "bridge" / "singleton.py", "tests.test_singleton",
        "        try:\n"
        "            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "        except OSError:\n"
        "            raise AlreadyRunning(",
        "        try:\n"
        "            pass\n"
        "        except OSError:\n"
        "            raise AlreadyRunning("),
    "the probe matches an executable, not a mention": (
        ROOT / "src" / "alb" / "doctor" / "checks.py", "tests.test_doctor_probe",
        "        head = argv_for_match[:2]", "        head = argv_for_match"),
    # The probe was wrong both ways at once: it announced relays holding
    # other bots, and could not see the one bridge that could actually
    # compete. Clearing is the property, and it must be earned by PROOF.
    "a different bot is not a competitor": (
        ROOT / "src" / "alb" / "doctor" / "checks.py", "tests.test_doctor_probe",
        "            elif theirs:\n",
        "            elif False:\n"),
    "an unreadable bot is unknown, never cleared": (
        ROOT / "src" / "alb" / "doctor" / "checks.py", "tests.test_doctor_probe",
        '        verdict = "unknown"',
        '        verdict = "different"'),
    # The config a process LOADED, not one inferred from a neighbouring flag.
    "the config a candidate loaded is the one that is read": (
        ROOT / "src" / "alb" / "doctor" / "checks.py", "tests.test_doctor_probe",
        '    named = _flag(argv, "--config")\n    if named:\n        return pathlib.Path(named)',
        '    named = None\n    if named:\n        return pathlib.Path(named)'),
    "the doctor names what it cannot prove": (
        ROOT / "src" / "alb" / "doctor" / "checks.py", "tests.test_doctor_probe",
        '    lines.append("  A consumer on ANOTHER MACHINE is not detectable from here.")',
        "    pass"),
    "canary refuses without an allowlisted target": (
        ROOT / "src" / "alb" / "canary" / "probe.py", "tests.test_canary",
        '        raise NoCanaryTarget("no allowlisted chat to send a canary to")',
        '        return "999"'),
    "canary goes through the real send path": (
        ROOT / "src" / "alb" / "canary" / "probe.py", "tests.test_canary",
        "        reply_id = reply.send_reply(", "        reply_id = 'faked'  # noqa\n        _unused = (reply.send_reply,) and ("),
    "canary fixtures never enter the inbox": (
        ROOT / "src" / "alb" / "canary" / "probe.py", "tests.test_canary",
        '    fixtures = root / "state" / "canary"', '    fixtures = root / "inbox"'),
    "the credential check is scoped to this tool": (
        ROOT / "src" / "alb" / "doctor" / "checks.py", "tests.test_doctor",
        "        key.upper().startswith(_OUR_PREFIX)\n        and any(",
        "        any("),
    "the probe finds an env-prefixed invocation": (
        ROOT / "src" / "alb" / "doctor" / "checks.py", "tests.test_doctor_probe",
        '        if argv and pathlib.PurePath(argv[0]).name == "env":',
        "        if False:"),
    "an undeliverable bridge is not reported as healthy": (
        ROOT / "src" / "alb" / "doctor" / "checks.py", "tests.test_doctor_probe",
        '        lines.append("*** NOTHING WILL BE DELIVERED ***")', "        pass"),
    "a missing allowlist means it cannot deliver": (
        ROOT / "src" / "alb" / "doctor" / "checks.py", "tests.test_doctor_probe",
        '    if not path.is_file():\n        return {"can_deliver": False,',
        '    if False:\n        return {"can_deliver": False,'),
    "letters carry the routing envelope": (
        ROOT / "src" / "alb" / "letter" / "store.py", "tests.test_envelope",
        '    if "id" in meta:\n        meta["id"] = letter_id',
        "    if False:\n        meta[\"id\"] = letter_id"),
    "the envelope precedes platform fields": (
        ROOT / "src" / "alb" / "letter" / "store.py", "tests.test_envelope",
        "    out = {k: meta[k] for k in ENVELOPE_ORDER if k in meta}", "    out = {}"),
    "the id timestamp is dashed for the shared parser": (
        ROOT / "src" / "alb" / "letter" / "store.py", "tests.test_envelope",
        'stamp = time.strftime("%Y-%m-%dT%H%M%S", published_at)',
        'stamp = time.strftime("%Y%m%dT%H%M%S", published_at)'),
    "publication time is UTC rather than host local": (
        SRC, "tests.test_publication_time",
        "    published_at = time.gmtime(time.time())",
        "    published_at = time.localtime(time.time())"),
    "published letter carries explicit sent metadata": (
        SRC, "tests.test_publication_time",
        '    meta["sent"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", published_at)',
        '    meta.pop("sent", None)'),
    "id and sent use the same clock snapshot": (
        SRC, "tests.test_publication_time",
        '    meta["sent"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", published_at)',
        '    meta["sent"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time()))'),
    "reply composition carries explicit sent metadata": (
        OUTBOUND, "tests.test_publication_time",
        '    meta["sent"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time()))',
        '    meta.pop("sent", None)'),
    "reply sent time is UTC rather than host local": (
        OUTBOUND, "tests.test_publication_time",
        '    meta["sent"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time()))',
        '    meta["sent"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.localtime(time.time()))'),
    "an empty value is a bare key": (
        ROOT / "src" / "alb" / "letter" / "store.py", "tests.test_envelope",
        'lines.append(f"{key}: {text}" if text else f"{key}:")',
        'lines.append(f"{key}: {text}")'),
    "it runs without a multiplexer": (
        BRIDGE, "tests.test_bridge",
        'REQUIRED = ("ALB_TOKEN",)', 'REQUIRED = ("ALB_TOKEN", "ALB_SURFACE")'),
    "a missing surface is recorded, not silent": (
        BRIDGE, "tests.test_bridge",
        "            _record_ring(root, \"disabled\",\n"
        "                         \"no ALB_SURFACE configured; mail lands, nothing rings\")",
        "            pass"),
    "the letter's NAME is made durable, not just its bytes": (
        ROOT / "src" / "alb" / "letter" / "store.py", "tests.test_letter",
        "        _fsync_dir(inbox)", "        pass"),
    "the claim's NAME is made durable": (
        SEND, "tests.test_send",
        "    _fsync_dir(path.parent)", "    pass"),
    "the dependency gate itself can fail": (
        ROOT / "scripts" / "deps_check.py", "tests.test_deps_gate",
        "        if deps:", "        if False:"),
    "a smuggled manifest is refused": (
        ROOT / "scripts" / "deps_check.py", "tests.test_deps_gate",
        "        if (ROOT / name).exists():", "        if False:"),
    "an unknown setting is refused, not ignored": (
        BRIDGE, "tests.test_bridge", "    if unknown:", "    if False:"),
    "a reply finds a letter that has been swept": (
        SEND, "tests.test_send",
        "    stored = None\n"
        "    for directory in (searched or [inbox]):",
        "    stored = None\n"
        "    for directory in [inbox]:"),
    "a reply resolves the destination the poller actually writes": (
        SEND, "tests.test_send",
        'DESTINATION_KEYS = ("telegram_chat_id", "chat_id")',
        'DESTINATION_KEYS = ("chat_id",)'),
    "a missing pyproject is refused": (
        ROOT / "scripts" / "deps_check.py", "tests.test_deps_gate",
        '        failures.append("pyproject.toml is missing: the package must be installable")',
        "        pass"),
    "the state layout is created private": (
        BRIDGE, "tests.test_permissions",
        "            path.chmod(DIR_MODE)", "            pass"),
    "state files are created private": (
        BRIDGE, "tests.test_permissions",
        "    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)",
        "    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)"),
    "an unsupported notifier is refused": (
        BRIDGE, "tests.test_bridge",
        "    if notifier not in NOTIFIERS:", "    if False:"),
    "the tmux payload is sent literally": (
        ROOT / "src" / "alb" / "adapters" / "tmux" / "transport.py",
        "tests.test_tmux_adapter",
        '_run([self._binary, "send-keys", "-t", surface, "-l", line])',
        '_run([self._binary, "send-keys", "-t", surface, line])'),
    "herdr is a selectable notifier": (
        BRIDGE, "tests.test_bridge",
        'NOTIFIERS = ("cmux", "tmux", "herdr", "rex")', 'NOTIFIERS = ("cmux", "tmux", "rex")'),
    "the herdr socket key is read": (
        BRIDGE, "tests.test_herdr_adapter",
        '"ALB_BUS_BINARY", "ALB_HERDR_SOCKET", "ALB_REX_SERVER")',
        '"ALB_BUS_BINARY", "ALB_REX_SERVER")'),
    "selecting herdr rings through herdr": (
        CLI, "tests.test_herdr_adapter",
        '    elif config.get("ALB_NOTIFIER") == "herdr":', '    elif False:'),
    "the herdr socket pins the server": (
        HERDR, "tests.test_herdr_adapter",
        'env = dict(os.environ, HERDR_SOCKET_PATH=self._socket)', 'env = None'),
    "pinning the herdr socket keeps the environment": (
        HERDR, "tests.test_herdr_adapter",
        'env = dict(os.environ, HERDR_SOCKET_PATH=self._socket)',
        'env = {"HERDR_SOCKET_PATH": self._socket}'),
    "a herdr refusal names its code": (
        HERDR, "tests.test_herdr_adapter",
        'raise HerdrRefused(code) from exc', 'pass'),
    "no herdr pane means no ring": (
        HERDR, "tests.test_herdr_adapter",
        'raise ring.NoTargetSurface("no herdr pane; refusing to guess")', 'pass'),
    "the herdr payload is one line": (
        HERDR, "tests.test_herdr_adapter",
        'if "\\n" in line or "\\r" in line:', 'if "\\n" in line:'),
    "the herdr ring cannot hang": (
        HERDR, "tests.test_notifier_bounds",
        'timeout=RING_TIMEOUT, env=env)', 'env=env)'),
    "rex is a selectable notifier": (
        BRIDGE, "tests.test_bridge",
        'NOTIFIERS = ("cmux", "tmux", "herdr", "rex")', 'NOTIFIERS = ("cmux", "tmux", "herdr")'),
    "the rex server key is read": (
        BRIDGE, "tests.test_rex_adapter",
        '"ALB_BUS_BINARY", "ALB_HERDR_SOCKET", "ALB_REX_SERVER")',
        '"ALB_BUS_BINARY", "ALB_HERDR_SOCKET")'),
    "selecting rex rings through rex": (
        CLI, "tests.test_rex_adapter",
        '    elif config.get("ALB_NOTIFIER") == "rex":', '    elif False:'),
    "a blocked rex agent is refused": (
        REX, "tests.test_rex_adapter",
        '            raise RexRefused(ring.AGENT_BLOCKED)', '            pass'),
    "a rex ring never starts a server": (
        REX, "tests.test_rex_adapter",
        'argv = [self._binary, "--autostart=false"]', 'argv = [self._binary]'),
    "a rex ring needs a full block id": (
        REX, "tests.test_rex_adapter",
        'if not surface.startswith("block:"):', 'if False:'),
    "an unreadable rex status fails closed": (
        REX, "tests.test_rex_adapter",
        '            raise RexRefused("status_unreadable") from exc', '            return False'),
    "the rex payload cannot be read as an option": (
        REX, "tests.test_rex_adapter",
        'self._call("send", "--submit", "-b", surface, "--", line)',
        'self._call("send", "--submit", "-b", surface, line)'),
    "the rex line and its Enter are one input": (
        REX, "tests.test_rex_adapter",
        'self._call("send", "--submit", "-b", surface, "--", line)',
        'self._call("send", "-b", surface, "--", line)'),
    "a ring refused at a question is held": (
        BRIDGE, "tests.test_held_ring",
        '                    _write_hold(root, held + [i for i in published if i not in held])',
        '                    pass'),
    "every letter refused at a question is kept, not only the newest": (
        BRIDGE, "tests.test_held_ring",
        'held + [i for i in published if i not in held]', 'list(published)'),
    "a held ring is marked under way before it rings": (
        BRIDGE, "tests.test_held_ring",
        '    _write_hold(root, letters, attempting=True)', '    pass'),
    "a new ring marks old holds under way first": (
        BRIDGE, "tests.test_held_ring",
        '                _write_hold(root, held, attempting=True)', '                pass'),
    "a ring under way at a crash is reported, never repeated": (
        BRIDGE, "tests.test_held_ring",
        '    elif attempting:\n        problem = UNCONFIRMED_HOLD',
        '    elif False:\n        problem = UNCONFIRMED_HOLD'),
    "an older held letter still gets its bell": (
        BRIDGE, "tests.test_held_ring",
        '            gone.append(letter_id)  # already read or filed; try an older one\n            continue',
        '            gone.append(letter_id)  # already read or filed; try an older one\n            break'),
    "a hold of the wrong shape is dropped": (
        BRIDGE, "tests.test_held_ring",
        '            or not all(isinstance(i, str) and i for i in letters)\n',
        '            or False\n'),
    "a hold flag must be a real boolean": (
        BRIDGE, "tests.test_held_ring",
        '            or not isinstance(attempting, bool)):', '            or False):'),
    "an unconfirmed hold is never carried into a new one": (
        BRIDGE, "tests.test_held_ring",
        '    return [], problem', '    return letters, problem'),
    "an earlier hold problem stays in the next ring's health": (
        BRIDGE, "tests.test_held_ring",
        '    return f"{reason} (earlier: {problem})" if problem else reason', '    return reason'),
    "a dropped hold is said": (
        BRIDGE, "tests.test_held_ring",
        '    _record_ring(root, "failing", problem)\n    _release_held(root)',
        '    _release_held(root)'),
    "a dropped hold is reported before it is removed": (
        BRIDGE, "tests.test_held_ring",
        '    _record_ring(root, "failing", problem)\n    _release_held(root)',
        '    _release_held(root)\n    _record_ring(root, "failing", problem)'),
    "a held ring is tried again": (
        BRIDGE, "tests.test_held_ring",
        '        _ring_held(transport, surface, root, mail)', '        pass'),
    "only a question holds a ring": (
        NOTIFY, "tests.test_held_ring",
        'return isinstance(exc, RingRefused) and str(exc) == AGENT_BLOCKED',
        'return isinstance(exc, RingRefused)'),
    "a held ring rings once": (
        BRIDGE, "tests.test_held_ring",
        "        _release_held(root)\n        _record_ring(root, \"ok\", \"typed into the agent's pane after its question\")",
        "        _record_ring(root, \"ok\", \"typed into the agent's pane after its question\")"),
    "held letters already read are not announced": (
        BRIDGE, "tests.test_held_ring",
        '    _release_held(root)\n    _record_ring(root, "ok", "held letters were all read before the ring")',
        '    _record_ring(root, "ok", "held letters were all read before the ring")'),
    "the rex ring cannot hang": (
        REX, "tests.test_notifier_bounds",
        '                          timeout=RING_TIMEOUT)', '                          )'),
    "the platform destination field takes precedence": (
        SEND, "tests.test_send",
        'DESTINATION_KEYS = ("telegram_chat_id", "chat_id")',
        'DESTINATION_KEYS = ("chat_id", "telegram_chat_id")'),
    "new letters carry no raw chat id": (
        POLLER, "tests.test_send",
        '            extra = {\n                "telegram_update_id": item["update_id"],\n            }',
        '            extra = {\n                "telegram_chat_id": chat_id,\n                "telegram_update_id": item["update_id"],\n            }'),
    "old-letter raw-id fallback preserved": (
        SEND, "tests.test_send",
        "    for field in DESTINATION_KEYS:\n        value = meta.get(field)\n        if value:\n            return value",
        "    if False:\n        return None"),
    "persistence does not move back into ack": (
        TG, "tests.test_offset_state_machine",
        "        if self._acked is None or update_id > self._acked:\n            self._acked = update_id",
        "        if self._acked is None or update_id > self._acked:\n            self._acked = update_id\n            self._save_offset()"),
    "a failed cycle does not claim liveness": (
        BRIDGE, "tests.test_offset_state_machine",
        '    loop._write_heartbeat(root / "state" / "health.json")', "    pass"),
    "the mailbox never receives private state": (
        BRIDGE, "tests.test_mail_root",
        '        (mail_root / name).mkdir(exist_ok=True)\n    return mail_root',
        "        (mail_root / name).mkdir(exist_ok=True)\n    prepare_root(mail_root)\n    return mail_root"),
    "a missing mailbox is refused, not invented": (
        BRIDGE, "tests.test_mail_root",
        "    if not mail_root.is_dir():", "    if False:"),
    "a mail root that is not the recipient's mailbox is refused": (
        BRIDGE, "tests.test_mail_root",
        "    if mail_root.name != recipient:", "    if False:"),
    "integrated mode rings through the letterbox helper": (
        BRIDGE, "tests.test_mail_root",
        '            _bus_ring(recipient, "info", published[-1], binary=bus_binary)',
        '            ring.notify(transport, surface, mail / "inbox", published[-1])'),
    "standalone keeps its own ring and store": (
        BRIDGE, "tests.test_mail_root",
        "    integrated = mail_root is not None and pathlib.Path(mail_root) != root",
        "    integrated = True"),
    "the ring outcome is parsed, not assumed from the exit code": (
        BRIDGE, "tests.test_mail_root",
        "        if cls.health == \"ok\":\n            return",
        "        if result.returncode == 0:\n            return"),
    "stderr is not an outcome": (
        BRIDGE, "tests.test_mail_root",
        '            result.stdout or "", result.stderr or "",\n'
        "            exit_code=result.returncode)",
        '            f"{result.stdout}\\n{result.stderr}", "",\n'
        "            exit_code=result.returncode)"),
    "the BINARY replies to letters where they live": (
        ROOT / "src" / "alb" / "cli.py", "tests.test_mail_root",
        '    mail = pathlib.Path(args.mail_root or config.get("ALB_MAIL_ROOT") or root)',
        "    mail = root"),
    "a rate limit is waited out, not died on": (
        TG, "tests.test_telegram_adapter",
        '            if exc.code == 429 or exc.code >= 500:\n'
        '                # The platform asking for time, or failing at its own gateway.\n'
        '                # Neither is a verdict about us and both clear on their own.\n'
        '                raise TransientFailure(f"getUpdates deferred: HTTP {exc.code}",\n'
        '                                       _retry_after(exc)) from None\n',
        ""),
    "a throttled send is not a refusal": (
        TG, "tests.test_telegram_adapter",
        '            if exc.code == 429:',
        "            if False:"),
    "the stated wait is a floor, not a suggestion": (
        CLI, "tests.test_poll_backoff",
        "            time.sleep(max(backoff, floor))",
        "            time.sleep(backoff)"),
    "the wait is read from where the platform puts it": (
        TG, "tests.test_telegram_adapter",
        "            payload = json.loads(raw.decode(\"utf-8\", \"replace\"))",
        "            payload = {}"),
    "a throttle survives a restart": (
        OUTBOUND, "tests.test_outbound",
        "        if events and events[-1] in DEFERRED:",
        "        if False:"),
    "resume refuses a letter that is not waiting": (
        SEND, "tests.test_send",
        '        raise NotDeferred(f"{out_id}: not waiting on a throttle")',
        "        pass"),
    "retyping a delivered reply never re-sends it": (
        CLI, "tests.test_resume_cli",
        '        if outbound.reconcile(state).get(out_id) != "throttled":\n'
        '            raise\n',
        ""),
    "resume finds a source letter that has been filed": (
        SEND, "tests.test_send",
        "    for directory in (searched or [inbox]):\n"
        "        try:\n"
        "            source = store.resolve(directory, source_id)\n"
        "            break\n"
        "        except store.NoSuchLetter:\n"
        "            continue\n",
        "    source = store.resolve(pathlib.Path(inbox), source_id)\n"),
    "event order is numeric, not alphabetical": (
        OUTBOUND, "tests.test_outbound",
        "    for path in sorted(d.iterdir(), key=_seq):",
        "    for path in sorted(d.iterdir()):"),
    "correspondent is salted not a chat fingerprint": (
        OUTBOUND, "tests.test_outbound",
        "    key = hashlib.sha256(salt + origin.encode()).hexdigest()[:16]",
        "    key = hashlib.sha256(origin.encode()).hexdigest()[:16]"),
    "stored correspondent value wins forever": (
        OUTBOUND, "tests.test_outbound",
        "        if origin not in table:",
        "        if True:"),
    "cached correspondent still requires dir fsync": (
        OUTBOUND, "tests.test_outbound",
        "        key = table[origin]\n        _fsync_dir(state)\n        return key",
        "        key = table[origin]\n        return key"),
    "publish writes every byte": (
        OUTBOUND, "tests.test_outbound",
        "        sent += n",
        "        sent = len(data)"),
    "unreadable salt is not rotated": (
        OUTBOUND, "tests.test_outbound",
        "    except SaltMalformed:\n        return _mint_salt(path)",
        "    except OSError:\n        return _mint_salt(path)"),
    "correspondent salt is owner-only": (
        OUTBOUND, "tests.test_outbound",
        "    os.replace(tmp, path)\n    os.chmod(path, 0o600)",
        "    os.replace(tmp, path)\n    os.chmod(path, 0o644)"),
    "a stray receipt file does not crash the startup pass": (
        OUTBOUND, "tests.test_send",
        "        if not event or _seq(path) < 0:\n            continue\n",
        ""),
    "only one resumer crosses the send boundary": (
        SEND, "tests.test_send",
        "            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)",
        "            pass"),
    "resume refuses text the letter does not carry": (
        SEND, "tests.test_send",
        "    if text is not None and text != letter.body:",
        "    if False:"),
    "resume validates the id before touching the filesystem": (
        SEND, "tests.test_send",
        "    store._check_id(out_id)\n",
        ""),
    "a failure reaches the log, not just the pane": (
        CLI, "tests.test_logging",
        '            handle.write(f"{stamp} {message}\\n")',
        "            pass"),
    "a broken log never stops the bridge": (
        CLI, "tests.test_logging",
        "    except Exception:  # noqa: BLE001 - see docstring; never fail while failing\n        pass",
        "    except Exception:\n        raise"),
    "a starting bridge does not read as a dead one": (
        CLI, "tests.test_poll_backoff",
        '    _loop._write_heartbeat(root / "state" / "health.json",\n'
        '                           state="starting", reason="starting")\n',
        ""),
    # Both halves of the wizard-versus-runtime contradiction. The first
    # pin makes integrated mode stop being its own ring; the second
    # restores the gate that then called the result "not an install".
    "integrated mode IS the ring": (
        WIZARD, "tests.test_setup",
        '    if integrated:\n'
        '        console.say()\n'
        '        console.say("A new message will be announced through the folder")',
        '    if False:\n'
        '        console.say()\n'
        '        console.say("A new message will be announced through the folder")'),
    "a helper ring is a ring": (
        WIZARD, "tests.test_setup",
        '    if summary.get("ring") not in RINGS:',
        '    if summary.get("ring") != "configured":'),
    # Both found on the first REAL install, by crossing a shell and by
    # meeting a deny-all allowlist - neither of which a fixture had done.
    "the started bridge is THIS installation": (
        WIZARD, "tests.test_setup",
        '    argv = [exe, _ISOLATED, "-m", "alb"]',
        '    argv = ["alb"]'),
    # The guarantee is the isolation, not merely the absolute path.
    "the launch is isolated, not only the probe": (
        WIZARD, "tests.test_resident_launch",
        '_ISOLATED = "-I"',
        '_ISOLATED = "-B"'),
    "the offer asks the builder rather than carrying its own literal": (
        WIZARD, "tests.test_setup",
        "    command = _resident_command(root) if command is _UNSET else command",
        '    command = f"alb --config {root}/bridge.env --root {root}"'),
    # Read the file that will be read, not the answers given this run.
    "the start warning reads the SAVED allowlist": (
        WIZARD, "tests.test_setup",
        '    summary["delivers"] = _allowlist_delivers(allow_path)',
        '    summary["delivers"] = bool(chats)'),
    # A clean environment, or the import question answers itself.
    # Reaching SOME alb is not reaching THIS one.
    "identity is checked, not mere importability": (
        WIZARD, "tests.test_resident_launch",
        "    if not _same_installation(origin):\n        return None",
        "    if origin is None:\n        return None"),
    # A gate and the advice beside it cannot have two definitions.
    "deliverability is the gate's own definition": (
        ALLOW, "tests.test_setup",
        "    return isinstance(chats, list) and bool(chats)",
        "    return bool(chats)"),
    "an empty allowlist does not start by default": (
        WIZARD, "tests.test_setup",
        '        default = "n"\n'
        '        prompt = "  start it anyway, with an empty allowlist? [y/N]"',
        '        default = "y"\n'
        '        prompt = "  start it anyway, with an empty allowlist? [y/N]"'),
    "a correct wait still says it is alive": (
        CLI, "tests.test_poll_backoff",
        '            _loop._write_heartbeat(\n'
        '                root / "state" / "health.json", state="degraded",\n'
        '                reason=_transient_reason(exc))\n',
        ""),
    "a health reason is a code, never the caller's text": (
        POLL, "tests.test_heartbeat_states",
        '            payload["reason"] = reason if reason in REASONS else "unknown"',
        '            payload["reason"] = reason'),
    "a waiting bridge is not restarted": (
        ROOT / "src" / "alb" / "watchdog" / "health.py", "tests.test_wake_check",
        '    allowance = ALLOWANCE.get(state, DEFAULT_ALLOWANCE)',
        "    allowance = DEFAULT_ALLOWANCE"),
    "absence is not death": (
        ROOT / "src" / "alb" / "watchdog" / "health.py", "tests.test_wake_check",
        '        return Verdict("unknown", "investigate",\n'
        '                       "no readable health file: the bridge may never have "',
        '        return Verdict("dead", "restart",\n'
        '                       "no readable health file: the bridge may never have "'),
    "a yielded bridge is never restarted": (
        ROOT / "src" / "alb" / "watchdog" / "health.py", "tests.test_wake_check",
        '    if allowance is None:',
        "    if False:"),
    "an unreadable state is investigated, never acted on": (
        ROOT / "src" / "alb" / "watchdog" / "health.py", "tests.test_wake_check",
        '    if state not in ALLOWANCE and state != "running":',
        "    if False:"),
    "a future timestamp is not freshness": (
        ROOT / "src" / "alb" / "watchdog" / "health.py", "tests.test_wake_check",
        "    if age < -CLOCK_SKEW_TOLERANCE:",
        "    if False:"),
    "the yield is recorded before the bridge leaves": (
        CLI, "tests.test_poll_backoff",
        '            _loop._write_heartbeat(root / "state" / "health.json",\n'
        '                                   state="yielded", reason="conflict")\n',
        ""),
    "the advice names only commands that exist": (
        CLI, "tests.test_check_command",
        '                  "running one first with `alb --stop --root <your root>`, "',
        '                  "running one first with `alb --halt`, "'),
    "a non-finite heartbeat is investigated, never a crash": (
        ROOT / "src" / "alb" / "watchdog" / "health.py", "tests.test_wake_check",
        "        if not math.isfinite(heartbeat):\n"
        '            raise ValueError("non-finite heartbeat")\n',
        ""),
    "a stop request names the run it was meant for": (
        ROOT / "src" / "alb" / "bridge" / "singleton.py", "tests.test_stop",
        '        return data.get("generation") == generation',
        "        return True"),
    "nothing running leaves no trap for the next bridge": (
        ROOT / "src" / "alb" / "bridge" / "singleton.py", "tests.test_stop",
        "    generation = current_generation(root)\n"
        "    if generation is None:\n"
        "        return None\n",
        "    generation = current_generation(root) or \"any\"\n"),
    "the holder mints a generation": (
        ROOT / "src" / "alb" / "bridge" / "singleton.py", "tests.test_stop",
        "        generation = secrets.token_hex(8)",
        '        generation = "fixed"'),
    "the bridge honours a stop request": (
        CLI, "tests.test_poll_backoff",
        "        if generation is not None and singleton.stop_requested(root, generation):",
        "        if False:"),
    "the stop remembers the generation it asked for": (
        CLI, "tests.test_stop",
        "        asked = singleton.request_stop(args.root)",
        "        singleton.request_stop(args.root)\n"
        "        asked = singleton.current_generation(args.root)"),
    "the two restart rituals name the same command": (
        CLI, "tests.test_check_command",
        '            print("action: restart the bridge in its own pane. Stop the "\n'
        '                  "running one first with `alb --stop --root <your root>`, "',
        '            print("action: restart the bridge in its own pane. Interrupt "\n'
        '                  "it with cmux send-key ctrl+c, "'),
    "honoured is proved, never inferred from absence": (
        CLI, "tests.test_stop",
        "                if _recorded_stand_down(args.root, requested_at, asked):",
        "                if True:"),
    "the env is parsed, not pattern-matched": (
        ROOT / "src" / "alb" / "setup" / "wizard.py", "tests.test_setup",
        "    config = _effective(env_path) if env_path_existed else {}",
        "    config = {}"),
    "an append never joins onto the previous value": (
        ROOT / "src" / "alb" / "setup" / "wizard.py", "tests.test_setup",
        '        if existing and not existing.endswith("\\n"):\n'
        '            handle.write("\\n")\n',
        ""),
    "configured means the runtime would find a ring": (
        ROOT / "src" / "alb" / "setup" / "wizard.py", "tests.test_setup",
        '    if not after.get("ALB_SURFACE"):\n'
        '        summary["ring"] = "not configured"',
        "    if False:\n        pass"),
    "a stand-down proves which run stood down": (
        CLI, "tests.test_stop",
        '                and data.get("generation") == generation\n',
        ""),
    "a retained surface keeps its own type": (
        ROOT / "src" / "alb" / "setup" / "wizard.py", "tests.test_setup",
        "    if notifier and not config.get(\"ALB_NOTIFIER\") and not retained_surface:",
        "    if notifier and not config.get(\"ALB_NOTIFIER\"):"),
    "an unreadable config stops persistence": (
        ROOT / "src" / "alb" / "setup" / "wizard.py", "tests.test_setup",
        "        raise UnreadableConfig(str(exc)) from None",
        "        return {}"),
    "the fallback does not claim a cause": (
        CLI, "tests.test_stop",
        '                print("the bridge is gone; consumption unconfirmed. It did not "',
        '                print("the bridge is gone. It ended for its own reasons. "'),
    "a ring cannot hang the bridge": (
        ROOT / "src" / "alb" / "adapters" / "cmux" / "transport.py", "tests.test_notifier_bounds",
        "    subprocess.run(argv, check=True, capture_output=True,\n"
        "                   timeout=RING_TIMEOUT)",
        "    subprocess.run(argv, check=True, capture_output=True)"),
    "silence is suspicion, not proof of death": (
        ROOT / "src" / "alb" / "watchdog" / "health.py", "tests.test_wake_check",
        '    return Verdict("unresponsive", "restart",',
        '    return Verdict("dead", "restart",'),
    "the ritual and the verdict use the same word": (
        ROOT / "src" / "alb" / "watchdog" / "health.py", "tests.test_check_command",
        '    return Verdict("unresponsive", "restart",',
        '    return Verdict("silent", "restart",'),
    "the tmux ring cannot hang either": (
        ROOT / "src" / "alb" / "adapters" / "tmux" / "transport.py", "tests.test_notifier_bounds",
        "    subprocess.run(argv, check=True, capture_output=True,\n"
        "                   timeout=RING_TIMEOUT)",
        "    subprocess.run(argv, check=True, capture_output=True)"),
    "no surface means no ring": (
        NOTIFY, "tests.test_notifier",
        '        raise NoTargetSurface("no registered surface; refusing to guess")',
        "        surface = \"GUESS\""),
    "a missing grant fails closed": (
        GRANT, "tests.test_grant",
        '        raise PolicyError("grant missing") from None  # unpublished',
        "        return {}"),
    "missing-on-use never mints a grant": (
        GRANT, "tests.test_grant",
        "    gid = _safe_id(grant_id)\n    grants_dir = _require_grants_dir(state)",
        "    gid = _safe_id(grant_id)\n"
        "    pathlib.Path(state).mkdir(parents=True, exist_ok=True)\n"
        '    (pathlib.Path(state) / "grants").mkdir(parents=True, exist_ok=True)\n'
        "    grants_dir = _require_grants_dir(state)"),
    "disabled grants cannot target": (
        GRANT, "tests.test_grant",
        '    if "enabled" not in grant or grant["enabled"] is not True:',
        "    if False:"),
    "grant files are owner-only": (
        GRANT, "tests.test_grant",
        "        os.chmod(dest, 0o600)",
        "        os.chmod(dest, 0o644)"),
    "malformed expiry is a policy error": (
        GRANT, "tests.test_grant",
        "        if not math.isfinite(until):\n            raise PolicyError(\"grant invalid\")",
        "        if False:\n            raise PolicyError(\"grant invalid\")"),
    "allowlisted is not granted": (
        GRANT, "tests.test_grant",
        '    if not found:\n        raise PolicyError("grant missing")',
        "    if not found:\n        return {\"enabled\": True,"
        " \"platform\": \"telegram\", \"chat_id\": \"fixture-chat\","
        " \"grant_id\": \"ab\" * 16, \"created\": 1, \"expiry\": None,"
        " \"binding_key\": binding_key(\"telegram\", \"fixture-chat\"), **POLICY}"),
    "enabled must be the boolean True": (
        GRANT, "tests.test_grant",
        '    if "enabled" not in grant or grant["enabled"] is not True:',
        '    if not grant.get("enabled"):'),
    "grant ids cannot traverse": (
        GRANT, "tests.test_grant",
        "    if not isinstance(grant_id, str) or not _GRANT_ID_RE.fullmatch(grant_id):",
        "    if not isinstance(grant_id, str) or not grant_id:"),
    "stale temp aliases are not followed": (
        GRANT, "tests.test_grant",
        "        _unlink_stale(tmp)",
        "        pass"),
    "partial files are exclusive": (
        GRANT, "tests.test_grant",
        "    claim_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW",
        "    claim_flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW"),
    "temp stage is exclusive": (
        GRANT, "tests.test_grant",
        "        fd = os.open(tmp, tmp_flags, 0o600)",
        "        fd = os.open(tmp, (tmp_flags & ~os.O_EXCL) | os.O_TRUNC, 0o600)"),
    "leftover ready is not reused": (
        GRANT, "tests.test_grant",
        '    raise PolicyError("grant create refused")  # leftover marker',
        "    return"),
    "marker lookup EIO is not absence": (
        GRANT, "tests.test_grant",
        "        if exc.errno == errno.ENOENT:\n            return True",
        "        if True:\n            return True"),
    "unreadable marker refuses (reader)": (
        GRANT, "tests.test_grant",
        "            if _confirmed_absent(ready):\n                continue",
        "            if True:\n                continue"),
    "cleanup only unlinks owned temp": (
        GRANT, "tests.test_grant",
        "        _cleanup_failed(tmp if tmp_owned else None, dest if exclusive else None,\n"
        "                        dest_claimed, ready if exclusive else None, ready_claimed)",
        "        _cleanup_failed(tmp, dest if exclusive else None,\n"
        "                        dest_claimed, ready if exclusive else None, ready_claimed)"),
    "partial stage names are unique": (
        GRANT, "tests.test_grant",
        '    tmp = grants_dir / f".{gid}.{os.getpid()}.{nonce}.partial"',
        '    tmp = grants_dir / f".{gid}.json.partial"'),
    "failed exclusive publish is unusable": (
        GRANT, "tests.test_grant",
        "    if dest is not None and dest_claimed:",
        "    if False:"),
    "unfinished publication is not authority": (
        GRANT, "tests.test_grant",
        "        rst = os.lstat(ready)  # completion marker, not the payload",
        '        rst = os.lstat(grants_dir / f"{gid}.json")  # completion marker, not the payload'),
    "route_ref is not a chat fingerprint": (
        INITIATE_SEND, "tests.test_initiate",
        '                route_ref=ids.route_ref(grant["grant_id"], grant["binding_key"]),',
        '                route_ref=grant["binding_key"],'),
    "terminal receipt repairs live reservation": (
        INITIATE_SEND, "tests.test_initiate",
        "        _repair_live_reservation(state, rec, existing)",
        "        pass"),
    "sending without terminal is ambiguous": (
        INITIATE_SEND, "tests.test_initiate",
        '            if _unresolved_sending(state, oid):\n                _settle(state, existing, "ambiguous",',
        '            if False:\n                _settle(state, existing, "ambiguous",'),
    "staged photo hash is verified": (
        INITIATE_SEND, "tests.test_media",
        "        if photo is None or hashlib.sha256(photo).hexdigest() != photo_hash:",
        "        if False:"),
    "latest sending is unresolved": (
        INITIATE_SEND, "tests.test_initiate",
        '    return events[-1] == "sending"',
        '    return "sending" in events and "throttled" not in events'),
    "resume requires a matching claim": (
        INITIATE_SEND, "tests.test_initiate",
        '                _require_claim(outbox, existing, grant, text=text, reason=reason,\n                               seat=seat, intent_id=intent_id,\n                               photo_hash=photo_hash)',
        '                pass'),
    "msgindex writers take an exclusive flock": (
        MSGINDEX, "tests.test_msgindex",
        "        fcntl.flock(fd, fcntl.LOCK_EX)",
        "        pass"),
    "msgindex write uses a unique temp": (
        MSGINDEX, "tests.test_msgindex",
        '    tmp = path.parent / f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.partial"',
        '    tmp = pathlib.Path(f"{path}.tmp")'),
    "grant validate checks binding identity": (
        GRANT, "tests.test_grant",
        "    if grant.get(\"binding_key\") != binding_key(platform, chat_id):\n"
        "        raise PolicyError(\"grant invalid\")",
        "    if False:\n        raise PolicyError(\"grant invalid\")"),
    "token file must be mode 600": (
        WIZARD, "tests.test_setup",
        "        if st2.st_mode & 0o077:\n            raise SetupError(\"token file must be mode 600\")",
        "        if False:\n            raise SetupError(\"token file must be mode 600\")"),
    "check shows ring-health age": (
        CLI, "tests.test_check_command",
        "        print(f\"ring: {ring}\")",
        "        pass"),
    "reply photo preflights before claim": (
        SEND, "tests.test_media",
        "        photo_bytes = attach.read_allowed(state, photo_path)",
        "        photo_bytes = pathlib.Path(photo_path).read_bytes()"),
    "empty token file is kept": (
        WIZARD, "tests.test_setup",
        "    if not token:\n        raise SetupError(\"token file empty\")",
        "    if False:\n        raise SetupError(\"token file empty\")"),
    "token file may not contain whitespace": (
        WIZARD, "tests.test_setup",
        "    if any(ch.isspace() for ch in token):\n        raise SetupError(\"token file refused\")",
        "    if False:\n        raise SetupError(\"token file refused\")"),
    "hourly limit comparison is inclusive": (
        BUDGET, "tests.test_initiate",
        "    if used_hour >= per_hour:",
        "    if used_hour > per_hour:"),
    "daily limit comparison is inclusive": (
        BUDGET, "tests.test_initiate",
        "    if used_day >= per_day:",
        "    if used_day > per_day:"),
    "queued limit comparison is inclusive": (
        BUDGET, "tests.test_initiate",
        "    if active_q >= max_queued:",
        "    if active_q > max_queued:"),
    "grant overrides are not clamped to POLICY": (
        GRANT, "tests.test_grant",
        "        out[key] = value",
        "        out[key] = min(value, POLICY[key]) if isinstance(value, int) else value"),
    "hard link inside an attach root is sendable": (
        ATTACH, "tests.test_media",
        "    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):\n"
        "        raise store.MediaError(\"photo path refused\")",
        "    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:\n"
        "        raise store.MediaError(\"photo path refused\")"),
    "fstat identity checked": (
        WIZARD, "tests.test_setup",
        "        if (st2.st_dev, st2.st_ino) != (st.st_dev, st.st_ino):\n"
        "            raise SetupError(\"token file refused\")",
        "        if False:\n"
        "            raise SetupError(\"token file refused\")"),
    "slack acks only in confirm": (
        SLACK, "tests.test_slack_inbound",
        "        items = list(self._queue)\n"
        "        self._queue.clear()\n"
        "        self._inflight = list(items)\n"
        "        return items",
        "        items = list(self._queue)\n"
        "        self._queue.clear()\n"
        "        self._inflight = list(items)\n"
        "        for _envelopes in self._envelopes.values():\n"
        "            for _envelope in _envelopes:\n"
        "                self._ws.send_text(json.dumps({\"envelope_id\": _envelope}))\n"
        "        return items"),
    "slack marker persisted only in confirm": (
        SLACK, "tests.test_slack_catchup",
        "            self._read_live()\n",
        "            self._read_live()\n"
        "            self._persist_markers()\n"),
    "failed catch-up freezes its marker": (
        SLACK, "tests.test_slack_catchup",
        '            if mark["conv"] in self._pending:\n                held.append(mark)',
        "            if False:\n                held.append(mark)"),
    "unread conversations stay pending": (
        SLACK, "tests.test_slack_catchup",
        "        for conv in watched:\n"
        "            self._pending.add(conv)\n"
        "        for conv in watched:\n"
        "            self._read_conversation(conv)\n",
        "        for conv in watched:\n"
        "            self._read_conversation(conv)\n"),
    "catch-up rate limit still returns a live event": (
        SLACK, "tests.test_slack_catchup",
        "            except TransientFailure as exc:\n"
        "                deferred = exc\n",
        "            except TransientFailure as exc:\n"
        "                raise\n"),
    "slack letter before ack": (
        BRIDGE, "tests.test_slack_poller",
        "    published = loop.Cycle()\n",
        "    confirm = getattr(platform, \"confirm\", None)\n"
        "    if confirm is not None:\n"
        "        confirm()\n"
        "    published = loop.Cycle()\n"),
    "slack bookkeeping is dropped after confirm": (
        SLACK, "tests.test_slack_inbound",
        "        for update_id in acked:\n"
        "            self._marks.pop(update_id, None)\n"
        "        self._dropped_marks.clear()\n"
        "        self._file_urls.clear()\n",
        ""),
    "unreadable slack response is transient": (
        SLACK, "tests.test_slack_inbound",
        "        except ValueError:\n"
        "            raise TransientFailure(\"network: slack unreadable response\") from None\n"
        "        except web.HttpError as exc:\n",
        "        except web.HttpError as exc:\n"),
    "unreadable files.info is transient": (
        SLACK, "tests.test_slack_inbound",
        "        except ValueError:\n"
        "            raise TransientFailure(\"network: slack unreadable response\") from None\n"
        "        if not isinstance(body, dict) or body.get(\"ok\") is False:\n",
        "        if not isinstance(body, dict) or body.get(\"ok\") is False:\n"),
    "file download stops at the size limit": (
        SLACK_WEB, "tests.test_slack_web",
        "min(64 * 1024, max_bytes + 1 - total)",
        "min(64 * 1024, max_bytes + 10 ** 9 - total)"),
    "partial frame timeout is not retried": (
        SOCKET, "tests.test_slack_websocket",
        "            chunk = self.sock.recv(count - len(self.buf))\n"
        "            if not chunk:\n",
        "            try:\n"
        "                chunk = self.sock.recv(count - len(self.buf))\n"
        "            except socket.timeout:\n"
        "                if self.buf:\n"
        "                    continue\n"
        "                raise\n"
        "            if not chunk:\n"),
    "reassembled message stays within one frame": (
        SOCKET, "tests.test_slack_websocket",
        "            if pending + size > MAX_MESSAGE:\n",
        "            if pending + size > MAX_MESSAGE + MAX_MESSAGE:\n"),
    "fragment count is bounded": (
        SOCKET, "tests.test_slack_websocket",
        "            if len(self._parts) > MAX_FRAGMENTS:\n",
        "            if len(self._parts) > MAX_FRAGMENTS + 10 ** 9:\n"),
    "control frames are final and small": (
        SOCKET, "tests.test_slack_websocket",
        "        if opcode >= 0x8 and (not fin or size > 125):\n"
        "            raise WebSocketError(\"control frame refused\")\n",
        ""),
    "reserved bits are refused": (
        SOCKET, "tests.test_slack_websocket",
        "        if first & 0x70:\n"
        "            raise WebSocketError(\"reserved bits set\")\n",
        ""),
    "a server frame is unmasked": (
        SOCKET, "tests.test_slack_websocket",
        "        if second & 0x80:\n"
        "            raise WebSocketError(\"server frame is masked\")\n",
        ""),
    "a data frame cannot interrupt a message": (
        SOCKET, "tests.test_slack_websocket",
        "            if opcode in (0x1, 0x2) and self._parts:\n"
        "                self._parts = []\n"
        "                raise WebSocketError(\"message already started\")\n",
        ""),
    "a continuation needs a message": (
        SOCKET, "tests.test_slack_websocket",
        "            if opcode == 0x0 and not self._parts:\n"
        "                raise WebSocketError(\"continuation without a message\")\n",
        ""),
    "a slow frame cannot outlive its deadline": (
        SOCKET, "tests.test_slack_websocket",
        "            self._honor_deadline()\n",
        ""),
    "the poll passes its deadline to recv": (
        SLACK, "tests.test_slack_websocket",
        "        if isinstance(self._ws, websocket.WebSocket):\n"
        "            return self._ws.recv(deadline, self._clock)\n",
        ""),
    "a progressing partial frame is not a silent socket": (
        SLACK, "tests.test_slack_websocket",
        "                        and received > received_at_start):\n"
        "                    self._saw_frame = True\n",
        "                        and received > received_at_start):\n"
        "                    pass\n"),
    # --- Discord inbound -------------------------------------------------
    "discord refuses an app token": (
        BRIDGE, "tests.test_discord_config",
        "        if app_token:\n"
        "            raise ConfigError(\n"
        "                \"ALB_APP_TOKEN is set on a discord bridge, where nothing \"\n",
        "        if False:\n"
        "            raise ConfigError(\n"
        "                \"ALB_APP_TOKEN is set on a discord bridge, where nothing \"\n"),
    "discord refuses a foreign token shape": (
        BRIDGE, "tests.test_discord_config",
        "        kind = _other_platform_token(config.get(\"ALB_TOKEN\", \"\"))\n"
        "        if kind:\n",
        "        kind = _other_platform_token(config.get(\"ALB_TOKEN\", \"\"))\n"
        "        if False:\n"),
    "recv clock defaults to monotonic": (
        SOCKET, "tests.test_discord_config",
        "        self._clock = time.monotonic if clock is None else clock\n",
        "        self._clock = clock\n"),
    "discord redirects are refused": (
        DISCORD_REST, "tests.test_discord_rest",
        "    if status in (301, 302, 303, 307, 308):\n"
        "        raise ValueError(\"redirect refused\")\n",
        "    if False:\n"
        "        raise ValueError(\"redirect refused\")\n"),
    "discord cdn gets no authorization": (
        DISCORD_REST, "tests.test_discord_rest",
        "    request = urllib.request.Request(url, method=\"GET\")\n",
        "    request = urllib.request.Request(url, method=\"GET\")\n"
        "    request.add_header(\"Authorization\", \"Bot injected\")\n"),
    "discord errors omit the response body": (
        DISCORD_REST, "tests.test_discord_rest",
        "        raise ValueError(\"discord response is not json\") from None\n",
        "        raise ValueError(bytes(payload).decode(\"utf-8\", \"replace\")) from None\n"),
    "a guild message must mention the bot": (
        DISCORD_EVENTS, "tests.test_discord_events",
        "    if not direct and not _mentioned(message, content, bot_user):\n"
        "        return None\n",
        "    if False:\n"
        "        return None\n"),
    "the bot mention is removed from the text": (
        DISCORD_EVENTS, "tests.test_discord_events",
        "    text = content.replace(f\"<@{bot_user}>\", \"\").replace("
        "f\"<@!{bot_user}>\", \"\").strip()\n",
        "    text = content.strip()\n"),
    "discord markers persist only in confirm": (
        DISCORD_API, "tests.test_discord_gateway",
        "        self._advance_markers(acked)\n"
        "        self._persist_markers()\n",
        "        self._advance_markers(acked)\n"),
    "heartbeat ACK required for liveness": (
        DISCORD_API, "tests.test_discord_gateway",
        "            if not self._queue and not self._ack_is_fresh():\n",
        "            if False and not self._queue and not self._ack_is_fresh():\n"),
    "fatal close is not transient": (
        DISCORD_API, "tests.test_discord_gateway",
        "            raise FetchFailed(f\"discord refused: {reason}\")\n",
        "            raise TransientFailure(f\"discord refused: {reason}\")\n"),
    "failed read freezes its marker": (
        DISCORD_API, "tests.test_discord_catchup",
        "        self._pending.add(channel)\n",
        "        self._pending.discard(channel)\n"),
    "first run window": (
        DISCORD_API, "tests.test_discord_catchup",
        "self._clock() - self.FIRST_RUN_WINDOW",
        "self._clock() - 0"),
    "discord update ids can be staged": (
        MEDIA, "tests.test_discord_poller",
        "^discord:[0-9]+:[0-9]+$",
        "^discord:refused$"),
    "resume knows the bot without READY": (
        DISCORD_API, "tests.test_discord_fixes",
        "self._bot_user = bot_user_from_token(token)",
        "self._bot_user = None"),
    "history rows take the channel guild": (
        DISCORD_API, "tests.test_discord_fixes",
        "        stamped[\"guild_id\"] = guild\n",
        "        stamped[\"guild_id\"] = \"\"\n"),
    "only thread types have a thread parent": (
        DISCORD_API, "tests.test_discord_fixes",
        "        if record.get(\"type\") not in (10, 11, 12):\n",
        "        if False and record.get(\"type\") not in (10, 11, 12):\n"),
    "catch-up is not every poll": (
        DISCORD_API, "tests.test_discord_fixes",
        "        if not full:\n",
        "        if False:\n"),
    "unresolved thread lookup is not a denial": (
        DISCORD_API, "tests.test_discord_hold",
        "            if self._remember_unresolved(channel, message_id):\n",
        "            if False and self._remember_unresolved(channel, message_id):\n"),
    "a rate limit holds channels not yet read": (
        DISCORD_API, "tests.test_discord_hold",
        "        self._pending.update(channels)\n",
        "        self._pending.clear()\n"),
    "gateway identifies share one attempt budget": (
        DISCORD_API, "tests.test_discord_hold",
        "        if self._connect_attempts > self.CONNECT_ATTEMPTS:\n",
        "        if False and self._connect_attempts > self.CONNECT_ATTEMPTS:\n"),
    "a spent session budget does not identify": (
        DISCORD_API, "tests.test_discord_hold",
        "        raise TransientFailure(\"discord deferred: session start limit\", retry)\n",
        "        return\n"),
    "a lapsed heartbeat is not a live cycle": (
        DISCORD_API, "tests.test_discord_hold",
        "        return self._monotonic() > self._heartbeat_due + self._heartbeat_interval\n",
        "        return False\n"),
    "identifies wait out one shared start window": (
        DISCORD_API, "tests.test_discord_hold",
        "        while self._next_identify is not None and now < self._next_identify:\n",
        "        while False and self._next_identify is not None and now < self._next_identify:\n"),
    "the identify window counts from the identify": (
        DISCORD_API, "tests.test_discord_hold",
        "        self._take_identify_slot(info)\n        self._send({\"op\": 2, \"d\": {\n",
        "        self._send({\"op\": 2, \"d\": {\n"),
    "a global rate limit holds every discord route": (
        DISCORD_API, "tests.test_discord_hold",
        "        if blocked is not None and now < blocked:\n            failure = TransientFailure(\"discord deferred: global rate limit\",\n",
        "        if False:\n            failure = TransientFailure(\"discord deferred: global rate limit\",\n"),
    "every discord route waits out its own rate limit": (
        DISCORD_API, "tests.test_discord_hold",
        "        if until is not None and now < until:\n            raise TransientFailure(\"discord deferred: rate limit\", until - now)\n",
        "        if False:\n            raise TransientFailure(\"discord deferred: rate limit\", until - now)\n"),
    "a discord history rate limit is waited out": (
        DISCORD_API, "tests.test_discord_hold",
        "        if self._history_waiting(channel):\n",
        "        if False:\n"),
    "a rest wait does not stop the discord gateway": (
        DISCORD_API, "tests.test_discord_hold",
        "            if deferred is not None and not self._queue and self._ws is None:\n",
        "            if deferred is not None and not self._queue:\n"),
    "a late heartbeat stays lapsed": (
        DISCORD_API, "tests.test_discord_hold",
        "        if now > self._heartbeat_due + self._heartbeat_interval:\n",
        "        if False and now > self._heartbeat_due + self._heartbeat_interval:\n"),
    # --- Documents through the bridge (Telegram) -------------------------
    "a document's type comes from its bytes": (
        INSPECT, "tests.test_media",
        '        raise MediaError("unsupported document type")\n',
        "        return PDF\n"),
    "an image file is not held to the photo cap": (
        INSPECT, "tests.test_media",
        "    # document limit allows, as the wrong type.\n"
        "    media_type = _image_type(data)\n",
        "    # document limit allows, as the wrong type.\n"
        "    media_type = _image_type(data) if len(data) <= MAX_BYTES else None\n"),
    "a document that cannot be saved is not acked": (
        POLL, "tests.test_media",
        "        return _join_marker(body, _NOT_CARRIED_TYPE), {}\n    return body, {",
        "        return _join_marker(body, _NOT_CARRIED_TYPE), {}\n"
        "    except OSError:\n"
        '        return _join_marker(body, "[document unavailable]"), {}\n'
        "    return body, {"),
    "a photo that cannot be saved is not acked": (
        POLL, "tests.test_media",
        "        except media_inspect.MediaError:\n"
        '            extra["media_status"] = "fetch-failed"\n',
        "        except (media_inspect.MediaError, OSError):\n"
        '            extra["media_status"] = "fetch-failed"\n'),
    "a file not placed is not acked": (
        POLL, "tests.test_bridge",
        "                    media_store.promote(state, item[\"update_id\"], letter_id,\n"
        "                                        extra[\"media_asset_id\"])\n",
        "                    try:\n"
        "                        media_store.promote(state, item[\"update_id\"], letter_id,\n"
        "                                            extra[\"media_asset_id\"])\n"
        "                    except (media_store.MediaError, OSError):\n"
        "                        pass\n"),
    "dedup recovers the stored letter asset": (
        POLLER, "tests.test_media",
        "    try:\n        media_store.promote(state, update_id, letter_id, advertised)\n",
        "    try:\n        pass\n"),
    "a failed retry keeps the staged copy": (
        POLL, "tests.test_media",
        "    except media_store.MediaError:\n        return False\n    return True\n",
        "    except (media_store.MediaError, OSError):\n        return False\n    return True\n"),
    "nothing placed is consumed": (
        POLL, "tests.test_media",
        "                        result.media_lost += 1\n",
        "                        raise media_store.MediaError(\"held\")\n"),
    "a file not placed keeps its staging": (
        POLL, "tests.test_media",
        "                    else:\n"
        "                        media_store.discard_staging(state, item[\"update_id\"])\n",
        "                    media_store.discard_staging(state, item[\"update_id\"])\n"),
    "a lost file is counted": (
        POLL, "tests.test_media",
        "        result.media_lost += 1\n",
        "        pass\n"),
    "a lost file is reported": (
        CLI, "tests.test_cycle_report",
        "    if lost:\n",
        "    if False:\n"),
    "an animation is not downloaded as a document": (
        TG, "tests.test_telegram_adapter",
        '    if message.get("animation"):\n        return "animation"\n',
        ""),
    "a PDF is known by its first bytes only": (
        INSPECT, "tests.test_media",
        '    if data.startswith(b"%PDF-"):\n',
        '    if b"%PDF-" in data:\n'),
    "a document over the limit is refused by its bytes": (
        INSPECT, "tests.test_media",
        "    if len(data) > MAX_DOCUMENT_BYTES:\n",
        "    if False:\n"),
    "a kept document name is plain in full": (
        INSPECT, "tests.test_media",
        "_PLAIN_NAME.fullmatch(name)",
        "_PLAIN_NAME.match(name)"),
    "a kept document name has no double dot": (
        INSPECT, "tests.test_media",
        ' and ".." not in name\n',
        "\n"),
    "a kept document name ends in its type's extension": (
        INSPECT, "tests.test_media",
        "            and name.lower().endswith(extensions)):\n",
        "            and True):\n"),
    "the store checks a document as a document": (
        MEDIA, "tests.test_media",
        "        media_type = inspect.detect_document(data)\n",
        "        media_type = inspect.detect(data)\n"),
    "a declared size over the limit is never downloaded": (
        POLL, "tests.test_media",
        "    if isinstance(size, int) and size > media_inspect.MAX_DOCUMENT_BYTES:\n",
        "    if False:\n"),
    "a retryable document failure is not acked": (
        POLL, "tests.test_media",
        "    except TransientFailure:\n        raise\n    except media_inspect.DocumentTooLarge:\n",
        "    except media_inspect.DocumentTooLarge:\n"),
    "Telegram's file size stops an over-limit download": (
        TG, "tests.test_telegram_adapter",
        "        if isinstance(declared, int) and declared > limit:\n",
        "        if False:\n"),
    "a download stream is capped": (
        TG, "tests.test_telegram_adapter",
        "                    if total > limit:\n",
        "                    if False:\n"),
    "a downloaded document passes the document check": (
        TG, "tests.test_telegram_adapter",
        "        media_inspect.detect_document(data)\n        return data\n",
        "        return data\n"),
    "a photo keeps the photo cap": (
        TG, "tests.test_telegram_adapter",
        'data = self._download(file_id, "photo", media_inspect.MAX_BYTES,',
        'data = self._download(file_id, "photo", media_inspect.MAX_DOCUMENT_BYTES,'),
    "a stopped bridge is not reported ok": (
        ROOT / "src" / "alb" / "watchdog" / "health.py", "tests.test_watchdog",
        '    if data.get("state") == "yielded":\n',
        '    if False:\n'),
    "a requested stop is not called a token conflict": (
        ROOT / "src" / "alb" / "watchdog" / "health.py", "tests.test_wake_check",
        '        if data.get("reason") == "requested":\n'
        '            return Verdict(state, "investigate",\n',
        '        if False:\n'
        '            return Verdict(state, "investigate",\n'),
    "a stopped bridge is not called running": (
        CLI, "tests.test_check_command",
        '        ran = "last ran" if bridge.state == "stopped" else "running"\n',
        '        ran = "running"\n'),
    "a bridge that stood down is not said to have never run": (
        CLI, "tests.test_check_command",
        '            if v.state == "yielded":\n'
        '                # It wrote its own stand-down',
        '            if False:\n'
        '                # It wrote its own stand-down'),
    "a placed file leaves no empty staging folder": (
        MEDIA, "tests.test_media",
        "            os.rmdir(src_root)\n",
        "            pass\n"),
    "a reply to a file whose placing failed still threads": (
        POLL, "tests.test_media",
        "                result.published += 1\n"
        "                if message_id:\n",
        "                result.published += 1\n"
        "                if extra.get(\"media_asset_id\"):\n"
        "                    media_store.promote(state, item[\"update_id\"], letter_id,\n"
        "                                        extra[\"media_asset_id\"])\n"
        "                if message_id:\n"),
    "names from outside reach the screen without control characters": (
        WIZARD, "tests.test_setup",
        '    return "".join(c if c.isprintable() else "?" for c in line)\n',
        "    return line\n"),
}

MUTATIONS = {
    "two-fence required": (
        'if len(parts) < 3 or parts[0] != "":', "if False:"),
    "path-shaped identifier refused": (
        "if not isinstance(letter_id, str) or not _SAFE_ID.match(letter_id):",
        "if False:"),
    "exact resolution, no substring match": (
        "    if not path.is_file():\n"
        '        raise NoSuchLetter(f"{letter_id}: no letter with this exact id")',
        '    if not path.is_file():\n'
        '        _m = sorted(pathlib.Path(inbox).glob(f"{letter_id}*.md"))\n'
        "        if _m:\n"
        "            path = _m[0]\n"
        "        else:\n"
        '            raise NoSuchLetter(f"{letter_id}: no letter with this exact id")'),
    "atomic publish via temp + hardlink": (
        "        os.link(temp, dest)",
        '        dest.write_text(_serialise(meta, body), encoding="utf-8")'),
    "ledger recorded AFTER the letter": (
        "    letter_id = publish(inbox, body, meta, update_id=key)\n"
        "    # Keep the raw key beside the qualified key in this platform's private\n"
        "    # ledger so a normal rollback to an older Bridge will not republish it.\n"
        "    _record_delivered(ledger, delivered, ledger_keys, cap)",
        "    _record_delivered(ledger, delivered, ledger_keys, cap)\n"
        "    letter_id = publish(inbox, body, meta, update_id=key)"),
    "durable update lookup closes the crash window": (
        "    if find_by_update(raw, searched, platform=platform) is not None:", "    if False:"),
    "token match is VERIFIED, never trusted": (
        '                if str(fields.get("source_id", "")) != raw:\n'
        "                    continue",
        "                if False:\n                    continue"),
    "the letter records its own update id": (
        '    meta["source_id"] = raw', "    pass"),
    "the letter records its source platform": (
        "        meta[\"source_platform\"] = platform", "        pass"),
}


def _git_status(root):
    result = subprocess.run(
        ["git", "status", "--porcelain"], cwd=root,
        capture_output=True, text=True)
    return result.stdout


def _purge_bytecode(root):
    """Remove every __pycache__ under the tree.

    THIS IS NOT TIDINESS. Python invalidates cached bytecode on (mtime, size).
    A mutation writes a file, the test run compiles it, and the restore writes
    a file of a DIFFERENT size but often within the same mtime granularity - so
    a stale .pyc can survive in either direction:

      - after a run, the tree behaves as MUTATED while the source is correct,
        which is how a green suite and a red one disagreed and a broken commit
        got pushed;
      - during a run, a mutation may not take effect at all, and the gate
        reports a pin that was never actually exercised.

    The second is the dangerous one: a gate that silently stops mutating still
    prints ok. So caches are purged around every mutation, and the subprocess
    is told not to write new ones.
    """
    for cache in pathlib.Path(root).rglob("__pycache__"):
        for f in cache.glob("*"):
            try:
                f.unlink()
            except OSError:
                pass
        try:
            cache.rmdir()
        except OSError:
            pass


def _isolate():
    """Throwaway tree: git archive HEAD + overlay of working-tree src/tests/scripts.

    Never copies source .git (a linked worktree's .git is a pointer; git in the
    copy would mutate the real index). Mutations live only here, under /tmp,
    so SIGKILL cannot leave the source tree contaminated.
    """
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="alb-mut.", dir="/tmp"))
    source = str(SOURCE_ROOT.resolve())
    if str(tmp.resolve()).startswith(source + os.sep) or tmp.resolve() == SOURCE_ROOT.resolve():
        shutil.rmtree(tmp, ignore_errors=True)
        print("FAIL: mutation temp dir is inside the scanned tree", file=sys.stderr)
        sys.exit(1)
    archive = subprocess.run(
        ["git", "archive", "HEAD"], cwd=SOURCE_ROOT,
        capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(tmp)], input=archive.stdout, check=True)
    for name in ("src", "tests", "scripts"):
        src, dst = SOURCE_ROOT / name, tmp / name
        if not src.is_dir():
            continue
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(
            src, dst,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
    return tmp


def _in_work(work, target):
    return work / target.relative_to(SOURCE_ROOT)


def _run(name, target, tests, old, new, failures, work):
    target = _in_work(work, target)
    original = target.read_text(encoding="utf-8")
    hits = original.count(old)
    if hits == 0:
        failures.append(f"{name}: mutation anchor no longer present")
        print(f"  FAIL {name} (anchor missing)")
        return
    if hits > 1:
        # Membership is not uniqueness. replace(old, new, 1) takes the FIRST
        # occurrence, which need not be the seam the pin is named for - so an
        # ambiguous anchor can mutate one place and be killed by a test
        # guarding another. The wrong-seam species, at the level of the tool
        # we check everything else with.
        failures.append(f"{name}: ANCHOR IS AMBIGUOUS - {hits} occurrences, so "
                        f"the mutation may not land on the seam this pin names")
        print(f"  FAIL {name} (ambiguous anchor x{hits})")
        return
    try:
        _purge_bytecode(work)
        target.write_text(original.replace(old, new, 1), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-m", "unittest", tests],
            capture_output=True, text=True, cwd=work,
            env={**os.environ, "PYTHONPATH": str(work / "src"),
                 "PYTHONDONTWRITEBYTECODE": "1"},
        )
    finally:
        target.write_text(original, encoding="utf-8")
        _purge_bytecode(work)
    _verdict(name, original.replace(old, new, 1), result, failures)


def _baseline(work, failures):
    """Every selected test module must be GREEN before anything is mutated.

    A second false-positive path: an already-failing or flaky test in a
    module can be reported as the mutant's killer, so a pin passes on a
    failure that was there before we broke anything. A kill only means
    something if the module was clean first.
    """
    modules = sorted({tests for _, tests, *_ in
                      ((n, ts) + tuple() for n, (tg, ts, o, w) in EXTRA.items())}
                     ) if False else sorted({ts for (_tg, ts, _o, _n) in EXTRA.values()})
    modules = sorted(set(modules) | {"tests.test_letter"})
    for module in modules:
        result = subprocess.run(
            [sys.executable, "-m", "unittest", module],
            capture_output=True, text=True, cwd=work,
            env={**os.environ, "PYTHONPATH": str(work / "src"),
                 "PYTHONDONTWRITEBYTECODE": "1"},
        )
        if result.returncode != 0:
            failures.append(
                f"BASELINE NOT CLEAN: {module} fails before any mutation, so "
                f"any kill it reports proves nothing")
            print(f"  FAIL baseline {module}")
    return not failures


def _verdict(name, mutated_source, result, failures):
    """Did THIS mutant die, and at whose hands?

    Four rules from the contract review. An invalid mutant is a GATE
    ERROR, never a kill: if it does not compile, no test judged it - the
    module never imports, unittest runs nothing, and a loader failure wears a
    kill's clothes. That is how a pin here stayed green for weeks. Zero
    executed tests is an error for the same reason. An unnamed killer FAILS,
    because if provenance is the point then evidence we cannot attribute is
    not evidence. And a kill counts only when tests ran and something died.
    """
    try:
        compile(mutated_source, "<mutant>", "exec")
    except SyntaxError as exc:
        failures.append(f"{name}: MUTANT DOES NOT COMPILE ({exc.msg} at line "
                        f"{exc.lineno}) - no test could have judged it")
        print(f"  FAIL {name} (invalid mutant)")
        return
    stderr = result.stderr or ""
    ran = re.search(r"^Ran (\d+) test", stderr, re.MULTILINE)
    if not ran or int(ran.group(1)) == 0:
        failures.append(f"{name}: ZERO TESTS RAN - nothing judged this mutant")
        print(f"  FAIL {name} (no tests ran)")
        return
    if result.returncode == 0:
        failures.append(f"{name}: DISABLED BUT NO TEST FAILED")
        print(f"  FAIL {name}")
        return
    killers = sorted({
        line.split(" ", 1)[1].split(" ")[0].strip()
        for line in stderr.splitlines()
        if line.startswith(("FAIL: ", "ERROR: "))
    })
    if not killers:
        failures.append(f"{name}: KILLER UNNAMED - the gate cannot say which "
                        f"test judged this mutant")
        print(f"  FAIL {name} (killer unnamed)")
        return
    print(f"  ok   {name}  [killed by {', '.join(killers)}]")


def main():
    before = _git_status(SOURCE_ROOT)
    work = _isolate()
    failures = []
    src = _in_work(work, SRC)
    original = src.read_text(encoding="utf-8")
    try:
        if not _baseline(work, failures):
            print("\nMUTATION GATE FAILED\n")
            for line in failures:
                print(f"  {line}")
            return 1
        for name, (target, tests, old, new) in EXTRA.items():
            _run(name, target, tests, old, new, failures, work)
        for name, (old, new) in MUTATIONS.items():
            hits = original.count(old)
            if hits == 0:
                failures.append(f"{name}: mutation anchor no longer present")
                print(f"  FAIL {name} (anchor missing)")
                continue
            if hits > 1:
                failures.append(
                    f"{name}: ANCHOR IS AMBIGUOUS - {hits} occurrences, so the "
                    f"mutation may not land on the seam this pin names")
                print(f"  FAIL {name} (ambiguous anchor x{hits})")
                continue
            mutated = original.replace(old, new, 1)
            src.write_text(mutated, encoding="utf-8")
            _purge_bytecode(work)
            result = subprocess.run(
                [sys.executable, "-m", "unittest", "tests.test_letter"],
                capture_output=True, text=True, cwd=work,
                env={**os.environ, "PYTHONPATH": str(work / "src"),
                     "PYTHONDONTWRITEBYTECODE": "1"},
            )
            _verdict(name, mutated, result, failures)
    finally:
        src.write_text(original, encoding="utf-8")
        _purge_bytecode(work)
        shutil.rmtree(work, ignore_errors=True)

    after = _git_status(SOURCE_ROOT)
    if after != before:
        print("FAIL: source tree contaminated by the mutation gate", file=sys.stderr)
        print(after, file=sys.stderr)
        failures.append("source tree status changed")

    if failures:
        print("\nMUTATION GATE FAILED\n")
        for f in failures:
            print(f"  {f}")
        return 1
    print(f"\nmutation gate: {len(MUTATIONS) + len(EXTRA)} invariants pinned")
    return 0


if __name__ == "__main__":
    sys.exit(main())
