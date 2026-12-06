"""Rex notifier adapter: types a fixed line into one identified block.

Held to the same contract as the cmux, tmux and Herdr adapters, plus what only
this transport does: it reads the block's own program status first and refuses
a blocked program, and it never lets `rex` start a server or pick a block.
"""
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from fake_platform import FakePlatform  # noqa: E402
from alb import cli  # noqa: E402
from alb.adapters.rex import transport  # noqa: E402
from alb.adapters.telegram import api  # noqa: E402
from alb.bridge import run  # noqa: E402
from alb.notifier import ring  # noqa: E402
import registry_isolation  # noqa: E402

setUpModule, tearDownModule = registry_isolation.start, registry_isolation.stop

BLOCK = "block:01a1fd81-0636-782d-9b70-ad605d3aff9a"


def status(*states):
    """What `rex block call ... program_status` prints."""
    body = json.dumps({"records": [{"state": s, "app": "agent"} for s in states]})
    return subprocess.CompletedProcess([], 0, body.encode(), b"")


def fake(status_result):
    """A _run that answers the status read and records every call."""
    calls = []

    def _run(argv):
        calls.append(argv)
        if "program_status" in argv:
            if isinstance(status_result, BaseException):
                raise status_result
            return status_result
        return subprocess.CompletedProcess(argv, 0, b"", b"")
    return _run, calls


def failed(code):
    return subprocess.CalledProcessError(code, ["rex"], b"", b"Error: x")


class Delivery(unittest.TestCase):
    def setUp(self):
        self.t = transport.Rex()

    def test_it_reads_status_then_types_then_presses_enter(self):
        run_, calls = fake(status())
        with mock.patch.object(transport, "_run", run_):
            self.t.deliver(BLOCK, "you have mail")
        self.assertEqual(calls, [
            ["rex", "--autostart=false", "block", "call", "-b", BLOCK, "program_status"],
            ["rex", "--autostart=false", "send", "-b", BLOCK, "--", "you have mail"],
            ["rex", "--autostart=false", "send-key", "-b", BLOCK, "enter"],
        ])

    def test_every_call_names_the_block_and_never_starts_a_server(self):
        """`rex send` with no block types into whichever block is focused, and
        a ring must not start a server as a side effect."""
        run_, calls = fake(status("idle"))
        with mock.patch.object(transport, "_run", run_):
            self.t.deliver(BLOCK, "you have mail")
        for argv in calls:
            self.assertIn("--autostart=false", argv)
            self.assertEqual(argv[argv.index("-b") + 1], BLOCK)

    def test_a_working_or_idle_agent_is_rung(self):
        for states in (("working",), ("idle",), ("done",), ("working", "idle"), ()):
            run_, calls = fake(status(*states))
            with mock.patch.object(transport, "_run", run_):
                self.t.deliver(BLOCK, "you have mail")
            self.assertEqual(len(calls), 3, states)

    def test_it_refuses_an_empty_block_id(self):
        run_, calls = fake(status())
        with mock.patch.object(transport, "_run", run_):
            with self.assertRaises(ring.NoTargetSurface):
                self.t.deliver("", "you have mail")
        self.assertEqual(calls, [])

    def test_it_refuses_a_label_or_a_short_id(self):
        """Rex never reuses a block id; a label can be renamed or shared."""
        for surface in ("shell", "logs", "c2a9f3", "w1:p1", "%1"):
            run_, calls = fake(status())
            with mock.patch.object(transport, "_run", run_):
                with self.assertRaises(ring.NoTargetSurface):
                    self.t.deliver(surface, "you have mail")
            self.assertEqual(calls, [], surface)

    def test_it_refuses_multi_line_payloads(self):
        """A newline would submit early and make the remainder a second,
        unreviewed instruction."""
        run_, calls = fake(status())
        with mock.patch.object(transport, "_run", run_):
            with self.assertRaises(ValueError):
                self.t.deliver(BLOCK, "you have mail\rrm -rf /")
        self.assertEqual(calls, [])

    def test_the_payload_is_one_argument_after_a_double_dash(self):
        """Never a shell string, and never readable as an option."""
        run_, calls = fake(status())
        with mock.patch.object(transport, "_run", run_):
            self.t.deliver(BLOCK, "-S evil you have mail")
        send = calls[1]
        self.assertIsInstance(send, list)
        self.assertEqual(send[-2:], ["--", "-S evil you have mail"])


class ServerPinning(unittest.TestCase):
    def test_a_pinned_server_is_passed_to_every_call(self):
        run_, calls = fake(status())
        with mock.patch.object(transport, "_run", run_):
            transport.Rex(server="mini").deliver(BLOCK, "x")
        for argv in calls:
            self.assertEqual(argv[1:4], ["--autostart=false", "-S", "mini"])

    def test_no_server_leaves_rex_to_use_its_default(self):
        run_, calls = fake(status())
        with mock.patch.object(transport, "_run", run_):
            transport.Rex().deliver(BLOCK, "x")
        for argv in calls:
            self.assertNotIn("-S", argv)


class Refusals(unittest.TestCase):
    """Refusals come before anything is typed. The reason is the message."""

    def _refusal(self, status_result):
        run_, calls = fake(status_result)
        with mock.patch.object(transport, "_run", run_):
            with self.assertRaises(transport.RexRefused) as caught:
                transport.Rex().deliver(BLOCK, "x")
        typed = [c for c in calls if "send" in c or "send-key" in c]
        self.assertEqual(typed, [], "nothing may be typed after a refusal")
        return str(caught.exception)

    def test_a_blocked_agent_is_refused(self):
        """Typing into a permission prompt or a question answers it."""
        self.assertEqual(self._refusal(status("blocked")), "agent_blocked")

    def test_one_blocked_record_among_others_is_enough(self):
        self.assertEqual(self._refusal(status("working", "blocked")), "agent_blocked")

    def test_a_missing_block_is_named(self):
        self.assertEqual(self._refusal(failed(3)), "block_not_found")

    def test_no_server_is_named(self):
        self.assertEqual(self._refusal(failed(4)), "server_not_running")

    def test_an_unreadable_status_fails_closed(self):
        garbled = subprocess.CompletedProcess([], 0, b"not json", b"")
        self.assertEqual(self._refusal(garbled), "status_unreadable")
        wrong_shape = subprocess.CompletedProcess([], 0, b'{"records": "x"}', b"")
        self.assertEqual(self._refusal(wrong_shape), "status_unreadable")

    def test_ring_health_carries_the_reason(self):
        run_, _ = fake(status("blocked"))
        with mock.patch.object(transport, "_run", run_):
            try:
                transport.Rex().deliver(BLOCK, "x")
            except Exception as exc:  # noqa: BLE001
                reason = run._ring_failure_reason(exc)
        self.assertIn("agent_blocked", reason)

    def test_an_unknown_failure_is_not_invented_into_a_reason(self):
        run_, _ = fake(failed(1))
        with mock.patch.object(transport, "_run", run_):
            with self.assertRaises(subprocess.CalledProcessError):
                transport.Rex().deliver(BLOCK, "x")

    def test_a_failure_while_typing_is_not_retried(self):
        calls = []

        def _run(argv):
            calls.append(argv)
            if "program_status" in argv:
                return status()
            raise failed(1)

        with mock.patch.object(transport, "_run", _run):
            with self.assertRaises(subprocess.CalledProcessError):
                transport.Rex().deliver(BLOCK, "x")
        self.assertEqual(len(calls), 2, "the send failed; Enter must not follow")

    def test_a_missed_enter_is_not_a_refusal(self):
        """The line is in the pane; only a ring that typed nothing may be held
        and rung again."""
        def _run(argv):
            if "program_status" in argv:
                return status()
            if "send-key" in argv:
                raise failed(3)
            return subprocess.CompletedProcess(argv, 0, b"", b"")

        with mock.patch.object(transport, "_run", _run):
            with self.assertRaises(transport.RexNotSubmitted) as caught:
                transport.Rex().deliver(BLOCK, "x")
        self.assertNotIsInstance(caught.exception, ring.RingRefused)
        self.assertIn("enter_failed", str(caught.exception))

    def test_every_refusal_is_one_that_typed_nothing(self):
        for code in (3, 4):
            run_, calls = fake(failed(code))
            with mock.patch.object(transport, "_run", run_):
                with self.assertRaises(ring.RingRefused):
                    transport.Rex().deliver(BLOCK, "x")
            self.assertEqual([c for c in calls if "send" in c], [])

    def test_a_timeout_is_not_retried_and_stays_unconfirmed(self):
        calls = []

        def timing_out(argv, **kw):
            calls.append(argv)
            raise subprocess.TimeoutExpired(argv, kw.get("timeout", 0))

        with mock.patch.object(subprocess, "run", timing_out):
            with self.assertRaises(subprocess.TimeoutExpired) as caught:
                transport.Rex().deliver(BLOCK, "x")
        self.assertEqual(len(calls), 1)
        self.assertEqual(run._ring_failure_reason(caught.exception), "unconfirmed")


class SelectionIsHonoured(unittest.TestCase):
    """Through cli.main. A dogfood install once selected a notifier that
    nothing read; accepting the key is not the same as using it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self.tmp.name)
        self.root = run.prepare_root(base / "alb")
        (self.root / "allowlist.json").write_text(
            json.dumps({"chats": ["111"]}), encoding="utf-8")
        self.env = base / "bridge.env"
        self.env.write_text("ALB_TOKEN=1:x\nALB_NOTIFIER=rex\n"
                            f"ALB_SURFACE={BLOCK}\nALB_REX_SERVER=mini\n",
                            encoding="utf-8")
        os.chmod(self.env, 0o600)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_rex_config_rings_through_rex(self):
        updates = [{"update_id": 1, "chat_id": "111", "text": "hello"}]
        run_, calls = fake(status("idle"))
        with mock.patch.object(api, "Telegram", lambda *a, **k: FakePlatform(updates)), \
                mock.patch.object(transport, "_run", run_), \
                contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(["--config", str(self.env), "--root", str(self.root),
                             "--once"])
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[1], ["rex", "--autostart=false", "-S", "mini", "send",
                                    "-b", BLOCK, "--", ring.DOORBELL_LINE])


if __name__ == "__main__":
    unittest.main()
