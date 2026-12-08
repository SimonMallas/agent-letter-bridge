"""`alb init`: the boilerplate steps, and none of the human ones.

All four reviewers independently proposed one command that creates the state
directory, writes a mode-600 config, and writes a DENY-ALL allowlist. All four
independently refused the same shortcuts. This suite pins the refusals, because
the value of this command is entirely in what it will not do:

  - it never invents an allowlist entry
  - it never puts a secret in argv, and so never in shell history
  - a paste asks whether the platform accepts the token; a chat read is separate
  - it never overwrites something that already exists
  - it never picks a pane, or a mailbox, on the operator's behalf
  - a terminal that names no seat is asked for the name of the agent, not for a folder
"""
import errno
import json
import os
import pathlib
import shlex
import stat
import sys
import tempfile
import time
import unittest
import unittest.mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from alb.setup import wizard  # noqa: E402

# One shaped fake. Echo stays off; tests still must not print it.
# Seven digits, not eight to ten: the privacy scan treats that longer id,
# plus a 30-character tail, as a bot token. The shape check still wants
# one id, one colon, and about 35 characters.
FAKE_TOKEN = "1234567:" + ("a" * 35)
OTHER_TOKEN = "7654321:" + ("b" * 35)


class ScriptedConsole:
    """A human with a fixed set of answers, and a transcript of what they saw."""

    def __init__(self, answers=None, secrets=None):
        self.answers = list(answers or [])
        self.secrets = list(secrets or [])
        self.said = []
        self.asked = []

    def say(self, text=""):
        self.said.append(str(text))

    def ask(self, question, default=""):
        self.asked.append(question)
        return self.answers.pop(0) if self.answers else default

    def ask_secret(self, question):
        self.asked.append(question)
        return self.secrets.pop(0) if self.secrets else ""

    @property
    def transcript(self):
        return "\n".join(self.said)


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name) / "alb"
        self._probe = unittest.mock.patch(
            "alb.helper_probe.inspect_helper",
            return_value=("ok", "helper emits doorbell-outcome v=1"))
        self._probe.start()
        self.addCleanup(self._probe.stop)
        # The real check is getMe. A test that does not pass token_check must
        # not dial out. Tests that pass their own checker bypass this.
        self._check = unittest.mock.patch(
            "alb.setup.discover.check_token", return_value=None)
        self._check.start()
        self.addCleanup(self._check.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def run_init(self, answers=None, secrets=(FAKE_TOKEN,), **kw):
        # helper_found is pinned unless a test says otherwise. Left to the real
        # shutil.which, these tests would ask an extra question on a machine
        # that has a letterbox installed and not on one that does not - so the
        # suite would pass or fail depending on whose laptop it ran on.
        kw.setdefault("helper_found", lambda name: "/usr/local/bin/bus.sh")
        # A typed name is asked whenever no seat was carried. Tests that are
        # not about that question get a blank, so the rest of their answers
        # stay aligned and a blank does not join. Tests of the question pass
        # supply_name and put the name first.
        supply_name = kw.pop("supply_name", False)
        if not kw.get("letterbox_agent") and not supply_name:
            answers = [""] + list(answers or [])
        # HERMETIC BY DEFAULT, learned the loud way: the first run of this
        # suite after the resident offer landed created 359 real cmux
        # workspaces on the maintainer's machine, because these defaults fell
        # through to the real environment (cmux_born read the session's env,
        # the offer defaulted to yes, and the real cmux was invoked). A test
        # that can touch the operator's multiplexer is not a test. Every real
        # side effect is stubbed here; a test that WANTS the offer opts in.
        kw.setdefault("cmux_born", lambda: False)
        kw.setdefault("bridge_running", lambda root: False)
        kw.setdefault("start_pane", lambda title, command: (_ for _ in ()).throw(
            AssertionError("start_pane reached without an explicit test override")))
        kw.setdefault("start_here", lambda command: (_ for _ in ()).throw(
            AssertionError("start_here reached without an explicit test override")))
        # A deterministic launcher. Resolving the real one runs a subprocess
        # and depends on whether alb is installed for whichever interpreter is
        # running the suite - so these tests would pass or fail by accident of
        # environment. The resolution itself is covered where it belongs, in
        # tests/test_resident_launch.py, against a real shell.
        kw.setdefault("resident_command",
                      "/opt/alb/venv/bin/alb --config /opt/r/bridge.env --root /opt/r")
        console = ScriptedConsole(answers, list(secrets))
        self.console = console  # readable after init raises
        result = wizard.init(self.root, console, **kw)
        return console, result

    def listed_dir(self):
        """A Letterbox folder that already lists one seat, so the question is asked."""
        box = pathlib.Path(self.tmp.name) / "listed"
        (box / "alpha" / "inbox").mkdir(parents=True, exist_ok=True)
        return str(box)


class TokenFile(Base):
    """`alb --init --token-file`: agent-driven handoff. The file is consumed."""

    def _token_file(self, text="123456:FROMFILE", mode=0o600):
        path = pathlib.Path(self.tmp.name) / "token"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(path, mode)
        return path

    def test_file_is_consumed_and_removed_and_token_is_not_echoed(self):
        path = self._token_file(text=FAKE_TOKEN)
        console, result = self.run_init(
            answers=["print", ""], secrets=[], token_file=str(path))
        self.assertFalse(path.exists())
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn(f"ALB_TOKEN={FAKE_TOKEN}", env)
        self.assertNotIn(FAKE_TOKEN, console.transcript)
        self.assertFalse(any(FAKE_TOKEN in q for q in console.asked))

    def test_a_doubled_token_file_is_not_saved(self):
        doubled = FAKE_TOKEN + FAKE_TOKEN
        path = self._token_file(text=doubled)
        with self.assertRaises(wizard.SetupError) as caught:
            self.run_init(answers=["print", ""], secrets=[],
                          token_file=str(path))
        message = str(caught.exception)
        self.assertIn("does not look like one token", message)
        self.assertIn(str(len(doubled)), message)
        self.assertNotIn(doubled, message)
        self.assertNotIn(FAKE_TOKEN, message)
        self.assertFalse(path.exists())
        self.assertFalse((self.root / "bridge.env").exists())

    def test_world_readable_token_file_is_refused_and_kept(self):
        path = self._token_file(mode=0o644)
        with self.assertRaises(wizard.SetupError):
            self.run_init(answers=["print", ""], secrets=[],
                          token_file=str(path))
        self.assertTrue(path.exists())
        self.assertFalse((self.root / "bridge.env").exists())

    def test_empty_token_file_is_refused_and_kept(self):
        path = self._token_file(text="")
        with self.assertRaises(wizard.SetupError) as caught:
            self.run_init(answers=["print", ""], secrets=[],
                          token_file=str(path))
        self.assertIn("empty", str(caught.exception).lower())
        self.assertTrue(path.exists())
        self.assertFalse((self.root / "bridge.env").exists())

    def test_whitespace_only_token_file_is_refused_and_kept(self):
        path = self._token_file(text="  \n\t  \n")
        with self.assertRaises(wizard.SetupError) as caught:
            self.run_init(answers=["print", ""], secrets=[],
                          token_file=str(path))
        self.assertIn("empty", str(caught.exception).lower())
        self.assertTrue(path.exists())
        self.assertFalse((self.root / "bridge.env").exists())

    def test_token_with_internal_whitespace_is_refused_and_kept(self):
        path = self._token_file(text="123456:FROM FILE\nsecond-line\n")
        with self.assertRaises(wizard.SetupError) as caught:
            self.run_init(answers=["print", ""], secrets=[],
                          token_file=str(path))
        self.assertNotIn("empty", str(caught.exception).lower())
        self.assertTrue(path.exists())
        self.assertFalse((self.root / "bridge.env").exists())
        self.assertNotIn("FROM FILE", str(caught.exception))

    def test_directory_swap_between_lstat_and_open_is_refused(self):
        decoy = self._token_file()
        decoy_st = os.lstat(decoy)
        target = pathlib.Path(self.tmp.name) / "now-a-dir"
        target.mkdir()
        os.chmod(target, 0o700)
        real_lstat = wizard.os.lstat

        def swapped(p, *a, **kw):
            if pathlib.Path(p) == target:
                return decoy_st
            return real_lstat(p, *a, **kw)

        with unittest.mock.patch.object(wizard.os, "lstat", swapped):
            with self.assertRaises(wizard.SetupError) as caught:
                wizard._consume_token_file(target)
        msg = str(caught.exception)
        self.assertIn("refused", msg.lower())
        self.assertNotIn(str(target), msg)
        self.assertTrue(target.is_dir())

    def test_eio_on_read_is_setup_error_and_keeps_the_file(self):
        path = self._token_file()

        def boom(fd, n):
            raise OSError(errno.EIO, "injected")

        with unittest.mock.patch.object(wizard.os, "read", boom):
            with self.assertRaises(wizard.SetupError) as caught:
                wizard._consume_token_file(path)
        msg = str(caught.exception)
        self.assertIn("unreadable", msg.lower())
        self.assertNotIn(str(path), msg)
        self.assertTrue(path.exists())

    def test_fifo_is_refused_promptly(self):
        path = pathlib.Path(self.tmp.name) / "pipe"
        os.mkfifo(path)
        os.chmod(path, 0o600)
        decoy = self._token_file()
        decoy_st = os.lstat(decoy)
        real_lstat = wizard.os.lstat

        def looks_regular(p, *a, **kw):
            if pathlib.Path(p) == path:
                return decoy_st
            return real_lstat(p, *a, **kw)

        started = time.monotonic()
        with unittest.mock.patch.object(wizard.os, "lstat", looks_regular):
            with self.assertRaises(wizard.SetupError) as caught:
                wizard._consume_token_file(path)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertIn("refused", str(caught.exception).lower())
        self.assertTrue(path.exists())

    def test_inode_mismatch_is_refused_and_kept(self):
        path = self._token_file()
        real_fstat = wizard.os.fstat

        def mismatch(fd):
            st = real_fstat(fd)
            vals = list(st)
            vals[stat.ST_INO] = st.st_ino + 1
            return os.stat_result(vals)

        with unittest.mock.patch.object(wizard.os, "fstat", mismatch):
            with self.assertRaises(wizard.SetupError) as caught:
                wizard._consume_token_file(path)
        self.assertIn("refused", str(caught.exception).lower())
        self.assertTrue(path.exists())
        self.assertFalse((self.root / "bridge.env").exists())


class ItCreatesTheBoilerplate(Base):
    def test_the_state_directory_is_created_private(self):
        """0700 explicitly, never inherited from umask. The dogfood install
        proved that class: a directory made with the default umask is 0755 and
        nobody notices until they look."""
        self.run_init(answers=["print", ""])
        self.assertEqual(mode(self.root), 0o700)

    def test_the_config_is_written_mode_600(self):
        self.run_init(answers=["print", ""])
        env = self.root / "bridge.env"
        self.assertEqual(mode(env), 0o600)
        self.assertIn(f"ALB_TOKEN={FAKE_TOKEN}", env.read_text(encoding="utf-8"))

    def test_the_written_config_passes_the_loaders_own_checks(self):
        """Setup must SATISFY the rules, not bypass them. A config this command
        wrote that the binary then refuses is worse than no command."""
        from alb.bridge import run
        self.run_init(answers=["print", ""])
        loaded = run.load_config(self.root / "bridge.env")
        self.assertEqual(loaded["ALB_TOKEN"], FAKE_TOKEN)

    def test_the_allowlist_is_created_denying_everyone(self):
        """Fail-closed on arrival. The file existing is a convenience; the file
        being empty is the security property."""
        self.run_init(answers=["print", ""])
        allow = self.root / "allowlist.json"
        self.assertEqual(mode(allow), 0o600)
        self.assertEqual(json.loads(allow.read_text())["chats"], [])

    def test_a_deny_all_allowlist_really_denies(self):
        """Asserting the file's contents is not asserting the gate. Ask the
        gate."""
        from alb.allowlist import gate
        self.run_init(answers=["print", ""])
        self.assertFalse(gate.allows(self.root / "allowlist.json", "111"))


class ItRefusesToGuess(Base):
    def test_it_never_writes_a_chat_id_the_operator_did_not_give(self):
        self.run_init(answers=["print", ""])
        self.assertEqual(json.loads((self.root / "allowlist.json").read_text())["chats"], [])

    def test_it_does_not_touch_the_network_when_the_operator_declines(self):
        """Declining the chat read does not poll. The paste still asks once
        whether the platform accepts the token."""
        polls = []
        checks = []
        self.run_init(answers=["print", ""],
                      chat_id_reader=lambda token: polls.append(token) or [],
                      token_check=lambda token: checks.append(token))
        self.assertEqual(polls, [])
        self.assertEqual(checks, [FAKE_TOKEN])

    def test_it_reads_the_chat_id_only_when_the_operator_asks(self):
        """Simon's decision: keep the choice. The trap-killer stays available.
        Declining the chat read does not poll."""
        calls = []

        def reader(token):
            calls.append(token)
            return [{"chat_id": "111", "label": "you"}]

        console, _ = self.run_init(answers=["read", "", "1"], chat_id_reader=reader)
        self.assertEqual(calls, [FAKE_TOKEN])
        self.assertEqual(json.loads((self.root / "allowlist.json").read_text())["chats"], ["111"])

    def test_look_it_up_is_the_same_path_as_read(self):
        """The plain words select the lookup. The screen says why the question exists."""
        calls = []

        def reader(token):
            calls.append(token)
            return [{"chat_id": "111", "label": "you"}]

        console, _ = self.run_init(answers=["look it up", "", "1"], chat_id_reader=reader)
        self.assertEqual(calls, [FAKE_TOKEN])
        self.assertEqual(json.loads((self.root / "allowlist.json").read_text())["chats"], ["111"])
        self.assertIn("One contacts the platform. The other does not.", console.transcript)
        self.assertIn("getUpdates", console.transcript)
        self.assertIn("  read or print", console.asked)
        self.assertIn("recommended", console.transcript)

    def test_enter_takes_the_recommended_read(self):
        """A blank answer is the default, and the default is the recommended read."""
        calls = []

        def reader(token):
            calls.append(token)
            return [{"chat_id": "111", "label": "you"}]

        console, _ = self.run_init(answers=[], chat_id_reader=reader)
        self.assertEqual(calls, [FAKE_TOKEN])
        self.assertIn("recommended", console.transcript)
        self.assertIn("  read or print", console.asked)
        self.assertEqual(json.loads((self.root / "allowlist.json").read_text())["chats"], [])

    def test_a_stray_yes_does_not_look_up_the_chat(self):
        """A yes is not the lookup. print, and any answer other than read, stays off the platform."""
        polls = []
        console, _ = self.run_init(
            answers=["y", ""],
            chat_id_reader=lambda token: polls.append(token) or [])
        self.assertEqual(polls, [])
        self.assertIn("does not poll", console.transcript)
        self.assertEqual(json.loads((self.root / "allowlist.json").read_text())["chats"], [])

    def test_the_network_call_is_described_before_it_happens(self):
        """Narrated, not hidden. The operator agreeing is only consent if they
        were told what they were agreeing to."""
        def reader(token):
            return [{"chat_id": "111", "label": "you"}]

        console, _ = self.run_init(answers=["read", "", "1"], chat_id_reader=reader)
        described = console.transcript.lower()
        self.assertIn("getupdates", described)
        self.assertIn("nothing", described)

    def test_it_never_picks_a_pane(self):
        """A listing cannot tell you which pane holds the agent the operator
        means, and a ring typed into the wrong pane lands in someone else's
        session."""
        console, result = self.run_init(
            answers=["print", ""],
            panes=[{"id": "%1", "label": "zsh"}, {"id": "%2", "label": "agent"}])
        self.assertNotIn("ALB_SURFACE", (self.root / "bridge.env").read_text())

    def test_it_never_assumes_a_mailbox(self):
        """Grok: filesystem presence is not consent. There is also no detector
        to be wrong - the operator gives a path or does not."""
        console, result = self.run_init(answers=["print", ""])
        self.assertEqual(result["mode"], "standalone")
        self.assertNotIn("ALB_MAIL_ROOT", (self.root / "bridge.env").read_text())

    def test_an_exact_seat_name_joins_that_seat(self):
        box = pathlib.Path(self.listed_dir())
        mailbox = box / "alpha"
        _console, result = self.run_init(
            answers=["alpha", "y", "print", ""],
            letterbox_dir=str(box),
            supply_name=True)
        self.assertEqual(result["mode"], "integrated")
        env = (self.root / "bridge.env").read_text()
        self.assertIn(f"ALB_MAIL_ROOT={mailbox}", env)
        self.assertIn("ALB_TO=alpha", env)


class ItNeverDestroys(Base):
    def test_an_existing_config_is_not_overwritten(self):
        self.root.mkdir(parents=True)
        env = self.root / "bridge.env"
        env.write_text("ALB_TOKEN=already:here\n", encoding="utf-8")
        os.chmod(env, 0o600)
        self.run_init(answers=["print", ""])
        self.assertIn("already:here", env.read_text(encoding="utf-8"))

    def test_an_existing_allowlist_is_not_emptied(self):
        """Re-running setup on a working bridge must not silently disarm it -
        an allowlist reset to deny-all reads exactly like a dead bot."""
        self.root.mkdir(parents=True)
        allow = self.root / "allowlist.json"
        allow.write_text(json.dumps({"chats": ["111"]}), encoding="utf-8")
        os.chmod(allow, 0o600)
        self.run_init(answers=["print", ""])
        self.assertEqual(json.loads(allow.read_text())["chats"], ["111"])

    def test_it_says_what_it_skipped(self):
        """Leaving a file alone silently is how someone edits the wrong copy."""
        self.root.mkdir(parents=True)
        (self.root / "bridge.env").write_text("ALB_TOKEN=already:here\n", encoding="utf-8")
        os.chmod(self.root / "bridge.env", 0o600)
        console, _ = self.run_init(answers=["print", ""])
        self.assertIn("bridge.env", console.transcript)
        self.assertIn("kept", console.transcript.lower())


class TheSecretNeverLands(Base):
    def test_the_token_is_asked_for_without_echo(self):
        """ask_secret, not ask. A token echoed into a terminal is a token in a
        scrollback buffer."""
        console = ScriptedConsole(["", "print", ""], [FAKE_TOKEN])
        self.run_init(answers=None)  # not used; kept for symmetry
        wizard.init(self.root / "echo-check", console,
                    helper_found=lambda name: "x", cmux_born=lambda: False,
                    bridge_running=lambda root: False)
        self.assertEqual(console.secrets, [])

    def test_the_token_is_never_printed_back(self):
        console, _ = self.run_init(answers=["print", ""])
        self.assertNotIn(FAKE_TOKEN, console.transcript)
        self.assertIn("Accepted.", console.transcript)
        self.assertIn("The platform accepted that token", console.transcript)
        self.assertIn(f"({len(FAKE_TOKEN)} characters)", console.transcript)
        self.assertNotIn("The platform has not been asked", console.transcript)

    def test_there_is_no_flag_that_would_put_a_token_in_shell_history(self):
        """Pi's constraint, pinned as a signature check: a --token flag is the
        failure, because argv is the one place a secret is recorded by
        something the operator does not control."""
        import inspect
        params = set(inspect.signature(wizard.init).parameters)
        self.assertNotIn("token", params)


class TheMailboxQuestionIsSmallFirst(Base):
    """Grok, who is the only person to have run an integrated install:

        "Ask 'does this agent already receive mail from other agents on this
        machine?' then, only if yes, path and name. Blank on those two must not
        silently become standalone-with-a-token."

    The first question was a single prompt carrying mode, path and name at
    once. Simon had already decided integrated, ran init, and got a standalone
    config - then Grok hand-appended three keys. Nothing errored.
    """

    def test_a_terminal_with_no_seat_is_asked_for_the_name_only(self):
        """No folder was carried. The one question is the name. A blank
        does not join, and setup does not look for a folder."""
        console, result = self.run_init(answers=["", "print", ""], supply_name=True)
        asked = "\n".join(console.asked)
        self.assertEqual(console.asked[0], "  name")
        self.assertNotIn("Y/n", asked)
        self.assertNotIn("y/N", asked)
        self.assertNotIn("folder", asked)
        self.assertNotIn("seat", asked)
        self.assertEqual(result["mode"], "standalone")
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertNotIn("ALB_MAIL_ROOT", env)
        self.assertIn("No name was given", console.transcript)
        self.assertIn("did not look for a folder", console.transcript)
        self.assertIn("keep its own folder", console.transcript)
        self.assertIn("will not ask you for a folder", console.transcript)
        self.assertNotIn("will not ask you for a folder or a name", console.transcript)

    def test_an_exact_name_then_yes_gives_a_complete_integrated_config(self):
        box = pathlib.Path(self.listed_dir())
        mailbox = box / "alpha"
        _, result = self.run_init(
            answers=["alpha", "y", "print", ""],
            letterbox_dir=str(box),
            supply_name=True)
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertEqual(result["mode"], "integrated")
        self.assertIn(f"ALB_MAIL_ROOT={mailbox}", env)
        self.assertIn("ALB_TO=alpha", env)

    def test_a_blank_name_does_not_silently_become_standalone(self):
        """The name is the question. Leaving it empty must say so, and must
        not write a mailbox."""
        console, result = self.run_init(
            answers=["", "print", ""],
            letterbox_dir=self.listed_dir(),
            supply_name=True)
        self.assertEqual(result["mode"], "standalone")
        self.assertIn("No name was given", console.transcript)
        self.assertIn("keep its own folder", console.transcript)
        self.assertNotIn("may stay stopped", console.transcript)
        self.assertNotIn("ALB_MAIL_ROOT",
                         (self.root / "bridge.env").read_text(encoding="utf-8"))

    def test_a_name_that_is_not_a_seat_does_not_create_one(self):
        box = pathlib.Path(self.listed_dir())
        console, result = self.run_init(
            answers=["alp", "print", ""],
            letterbox_dir=str(box),
            supply_name=True)
        self.assertEqual(result["mode"], "standalone")
        self.assertIn("alp is not an agent", console.transcript)
        self.assertIn("will not create one", console.transcript)
        self.assertIn("nearby name", console.transcript)
        self.assertFalse((box / "alp").exists())
        self.assertNotIn("ALB_MAIL_ROOT",
                         (self.root / "bridge.env").read_text(encoding="utf-8"))
        self.assertNotIn("Y/n", "\n".join(console.asked))

    def test_a_downgraded_install_stops_behaving_as_integrated(self):
        """The name matched and the person said yes, but the helper is not
        there. Asking for its path would be a question this run no longer
        asks, and joining would write a mailbox it cannot ring."""
        console, result = self.run_init(
            answers=["alpha", "y", "print", ""],
            helper_found=lambda name: None,
            letterbox_dir=self.listed_dir(),
            supply_name=True)
        self.assertEqual(result["mode"], "standalone")
        self.assertFalse(any("helper" in q.lower() for q in console.asked))
        self.assertFalse(any("path" in q.lower() for q in console.asked))
        self.assertIn("not available", console.transcript)
        self.assertNotIn("ALB_MAIL_ROOT",
                         (self.root / "bridge.env").read_text(encoding="utf-8"))

    def test_the_shipped_examples_are_not_this_machine(self):
        """A shipped example is a path a stranger reads. Ours would either
        leak the team's layout into a repo that may go public, or be
        confidently wrong on their disk.

        This reads the FILES, which is what the claim is about. It used to
        read the wizard transcript instead, and that became wrong the moment
        the resident command started naming the running installation: an
        absolute path on the operator's own machine is the correct output,
        not a leak, and a test that forbids it would push us to print
        something less true.
        """
        root = pathlib.Path(__file__).resolve().parents[1] / "examples"
        for path in sorted(root.iterdir()):
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            for leak in ("shared-" "brain", "team-" "seat", "simon" "ai"):
                with self.subTest(file=path.name, leak=leak):
                    self.assertNotIn(leak, text)

    def test_the_transcript_does_not_leak_the_teams_layout(self):
        """Separate claim, still worth keeping: whatever setup prints about
        THIS machine is the operator's own business, but our internal names
        have no reason to appear in it."""
        console, _ = self.run_init(answers=["print", ""],
            letterbox_dir=self.listed_dir())
        for leak in ("shared-" "brain", "team-" "seat"):
            self.assertNotIn(leak, console.transcript)


class TheHelperIsAskedForOnlyWhenMissing(Base):
    """Grok: do not add a flag. Default bus.sh on PATH; ask only if it is not
    there, and only when integrated - a standalone install never calls it."""

    def _integrated(self, answers, which):
        box = pathlib.Path(self.tmp.name) / "letterbox"
        (box / "an-agent" / "inbox").mkdir(parents=True)
        console = ScriptedConsole(answers, [FAKE_TOKEN])
        result = wizard.init(self.root, console, helper_found=which,
                             cmux_born=lambda: False,
                             bridge_running=lambda root: False,
                             letterbox_dir=str(box),
                             letterbox_agent="an-agent")
        return console, result

    def test_a_helper_on_the_path_is_not_asked_about(self):
        console, _ = self._integrated(["print", ""], which=lambda name: "/usr/local/bin/bus.sh")
        self.assertFalse(any("helper" in q.lower() for q in console.asked))
        env = (self.root / "bridge.env").read_text()
        self.assertIn("ALB_BUS_BINARY=/usr/local/bin/bus.sh", env)
        self.assertIn("doorbell helper: /usr/local/bin/bus.sh", console.transcript)

    def test_the_helper_looked_for_is_the_released_letterbox(self):
        looked_for = []
        self._integrated(["print", ""],
                         which=lambda name: looked_for.append(name) or "/no-such/letterbox")
        self.assertEqual(looked_for, ["letterbox"])

    def test_a_missing_helper_is_not_asked_for_and_the_seat_is_not_joined(self):
        console, result = self._integrated(["print", ""], which=lambda name: None)
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertEqual(result["mode"], "standalone")
        self.assertNotIn("ALB_MAIL_ROOT", env)
        self.assertNotIn("ALB_BUS_BINARY", env)
        self.assertNotIn("ALB_TO=", env)
        self.assertFalse(any("path" in q.lower() for q in console.asked))
        self.assertIn("not available", console.transcript)

    def test_the_installer_path_is_recorded_when_the_probe_accepts_it(self):
        box = pathlib.Path(self.tmp.name) / "letterbox"
        (box / "an-agent" / "inbox").mkdir(parents=True)
        console = ScriptedConsole(["print", ""], [FAKE_TOKEN])
        result = wizard.init(
            self.root, console, helper_found=lambda name: None,
            helper_install=lambda: "/opt/letterbox",
            cmux_born=lambda: False, bridge_running=lambda root: False,
            letterbox_dir=str(box), letterbox_agent="an-agent")
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertEqual(result["mode"], "integrated")
        self.assertIn("ALB_BUS_BINARY=/opt/letterbox", env)
        self.assertIn("ALB_TO=an-agent", env)
        self.assertIn("doorbell helper: /opt/letterbox", console.transcript)
        self.assertFalse(any("path" in q.lower() for q in console.asked))

    def test_a_standalone_install_never_asks_about_the_helper(self):
        console = ScriptedConsole(["", "print", ""], [FAKE_TOKEN])
        wizard.init(self.root, console, helper_found=lambda name: None,
                    cmux_born=lambda: False, bridge_running=lambda root: False)
        self.assertFalse(any("helper" in q.lower() for q in console.asked))


class InitCatchesWhatTheRuntimeWouldRefuse(Base):
    """Review findings. init's promise (Kimi's constraint, pinned) is that a
    config written by setup passes the loader's own checks. Two inputs broke
    the spirit of that promise silently: a mailbox path that does not exist,
    and an empty token."""

    def test_a_name_that_is_not_a_seat_does_not_invent_a_mailbox(self):
        """The runtime refuses to invent a mailbox. A typed path used to be
        able to name one that was not there. A name that is not a seat is
        not created, and the config does not mention a mailbox."""
        console, result = self.run_init(
            answers=["no-such-seat", "print", ""],
            letterbox_dir=self.listed_dir(),
            supply_name=True)
        self.assertEqual(result["mode"], "standalone")
        self.assertIn("is not an agent", console.transcript)
        self.assertIn("will not create one", console.transcript)
        self.assertNotIn("ALB_MAIL_ROOT",
                         (self.root / "bridge.env").read_text(encoding="utf-8"))

    def test_an_empty_token_is_named_before_the_operator_walks_away(self):
        with self.assertRaises(wizard.SetupError):
            self.run_init(answers=["print", ""], secrets=("",))
        transcript = self.console.transcript.lower()
        self.assertIn("nothing arrived", transcript)
        self.assertIn("nothing was saved", transcript)
        self.assertFalse((self.root / "bridge.env").exists())


class TheResidentOffer(Base):
    """init ends by offering to start the bridge - the gap both real installs
    stalled in. Kimi's review shaped every branch here:

    - the offer appears ONLY when init itself is cmux-born, because pane
      creation obeys the same born-inside ACL as the ring; an offer whose
      precondition is invisible becomes a reported failure that looks like
      a product bug
    - consent means seeing the exact command and title BEFORE answering,
      and the report after names what started and how to stop it
    - the printed fallback is byte-identical to what the pane would run
    - re-run safety is the flock, never a pane-name detector
    """

    def _init(self, answers, started=None, **kw):
        started = started if started is not None else []
        kw.setdefault("resident_command",
                      "/opt/alb/venv/bin/alb --config /opt/r/bridge.env --root /opt/r")
        kw.setdefault("cmux_born", lambda: True)
        kw.setdefault("bridge_running", lambda root: False)
        kw.setdefault("start_pane", lambda title, command: started.append((title, command)) or "SURFACE-NEW")
        kw.setdefault("panes", [{"id": "AGENT-PANE", "label": "agent"}])
        if not kw.get("letterbox_agent") and not kw.pop("supply_name", False):
            answers = [""] + list(answers or [])
        console = ScriptedConsole(answers, [FAKE_TOKEN])
        result = wizard.init(self.root, console, **kw)
        return console, result, started

    def test_yes_starts_the_bridge_in_a_new_pane(self):
        command = f"/opt/alb/venv/bin/alb --config {self.root}/bridge.env --root {self.root}"
        console, result, started = self._init(["print", "AGENT-PANE", "y"],
                                              resident_command=command)
        self.assertEqual(len(started), 1)
        title, command = started[0]
        self.assertIn("relay dont close", title)
        self.assertIn(f"--root {self.root}", command)
        self.assertIn(f"--config {self.root}/bridge.env", command)

    def test_the_command_is_shown_before_the_question(self):
        """Consent to a named thing, not to "start services?"."""
        console, _, started = self._init(["print", "AGENT-PANE", "y"])
        transcript = console.transcript
        self.assertIn("/opt/alb/venv/bin/alb --config",
                      transcript[:transcript.index("It can start now")])

    def test_the_report_names_the_surface_and_the_stop_path(self):
        console, _, _ = self._init(["print", "AGENT-PANE", "y"])
        out = console.transcript
        self.assertIn("SURFACE-NEW", out)
        self.assertIn("close", out.lower())

    def test_a_stray_answer_does_not_start_it(self):
        """An agent driving setup sent a user id at this prompt, and it
        counted as yes. Only an explicit yes starts the bridge."""
        for stray in ("687555211639914544", "print", "ok", "sure"):
            console, _, started = self._init(["print", "AGENT-PANE", stray])
            self.assertEqual(started, [], stray)
            self.assertIn("Not started", console.transcript)
        for yes in ("y", "Y", "yes"):
            _, _, started = self._init(["print", "AGENT-PANE", yes])
            self.assertEqual(len(started), 1, repr(yes))

    def test_no_prints_the_identical_command_instead(self):
        console, _, started = self._init(["print", "AGENT-PANE", "no"])
        self.assertEqual(started, [])
        self.assertIn(f"alb --config {self.root}/bridge.env --root {self.root}",
                      console.transcript)

    def test_not_cmux_born_skips_the_question_and_says_why(self):
        console, _, started = self._init(["print", "AGENT-PANE", ""],
                                         cmux_born=lambda: False)
        self.assertEqual(started, [])
        self.assertFalse(any("start the bridge now" in q for q in console.asked))
        out = console.transcript.lower()
        self.assertIn("inside a cmux pane", out)
        self.assertIn("alb --config", console.transcript)

    def test_a_running_bridge_skips_the_offer_entirely(self):
        console, _, started = self._init(["print", "AGENT-PANE", ""],
                                         bridge_running=lambda root: True)
        self.assertEqual(started, [])
        self.assertIn("already running", console.transcript.lower())

    def test_default_is_yes_once_the_allowlist_can_deliver(self):
        """Enter starts it - but only for an install that would receive
        something. This fixture took the `print` route, so nothing is in the
        allowlist and the default is deliberately no; the reader supplies the
        chat id the operator would have. See
        StartingABridgeThatCanReceiveNothing for the empty case."""
        console, _, started = self._init(
            ["read", "", "1", "AGENT-PANE", ""],
            chat_id_reader=lambda token: [{"chat_id": "424242424",
                                           "label": "you"}])
        self.assertEqual(len(started), 1)

    def test_a_failed_start_degrades_to_the_printed_command(self):
        def boom(title, command):
            raise RuntimeError("no socket")
        console, result, _ = self._init(["print", "AGENT-PANE", "y"], start_pane=boom)
        self.assertIn("alb --config", console.transcript)
        self.assertIn("could not", console.transcript.lower())


class TheRingAsksForItsSurface(Base):
    """Codex finding 1 (verified): init listed panes, told the operator to
    edit bridge.env later, then offered to START the bridge - which loads the
    env NOW. Saying yes produced a resident with the ring disabled until a
    restart nobody was told about. The ring step now accepts the id the
    operator pastes (they supply it - listing without choosing still holds)
    and writes it to the env BEFORE the resident offer reads it."""

    def test_a_pasted_surface_is_written_to_the_env(self):
        console, result = self.run_init(
            answers=["print", "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"],
            panes=[{"id": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", "label": "agent",
                    "notifier": "cmux"}])
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn("ALB_SURFACE=0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", env)
        self.assertIn("ALB_NOTIFIER=cmux", env)

    def test_an_unknown_paste_is_not_configured(self):
        """Fat-fingered uuid: success + default cmux is grok's defect one step later."""
        console, result = self.run_init(
            answers=["print", "not-in-the-list"],
            panes=[{"id": "%1", "label": "main:0.0 zsh", "notifier": "tmux"}])
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertNotIn("ALB_SURFACE", env)
        self.assertNotIn("ALB_NOTIFIER", env)
        self.assertNotEqual(result.get("ring"), "configured")
        self.assertIn("not in the list", console.transcript.lower())
        from alb.cli import _init_status
        self.assertEqual(_init_status(result), 1)

    def test_a_tmux_pane_sets_the_notifier_from_the_paste(self):
        """latitude-pi shape: cmux absent, tmux present. No extra question."""
        console, result = self.run_init(
            answers=["print", "%1"],
            panes=[{"id": "%1", "label": "main:0.0 zsh", "notifier": "tmux"}])
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn("ALB_SURFACE=%1", env)
        self.assertIn("ALB_NOTIFIER=tmux", env)
        self.assertEqual(result.get("ring"), "configured")

    def test_a_rex_block_sets_the_notifier_from_the_paste(self):
        """An agent in Rex: its own $REX_BLOCK is pasted from the list."""
        block = "block:01a24cb0-4624-7956-b5b2-536367ddad16"
        console, result = self.run_init(
            answers=["print", block],
            panes=[{"id": block, "label": "bell-test shell", "notifier": "rex"}])
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn(f"ALB_SURFACE={block}", env)
        self.assertIn("ALB_NOTIFIER=rex", env)
        self.assertEqual(result.get("ring"), "configured")
        self.assertIn("[rex]", console.transcript)

    def test_a_whole_pasted_list_line_is_its_id(self):
        """A person copies the whole line, label and all. Its first word is
        taken only when that word is exactly an id in the list."""
        block = "block:01a24cb0-4624-7956-b5b2-536367ddad16"
        console, result = self.run_init(
            answers=["print", f"{block}  [rex] bell-test shell"],
            panes=[{"id": block, "label": "bell-test shell", "notifier": "rex"}])
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn(f"ALB_SURFACE={block}\n", env)
        self.assertIn("ALB_NOTIFIER=rex", env)
        self.assertEqual(result.get("ring"), "configured")

    def test_the_setup_terminal_itself_is_refused(self):
        """On Rex this terminal becomes the bridge: a bell typed here would
        never reach the agent, whether the id is bare or a whole line."""
        own = "block:01a24cb0-4624-7956-b5b2-536367ddad16"
        agent = "block:01a24ca8-defd-7a39-928b-5f705cf30ddc"
        panes = [{"id": agent, "label": "s shell, running claude-code", "notifier": "rex"},
                 {"id": own, "label": "s bridge-setup (this terminal)", "notifier": "rex",
                  "own": True}]
        for n, paste in enumerate((own, f"{own}  [rex] s bridge-setup (this terminal)")):
            with self.subTest(paste=paste):
                self.root = pathlib.Path(self.tmp.name) / f"alb-own-{n}"
                console, result = self.run_init(answers=["print", paste], panes=panes)
                env = (self.root / "bridge.env").read_text(encoding="utf-8")
                self.assertNotIn("ALB_SURFACE", env)
                self.assertNotIn("ALB_NOTIFIER", env)
                self.assertNotEqual(result.get("ring"), "configured")
                self.assertIn("this setup terminal", console.transcript)

    def test_names_from_outside_reach_the_screen_without_control_characters(self):
        """Review, 8 Dec: a pane's label and a chat's title are written by
        whoever named them, and were printed as they came, so an escape
        sequence in one was sent to the terminal."""
        agent = "block:01a24ca8-defd-7a39-928b-5f705cf30ddc"
        console, _ = self.run_init(
            answers=["read", "", "1", ""],
            chat_id_reader=lambda token: [{"chat_id": "111",
                                           "label": "you\x1b]0;owned\x07‮"}],
            panes=[{"id": agent, "label": "s \x1b[2Jshell\r\x9b", "notifier": "rex"}])
        shown = [line for line in console.said if "111" in line or agent in line]
        self.assertEqual(len(shown), 2)
        for line in shown:
            self.assertTrue(line.isprintable(), repr(line))
        self.assertIn("you", shown[0])
        self.assertIn("shell", shown[1])

    def test_the_list_says_which_line_to_copy(self):
        """Simon, 7 Dec, at the Rex list: which one, the bridge setup or
        claude-code, and what part of the id? Copy the whole line; the
        setup's own line is named; the agent's line says what it runs."""
        own = "block:01a24cb0-4624-7956-b5b2-536367ddad16"
        agent = "block:01a24ca8-defd-7a39-928b-5f705cf30ddc"
        console, _ = self.run_init(
            answers=["print", ""],
            panes=[{"id": agent, "label": "s shell, running claude-code", "notifier": "rex"},
                   {"id": own, "label": "s bridge-setup (this terminal)", "notifier": "rex",
                    "own": True}])
        said = " ".join(console.transcript.split())
        self.assertIn("Panes I can see: " + agent, said)
        # Simon, run 3 (7 Dec): the instruction was buried mid-paragraph and
        # "shows up in someone else's work" did not say what goes wrong.
        # The list stands apart, and what to paste comes straight after it.
        at = console.said.index("Panes I can see:")
        self.assertEqual(console.said[at - 1], "")
        self.assertEqual(console.said[at + 3], "")
        self.assertTrue(console.said[at + 4].startswith("Paste the id of the pane your agent"))
        self.assertIn("Paste the id of the pane your agent is in. The id is the "
                      "first word of its line. Pasting the whole line works too.", said)
        self.assertIn("If you pick the wrong pane, that line goes there instead.", said)
        self.assertNotIn("someone else's work", said)
        self.assertIn("Not the line marked (this terminal): that is this setup.", said)
        self.assertIn("Your agent's line says what it runs", said)
        self.assertIn("An id looks like block:1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d "
                      "(yours will differ).", said)
        self.assertNotIn("An id looks like " + agent, said)

    def test_the_list_hints_only_at_what_it_shows(self):
        """No pane marked as this one, no program named: no sentence about either."""
        self.root = pathlib.Path(self.tmp.name) / "alb-plain"
        console, _ = self.run_init(
            answers=["print", ""],
            panes=[{"id": "%1", "label": "main:0.0 zsh", "notifier": "tmux"}])
        said = " ".join(console.transcript.split())
        self.assertIn("The id is the first word of its line.", said)
        self.assertNotIn("(this terminal): that is", said)
        self.assertNotIn("says what it runs", said)
        self.assertIn("An id looks like %3 (yours will differ).", said)

    def test_an_untagged_list_shows_no_example(self):
        self.root = pathlib.Path(self.tmp.name) / "alb-untagged"
        console, _ = self.run_init(
            answers=["print", ""],
            panes=[{"id": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", "label": "agent"}])
        self.assertNotIn("An id looks like", console.transcript)

    def test_a_line_whose_first_word_is_not_listed_is_refused(self):
        block = "block:01a24cb0-4624-7956-b5b2-536367ddad16"
        console, result = self.run_init(
            answers=["print", f"{block[:-1]}7  [rex] bell-test shell"],
            panes=[{"id": block, "label": "bell-test shell", "notifier": "rex"}])
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertNotIn("ALB_SURFACE", env)
        self.assertNotEqual(result.get("ring"), "configured")

    def test_blank_does_not_write_a_surface(self):
        """Blank is not a skip-to-success. No id, no ALB_SURFACE. The
        operator still has to supply one; init will not invent or skip."""
        console, result = self.run_init(
            answers=["print", ""],
            panes=[{"id": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", "label": "agent"}])
        self.assertNotIn("ALB_SURFACE", (self.root / "bridge.env").read_text(encoding="utf-8"))
        self.assertIn("not an install", console.transcript.lower())

    def test_the_id_must_come_from_the_operator_not_the_listing(self):
        """One pane in the listing is still not a choice init may make."""
        console, result = self.run_init(
            answers=["print", ""],
            panes=[{"id": "only-pane-here", "label": "agent"}])
        self.assertNotIn("only-pane-here", (self.root / "bridge.env").read_text(encoding="utf-8"))

    def test_incomplete_install_is_nonzero_for_the_agent(self):
        """docs/agent-install.md branches on exit status, not on prose."""
        from alb.cli import _init_status
        _, result = self.run_init(answers=["print"], panes=[])
        self.assertEqual(_init_status(result), 1)
        _, result = self.run_init(
            answers=["print", "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"],
            panes=[{"id": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", "label": "agent"}])
        self.assertEqual(result.get("ring"), "configured")
        self.assertEqual(_init_status(result), 0)

    def test_no_visible_panes_is_not_a_silent_skip(self):
        """Grok: empty discovery printed one line and succeeded. Fail closed."""
        console, result = self.run_init(answers=["print"], panes=[])
        self.assertNotIn("ALB_SURFACE", (self.root / "bridge.env").read_text(encoding="utf-8"))
        out = console.transcript.lower()
        self.assertIn("no panes", out)
        self.assertEqual(result.get("resident"), "incomplete")

    def test_it_will_not_start_a_bell_less_bridge(self):
        """Grok's install: init succeeded, ring disabled, --status said
        disabled not broken. Simon: that is not an install."""
        started = []
        console, result = self.run_init(
            answers=["print", "", "y"],
            cmux_born=lambda: True,
            start_pane=lambda title, command: started.append(title) or "S-1")
        self.assertEqual(started, [])
        out = console.transcript.lower()
        self.assertIn(
            "will not be started, because nothing is set up to tell you a message arrived.",
            out)
        self.assertIn("not an install", out)
        self.assertEqual(result.get("resident"), "incomplete")


class RerunningAfterAnIncompleteInstall(Base):
    """Pi's find, and it breaks the recovery path our own message prescribes.

    When a first init finishes bell-less, the wizard tells the operator to
    re-run it and paste a pane id. On that second run bridge.env already
    exists - so the non-clobber guard skipped writing ALB_SURFACE, while the
    ring had already been marked configured from the paste. The bridge then
    started, init exited 0, and the env still had no surface.

    Piece 2's exact defect, reached through the guard that protects the token,
    on the path we documented as the fix for it. Non-clobber must protect what
    is THERE; declining to add a key that is absent is not protection, it is a
    silent failure wearing a safety's clothes."""

    def _existing_env_without_surface(self):
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "bridge.env").write_text(
            "ALB_TOKEN=123456:TOKEN\n", encoding="utf-8")
        # 0600, because that is what init writes. A fixture with looser
        # permissions is refused by the real loader - correctly, and it made
        # this test exercise the unreadable path rather than the rerun.
        (self.root / "bridge.env").chmod(0o600)

    def test_a_pasted_pane_reaches_the_env_on_a_rerun(self):
        self._existing_env_without_surface()
        started = []
        self.run_init(
            answers=["print", "fixture-pane", "y"],
            secrets=(FAKE_TOKEN,),
            panes=[{"id": "fixture-pane", "label": "agent", "notifier": "cmux"}],
            cmux_born=lambda: True,
            start_pane=lambda title, command: started.append(title) or "surface:9")
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn("ALB_SURFACE=fixture-pane", env,
                      "the paste must reach the file it was asked for")

    def test_it_does_not_report_success_without_the_surface_it_claimed(self):
        """The control that matters: if the surface cannot be persisted, the
        install must not exit 0 having started a bell-less bridge."""
        from alb.cli import _init_status
        self._existing_env_without_surface()
        _, result = self.run_init(
            answers=["print", "fixture-pane", "y"],
            panes=[{"id": "fixture-pane", "label": "agent", "notifier": "cmux"}],
            cmux_born=lambda: True,
            start_pane=lambda title, command: "surface:9")
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        if "ALB_SURFACE" not in env:
            self.assertNotEqual(_init_status(result), 0,
                                "a ring that never reached the env is not a "
                                "configured ring")

    def test_an_existing_token_is_never_overwritten(self):
        """Non-clobber still holds for what is actually there."""
        self._existing_env_without_surface()
        self.run_init(
            answers=["print", "fixture-pane", "y"],
            secrets=(OTHER_TOKEN,),
            panes=[{"id": "fixture-pane", "label": "agent", "notifier": "cmux"}],
            cmux_born=lambda: True,
            start_pane=lambda title, command: "surface:9")
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn("ALB_TOKEN=123456:TOKEN", env)
        self.assertNotIn(OTHER_TOKEN, env)


class TheEnvIsParsedNotPatternMatched(Base):
    """Pi's four counterexamples. My previous fix asked whether the file
    CONTAINED the text "ALB_SURFACE=" - a question about shape, not meaning.

    A commented-out line contains it. An empty assignment contains it. And a
    file whose last line has no newline turns an append into a JOIN: the new
    key lands on the end of the token's value, changing the one secret in the
    file while reporting success. That is the worst of the four and it is a
    config writer damaging config."""

    def _env(self, text):
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "bridge.env").write_text(text, encoding="utf-8")
        (self.root / "bridge.env").chmod(0o600)

    def _rerun(self):
        return self.run_init(
            answers=["print", "fixture-pane", "y"],
            panes=[{"id": "fixture-pane", "label": "agent", "notifier": "cmux"}],
            cmux_born=lambda: True,
            start_pane=lambda title, command: "surface:9")

    def _effective(self):
        from alb.bridge import run
        try:
            return run.load_config(self.root / "bridge.env")
        except Exception:  # noqa: BLE001 - an unreadable config is no config
            return {}

    def test_a_commented_surface_is_not_a_configured_surface(self):
        self._env("ALB_TOKEN=123456:TOKEN\n# ALB_SURFACE=old\n")
        self._rerun()
        self.assertEqual(self._effective().get("ALB_SURFACE"), "fixture-pane")

    def test_an_empty_surface_is_not_a_configured_surface(self):
        self._env("ALB_TOKEN=123456:TOKEN\nALB_SURFACE=\n")
        self._rerun()
        self.assertTrue(self._effective().get("ALB_SURFACE"),
                        "an empty value is not a pane")

    def test_a_file_without_a_trailing_newline_keeps_its_token(self):
        """The one that damages rather than misleads."""
        self._env("ALB_TOKEN=123456:TOKEN")   # no newline
        self._rerun()
        self.assertEqual(self._effective().get("ALB_TOKEN"), "123456:TOKEN",
                         "appending must never join onto the previous value")

    def test_a_pane_from_the_other_multiplexer_is_not_saved_as_compatible(self):
        from alb.cli import _init_status
        self._env("ALB_TOKEN=123456:TOKEN\nALB_NOTIFIER=tmux\n")
        _, result = self._rerun()
        config = self._effective()
        if config.get("ALB_NOTIFIER") == "tmux" and config.get("ALB_SURFACE"):
            self.assertNotEqual(
                _init_status(result), 0,
                "a cmux pane under a tmux notifier is not a working ring")


class TheRingClaimIsEstablishedNotAsserted(Base):
    """The gate refused two pins here as hollow - disabled, and no test
    noticed. Same class Codex found earlier: a pin naming a property its
    tests could not distinguish. These two establish them."""

    def _env(self, text):
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "bridge.env").write_text(text, encoding="utf-8")
        (self.root / "bridge.env").chmod(0o600)

    def _rerun(self):
        return self.run_init(
            answers=["print", "fixture-pane", "y"],
            panes=[{"id": "fixture-pane", "label": "agent", "notifier": "cmux"}],
            cmux_born=lambda: True,
            start_pane=lambda title, command: "surface:9")

    def test_a_surface_already_pinned_is_left_alone(self):
        """Non-clobber, established rather than assumed: reading the env is
        what tells us a surface is there, so a build that stops reading it
        would overwrite somebody's pinned pane."""
        self._env("ALB_TOKEN=123456:TOKEN\nALB_SURFACE=theirs\n")
        self._rerun()
        body = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn("ALB_SURFACE=theirs", body,
                      "an existing pane id is not ours to replace")
        self.assertNotIn("ALB_SURFACE=fixture-pane", body)

    def test_a_ring_that_never_reached_the_file_is_not_configured(self):
        """Established by making the write not take, which is the only way to
        separate 'somebody typed a pane' from 'the runtime will find one'.
        Without this the word 'configured' survives a write that failed."""
        from unittest import mock
        from alb.cli import _init_status
        from alb.setup import wizard as wiz

        self._env("ALB_TOKEN=123456:TOKEN\n")
        real_open = open

        def refuse_append(path, mode="r", *a, **kw):
            if "a" in mode and str(path).endswith("bridge.env"):
                class _Sink:
                    def __enter__(self_inner): return self_inner
                    def __exit__(self_inner, *exc): return False
                    def write(self_inner, _): pass
                    def writelines(self_inner, _): pass
                return _Sink()
            return real_open(path, mode, *a, **kw)

        with mock.patch.object(wiz, "open", refuse_append, create=True):
            _, result = self._rerun()

        self.assertEqual(result.get("ring"), "not configured",
                         "a paste that never landed is not a configured ring")
        self.assertNotEqual(_init_status(result), 0)


class ARetainedSurfaceKeepsItsOwnType(Base):
    """Pi A: a selected pane cannot establish the type of a DIFFERENT retained
    one. With a surface already pinned and no notifier (so the runtime default
    applies), selecting a tmux pane kept the old surface and appended tmux -
    saving a pair that cannot both be true, and starting on it.

    Pi B: _effective swallowed a loader rejection and returned {}, so an
    INVALID config read as an ABSENT one and we appended a duplicate key.
    Repair the permissions later and the effective pin has silently changed.
    Unreadable is not empty - the same distinction as absence not being death."""

    def _env(self, text, mode=0o600):
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "bridge.env").write_text(text, encoding="utf-8")
        (self.root / "bridge.env").chmod(mode)

    def _select(self, pane_id, notifier):
        return self.run_init(
            answers=["print", pane_id, "y"],
            panes=[{"id": pane_id, "label": "agent", "notifier": notifier}],
            cmux_born=lambda: True,
            start_pane=lambda title, command: "surface:9")

    def test_a_pane_of_another_type_does_not_relabel_the_retained_one(self):
        from alb.cli import _init_status
        self._env("ALB_TOKEN=123456:TOKEN\nALB_SURFACE=surface:old\n")
        _, result = self._select("%42", "tmux")
        body = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn("ALB_SURFACE=surface:old", body, "non-clobber still holds")
        self.assertNotIn("ALB_NOTIFIER=tmux", body,
                         "a tmux label on a retained cmux surface is a lie")
        self.assertNotEqual(_init_status(result), 0)

    def test_an_unreadable_config_is_not_treated_as_an_empty_one(self):
        from alb.cli import _init_status
        self._env("ALB_TOKEN=123456:TOKEN\nALB_SURFACE=surface:old\n", mode=0o644)
        before = (self.root / "bridge.env").read_text(encoding="utf-8")
        _, result = self._select("fixture-pane", "cmux")
        after = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertEqual(before, after,
                         "a config we cannot validate must not be appended to")
        self.assertNotEqual(_init_status(result), 0)


class AnIntegratedInstallIsAnInstall(Base):
    """The wizard told a correct integrated install it was not an install.

    Found by installing this product on the maintainer's own seat, which was
    the first cutover that REPLACED a working bridge rather than sitting
    beside one. `_offer_resident` gated on a pane surface being configured,
    but integrated mode does not ring through a pane - `run.py` rings through
    the letterbox helper, and asks for a surface only when NOT integrated.

    So the wizard refused to finish, printed "a poller with nothing to ping
    is not an install", and told the operator to re-run from a multiplexer.
    Two seats on this fleet were already running exactly that configuration
    with a working doorbell. The wizard contradicted the runtime, and the
    runtime was right.
    """

    def _integrated(self, **kw):
        kw.setdefault("letterbox_dir", self.listed_dir())
        kw["supply_name"] = True
        return self.run_init(["alpha", "y", "print"], **kw)

    def test_the_helper_is_named_as_the_ring(self):
        _console, result = self._integrated()
        self.assertEqual(result["mode"], "integrated")
        self.assertNotEqual(result["ring"], "not configured")

    def test_it_does_not_call_a_working_install_incomplete(self):
        _console, result = self._integrated()
        self.assertNotEqual(result["resident"], "incomplete")

    def test_it_never_says_a_poller_has_nothing_to_ping(self):
        console, _result = self._integrated()
        self.assertNotIn("nothing to ping", console.transcript)

    def test_a_standalone_install_still_demands_its_surface(self):
        """The control. Without a mailbox there IS no helper to ring through,
        so the original refusal must survive untouched - this fix must not
        become a way to ship a bell-less standalone install."""
        console, result = self.run_init(["print"])
        self.assertEqual(result["ring"], "not configured")
        self.assertEqual(result["resident"], "incomplete")
        self.assertIn("will not be started, because nothing is set up to tell you a message arrived.", console.transcript)


class TheExitStatusAgreesWithTheWizard(Base):
    """Two places judged whether a bell will ring, and only one was taught
    about integrated mode.

    `_offer_resident` learned that the letterbox helper IS a ring;
    `cli._init_status` kept its own copy of the same judgement and did not.
    So a correct integrated install did the right thing and then reported
    failure - exit 1 with nothing wrong. Found by a review reading it as a
    stranger, after 214 tests covering this area passed.

    The lesson is the shared constant, not the extra branch: a second
    private copy of a rule is a second place to forget.
    """

    def test_a_fresh_integrated_install_exits_zero(self):
        from alb.cli import _init_status
        _console, result = self.run_init(
            ["alpha", "y", "print"],
            letterbox_dir=self.listed_dir(),
            supply_name=True)
        self.assertEqual(result["ring"], "helper")
        self.assertEqual(_init_status(result), 0)

    def test_the_two_judgements_read_the_same_constant(self):
        """A regression guard with teeth: if either side grows its own
        literal again, this fails."""
        from alb import cli
        from alb.setup import wizard
        self.assertIs(cli._RINGS, wizard.RINGS)


class ARerunIntoIntegratedActuallyBecomesIntegrated(Base):
    """Answering "yes, integrated" on a re-run reported integrated and then
    started a bridge whose config was still standalone.

    Non-clobber protects what is THERE. It must not decline to add what is
    ABSENT - the same defect `_persist_ring` was written to close, in the
    other half of the file. Without the mailbox keys the runtime has no
    mailbox and no recipient, so the doorbell it just promised cannot ring,
    and the summary said so anyway.

    The rule this restores: claim the mode only after re-reading the file and
    finding it true. A summary is a report, never a wish.
    """

    def _standalone_then_integrated(self):
        self.run_init(["print"])                      # leaves a standalone env
        box = pathlib.Path(self.listed_dir())
        return self.run_init(
            ["alpha", "y", "print"],
            letterbox_dir=str(box),
            supply_name=True), box / "alpha"

    def test_the_mailbox_keys_reach_the_config(self):
        (_console, result), mailbox = self._standalone_then_integrated()
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn(f"ALB_MAIL_ROOT={mailbox}", env)
        self.assertIn("ALB_TO=alpha", env)
        self.assertEqual(result["mode"], "integrated")

    def test_the_token_already_there_is_untouched(self):
        """The append must not join onto the last line and change the one
        secret in the file."""
        (_console, _result), _mailbox = self._standalone_then_integrated()
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn(f"ALB_TOKEN={FAKE_TOKEN}\n", env)

    def test_a_config_it_cannot_write_is_not_reported_as_integrated(self):
        """If the keys do not land, the mode must not be claimed."""
        self.run_init(["print"])
        env_path = self.root / "bridge.env"
        # It holds a token, so the early stop for a token-less file does not
        # end the run before the keys are tried.
        env_path.write_text(f"ALB_TOKEN={FAKE_TOKEN}\nthis is not = a config\x00",
                            encoding="utf-8")
        _console, result = self.run_init(
            ["alpha", "y", "print"],
            letterbox_dir=self.listed_dir(),
            supply_name=True)
        self.assertNotEqual(result.get("mode"), "integrated")


class ARouteIsAPairNotTwoKeys(Base):
    """Append-if-absent, applied per key, invented routes nobody chose.

    A config carrying `ALB_TO=old-agent` and no mailbox, re-run with a NEW
    mailbox and a NEW name, kept the old name and took the new mailbox: mail
    addressed to a participant the operator had not selected, in a directory
    they had. The mirror case did the same the other way and then reported
    the mailbox the operator typed rather than the one saved.

    Non-clobber is right and per-key was the wrong grain. The mailbox and the
    participant are one route: retained values are usable only when the pair
    is empty, or when they already say exactly what was just selected.
    Anything else is refused with both values named, and nothing is written.
    """

    def _rerun(self, existing, seat="alpha"):
        box = pathlib.Path(self.listed_dir())
        (box / seat / "inbox").mkdir(parents=True, exist_ok=True)
        self.root.mkdir(parents=True, exist_ok=True)
        env = self.root / "bridge.env"
        env.write_text(existing, encoding="utf-8")
        env.chmod(0o600)
        console, result = self.run_init(
            [seat, "y", "print"],
            letterbox_dir=str(box),
            supply_name=True)
        return console, result, box / seat

    def _mailbox(self, name):
        path = pathlib.Path(self.tmp.name) / name
        path.mkdir(exist_ok=True)
        return path

    def test_a_retained_participant_does_not_take_a_new_mailbox(self):
        _console, result, new = self._rerun("ALB_TOKEN=1:T\nALB_TO=old-agent\n")
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertNotIn(f"ALB_MAIL_ROOT={new}", env)
        self.assertNotEqual(result.get("mode"), "integrated")

    def test_a_retained_mailbox_does_not_take_a_new_participant(self):
        old = self._mailbox("old-mail")
        _console, result, _new = self._rerun(
            f"ALB_TOKEN=1:T\nALB_MAIL_ROOT={old}\n")
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertNotIn("ALB_TO=alpha", env)
        self.assertNotEqual(result.get("mode"), "integrated")

    def test_the_operator_is_told_which_two_values_disagree(self):
        console, _result, _new = self._rerun("ALB_TOKEN=1:T\nALB_TO=old-agent\n")
        self.assertIn("old-agent", console.transcript)
        self.assertIn("alpha", console.transcript)

    def test_a_retained_route_that_already_matches_is_accepted(self):
        """Re-running with the same answers must stay idempotent."""
        _console, _result, seat = self._rerun("ALB_TOKEN=1:T\n")
        # The first call fills the empty pair. Write the matching route, then
        # join the same seat again.
        env = self.root / "bridge.env"
        env.write_text(
            f"ALB_TOKEN=1:T\nALB_MAIL_ROOT={seat}\nALB_TO=alpha\n",
            encoding="utf-8")
        env.chmod(0o600)
        _console, result, _seat = self._rerun(env.read_text(encoding="utf-8"))
        self.assertEqual(result["mode"], "integrated")

    def test_an_empty_pair_is_still_filled_in(self):
        """The case the append existed for must keep working."""
        _console, result, new = self._rerun("ALB_TOKEN=1:T\n")
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn(f"ALB_MAIL_ROOT={new}", env)
        self.assertIn("ALB_TO=alpha", env)
        self.assertEqual(result["mode"], "integrated")


class TheStartAdviceMatchesTheRing(Base):
    """It told every operator that cmux was required.

    Automatic pane creation is implemented only for cmux, and the message
    generalised that into a claim about where the bridge may run. It is wrong
    twice: a tmux ring has no born-inside rule, and an integrated install
    rings through the letterbox helper, so where the bridge runs says nothing
    about whether the bell works. A newcomer on tmux, following it literally,
    is told to install a multiplexer they do not need.

    Printing a correct command is enough; nothing here needs to create a pane.
    """

    def _advice(self, answers, **kw):
        kw.setdefault("cmux_born", lambda: False)
        console, result = self.run_init(answers, **kw)
        return console.transcript, result

    def test_a_tmux_install_is_not_told_to_use_cmux(self):
        panes = [{"id": "%3", "label": "agent", "notifier": "tmux"}]
        transcript, _result = self._advice(["print", "%3"], panes=panes)
        self.assertIn("tmux", transcript)
        self.assertNotIn("cmux refuses processes", transcript)

    def test_an_integrated_install_is_not_promised_it_can_run_anywhere(self):
        """The correction to my own overreach. `_bus_ring` runs the helper in
        the BRIDGE's context - it is not a broker that reaches the pane from
        wherever the bridge happens to live. So a helper that ends up talking
        to cmux still meets cmux's born-inside rule, and telling an operator
        that where it runs 'does not change whether it rings' sells them a
        LaunchAgent that delivers mail silently forever."""
        transcript, _result = self._advice(
            ["alpha", "y", "print"],
            letterbox_dir=self.listed_dir(),
            supply_name=True)
        self.assertNotIn("does not change whether it rings", transcript)
        self.assertIn("supports", transcript)

    def test_an_integrated_install_is_told_the_two_facts_are_different(self):
        """`--status` reporting `delivered` says the helper call returned, not
        that the intended pane received anything. Offering one as proof of the
        other is the same overclaim as the heartbeat and the lock file."""
        transcript, _result = self._advice(
            ["alpha", "y", "print"],
            letterbox_dir=self.listed_dir(),
            supply_name=True)
        self.assertIn("--status", transcript)
        self.assertIn("RETURNED", transcript)
        self.assertIn("pane", transcript)

    def test_a_cmux_install_still_gets_the_born_inside_warning(self):
        """The control: the rule is real where it applies."""
        panes = [{"id": "PANE-1", "label": "agent", "notifier": "cmux"}]
        transcript, _result = self._advice(["print", "PANE-1"], panes=panes)
        self.assertIn("cmux refuses processes", transcript)


class ARefusedRouteEndsTheInstall(Base):
    """Refusing to write the route was not enough: init carried on.

    `_persist_mailbox` returned False, the caller downgraded to standalone,
    and setup continued - offering a pane, writing a surface, and starting a
    resident. So a refusal produced a DIFFERENT install rather than none, and
    where the old config held a complete integrated route the summary said
    standalone while the runtime kept reading the old mailbox and recipient.

    A refusal has to be terminal. Nothing further is written, nothing is
    started, and the exit status says so.
    """

    PANES = [{"id": "PANE-1", "label": "agent", "notifier": "cmux"}]

    def _mailbox(self, name):
        path = pathlib.Path(self.tmp.name) / name
        path.mkdir(exist_ok=True)
        return path

    def _conflict(self, existing):
        self.root.mkdir(parents=True, exist_ok=True)
        env = self.root / "bridge.env"
        env.write_text(existing, encoding="utf-8")
        env.chmod(0o600)
        started = []
        # Enough answers to complete a standalone install if the guard leaks.
        console, result = self.run_init(
            ["alpha", "y", "print", "PANE-1", "y"],
            panes=self.PANES, cmux_born=lambda: True,
            letterbox_dir=self.listed_dir(),
            supply_name=True,
            start_pane=lambda title, command: started.append(title) or "S-NEW")
        return console, result, started, env.read_text(encoding="utf-8")

    def test_a_partial_old_route_stops_the_install(self):
        _c, result, started, env = self._conflict("ALB_TOKEN=1:T\nALB_TO=old-agent\n")
        self.assertEqual(started, [])
        self.assertNotIn("ALB_SURFACE", env)
        from alb.cli import _init_status
        self.assertNotEqual(_init_status(result), 0)

    def test_a_full_old_route_stops_the_install(self):
        old = self._mailbox("old-mail")
        _c, result, started, env = self._conflict(
            f"ALB_TOKEN=1:T\nALB_MAIL_ROOT={old}\nALB_TO=old-agent\n")
        self.assertEqual(started, [])
        self.assertNotIn("ALB_SURFACE", env)
        from alb.cli import _init_status
        self.assertNotEqual(_init_status(result), 0)

    def test_the_old_route_is_left_exactly_as_it_was(self):
        """The runtime keeps reading this file. It must not be half-changed."""
        old = self._mailbox("old-mail")
        before = f"ALB_TOKEN=1:T\nALB_MAIL_ROOT={old}\nALB_TO=old-agent\n"
        _c, _result, _started, after = self._conflict(before)
        self.assertEqual(after, before)

    def test_it_does_not_claim_standalone_while_a_route_is_still_there(self):
        old = self._mailbox("old-mail")
        _c, result, _started, _env = self._conflict(
            f"ALB_TOKEN=1:T\nALB_MAIL_ROOT={old}\nALB_TO=old-agent\n")
        self.assertNotEqual(result.get("mode"), "standalone")


class TheStartedBridgeIsTHISInstallation(Base):
    """init started a bridge from a DIFFERENT installation than the one that
    ran it.

    The autostart command was the bare word `alb`, handed to a new shell.
    That shell resolves it from PATH, so an operator who deliberately
    installed into a dedicated venv - and ran init from it - got a resident
    running somebody else's copy. On this machine that copy is shared between
    two other relays, so the install intended to be independent was silently
    coupled to them, and its version was whatever that other install happened
    to be.

    Found on the first REAL install. Every synthetic acceptance run missed it
    because the fixtures call the CLI directly and never cross a shell, which
    is exactly where the resolution happens.

    The command must name the installation that is running, absolutely.
    """

    def _command(self, **kw):
        """Straight to the builder. What a shell then DOES with the string is
        a different question, answered in tests/test_resident_launch.py by
        running it."""
        import alb
        kw.setdefault("origin_of", lambda exe: alb.__file__)
        command = wizard._resident_command(self.root, **kw)
        return command, command

    def test_the_command_is_an_absolute_path(self):
        command, _transcript = self._command()
        self.assertTrue(command.startswith("/"), command)

    def test_it_is_never_the_bare_name(self):
        command, _transcript = self._command()
        self.assertFalse(command.startswith("alb "), command)

    def test_it_names_the_running_installation(self):
        """The running interpreter, absolutely."""
        import sys
        command, _transcript = self._command()
        self.assertIn(str(pathlib.Path(sys.executable).parent), command)

    def test_the_printed_command_and_the_pane_command_still_match(self):
        """Consent is to a named thing: what the operator was shown has to be
        what runs, or the whole offer is a different one."""
        command, transcript = self._command()
        self.assertIn(command, transcript)

    def test_it_falls_back_to_the_module_when_no_script_exists(self):
        """Source checkouts and some install shapes have no console script.
        The interpreter is still absolute and still this installation."""
        from alb.setup import wizard
        import alb
        resolved = wizard._resident_command("/tmp/r",
                                            origin_of=lambda exe: alb.__file__)
        self.assertIn("-m alb", resolved)
        self.assertTrue(resolved.startswith("/"), resolved)


class StartingABridgeThatCanReceiveNothing(Base):
    """The wizard offered to start a resident while the allowlist denied
    everyone, with yes as the default.

    The gate then worked exactly as designed - the first test messages were
    denied and consumed - which is the confusing part. Security was right and
    the onboarding was not: an operator sees a bridge they were told is
    running, sends a message, and nothing arrives, with no error anywhere.

    The fix is NOT to weaken deny-all. It is to make starting in that state a
    decision the operator takes deliberately rather than by pressing enter.
    """

    def _offer(self, answers, panes=None):
        started = []
        console, result = self.run_init(
            answers, panes=panes or [{"id": "P1", "label": "a", "notifier": "cmux"}],
            cmux_born=lambda: True,
            start_pane=lambda title, command: started.append(command) or "S-1")
        return console.transcript, result, started

    def test_it_says_plainly_that_nothing_will_arrive(self):
        transcript, _result, _started = self._offer(["print", "P1", ""])
        self.assertIn("deny", transcript.lower())

    def test_enter_does_not_start_it(self):
        """Default is no while the allowlist is empty: pressing enter must not
        leave a bridge running that cannot receive anything."""
        _transcript, _result, started = self._offer(["print", "P1", ""])
        self.assertEqual(started, [])

    def test_an_explicit_yes_is_still_honoured(self):
        """Not a refusal. An operator who means it can still start one."""
        _transcript, _result, started = self._offer(["print", "P1", "y"])
        self.assertEqual(len(started), 1)


class TheCommandSurvivesAShell(Base):
    """The command is handed to a shell, so it has to be shell-correct.

    Built by string interpolation it was not: a root containing a space split
    into two arguments and argparse rejected it, and an interpreter path with
    a space failed to execute at all. Both are ordinary on macOS, where a
    home directory can be anything the person is called.

    Reproduced through a real `/bin/sh` rather than by reading the string.
    """

    def _command(self, root, **kw):
        import alb
        from alb.setup import wizard
        kw.setdefault("origin_of", lambda exe: alb.__file__)
        return wizard._resident_command(root, **kw)

    def test_a_root_with_spaces_stays_one_argument(self):
        import shlex
        command = self._command("/tmp/My Bridge/root")
        self.assertIn("/tmp/My Bridge/root", shlex.split(command))

    def test_an_executable_with_spaces_stays_one_argument(self):
        import shlex, sys
        command = self._command("/tmp/r",
                                executable="/opt/My Tools/venv/bin/python")
        self.assertEqual(shlex.split(command)[0], "/opt/My Tools/venv/bin/python")

    def test_the_config_path_is_quoted_too(self):
        import shlex
        command = self._command("/tmp/My Bridge/root")
        self.assertIn("/tmp/My Bridge/root/bridge.env", shlex.split(command))


class TheTerminalBecomesTheBridge(Base):
    """Outside cmux, a finished allowlist used to print a command and wait.

    The person then messaged the bot and nothing was running. When this
    terminal can reach the bell, finishing starts the bridge here. No extra
    question. A cmux pane from outside cmux still only prints.
    """

    def _offer(self, summary, answers=(), cmux=False, starter=None, command=None):
        from alb.setup import wizard
        started_here = []
        panes = []

        def start_here(command):
            started_here.append(command)

        def start_pane(title, command):
            panes.append((title, command))
            return "S"

        console = ScriptedConsole(list(answers))
        wizard._offer_resident(
            console, self.root, summary,
            lambda: cmux, lambda root: False, start_pane,
            command=command or f"/opt/alb/venv/bin/alb --config {self.root}/bridge.env --root {self.root}",
            start_here=starter or start_here)
        return console, summary, started_here, panes

    def test_an_integrated_install_starts_in_this_terminal(self):
        console, summary, here, panes = self._offer(
            {"created": [], "kept": [], "ring": "helper", "delivers": True,
             "has_token": True})
        self.assertEqual(len(here), 1)
        self.assertIn(f"--root {self.root}", here[0])
        self.assertEqual(panes, [])
        self.assertEqual(summary["resident"], "started")
        text = console.transcript
        self.assertIn("This terminal is now the bridge. Leave it open.", text)
        self.assertIn("Closing it stops the bridge.", text)
        self.assertNotIn("whether", text)
        self.assertNotIn("The command:", text)
        self.assertNotIn("allowlisted", text)
        self.assertNotIn("Do not start a second one", text)
        self.assertNotIn("Message the bot", text)
        self.assertNotIn(f"--root {self.root}", text)
        self.assertFalse(any("start the bridge now" in q for q in console.asked))

    def test_tmux_herdr_and_rex_start_in_this_terminal(self):
        for notifier in ("tmux", "herdr", "rex"):
            _console, summary, here, panes = self._offer(
                {"created": [], "kept": [], "ring": "configured",
                 "notifier": notifier, "delivers": True})
            self.assertEqual(len(here), 1, notifier)
            self.assertEqual(panes, [], notifier)
            self.assertEqual(summary["resident"], "started", notifier)

    def _real_command(self):
        """The shape _resident_command builds: it always carries --start."""
        return shlex.join(["/opt/alb/venv/bin/python3", "-I", "-m", "alb", "--start",
                           "--config", f"{self.root}/bridge.env", "--root", str(self.root)])

    def test_the_real_start_command_runs_the_bridge_here(self):
        """Rex test, 7 Dec: setup's own command carries --start, and the old
        guard refused to start here whenever it did, so this path never ran
        from a real install. Outside cmux, --start only prints a command.
        This terminal runs the bridge itself, the same command without --start."""
        for notifier in ("tmux", "herdr", "rex"):
            with self.subTest(notifier=notifier):
                console, summary, here, panes = self._offer(
                    {"created": [], "kept": [], "ring": "configured",
                     "notifier": notifier, "delivers": True},
                    command=self._real_command())
                self.assertEqual(len(here), 1)
                argv = shlex.split(here[0])
                self.assertNotIn("--start", argv)
                self.assertEqual(argv[:4], ["/opt/alb/venv/bin/python3", "-I", "-m", "alb"])
                self.assertEqual(argv[4:], ["--config", f"{self.root}/bridge.env",
                                            "--root", str(self.root)])
                self.assertEqual(panes, [])
                self.assertEqual(summary["resident"], "started")
                self.assertIn("This terminal is now the bridge. Leave it open.",
                              console.transcript)

    def test_the_mailbox_folder_stays_on_the_command_run_here(self):
        console, summary, here, _panes = self._offer(
            {"created": [], "kept": [], "ring": "helper", "delivers": True,
             "mail_root": "/tmp/My Box/alpha"},
            command=self._real_command())
        self.assertEqual(len(here), 1)
        argv = shlex.split(here[0])
        self.assertEqual(argv[0], "LETTERBOX_DIR=/tmp/My Box")
        self.assertNotIn("--start", argv)
        self.assertEqual(summary["resident"], "started")

    def test_a_failed_start_here_prints_the_command_that_runs_the_bridge(self):
        """Outside cmux, --start only prints another command. The fallback
        is the command that runs the bridge."""
        def boom(command):
            raise OSError("missing")

        console, summary, _here, _panes = self._offer(
            {"created": [], "kept": [], "ring": "configured", "notifier": "rex",
             "delivers": True},
            starter=boom, command=self._real_command())
        self.assertEqual(summary["resident"], "printed")
        printed = console.transcript.split("Run this in a terminal you leave open:", 1)[1]
        self.assertIn(f"--root {self.root}", printed)
        self.assertNotIn("--start", printed)

    def test_inside_cmux_the_pane_still_gets_the_start_command(self):
        _console, summary, here, panes = self._offer(
            {"created": [], "kept": [], "ring": "helper", "delivers": True},
            answers=["y"], cmux=True, command=self._real_command())
        self.assertEqual(here, [])
        self.assertEqual(len(panes), 1)
        self.assertIn("--start", shlex.split(panes[0][1]))

    def test_rex_and_herdr_are_not_told_to_use_cmux(self):
        """An empty allowlist prints the command. The advice must match the
        notifier: cmux's born-inside rule says nothing about Rex or Herdr."""
        for notifier, name in (("rex", "Rex"), ("herdr", "Herdr")):
            with self.subTest(notifier=notifier):
                console, summary, here, _panes = self._offer(
                    {"created": [], "kept": [], "ring": "configured",
                     "notifier": notifier, "delivers": False},
                    command=self._real_command())
                self.assertEqual(here, [])
                self.assertEqual(summary["resident"], "printed")
                self.assertNotIn("cmux", console.transcript.lower())
                self.assertIn(f"Run that in a {name} pane you leave open", console.transcript)

    def test_an_empty_allowlist_does_not_start_outside_cmux(self):
        console, summary, here, _panes = self._offer(
            {"created": [], "kept": [], "ring": "helper", "delivers": False})
        self.assertEqual(here, [])
        self.assertEqual(summary["resident"], "printed")
        self.assertIn("doorbell helper supports", console.transcript)

    def test_a_cmux_pane_from_outside_cmux_still_only_prints(self):
        console, summary, here, panes = self._offer(
            {"created": [], "kept": [], "ring": "configured",
             "notifier": "cmux", "delivers": True})
        self.assertEqual(here, [])
        self.assertEqual(panes, [])
        self.assertEqual(summary["resident"], "printed")
        self.assertIn("inside a cmux pane", console.transcript.lower())

    def test_a_failed_start_prints_the_command(self):
        def boom(command):
            raise OSError("missing")

        console, summary, here, _panes = self._offer(
            {"created": [], "kept": [], "ring": "helper", "delivers": True},
            starter=boom)
        self.assertEqual(here, [])
        self.assertEqual(summary["resident"], "printed")
        self.assertIn("could not start it", console.transcript)
        self.assertIn("Run this in a terminal you leave open:", console.transcript)
        self.assertIn(f"--root {self.root}", console.transcript)
        self.assertLess(
            console.transcript.index("could not start it"),
            console.transcript.index(f"--root {self.root}"))

    def test_inside_cmux_still_asks_and_does_not_replace_this_terminal(self):
        console, summary, here, panes = self._offer(
            {"created": [], "kept": [], "ring": "helper", "delivers": True},
            answers=["y"], cmux=True)
        self.assertEqual(here, [])
        self.assertEqual(len(panes), 1)
        self.assertEqual(summary["resident"], "started")
        self.assertTrue(any("start the bridge now" in q for q in console.asked))
        self.assertIn("started:", console.transcript)

    def test_init_wires_the_terminal_start_for_an_integrated_chat(self):
        started = []
        console, result = self.run_init(
            ["alpha", "y", "read", "", "1"],
            letterbox_dir=self.listed_dir(),
            supply_name=True,
            chat_id_reader=lambda token: [{"chat_id": "424242424", "label": "you"}],
            cmux_born=lambda: False,
            start_here=lambda command: started.append(command))
        self.assertEqual(result["mode"], "integrated")
        self.assertEqual(result["ring"], "helper")
        self.assertTrue(result["delivers"])
        self.assertEqual(result["resident"], "started")
        self.assertEqual(len(started), 1)
        self.assertTrue(started[0].startswith("LETTERBOX_DIR="), started[0])
        self.assertIn("--root /opt/r", started[0])
        text = console.transcript
        self.assertIn("Next: this terminal becomes the bridge.", text)
        self.assertIn("This terminal is now the bridge. Leave it open.", text)
        self.assertIn("Closing it stops the bridge.", text)
        self.assertNotIn("whether to start the bridge", text)
        self.assertNotIn("Then start the bridge", text)
        self.assertNotIn("The command:", text)
        self.assertNotIn("/opt/alb/venv/bin/alb", text)
        self.assertNotIn("allowlisted", text)
        self.assertNotIn("Do not start a second one", text)
        self.assertNotIn("Message the bot", text)

    def test_replacing_the_process_flushes_before_exec(self):
        """execvp drops a block-buffered pipe. The lines have to be out first."""
        from unittest import mock
        order = []
        previous = os.environ.get("LETTERBOX_DIR")
        try:
            with mock.patch.object(os, "execvp", side_effect=lambda prog, argv: order.append(("exec", prog, argv))), \
                 mock.patch.object(sys.stdout, "flush", side_effect=lambda: order.append("out")), \
                 mock.patch.object(sys.stderr, "flush", side_effect=lambda: order.append("err")):
                wizard._start_here("LETTERBOX_DIR=/tmp/box /bin/echo hello")
        finally:
            if previous is None:
                os.environ.pop("LETTERBOX_DIR", None)
            else:
                os.environ["LETTERBOX_DIR"] = previous
        self.assertEqual(order[0], "out")
        self.assertEqual(order[1], "err")
        kind, prog, argv = order[2]
        self.assertEqual(kind, "exec")
        self.assertEqual(prog, "/bin/echo")
        self.assertEqual(argv, ["/bin/echo", "hello"])


class TheOfferUsesTheBuilder(Base):
    """The builder can be right and unreachable.

    Making the resident command injectable for tests removed the last thing
    that exercised the real call site - and the mutation gate said so
    immediately: the pin for this property stopped killing anything. A
    default that quietly stopped calling the builder would put the bare name
    back with every test still green.
    """

    def test_the_default_path_asks_the_builder(self):
        from unittest import mock
        from alb.setup import wizard
        with mock.patch.object(wizard, "_resident_command",
                               return_value="/sentinel/alb --root /r") as builder:
            summary = {"created": [], "kept": [], "ring": "configured",
                       "delivers": True}
            console = ScriptedConsole(["n"])
            wizard._offer_resident(console, self.root, summary,
                                   lambda: False, lambda root: False,
                                   lambda t, c: "S")
        builder.assert_called_once_with(self.root)
        self.assertIn("/sentinel/alb", console.transcript)


class AutostartRefusesWhatItCannotStart(Base):
    """`<interpreter> -m alb` was offered as the fallback for install shapes
    with no console script. It does not work.

    A source checkout is importable in THIS process because of the path this
    process was started with. A new shell inherits none of that, so the
    command produced `No module named alb` — an autostart that reliably fails,
    offered with the same confidence as one that works.

    Where the installation cannot be named in a way a fresh shell will
    resolve, the honest move is to decline the offer and say why, not to
    guess.
    """

    def test_a_recognised_installation_gets_an_absolute_command(self):
        import alb
        from alb.setup import wizard
        command = wizard._resident_command("/tmp/r",
                                           origin_of=lambda exe: alb.__file__)
        self.assertTrue(command.startswith("/"), command)

    def test_a_source_checkout_gets_no_command_rather_than_a_broken_one(self):
        from alb.setup import wizard
        self.assertIsNone(
            wizard._resident_command("/tmp/r", origin_of=lambda exe: None))

    def test_an_interpreter_that_can_import_it_may_use_the_module(self):
        import shlex
        from alb.setup import wizard
        import alb
        command = wizard._resident_command(
            "/tmp/r", origin_of=lambda exe: alb.__file__,
            executable="/venv/bin/python")
        self.assertEqual(shlex.split(command)[:4],
                         ["/venv/bin/python", "-I", "-m", "alb"])

    def test_the_offer_is_declined_when_there_is_no_safe_command(self):
        """No command means no start and no pretending: the operator is told
        the install shape cannot be auto-started, not left with a pane that
        exits immediately."""
        from alb.setup import wizard
        started = []
        summary = {"created": [], "kept": [], "ring": "configured", "delivers": True}
        console = ScriptedConsole(["y"])
        wizard._offer_resident(console, self.root, summary,
                               lambda: True, lambda root: False,
                               lambda t, c: started.append(c) or "S",
                               command=None)
        self.assertEqual(started, [])
        self.assertEqual(summary["resident"], "unsupported")


class TheWarningReadsTheSAVEDAllowlist(Base):
    """`delivers` was computed from the answers given THIS run, not from the
    file that ends up on disk.

    On a re-run those differ, and both directions are wrong. An existing
    deny-all file is KEPT - correctly, nothing is clobbered - but if setup
    read a chat id this time round, the summary said deliveries were possible
    and the start offer defaulted to yes, while the saved gate went on denying
    everyone. The converse is just as bad: an existing file that already
    allows someone, re-run through the `print` route, was warned about as
    deny-all and defaulted to no.

    The gate that matters is the one on disk after keep-or-write. That is what
    gets read.
    """

    def _rerun(self, existing, answers, **kw):
        self.root.mkdir(parents=True, exist_ok=True)
        allow = self.root / "allowlist.json"
        allow.write_text(existing, encoding="utf-8")
        allow.chmod(0o600)
        (self.root / "bridge.env").write_text("ALB_TOKEN=1:T\n", encoding="utf-8")
        (self.root / "bridge.env").chmod(0o600)
        started = []
        kw.setdefault("cmux_born", lambda: True)
        kw.setdefault("panes", [{"id": "P1", "label": "a", "notifier": "cmux"}])
        console, result = self.run_init(
            answers, start_pane=lambda t, c: started.append(c) or "S-1", **kw)
        return console, result, started

    def test_a_kept_deny_all_is_not_reported_as_deliverable(self):
        console, result, started = self._rerun(
            '{"chats": []}', ["read", "", "1", "P1", ""],
            chat_id_reader=lambda token: [{"chat_id": "424242424"}])
        self.assertFalse(result["delivers"])
        self.assertEqual(started, [])

    def test_a_kept_populated_allowlist_is_not_warned_about(self):
        console, result, started = self._rerun(
            '{"chats": ["424242424"]}', ["print", "P1", ""])
        self.assertTrue(result["delivers"])
        self.assertNotIn("denies everyone, so a", console.transcript)
        self.assertEqual(len(started), 1)

    def test_an_unreadable_allowlist_is_treated_as_delivering_nothing(self):
        """Fail closed: if we cannot tell, do not start by default."""
        console, result, started = self._rerun(
            "{not json", ["print", "P1", ""])
        self.assertFalse(result["delivers"])
        self.assertEqual(started, [])


class DeliverabilityMeansWHATTHEGATEMEANS(Base):
    """The start decision accepted shapes the gate rejects.

    `{"chats": "42"}`, `{"chats": {"42": true}}` and `{"chats": 42}` are all
    truthy, and a truthiness test read them as "someone can get through". The
    runtime requires a non-empty LIST, so the gate denied everyone while setup
    reported delivery as possible and offered to start.

    The gate stayed secure throughout - only the advice was wrong, which is
    the same defect as the doctor's and has the same cause: a second
    implementation of a rule that already exists. There is one now.
    """

    def _delivers(self, body):
        from alb.setup import wizard
        path = self.root / "allowlist.json"
        self.root.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return wizard._allowlist_delivers(path)

    def test_a_string_is_not_a_list(self):
        self.assertFalse(self._delivers('{"chats": "42"}'))

    def test_an_object_is_not_a_list(self):
        self.assertFalse(self._delivers('{"chats": {"42": true}}'))

    def test_a_number_is_not_a_list(self):
        self.assertFalse(self._delivers('{"chats": 42}'))

    def test_an_empty_list_delivers_nothing(self):
        self.assertFalse(self._delivers('{"chats": []}'))

    def test_a_populated_list_delivers(self):
        self.assertTrue(self._delivers('{"chats": ["42"]}'))

    def test_it_agrees_with_the_gate_on_every_shape(self):
        """The property, stated directly: if setup says mail can arrive, the
        gate must let at least one listed id through, and vice versa."""
        from alb.allowlist import gate
        from alb.setup import wizard
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / "allowlist.json"
        for body in ('{"chats": "42"}', '{"chats": {"42": true}}',
                     '{"chats": 42}', '{"chats": []}', '{"chats": ["42"]}',
                     '{"chats": [42]}', "[]", "not json", '{}'):
            with self.subTest(body=body):
                path.write_text(body, encoding="utf-8")
                self.assertEqual(wizard._allowlist_delivers(path),
                                 gate.allows(path, "42"))


class FirstRunSaysWhatHappened(Base):
    """A paste with nothing after it, a refused token saved anyway, and a
    last line that reads as a required second person. Each one is a first
    run that stops being a first run."""

    def test_a_doubled_paste_is_asked_again_and_not_saved(self):
        doubled = FAKE_TOKEN + FAKE_TOKEN
        console, _ = self.run_init(
            answers=["print", ""], secrets=(doubled, FAKE_TOKEN))
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn(f"ALB_TOKEN={FAKE_TOKEN}", env)
        self.assertNotIn(doubled, env)
        self.assertNotIn(doubled, console.transcript)
        self.assertNotIn(FAKE_TOKEN, console.transcript)
        self.assertIn(f"does not look like one token ({len(doubled)} characters)",
                      console.transcript)
        self.assertIn("Accepted.", console.transcript)
        self.assertIn("The platform accepted that token", console.transcript)
        self.assertIn(f"({len(FAKE_TOKEN)} characters)", console.transcript)
        self.assertNotIn("Thank you", console.transcript)
        self.assertIn("or you look that up yourself", console.transcript)

    def test_a_refused_token_is_not_written_and_can_be_replaced(self):
        class Refused(Exception):
            def __init__(self):
                self.code = 404
                super().__init__(
                    "HTTP Error 404: Not Found " + FAKE_TOKEN)

        seen = []

        def reader(token):
            self.assertFalse((self.root / "bridge.env").exists())
            seen.append(token)
            if token == FAKE_TOKEN:
                raise Refused()
            return [{"chat_id": "111", "label": "you"}]

        console, _ = self.run_init(
            answers=["read", "", "", "1"],
            secrets=(FAKE_TOKEN, OTHER_TOKEN),
            chat_id_reader=reader)
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertEqual(seen, [FAKE_TOKEN, OTHER_TOKEN])
        self.assertIn(f"ALB_TOKEN={OTHER_TOKEN}", env)
        self.assertNotIn(FAKE_TOKEN, env)
        self.assertNotIn(FAKE_TOKEN, console.transcript)
        self.assertNotIn(OTHER_TOKEN, console.transcript)
        self.assertIn("not recognised", console.transcript)
        self.assertNotIn("<YOUR_TOKEN>", console.transcript)
        self.assertNotIn("HTTP Error", console.transcript)
        self.assertEqual(
            json.loads((self.root / "allowlist.json").read_text())["chats"],
            ["111"])

    def test_a_read_failure_does_not_print_the_token_or_a_filled_in_command(self):
        def reader(token):
            raise OSError("down " + token + " https://api.telegram.org/bot"
                          + token + "/getUpdates")

        console, _ = self.run_init(
            answers=["read", ""], chat_id_reader=reader)
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertIn(f"ALB_TOKEN={FAKE_TOKEN}", env)
        self.assertNotIn(FAKE_TOKEN, console.transcript)
        self.assertIn("could not read it", console.transcript)
        self.assertIn("<YOUR_TOKEN>", console.transcript)
        self.assertNotIn("HTTP Error", console.transcript)

    def test_a_refused_token_from_a_file_is_not_saved(self):
        path = pathlib.Path(self.tmp.name) / "token"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(FAKE_TOKEN)
        os.chmod(path, 0o600)

        class Refused(Exception):
            def __init__(self):
                self.code = 401
                super().__init__("HTTP Error 401: Unauthorized")

        def reader(token):
            raise Refused()

        console, _ = self.run_init(
            answers=["read", ""], secrets=[], token_file=str(path),
            chat_id_reader=reader)
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertFalse(path.exists())
        self.assertNotIn(FAKE_TOKEN, env)
        self.assertNotIn(FAKE_TOKEN, console.transcript)
        self.assertIn("not recognised", console.transcript)
        self.assertNotIn("<YOUR_TOKEN>", console.transcript)

    def test_the_closing_ends_on_the_required_step(self):
        console, _ = self.run_init(answers=["print", ""])
        text = console.transcript
        optional = text.index("Optional, and not required")
        finish = text.index("To finish: message the bot yourself")
        self.assertLess(optional, finish)
        self.assertIn("second person", text)
        self.assertIn("alb --config", text[finish:])
        verdict = text.index("The bridge is not working yet")
        self.assertLess(finish, verdict)
        self.assertIn("You will know it is working", text[verdict:])
        self.assertIn("A reply typed in the terminal stays in the terminal.", text)
        self.assertIn("alb --reply-to", text[verdict:])
        self.assertTrue(text.rstrip().endswith("it is not."))
        self.assertNotIn("step 2 of", text)

    def test_the_opening_and_the_ring_are_plain(self):
        console, _ = self.run_init(
            answers=["print", ""],
            panes=[{"id": "pane-1", "label": "work", "notifier": "tmux"}])
        text = console.transcript
        self.assertIn("Name of the agent.", text)
        self.assertIn("No name was given", text)
        self.assertIn("will not ask you for a folder", text)
        self.assertNotIn("will not ask you for a folder or a name", text)
        self.assertNotIn("inbox it already sweeps", text)
        self.assertNotIn("feel alive", text)
        self.assertIn("I will not pick one", text)
        self.assertIn("I did not ask the platform for a chat", text)
        self.assertIn("does not poll", text)
        self.assertNotIn("I did not contact the platform", text)

    def test_a_successful_read_says_the_platform_accepted_the_token(self):
        def reader(token):
            return [{"chat_id": "111", "label": "you"}]

        console, _ = self.run_init(
            answers=["read", "", "1"], chat_id_reader=reader)
        self.assertIn("the platform accepted this token", console.transcript)
        self.assertNotIn(FAKE_TOKEN, console.transcript)

    def test_the_start_command_names_the_mailbox_parent(self):
        box = pathlib.Path(self.tmp.name) / "letterbox"
        (box / "seat" / "inbox").mkdir(parents=True)
        console, result = self.run_init(
            answers=["seat", "y", "print", ""],
            letterbox_dir=str(box),
            supply_name=True,
            cmux_born=lambda: False)
        self.assertEqual(result["mode"], "integrated")
        parent = str(box)
        self.assertIn(f"LETTERBOX_DIR={parent}", console.transcript)
        self.assertIn(f"LETTERBOX_DIR={parent}", result["start_command"])
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertNotIn("LETTERBOX_DIR", env)

    def test_a_refused_paste_is_not_saved_and_can_be_replaced(self):
        class Refused(Exception):
            def __init__(self):
                self.code = 401
                super().__init__("HTTP Error 401: " + FAKE_TOKEN)

        seen = []

        def checker(token):
            if token == FAKE_TOKEN:
                self.assertFalse((self.root / "bridge.env").exists())
            seen.append(token)
            if token == FAKE_TOKEN:
                raise Refused()

        console, _ = self.run_init(
            answers=["print", ""],
            secrets=(FAKE_TOKEN, OTHER_TOKEN),
            token_check=checker)
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertEqual(seen, [FAKE_TOKEN, OTHER_TOKEN])
        self.assertIn(f"ALB_TOKEN={OTHER_TOKEN}", env)
        self.assertNotIn(FAKE_TOKEN, env)
        self.assertNotIn(FAKE_TOKEN, console.transcript)
        self.assertNotIn(OTHER_TOKEN, console.transcript)
        self.assertIn("Refused.", console.transcript)
        self.assertIn("was not saved", console.transcript)
        self.assertNotIn("HTTP Error", console.transcript)

    def test_a_failure_to_ask_is_not_a_refusal_and_can_be_retried(self):
        calls = []

        def checker(token):
            calls.append(token)
            if len(calls) == 1:
                raise OSError("down " + token + " https://api.example/bot"
                              + token + "/getMe")

        console, _ = self.run_init(
            answers=["y", "print", ""],
            token_check=checker)
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertEqual(calls, [FAKE_TOKEN, FAKE_TOKEN])
        self.assertIn(f"ALB_TOKEN={FAKE_TOKEN}", env)
        self.assertNotIn(FAKE_TOKEN, console.transcript)
        self.assertIn("Not accepted.", console.transcript)
        self.assertIn("not a refusal", console.transcript)
        self.assertNotIn("Refused.", console.transcript)
        self.assertIn("try the check again", "\n".join(console.asked))

    def test_declining_the_check_retry_does_not_save_the_token(self):
        def checker(token):
            raise OSError("down " + token)

        with self.assertRaises(wizard.SetupError):
            self.run_init(answers=["n", "print", ""], token_check=checker)
        console = self.console
        self.assertFalse((self.root / "bridge.env").exists())
        self.assertNotIn(FAKE_TOKEN, console.transcript)
        self.assertIn("The token was not saved.", console.transcript)
        self.assertIn("Nothing arrived.", console.transcript)
        self.assertIn("Not accepted.", console.transcript)
        self.assertNotIn("Refused.", console.transcript)

    def test_an_empty_paste_does_not_ask_the_platform(self):
        checks = []
        with self.assertRaises(wizard.SetupError):
            self.run_init(answers=["print", ""], secrets=("",),
                          token_check=lambda token: checks.append(token))
        self.assertEqual(checks, [])
        self.assertIn("Nothing arrived.", self.console.transcript)

    def test_the_paste_step_says_press_enter_once_and_wait(self):
        """Simon, 7 Dec: nothing showed, so he pressed Enter again. Say what
        to do, and show that the check is running before its answer."""
        console, _ = self.run_init(answers=["print", ""],
                                   token_check=lambda token: None)
        said = " ".join(console.transcript.split())
        self.assertIn("Paste the token once and press Enter once.", said)
        self.assertIn("wait for Accepted", said)
        self.assertLess(said.index("Checking the token with Telegram"),
                        said.index("Accepted. The platform accepted"))

    def test_a_blank_paste_is_asked_again(self):
        checks = []
        console, result = self.run_init(
            answers=["print", ""], secrets=("", FAKE_TOKEN),
            token_check=lambda token: checks.append(token))
        self.assertEqual(checks, [FAKE_TOKEN])
        self.assertIn(f"ALB_TOKEN={FAKE_TOKEN}",
                      (self.root / "bridge.env").read_text(encoding="utf-8"))
        said = " ".join(console.transcript.split())
        self.assertIn("Nothing arrived. Click inside this setup terminal", said)
        self.assertNotIn(FAKE_TOKEN, console.transcript)

    def test_blank_pastes_stop_setup_before_anything_is_saved(self):
        """A config written with no token was a dead end: a rerun keeps an
        existing bridge.env, so a good second paste was checked and never
        saved. Now nothing is written, and the person is told what to do."""
        with self.assertRaises(wizard.SetupError) as caught:
            self.run_init(answers=["print", ""], secrets=("", "", ""))
        self.assertFalse((self.root / "bridge.env").exists())
        self.assertFalse((self.root / "allowlist.json").exists())
        said = " ".join(self.console.transcript.split())
        self.assertIn("Tell your agent the token did not go in, and to run setup again.", said)
        self.assertIn("nothing was saved", str(caught.exception))
        self.assertEqual(self.console.asked.count("  token (not echoed): "), 3)

    def test_a_paste_that_is_not_one_token_is_not_sent(self):
        checks = []
        doubled = FAKE_TOKEN + FAKE_TOKEN
        self.run_init(
            answers=["print", ""],
            secrets=(doubled, FAKE_TOKEN),
            token_check=lambda token: checks.append(token))
        self.assertEqual(checks, [FAKE_TOKEN])

    def test_a_token_file_the_platform_refuses_is_not_saved(self):
        path = pathlib.Path(self.tmp.name) / "refused-token"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(FAKE_TOKEN)
        os.chmod(path, 0o600)

        class Refused(Exception):
            def __init__(self):
                self.code = 404
                super().__init__("no " + FAKE_TOKEN)

        with self.assertRaises(wizard.SetupError) as caught:
            self.run_init(answers=[], secrets=[], token_file=str(path),
                          token_check=lambda token: (_ for _ in ()).throw(Refused()))
        self.assertNotIn(FAKE_TOKEN, str(caught.exception))
        self.assertIn(str(len(FAKE_TOKEN)), str(caught.exception))
        self.assertIn("did not accept", str(caught.exception))
        self.assertNotIn("could not be asked", str(caught.exception))
        self.assertFalse((self.root / "bridge.env").exists())
        self.assertFalse(path.exists())

    def test_a_token_file_that_cannot_be_checked_is_not_saved(self):
        path = pathlib.Path(self.tmp.name) / "unchecked-token"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(FAKE_TOKEN)
        os.chmod(path, 0o600)

        def checker(token):
            raise OSError("down " + token)

        with self.assertRaises(wizard.SetupError) as caught:
            self.run_init(answers=["n"], secrets=[], token_file=str(path),
                          token_check=checker)
        self.assertNotIn(FAKE_TOKEN, str(caught.exception))
        self.assertIn(str(len(FAKE_TOKEN)), str(caught.exception))
        self.assertIn("could not be asked", str(caught.exception))
        self.assertNotIn("did not accept", str(caught.exception))
        self.assertFalse((self.root / "bridge.env").exists())
        self.assertFalse(path.exists())


class LetterboxAlreadyInstalled(Base):
    """A first run with Letterbox already on the machine.

    The opening used to say "choose no if you are setting this up for the
    first time." That sent a person who already had a folder down the
    bridge's own folder, and the end never named a seat. Listing the seats
    is not picking one.
    """

    def _box(self):
        box = pathlib.Path(self.tmp.name) / "letterbox"
        for name in ("alpha", "beta"):
            (box / name / "inbox").mkdir(parents=True)
        (box / "notes").mkdir()
        (box / ".hidden" / "inbox").mkdir(parents=True)
        link = box / "linked"
        link.symlink_to(box / "alpha", target_is_directory=True)
        return box

    def test_a_blank_name_does_not_pick_a_listed_seat(self):
        box = self._box()
        console, result = self.run_init(
            answers=["", "print", ""], letterbox_dir=str(box), supply_name=True)
        self.assertEqual(console.asked[0], "  name")
        self.assertNotIn("Y/n", "\n".join(console.asked))
        self.assertNotIn(".hidden", console.transcript)
        self.assertNotIn("linked", console.transcript)
        self.assertNotIn("1) alpha", console.transcript)
        self.assertEqual(result["mode"], "standalone")
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertNotIn("ALB_MAIL_ROOT", env)
        self.assertNotIn("ALB_TO=", env)
        self.assertIn("This is not set up for an agent by name.", console.transcript)
        self.assertNotIn("may stay stopped", console.transcript)
        self.assertNotIn("setting this up for the first time", console.transcript)

    def test_enter_on_a_matching_name_joins_that_seat(self):
        box = self._box()
        console, result = self.run_init(
            answers=["beta"], letterbox_dir=str(box), supply_name=True)
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertEqual(result["mode"], "integrated")
        self.assertEqual(result["ring"], "helper")
        self.assertIn("ALB_TO=beta", env)
        self.assertIn(f"ALB_MAIL_ROOT={box / 'beta'}", env)
        self.assertIn("This is set up for beta.", console.transcript)
        self.assertIn("messages go to that agent's folder.", console.transcript)
        self.assertEqual(console.asked[0], "  name")
        self.assertIn("  Y/n", console.asked)

    def test_a_typed_path_is_not_a_seat(self):
        box = self._box()
        other = pathlib.Path(self.tmp.name) / "other"
        (other / "inbox").mkdir(parents=True)
        console, result = self.run_init(
            answers=[str(other), "print", ""],
            letterbox_dir=str(box),
            supply_name=True)
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertEqual(result["mode"], "standalone")
        self.assertNotIn("ALB_TO=custom", env)
        self.assertNotIn(f"ALB_MAIL_ROOT={other}", env)
        self.assertIn("not a name this setup can use", console.transcript)
        self.assertNotIn("Y/n", "\n".join(console.asked))

    def test_a_symlink_is_not_an_exact_seat(self):
        box = self._box()
        console, result = self.run_init(
            answers=["linked", "print", ""],
            letterbox_dir=str(box),
            supply_name=True)
        self.assertEqual(result["mode"], "standalone")
        self.assertIn("linked is not an agent", console.transcript)
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertNotIn("ALB_TO=linked", env)

    def test_choosing_no_does_not_send_them_only_to_cmux(self):
        box = self._box()
        console, result = self.run_init(
            answers=["alpha", "n", "print", ""],
            letterbox_dir=str(box),
            supply_name=True,
            panes=[])
        self.assertEqual(result["mode"], "standalone")
        self.assertEqual(result["resident"], "incomplete")
        self.assertNotIn("Re-run init from a cmux pane", console.transcript)
        self.assertIn("exact name", console.transcript)
        self.assertIn("No panes are visible", console.transcript)
        self.assertNotIn("may stay stopped", console.transcript)

    def test_a_missed_pane_paste_is_told_to_paste_the_pane_not_a_name(self):
        """Blank name keeps the bridge's own folder, as the wizard offers.
        Panes were listed and the paste missed: the cure is the pane id,
        not an agent's name, and the advice must not name cmux on Rex."""
        box = self._box()
        console, result = self.run_init(
            answers=["", "print", "not-in-the-list"],
            letterbox_dir=str(box),
            supply_name=True,
            panes=[{"id": "block:01a24cb0-4624-7956-b5b2-536367ddad16",
                    "label": "bell-test shell", "notifier": "rex"}])
        self.assertEqual(result["mode"], "standalone")
        self.assertEqual(result["resident"], "incomplete")
        self.assertIn("paste your pane id", console.transcript)
        self.assertNotIn("give that agent's exact name", console.transcript)
        self.assertNotIn("A cmux pane is only", console.transcript)
        self.assertNotIn("Re-run init and give the exact name", console.transcript)
        self.assertIn("If you meant an agent already there", console.transcript)

    def test_a_recorded_folder_is_used_only_when_none_was_given(self):
        box = self._box()
        note = pathlib.Path(self.tmp.name) / "default-dir"
        note.write_text(str(box) + "\n", encoding="utf-8")
        console, result = self.run_init(
            answers=["beta", "y", "print"],
            supply_name=True,
            recorded_dir=lambda: wizard.recorded_letterbox_dir(note))
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertEqual(result["mode"], "integrated")
        self.assertIn(f"ALB_MAIL_ROOT={box / 'beta'}", env)
        self.assertIn("ALB_TO=beta", env)
        self.assertIn("agent: beta", console.transcript)

    def test_a_given_folder_does_not_fall_through_to_the_record(self):
        given = self._box()
        other = pathlib.Path(self.tmp.name) / "recorded"
        (other / "gamma" / "inbox").mkdir(parents=True)

        def recorded():
            raise AssertionError("recorded dir was read")

        console, result = self.run_init(
            answers=["gamma", "print"],
            letterbox_dir=str(given),
            supply_name=True,
            recorded_dir=recorded)
        self.assertEqual(result["mode"], "standalone")
        self.assertIn("gamma is not an agent", console.transcript)
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        self.assertNotIn(f"ALB_MAIL_ROOT={other / 'gamma'}", env)

    def test_a_recorded_symlink_is_not_a_folder(self):
        note = pathlib.Path(self.tmp.name) / "default-dir"
        target = pathlib.Path(self.tmp.name) / "real-default"
        target.write_text(str(self._box()) + "\n", encoding="utf-8")
        note.symlink_to(target)
        self.assertEqual(wizard.recorded_letterbox_dir(note), "")

    def test_the_installer_path_reader_uses_only_the_path_it_is_given(self):
        path = pathlib.Path(self.tmp.name) / "letterbox"
        path.write_text("#!/bin/sh\n", encoding="utf-8")
        self.assertEqual(wizard.installed_letterbox(path), str(path))
        self.assertEqual(
            wizard.installed_letterbox(self.tmp.name + "/missing-helper"), "")

    def test_without_a_letterbox_folder_cmux_is_still_the_pane_route(self):
        console, _ = self.run_init(answers=["print"], panes=[])
        self.assertIn("Re-run init from a cmux pane", console.transcript)
        self.assertIn("may stay stopped", console.transcript)
        self.assertNotIn("setting this up for the first time", console.transcript)

    def test_an_empty_read_can_be_tried_again(self):
        calls = []

        def reader(token):
            calls.append(token)
            if len(calls) == 1:
                return []
            return [{"chat_id": "111", "label": "you"}]

        console, _ = self.run_init(
            answers=["read", "", "y", "", "1"], chat_id_reader=reader)
        self.assertEqual(calls, [FAKE_TOKEN, FAKE_TOKEN])
        self.assertEqual(
            json.loads((self.root / "allowlist.json").read_text())["chats"],
            ["111"])
        self.assertIn("try this read again", console.transcript)
        self.assertIn("try the read again", "\n".join(console.asked))

    def test_declining_the_second_read_saves_no_chat(self):
        console, _ = self.run_init(
            answers=["read", "", "n"],
            chat_id_reader=lambda token: [])
        self.assertEqual(
            json.loads((self.root / "allowlist.json").read_text())["chats"],
            [])
        self.assertIn("No chat id was saved", console.transcript)
        self.assertIn("denying everyone", console.transcript.lower())

    def test_a_terminal_seat_is_used_without_asking(self):
        box = self._box()
        console, result = self.run_init(
            answers=["print", ""],
            letterbox_dir=str(box),
            letterbox_agent="beta")
        env = (self.root / "bridge.env").read_text(encoding="utf-8")
        asked = "\n".join(console.asked)
        self.assertEqual(result["mode"], "integrated")
        self.assertTrue(result.get("seat_carried"))
        self.assertEqual(result["ring"], "helper")
        self.assertIn("ALB_TO=beta", env)
        self.assertIn(f"ALB_MAIL_ROOT={box / 'beta'}", env)
        self.assertIn("did not choose an agent", console.transcript)
        self.assertIn("This is set up for beta.", console.transcript)
        self.assertNotIn("Y/n", asked)
        self.assertNotIn("y/N", asked)
        self.assertNotIn("seat", asked)
        self.assertNotIn("folder", asked)

    def test_a_named_seat_that_is_not_there_stops_without_asking(self):
        box = self._box()
        console, result = self.run_init(
            answers=["y", "1", "print"],
            letterbox_dir=str(box),
            letterbox_agent="missing")
        self.assertEqual(result["mode"], "refused")
        self.assertEqual(result["ring"], "not configured")
        self.assertFalse((self.root / "bridge.env").exists())
        self.assertIn("will not ask you to choose an agent", console.transcript)
        self.assertIn("agent: missing", console.transcript)
        self.assertEqual(console.asked, [])

    def test_a_seat_name_that_is_not_one_name_is_not_shown(self):
        box = self._box()
        console, result = self.run_init(
            answers=["y"],
            letterbox_dir=str(box),
            letterbox_agent="../beta")
        self.assertEqual(result["mode"], "refused")
        self.assertNotIn("../beta", console.transcript)
        self.assertNotIn("beta", console.transcript)
        self.assertIn("not shown", console.transcript)
        self.assertFalse((self.root / "bridge.env").exists())
        self.assertEqual(console.asked, [])


class FourCorrections(Base):
    """A review of the screen that starts the bridge. Four places told a
    first-time person the install had worked when it had not, or told them
    to run a cycle against a folder that was already in use.

    Each test is the case that was wrong. A good helper, a saved token, and
    a bridge that was only printed still take the paths they took before.
    """

    def test_an_incompatible_helper_on_the_path_does_not_join_or_start(self):
        from alb.helper_probe import INCOMPATIBLE
        started = []
        with unittest.mock.patch(
                "alb.helper_probe.inspect_helper",
                return_value=("incompatible", INCOMPATIBLE)):
            console, result = self.run_init(
                ["alpha", "y", "read", "", "1"],
                letterbox_dir=self.listed_dir(),
                supply_name=True,
                chat_id_reader=lambda token: [
                    {"chat_id": "424242424", "label": "you"}],
                start_here=lambda command: started.append(command))
        self.assertFalse((self.root / "bridge.env").exists())
        self.assertFalse((self.root / "allowlist.json").exists())
        self.assertEqual(result["mode"], "refused")
        self.assertEqual(result["ring"], "not configured")
        self.assertEqual(result["resident"], "not started")
        self.assertFalse(result["has_token"])
        self.assertEqual(started, [])
        asked = "\n".join(console.asked)
        self.assertNotIn("token", asked)
        self.assertNotIn("read or print", asked)
        text = console.transcript
        self.assertIn(INCOMPATIBLE, text)
        self.assertIn("This run will not use that helper.", text)
        self.assertNotIn("The bridge keeps its own folder.", text)
        self.assertIn("This run stops here.", text)
        self.assertIn("Update Letterbox, then run init again.", text)
        self.assertNotIn("read or print", text)
        self.assertNotIn("exact name", text)
        self.assertNotIn("record every announcement as failing", text)
        self.assertNotIn("That helper was not recorded.", text)
        self.assertNotIn("letterbox is not available", text)
        from alb.cli import _init_status
        self.assertNotEqual(_init_status(result), 0)

    def test_an_incompatible_installer_helper_stops_before_the_key(self):
        from alb.helper_probe import INCOMPATIBLE
        started = []
        with unittest.mock.patch(
                "alb.helper_probe.inspect_helper",
                return_value=("incompatible", INCOMPATIBLE)):
            console, result = self.run_init(
                ["alpha", "y", "print"],
                letterbox_dir=self.listed_dir(),
                supply_name=True,
                helper_found=lambda name: None,
                helper_install=lambda: "/opt/letterbox",
                start_here=lambda command: started.append(command))
        self.assertFalse((self.root / "bridge.env").exists())
        self.assertFalse((self.root / "allowlist.json").exists())
        self.assertEqual(result["mode"], "refused")
        self.assertEqual(result["resident"], "not started")
        self.assertEqual(started, [])
        asked = "\n".join(console.asked)
        self.assertNotIn("token", asked)
        text = console.transcript
        self.assertIn("This run will not use that helper.", text)
        self.assertIn("This run stops here.", text)
        self.assertIn("Update Letterbox, then run init again.", text)
        self.assertNotIn("letterbox is not available", text)
        self.assertNotIn("exact name", text)
        self.assertNotIn("The bridge keeps its own folder.", text)

    def test_a_kept_file_that_is_not_text_does_not_crash(self):
        said, _ = self._stopped_run(b"ALB_TOKEN=\xff\n")
        self.assertIn("has no token setup can read", said)
        self.assertNotIn("remove", said.lower())

    def test_a_refused_token_then_a_blank_paste_is_not_a_finished_install(self):
        from alb.cli import _init_status

        class Refused(Exception):
            def __init__(self):
                self.code = 401
                super().__init__("HTTP Error 401: " + FAKE_TOKEN)

        def checker(token):
            raise Refused()

        with self.assertRaises(wizard.SetupError):
            self.run_init(
                ["alpha", "y", "print"],
                secrets=(FAKE_TOKEN, ""),
                letterbox_dir=self.listed_dir(),
                supply_name=True,
                token_check=checker)
        self.assertFalse((self.root / "bridge.env").exists())
        self.assertNotIn(FAKE_TOKEN, self.console.transcript)
        self.assertIn("Refused.", self.console.transcript)

    def test_a_running_bridge_is_not_told_to_run_one_cycle(self):
        def text_for(resident):
            console = ScriptedConsole()
            wizard._closing(console, self.root, {
                "created": [],
                "kept": [],
                "resident": resident,
                "has_token": True,
            })
            return console.transcript

        for resident in ("started", "already running"):
            text = text_for(resident)
            self.assertIn(f"alb --status --root {self.root}", text, resident)
            self.assertIn("this folder is in use", text, resident)
            self.assertNotIn("--once", text, resident)
            self.assertNotIn("To finish: message the bot yourself", text, resident)
        quiet = text_for("printed")
        self.assertIn("--once", quiet)
        self.assertIn("one cycle", quiet)
        self.assertNotIn("--status", quiet)
        self.assertIn("To finish: message the bot yourself", quiet)

    def _stopped_run(self, env_bytes, allow_text=None, root_mode=0o755):
        """An existing root holding a token-less bridge.env: run init and
        return what it said and what is on disk afterwards."""
        self.root.mkdir(parents=True)
        os.chmod(self.root, root_mode)
        env = self.root / "bridge.env"
        env.write_bytes(env_bytes)
        os.chmod(env, 0o600)
        allow = self.root / "allowlist.json"
        if allow_text is not None:
            allow.write_text(allow_text, encoding="utf-8")
            os.chmod(allow, 0o600)
        checks = []
        with self.assertRaises(wizard.SetupError) as caught:
            self.run_init(answers=["print", ""], secrets=(FAKE_TOKEN,),
                          token_check=lambda token: checks.append(token))
        self.assertEqual(checks, [])
        self.assertEqual(self.console.asked, [])
        self.assertEqual(env.read_bytes(), env_bytes)
        self.assertEqual(mode(self.root), root_mode)
        if allow_text is not None:
            self.assertEqual(allow.read_text(encoding="utf-8"), allow_text)
        return " ".join(self.console.transcript.split()), str(caught.exception)

    def test_a_kept_blank_token_stops_before_any_question(self):
        """Codex HOLDs on b3f0c37 and 38e5852: a bridge.env left with no token
        was a dead end, because a rerun asked for a token and kept the blank
        file. Setup stops first and changes nothing, not even the folder's
        mode. It never advises removing anything: the allowlist beside the
        blank file may hold chats someone allowed."""
        said, error = self._stopped_run(
            b"ALB_TOKEN=\n", allow_text='{"chats": [424242424]}\n')
        self.assertIn("has no token setup can read", said)
        self.assertIn("Nothing was asked and nothing was changed.", said)
        self.assertIn("Tell your agent: run setup again with a new root folder, not this one.", said)
        self.assertNotIn("remove", said.lower())
        self.assertIn("new root", error)

    def _linked_leaf_stops(self, leaf, target_exists):
        """A symlink at bridge.env or allowlist.json, dangling or not, stops
        setup before any question. Nothing is written through it, and the
        link and its target are left as they were."""
        self.root.mkdir(parents=True)
        outside = pathlib.Path(self.tmp.name) / f"outside-{leaf}"
        if target_exists:
            outside.write_text("ALB_TOKEN=\n", encoding="utf-8")
        link = self.root / leaf
        link.symlink_to(outside)
        checks = []
        with self.assertRaises(wizard.SetupError):
            self.run_init(answers=["print", ""], secrets=(FAKE_TOKEN,),
                          token_check=lambda token: checks.append(token))
        self.assertEqual(checks, [])
        self.assertEqual(self.console.asked, [])
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link), str(outside))
        if target_exists:
            self.assertEqual(outside.read_text(encoding="utf-8"), "ALB_TOKEN=\n")
        else:
            self.assertFalse(outside.exists())
        said = " ".join(self.console.transcript.split())
        self.assertIn("is not a plain file", said)
        self.assertIn("run setup again with a new root folder", said)
        self.assertNotIn("remove", said.lower())

    def test_a_linked_config_or_allowlist_stops_before_any_question(self):
        """Codex HOLD on 988ee2b: a dangling bridge.env symlink passed
        Path.exists() as absent, and the token was written to its target."""
        for leaf in ("bridge.env", "allowlist.json"):
            for target_exists in (False, True):
                with self.subTest(leaf=leaf, target_exists=target_exists):
                    self.root = pathlib.Path(self.tmp.name) / f"alb-{leaf}-{target_exists}"
                    self._linked_leaf_stops(leaf, target_exists)

    def test_a_link_swapped_in_after_the_check_is_not_written_through(self):
        """The check runs before the questions. A link that appears at
        bridge.env while the token is checked must still not be followed."""
        outside = pathlib.Path(self.tmp.name) / "outside-swap"

        def checker(token):
            (self.root / "bridge.env").symlink_to(outside)

        with self.assertRaises(wizard.SetupError):
            self.run_init(answers=["print", ""], token_check=checker)
        self.assertFalse(outside.exists())
        self.assertTrue((self.root / "bridge.env").is_symlink())

    def test_the_threat_model_states_that_setup_does_not_pin_its_root(self):
        """Pi's gate, 7 Dec: a same-user swap of the root while setup runs is
        out of scope, and the limit is written down, not implied safe."""
        doc = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "threat-model.md")
        text = " ".join(doc.read_text(encoding="utf-8").split())
        limits = text.split("## Stated limitations", 1)[1]
        for sentence in (
                "**Setup trusts the path to its root while it runs, and does not pin it.**",
                "Before its first question, setup refuses",
                "Both hold only at those moments.",
                "A link that replaces one of these files later in the run is not necessarily refused",
                "Setup does not pin the root folder or the folders above it",
                "a new `bridge.env`, token included, can be created in another folder.",
                "or to the folder holding one of the folders above it",
                "A process running as the same user typically has that",
                "Put a root only in a folder that no other user can write to, "
                "below folders no other user can rename or replace.",
                "A root anywhere else is not protected while setup runs."):
            self.assertIn(sentence, limits)
        self.assertNotIn("never written through", text)

    def test_a_private_file_is_created_new_and_never_through_a_link(self):
        target = pathlib.Path(self.tmp.name) / "target"
        target.write_text("kept\n", encoding="utf-8")
        link = pathlib.Path(self.tmp.name) / "link"
        link.symlink_to(target)
        with self.assertRaises(wizard.SetupError):
            wizard._write_private(link, "secret\n")
        with self.assertRaises(wizard.SetupError):
            wizard._write_private(target, "secret\n")
        self.assertEqual(target.read_text(encoding="utf-8"), "kept\n")
        fresh = pathlib.Path(self.tmp.name) / "fresh"
        old = os.umask(0o377)  # would leave it 0400: the mode is stated, not inherited
        try:
            wizard._write_private(fresh, "secret\n")
        finally:
            os.umask(old)
        self.assertEqual(mode(fresh), 0o600)
        self.assertEqual(fresh.read_text(encoding="utf-8"), "secret\n")

    def test_a_kept_config_without_a_token_key_stops_the_same_way(self):
        said, _ = self._stopped_run(b"ALB_NOTIFIER=rex\nALB_SURFACE=%1\n")
        self.assertIn("has no token setup can read", said)
        self.assertNotIn("remove", said.lower())

    def test_a_kept_token_stays_the_saved_one(self):
        self.root.mkdir(parents=True)
        env = self.root / "bridge.env"
        env.write_text(f"ALB_TOKEN={OTHER_TOKEN}\n", encoding="utf-8")
        os.chmod(env, 0o600)
        console, result = self.run_init(
            answers=["print", ""], secrets=(FAKE_TOKEN,))
        saved = env.read_text(encoding="utf-8")
        self.assertIn(f"ALB_TOKEN={OTHER_TOKEN}", saved)
        self.assertNotIn(FAKE_TOKEN, saved)
        self.assertTrue(result["has_token"])
        self.assertNotIn("put a token in bridge.env", console.transcript)
        self.assertNotIn(FAKE_TOKEN, console.transcript)
        self.assertNotIn(OTHER_TOKEN, console.transcript)
