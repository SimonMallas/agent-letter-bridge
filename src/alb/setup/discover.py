"""The lookups `alb init` may perform.

The token check is what a paste asks for. The chat read is a separate ask.
Neither poll is implied by the other.

Neither happens unless the operator chose it in that moment. They live here,
apart from the wizard, so that what reaches the network and what reads the
process table are one short auditable file rather than a branch inside a
conversation.
"""
import json
import os
import re
import subprocess

from alb.adapters.telegram import api


class PlatformRefused(Exception):
    """getMe answered, and the answer was not acceptance.

    `code` matches the wizard's refusal check. The message stays fixed:
    the token must not be copied into it.
    """

    code = 401

    def __init__(self):
        super().__init__("platform refused the token")


def check_token(token, timeout=10):
    """One getMe call. It does not read messages and it sends no offset.

    getUpdates is the call that can take the poll and consume a queue.
    This one only asks whether the platform recognises the token. The
    payload is not returned: the wizard needs the outcome, not the bot.
    """
    payload = api._request(api.BASE, "getMe", {}, token, timeout=timeout)
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        raise PlatformRefused()


def read_chat_ids(token, timeout=10):
    """One getUpdates call. Consumes nothing, and cannot.

    NO OFFSET IS SENT. The platform consumes everything at or below the mark it
    is given, so a call that sends no mark cannot advance one - the operator's
    messages stay queued for the bridge to fetch properly later. This is the
    same read-only call the documented curl performs.

    Returns `chat` ids only. The payload also contains a `from` id, identical in
    a direct message and different in a group, and an allowlist holding the
    wrong one denies everything silently. Not returning it is what makes the
    trap unreachable rather than merely documented.
    """
    payload = api._request(api.BASE, "getUpdates", {"timeout": 0}, token,
                           timeout=timeout)

    found = {}
    for item in payload.get("result", []):
        message = item.get("message") or {}
        chat = message.get("chat") or {}
        if not chat.get("id"):
            continue
        chat_id = str(chat["id"])
        # A label so the operator can tell which id is theirs. Shown, never
        # written: the allowlist holds ids, and a name in it would be a record
        # of a person the file does not need.
        label = chat.get("title") or " ".join(
            part for part in (chat.get("first_name"), chat.get("username")) if part)
        found.setdefault(chat_id, {"chat_id": chat_id, "label": label or chat.get("type", "")})
    return list(found.values())


def list_panes(notifier="cmux"):
    """What the multiplexer says exists. Never interpreted, never chosen.

    Returns [] on any failure. A missing multiplexer is a supported
    configuration, not an error to report at setup.
    """
    if notifier == "rex":
        return _rex_blocks()
    if notifier == "tmux":
        argv = ["tmux", "list-panes", "-a", "-F",
                "#{pane_id}\t#{session_name}:#{window_index}.#{pane_index} #{pane_current_command}"]
    else:
        argv = ["cmux", "--id-format", "uuids", "tree", "--all"]

    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []

    if notifier == "tmux":
        panes = []
        for line in result.stdout.splitlines():
            pane_id, _, label = line.strip().partition("\t")
            if pane_id:
                panes.append({"id": pane_id, "label": label})
        return panes

    return _cmux_surfaces(result.stdout)


def list_all_panes():
    """Discover from both multiplexers. Tag each pane with where it came from.

    Init must not assume cmux: latitude-pi is tmux-only, and under Simon's
    strict ruling a cmux-only list would fail-close a machine whose bell
    works. The operator pastes an id; ALB_NOTIFIER follows from that pane.
    No extra question.
    """
    panes = []
    for notifier in ("cmux", "tmux", "rex"):
        for pane in list_panes(notifier):
            tagged = dict(pane)
            tagged["notifier"] = notifier
            panes.append(tagged)
    return panes


# Rex never reuses a block id; labels can be renamed or shared. Only a full,
# well-formed id (block: and an 8-4-4-4-12 hex UUID) is offered.
_REX_BLOCK = re.compile(
    r"block:[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")
# A program name Rex reports, shown only when it is one plain word.
_REX_APP = re.compile(r"[A-Za-z0-9._-]{1,32}")


def _rex_running(block_id):
    """What the block says it runs, such as claude-code, or "".

    Information for the person choosing, read with the same status call the
    ring makes. It never picks a pane, and an unreadable answer adds nothing.
    """
    status = _rex_json("block", "call", "-b", block_id, "program_status")
    records = status.get("records") if isinstance(status, dict) else None
    if not isinstance(records, list) or not records or not isinstance(records[0], dict):
        return ""
    app = records[0].get("app")
    if isinstance(app, str) and _REX_APP.fullmatch(app):
        return app
    return ""


def _rex_json(*rest):
    """One `rex` call that can never start a server. None on any failure."""
    try:
        result = subprocess.run(["rex", "--autostart=false", *rest],
                                capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    try:
        return json.loads(result.stdout)
    except ValueError:
        return None


def _rex_blocks():
    """Every block on the default Rex server, labelled "<session> <block>".

    `rex block ls --json` takes one session, so sessions are listed first.
    A failed call or an answer of the wrong shape, in any session, offers
    nothing: a partial list could hide the agent's pane. A block whose id
    is missing or not a full id is left out, never shown in a guessed form.
    """
    listed = _rex_json("session", "ls", "--json")
    sessions = listed.get("sessions") if isinstance(listed, dict) else None
    if not isinstance(sessions, list):
        return []
    own = os.environ.get("REX_BLOCK", "")
    panes = []
    for session in sessions:
        if not isinstance(session, dict) or not isinstance(session.get("session_id"), str):
            return []
        found = _rex_json("block", "ls", "-s", session["session_id"], "--json")
        blocks = found.get("blocks") if isinstance(found, dict) else None
        if not isinstance(blocks, list):
            return []
        for block in blocks:
            if not isinstance(block, dict):
                return []
            block_id = block.get("block_id")
            if isinstance(block_id, str) and _REX_BLOCK.fullmatch(block_id):
                label = " ".join(str(part) for part in
                                 (session.get("label"), block.get("label")) if part)
                running = _rex_running(block_id)
                if running:
                    label += f", running {running}"
                entry = {"id": block_id, "label": label}
                if block_id == own:
                    # Setup's own pane becomes the bridge on Rex: the wizard
                    # refuses it, and the label says why it is there.
                    entry["label"] += " (this terminal)"
                    entry["own"] = True
                panes.append(entry)
    return panes


# A cmux tree names windows, workspaces, panes and surfaces, each with its own
# uuid, drawn with box characters. The ring types into a SURFACE, so the other
# three ids are offers that would fail - and taking the first field of a tree
# line offers the box-drawing itself. Matched explicitly, and anything that
# does not match is not offered at all.
_SURFACE = re.compile(
    r'\bsurface\s+([0-9A-Fa-f-]{36})\b'      # the id the ring needs
    r'(?:[^"\n]*"([^"]*)")?'                  # its title, when it has one
)


def _cmux_surfaces(output):
    panes = []
    for line in output.splitlines():
        match = _SURFACE.search(line)
        if match:
            panes.append({"id": match.group(1), "label": match.group(2) or ""})
    return panes
