"""Every letter needs a bell, including one that arrives while the agent is at
a question.

A ring refused because the agent was waiting at a permission prompt or a
question typed nothing (Herdr and Rex both check before typing), so it is held
and tried again each cycle, and rings as soon as the question is gone. Nothing
else is held: a ring that may have typed its line is never repeated.
"""
import json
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
from alb.adapters.herdr import transport as herdr_transport  # noqa: E402
from alb.adapters.rex import transport as rex_transport  # noqa: E402
from alb.bridge import run  # noqa: E402
from alb.notifier import ring  # noqa: E402

BLOCK = "block:01a1fd81-0636-782d-9b70-ad605d3aff9a"


class Scripted:
    """A transport that answers each ring from a script of outcomes."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.rung = []
        self.attempts = 0

    def deliver(self, surface, line):
        self.attempts += 1
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if isinstance(outcome, BaseException):
            raise outcome
        self.rung.append((surface, line))


def blocked():
    return rex_transport.RexRefused(ring.AGENT_BLOCKED)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = run.prepare_root(pathlib.Path(self.tmp.name) / "alb")
        (self.root / "allowlist.json").write_text(
            json.dumps({"chats": ["111"]}), encoding="utf-8")
        self.platform = FakePlatform([])

    def tearDown(self):
        self.tmp.cleanup()

    def message(self, n):
        self.platform.updates.append(
            {"update_id": n, "chat_id": "111", "text": f"message {n}"})

    def cycle(self, transport, surface="S-1"):
        return run.run_once(self.platform, transport, surface, self.root)

    def health(self):
        return json.loads((self.root / "state" / "ring-health.json").read_text())

    def held(self):
        if not (self.root / "state" / run.HELD_RING).exists():
            return None
        return json.loads((self.root / "state" / run.HELD_RING).read_text())["letters"]


class AQuestionDelaysTheBellItDoesNotLoseIt(Base):
    def test_the_bell_rings_once_the_question_is_gone(self):
        t = Scripted(blocked(), None)
        self.message(1)
        published = self.cycle(t)
        self.assertEqual(t.rung, [])
        self.assertEqual(self.held(), [published[-1]])
        self.assertEqual(self.health()["state"], "failing")
        self.assertIn("agent_blocked", self.health()["reason"])
        self.assertIn("will ring again", self.health()["reason"])

        self.cycle(t)  # no new mail: the held ring is tried again
        self.assertEqual(len(t.rung), 1)
        self.assertEqual(t.rung[0][1], ring.DOORBELL_LINE)
        self.assertIsNone(self.held())
        self.assertEqual(self.health()["state"], "ok")

    def test_a_still_blocked_agent_is_asked_again_every_cycle(self):
        t = Scripted(blocked(), blocked(), blocked(), None)
        self.message(1)
        self.cycle(t)
        self.cycle(t)
        self.cycle(t)
        self.assertEqual(t.rung, [])
        self.assertIsNotNone(self.held())
        self.cycle(t)
        self.assertEqual(len(t.rung), 1)
        self.assertEqual(t.attempts, 4)

    def test_it_rings_once_not_once_per_cycle(self):
        t = Scripted(blocked(), None)
        self.message(1)
        for _ in range(4):
            self.cycle(t)
        self.assertEqual(len(t.rung), 1)
        self.assertEqual(t.attempts, 2)

    def test_the_hold_survives_a_bridge_restart(self):
        self.message(1)
        self.cycle(Scripted(blocked()))
        # A new transport, as a restarted bridge would build.
        fresh = Scripted(None)
        self.cycle(fresh)
        self.assertEqual(len(fresh.rung), 1)

    def test_a_new_letter_rings_for_itself_and_clears_the_hold(self):
        t = Scripted(blocked(), None)
        self.message(1)
        self.cycle(t)
        self.message(2)
        self.cycle(t)  # the new letter's own ring succeeds
        self.assertEqual(len(t.rung), 1)
        self.assertIsNone(self.held())
        self.cycle(t)
        self.assertEqual(len(t.rung), 1, "the hold must not ring a second time")

    def test_a_second_blocked_letter_is_held_with_the_first(self):
        t = Scripted(blocked(), blocked())
        self.message(1)
        first = self.cycle(t)
        self.message(2)
        second = self.cycle(t)
        self.assertEqual(self.held(), [first[-1], second[-1]])

    def test_a_herdr_question_is_held_the_same_way(self):
        t = Scripted(herdr_transport.HerdrRefused(ring.AGENT_BLOCKED), None)
        self.message(1)
        self.cycle(t)
        self.assertIsNotNone(self.held())
        self.cycle(t)
        self.assertEqual(len(t.rung), 1)


class OnlyAProvenUntypedRefusalIsHeld(Base):
    """A ring that may have typed its line is never repeated: the agent could
    get it twice, or a line left in its input could be submitted later."""

    def _not_held(self, exc):
        t = Scripted(exc, None)
        self.message(1)
        self.cycle(t)
        self.assertIsNone(self.held(), repr(exc))
        self.cycle(t)
        self.assertEqual(t.rung, [], repr(exc))
        self.assertEqual(t.attempts, 1, repr(exc))

    def test_an_old_rex_that_rejects_the_submit_is_not_held(self):
        self._not_held(subprocess.CalledProcessError(2, ["rex"]))

    def test_a_timeout_is_not_held(self):
        self._not_held(subprocess.TimeoutExpired(["rex"], 10))

    def test_an_unknown_failure_is_not_held(self):
        self._not_held(subprocess.CalledProcessError(1, ["rex"]))

    def test_other_refusals_are_not_held(self):
        for reason in ("block_not_found", "server_not_running", "status_unreadable"):
            with self.subTest(reason=reason):
                self.tearDown()
                self.setUp()
                self._not_held(rex_transport.RexRefused(reason))

    def test_a_held_ring_that_then_fails_otherwise_stops_and_says_so(self):
        """Blocked first, then a timeout: a timed-out ring may have typed, so
        it is not tried a third time, and the health file says why."""
        t = Scripted(blocked(), subprocess.TimeoutExpired(["rex"], 10), None)
        self.message(1)
        self.cycle(t)
        self.cycle(t)
        self.assertIsNone(self.held())
        self.assertEqual(self.health()["state"], "failing")
        self.assertEqual(self.health()["reason"], "unconfirmed")
        self.cycle(t)
        self.assertEqual(t.attempts, 2)
        self.assertEqual(t.rung, [])

    def test_no_surface_is_still_disabled_not_held(self):
        t = Scripted()
        self.message(1)
        self.cycle(t, surface="")
        self.assertIsNone(self.held())
        self.assertEqual(self.health()["state"], "disabled")


class TheHeldLetterMustStillBeWaiting(Base):
    def test_a_letter_already_read_is_not_announced(self):
        t = Scripted(blocked(), None)
        self.message(1)
        letter_id = self.cycle(t)[-1]
        inbox = self.root / "inbox"
        processed = self.root / "processed"
        processed.mkdir(exist_ok=True)
        for path in inbox.iterdir():
            if letter_id in path.name:
                path.rename(processed / path.name)
        self.cycle(t)
        self.assertEqual(t.rung, [])
        self.assertIsNone(self.held())
        self.assertEqual(self.health()["state"], "ok")

    def test_an_unreadable_hold_is_dropped_never_guessed_at(self):
        (self.root / "state").mkdir(exist_ok=True)
        (self.root / "state" / run.HELD_RING).write_text("{not json", encoding="utf-8")
        t = Scripted(None)
        self.cycle(t)
        self.assertEqual(t.rung, [])
        self.assertFalse((self.root / "state" / run.HELD_RING).exists())

    def test_the_hold_file_is_private(self):
        self.message(1)
        self.cycle(Scripted(blocked()))
        mode = (self.root / "state" / run.HELD_RING).stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)


class Crashing(Scripted):
    """The line reaches the pane, then the bridge dies before deliver returns."""

    def deliver(self, surface, line):
        super().deliver(surface, line)
        raise SystemExit("bridge killed after the ring reached the pane")


class NoBellTwiceAndNoneLost(Base):
    def test_a_crash_after_a_held_ring_does_not_ring_it_again(self):
        self.message(1)
        self.cycle(Scripted(blocked()))
        crashing = Crashing(None)
        with self.assertRaises(SystemExit):
            self.cycle(crashing)
        self.assertEqual(len(crashing.rung), 1)
        restarted = Scripted(None)
        self.cycle(restarted)
        self.assertEqual(restarted.attempts, 0, "the restart rang the same bell again")
        self.assertEqual(self.health()["state"], "failing")
        self.assertIn("unconfirmed", self.health()["reason"])

    def test_a_crash_after_a_new_letters_ring_does_not_replay_the_old_hold(self):
        self.message(1)
        self.cycle(Scripted(blocked()))
        self.message(2)
        with self.assertRaises(SystemExit):
            self.cycle(Crashing(None))
        restarted = Scripted(None)
        self.cycle(restarted)
        self.assertEqual(restarted.attempts, 0, "the restart rang the old hold again")

    def test_an_older_held_letter_still_gets_its_bell(self):
        """Two letters arrive while the agent is at a question; only the newer
        one is read. The older one still needs its bell."""
        t = Scripted(blocked(), blocked(), None)
        self.message(1)
        first = self.cycle(t)[-1]
        self.message(2)
        second = self.cycle(t)[-1]
        processed = self.root / "processed"
        processed.mkdir(exist_ok=True)
        for path in (self.root / "inbox").iterdir():
            if second in path.name:
                path.rename(processed / path.name)
        self.assertTrue(any(first in p.name for p in (self.root / "inbox").iterdir()))
        self.cycle(t)
        self.assertEqual(len(t.rung), 1)
        self.assertEqual(self.health()["state"], "ok")

    def test_a_hold_of_the_wrong_shape_is_dropped_and_said(self):
        for body in ('{"letter_id": null}', '{"letter_id": ""}', '{"letters": null}',
                     '{"letters": []}', '{"letters": [null]}', '{"letters": "x"}',
                     '[]', '"x"',
                     # A valid flag, so only the letters can be at fault.
                     '{"letters": [], "attempting": false}',
                     '{"letters": [null], "attempting": false}',
                     '{"letters": [""], "attempting": false}',
                     '{"letters": [1], "attempting": false}',
                     '{"letters": "x", "attempting": false}'):
            with self.subTest(body=body):
                (self.root / "state").mkdir(exist_ok=True)
                hold = self.root / "state" / run.HELD_RING
                hold.write_text(body, encoding="utf-8")
                t = Scripted(None)
                self.cycle(t)
                self.assertEqual(t.rung, [])
                self.assertFalse(hold.exists(), body)
                self.assertEqual(self.health()["state"], "failing")
                self.assertIn("unreadable", self.health()["reason"])


class AnUnconfirmedOrUnreadableHoldIsNeverRevived(Base):
    def _crash_during_a_held_ring(self):
        self.message(1)
        first = self.cycle(Scripted(blocked()))[-1]
        with self.assertRaises(SystemExit):
            self.cycle(Crashing(None))
        return first

    def test_new_mail_after_a_crash_does_not_carry_the_unconfirmed_letter(self):
        """Letter 1's ring reached the pane, then the bridge died. On restart
        letter 2 arrives at a question and is held; only letter 2 is read.
        Letter 1 must not be rung a second time."""
        self._crash_during_a_held_ring()
        self.message(2)
        t = Scripted(blocked(), None)
        second = self.cycle(t)[-1]
        self.assertEqual(self.platform.confirmed, 2)
        self.assertIn("unconfirmed", self.health()["reason"])
        self.assertEqual(self.held(), [second])
        processed = self.root / "processed"
        processed.mkdir(exist_ok=True)
        for path in (self.root / "inbox").iterdir():
            if second in path.name:
                path.rename(processed / path.name)
        self.cycle(t)
        self.assertEqual(t.rung, [], "letter 1 was rung again")

    def test_a_flag_that_is_not_a_boolean_is_refused(self):
        for flag in ('"true"', "null", "1", "0", None):
            with self.subTest(flag=flag):
                self.tearDown()
                self.setUp()
                self.message(1)
                letter = self.cycle(Scripted(blocked()))[-1]
                hold = self.root / "state" / run.HELD_RING
                body = {"letters": [letter]}
                text = json.dumps(body)
                if flag is not None:
                    text = text[:-1] + f', "attempting": {flag}}}'
                hold.write_text(text, encoding="utf-8")
                t = Scripted(None)
                self.cycle(t)
                self.assertEqual(t.rung, [], text)
                self.assertFalse(hold.exists(), text)
                self.assertIn("unreadable", self.health()["reason"], text)

    def test_an_earlier_hold_problem_survives_the_next_rings_health(self):
        """A new letter's ring covers the whole inbox, so it may report ok,
        but the problem with the earlier hold is still named."""
        (self.root / "state").mkdir(exist_ok=True)
        (self.root / "state" / run.HELD_RING).write_text("{not json", encoding="utf-8")
        self.message(1)
        self.cycle(Scripted(None))
        self.assertEqual(self.health()["state"], "ok")
        self.assertIn("unreadable", self.health()["reason"])

    def test_an_unconfirmed_ring_survives_the_next_rings_health(self):
        self._crash_during_a_held_ring()
        self.message(2)
        self.cycle(Scripted(None))
        self.assertEqual(self.health()["state"], "ok")
        self.assertIn("unconfirmed", self.health()["reason"])


class TheReportSurvivesASecondCrash(Base):
    """The report about a dropped hold is written before the hold is removed,
    so a bridge killed while reporting reports again on restart."""

    def _killed_while_reporting_then_restarted(self):
        def killed(*args, **kwargs):
            raise SystemExit("bridge killed while writing ring health")

        with mock.patch.object(run, "_record_ring", killed):
            with self.assertRaises(SystemExit):
                self.cycle(Scripted(None))
        restarted = Scripted(None)
        self.cycle(restarted)
        return restarted

    def test_unconfirmed_is_still_reported(self):
        self.message(1)
        self.cycle(Scripted(blocked()))
        with self.assertRaises(SystemExit):
            self.cycle(Crashing(None))
        restarted = self._killed_while_reporting_then_restarted()
        self.assertEqual(restarted.attempts, 0)
        self.assertIn("unconfirmed", self.health()["reason"])
        self.assertIsNone(self.held())

    def test_unreadable_is_still_reported(self):
        (self.root / "state").mkdir(exist_ok=True)
        (self.root / "state" / run.HELD_RING).write_text("{not json", encoding="utf-8")
        restarted = self._killed_while_reporting_then_restarted()
        self.assertEqual(restarted.attempts, 0)
        self.assertIn("unreadable", self.health()["reason"])
        self.assertIsNone(self.held())


class TheRealRexTransport(Base):
    """Through the Rex adapter, with only rex itself replaced: blocked at the
    first ring, idle at the second."""

    def test_status_is_read_again_and_the_line_typed_once(self):
        states = ["blocked", "idle"]
        calls = []

        def _run(argv):
            calls.append(argv)
            if "program_status" in argv:
                body = json.dumps({"records": [{"state": states.pop(0)}]})
                return subprocess.CompletedProcess(argv, 0, body.encode(), b"")
            return subprocess.CompletedProcess(argv, 0, b"", b"")

        t = rex_transport.Rex()
        self.message(1)
        with mock.patch.object(rex_transport, "_run", _run):
            self.cycle(t, surface=BLOCK)
            self.assertEqual([c[2] for c in calls], ["block"])
            self.cycle(t, surface=BLOCK)
        self.assertEqual([c[2] for c in calls], ["block", "block", "send"])
        self.assertIsNone(self.held())


if __name__ == "__main__":
    unittest.main()
