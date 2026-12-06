"""Rex notifier transport.

Delivers a fixed, content-free line to ONE explicitly identified Rex block
(a pane), then presses Enter. This adapter calls the `rex` command; it does not
modify Rex.

Use a block id such as block:01a1fd81-0636-782d-9b70-ad605d3aff9a from:

    rex block ls

or, inside the agent's own pane, `echo $REX_BLOCK`.

Three rules carry the safety here:
  - the block is always a full block id. Rex never reuses one, while a label
    can be renamed or shared. And `rex send` with no block types into whatever
    block is focused, so an empty or loose target must never reach it.
  - every call passes --autostart=false. A ring must not start a Rex server as
    a side effect; a new server has no such block anyway.
  - before typing, the block's own program status is read. A program that
    reports itself blocked (waiting at a permission prompt or a question,
    through OSC 7501) is refused, the same refusal the Herdr transport gets
    from `herdr agent prompt`. Typing into a dialog answers it.
"""
import json
import subprocess

from alb.notifier import ring

REX = "rex"


# A ring that cannot finish can stop the bridge. While any notifier call is
# unbounded, no finite liveness allowance is provable, because the number would
# describe a path with no ceiling - and a bridge stuck in a subprocess looks
# exactly like the death a supervisor exists to detect. A bounded ring can fail; an unbounded one can hang.
#
# PER SUBPROCESS, not per ring: this transport makes three calls (read status,
# type, press Enter), so the wall-clock ceiling is roughly three times this.
RING_TIMEOUT = 10

# rex's own exit statuses (`rex --help`): 3 when a target is not found,
# 4 when no server can be reached.
_EXIT_REASONS = {3: "block_not_found", 4: "server_not_running"}


class RexRefused(ring.RingRefused):
    """Rex, or the block's own status, ruled the ring out before anything was
    typed. The message is the reason, so ring health names it
    (agent_blocked, block_not_found, server_not_running, status_unreadable)
    instead of a bare exit status. Nothing was typed, so the bridge may ring
    again later."""


class RexNotSubmitted(Exception):
    """The line was typed but Enter failed. Not a refusal: the line may be
    sitting in the agent's input, so this ring is never repeated."""


def _run(argv):
    """Separated so tests never spawn a process."""
    return subprocess.run(argv, check=True, capture_output=True,
                          timeout=RING_TIMEOUT)


class Rex:
    """Ring by typing a line into a Rex block, then pressing Enter.

    THE TARGET SHOULD BE A DEDICATED AGENT PANE. Rex cannot see the agent's
    input box: like cmux and tmux, a ring into a pane holding half-typed text
    appends to it, and Enter submits the combination. The status check
    protects a dialog; it does not protect a human's draft.

    The status read, the typing and Enter are three separate calls, so a
    program that opens a question in between can still receive the line, and
    Enter can answer it. The check narrows that window; only a guarded send in
    Rex itself could close it. A program that reports no status at all is rung
    as cmux and tmux would ring it.

    A server pins which Rex server is used: a host label or address, as
    `rex -S` takes it. Without one, `rex` uses its own default server.
    """

    def __init__(self, binary=REX, server=""):
        self._binary = binary
        self._server = server

    def _argv(self, *rest):
        argv = [self._binary, "--autostart=false"]
        if self._server:
            argv += ["-S", self._server]
        return argv + list(rest)

    def _call(self, *rest):
        """A known refusal from rex means nothing was done by this call."""
        try:
            return _run(self._argv(*rest))
        except subprocess.CalledProcessError as exc:
            reason = _EXIT_REASONS.get(exc.returncode)
            if reason:
                raise RexRefused(reason) from exc
            raise

    def _blocked(self, surface):
        result = self._call("block", "call", "-b", surface, "program_status")
        try:
            records = json.loads(result.stdout)["records"] or []
            return any(r.get("state") == "blocked" for r in records)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            # Fail closed: an answer we cannot read is not "not blocked".
            raise RexRefused("status_unreadable") from exc

    def deliver(self, surface, line):
        if not surface:
            raise ring.NoTargetSurface("no rex block; refusing to guess")
        if not surface.startswith("block:"):
            raise ring.NoTargetSurface(
                "ALB_SURFACE must be a full rex block id (block:...), "
                "not a label: labels can be renamed or shared")
        if "\n" in line or "\r" in line:
            raise ValueError("the doorbell payload must be a single line")
        if self._blocked(surface):
            raise RexRefused(ring.AGENT_BLOCKED)
        # "--" so the line can never be read as an option.
        self._call("send", "-b", surface, "--", line)
        # From here the line is in the pane. A failed Enter is not a refusal.
        try:
            self._call("send-key", "-b", surface, "enter")
        except RexRefused as exc:
            raise RexNotSubmitted(f"enter_failed: {exc}") from exc
