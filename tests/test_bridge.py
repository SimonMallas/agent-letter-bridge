"""Wiring: config, and one full cycle of poll -> letter -> ring."""
import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from alb.bridge import run  # noqa: E402
from fake_platform import FakePlatform  # noqa: E402
from alb.poller import loop  # noqa: E402
from alb.adapters.telegram.api import TransientFailure  # noqa: E402


class Config(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / "bridge.env"

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, text, mode=0o600):
        self.path.write_text(text, encoding="utf-8")
        os.chmod(self.path, mode)

    def test_a_missing_env_file_refuses_before_anything_starts(self):
        with self.assertRaises(run.ConfigError):
            run.load_config(self.path)

    def test_a_world_readable_env_file_refuses(self):
        """The file holds a bot token. Refusing loudly beats starting with a
        credential any local process can read."""
        self._write("ALB_TOKEN=1:x\nALB_SURFACE=S\n", mode=0o644)
        with self.assertRaises(run.ConfigError) as caught:
            run.load_config(self.path)
        self.assertIn("permissions", str(caught.exception).lower())

    def test_it_runs_without_a_surface(self):
        """The docs promise mail lands with no multiplexer and nothing pings.
        The code required a surface, so it would not start at all - a direct
        contradiction, and the first thing someone installing on a machine
        without cmux would hit."""
        self._write("ALB_TOKEN=1:x\n")
        config = run.load_config(self.path)
        self.assertEqual(config.get("ALB_SURFACE", ""), "")

    def test_a_missing_token_still_refuses_and_names_it(self):
        self._write("ALB_SURFACE=S\n")
        with self.assertRaises(run.ConfigError) as caught:
            run.load_config(self.path)
        self.assertIn("ALB_TOKEN", str(caught.exception))

    def test_a_missing_required_key_refuses_and_names_it(self):
        self._write("ALB_SURFACE=S\n")
        with self.assertRaises(run.ConfigError) as caught:
            run.load_config(self.path)
        self.assertIn("ALB_TOKEN", str(caught.exception))

    def test_the_token_is_never_included_in_a_config_error(self):
        # A config that HAS a token but is otherwise incomplete: the error must
        # name what is missing and never echo what is present.
        self._write("ALB_TOKEN=1:SECRETVALUE\nALB_TOKEN=\n")
        with self.assertRaises(run.ConfigError) as caught:
            run.load_config(self.path)
        self.assertNotIn("SECRETVALUE", str(caught.exception))

    def test_a_notifier_can_be_selected(self):
        self._write("ALB_TOKEN=1:x\nALB_NOTIFIER=tmux\n")
        self.assertEqual(run.load_config(self.path)["ALB_NOTIFIER"], "tmux")

    def test_herdr_can_be_selected_with_a_pinned_socket(self):
        self._write("ALB_TOKEN=1:x\nALB_NOTIFIER=herdr\nALB_HERDR_SOCKET=/s.sock\n")
        config = run.load_config(self.path)
        self.assertEqual(config["ALB_NOTIFIER"], "herdr")
        self.assertEqual(config["ALB_HERDR_SOCKET"], "/s.sock")

    def test_rex_can_be_selected_with_a_pinned_server(self):
        self._write("ALB_TOKEN=1:x\nALB_NOTIFIER=rex\nALB_REX_SERVER=mini\n")
        config = run.load_config(self.path)
        self.assertEqual(config["ALB_NOTIFIER"], "rex")
        self.assertEqual(config["ALB_REX_SERVER"], "mini")

    def test_an_unsupported_notifier_is_refused_by_name(self):
        """Naming a transport we do not have must fail loudly. The dogfood
        install set a notifier nothing read, believed it had selected one, and
        diverged from its own config in silence."""
        self._write("ALB_TOKEN=1:x\nALB_NOTIFIER=screen\n")
        with self.assertRaises(run.ConfigError) as caught:
            run.load_config(self.path)
        self.assertIn("screen", str(caught.exception))
        self.assertIn("cmux", str(caught.exception))

    def test_a_typo_in_the_notifier_key_is_still_refused(self):
        """ALB_NOTIFER must not silently fall back to the default - that is the
        original failure with the typo made harder to spot."""
        self._write("ALB_TOKEN=1:x\nALB_NOTIFER=tmux\n")
        with self.assertRaises(run.ConfigError):
            run.load_config(self.path)

    def test_a_placeholder_surface_is_refused_by_name(self):
        """This build ran for days with ALB_SURFACE=PLACEHOLDER. Every ring
        failed and nothing said so: ring failures are swallowed on purpose so a
        dead notifier never costs a letter, which makes a fake surface the one
        wrong value that produces no signal anywhere.

        Unset is a supported configuration and reports 'disabled'. A surface
        that was never real is not a configuration, it is an unfinished edit."""
        for value in ("PLACEHOLDER", "placeholder", "CHANGEME", "TODO",
                      "THE-ID-FROM-ABOVE", "<your-pane-id>", "your-pane-id"):
            with self.subTest(value=value):
                self._write(f"ALB_TOKEN=1:x\nALB_SURFACE={value}\n")
                with self.assertRaises(run.ConfigError) as caught:
                    run.load_config(self.path)
                message = str(caught.exception)
                self.assertIn("ALB_SURFACE", message)
                self.assertIn(value, message)
                self.assertIn("unset", message.lower())

    def test_an_unset_surface_is_still_allowed(self):
        """The refusal must not take the documented no-multiplexer path with
        it. Running without a ring is supported and reports itself."""
        self._write("ALB_TOKEN=1:x\n")
        self.assertEqual(run.load_config(self.path).get("ALB_SURFACE", ""), "")

    def test_an_empty_surface_is_still_allowed(self):
        """ALB_SURFACE= is falsy everywhere downstream and already reports the
        ring as disabled with a reason, so it is honest rather than silent.
        Refusing it would break an operator who commented out their pane id."""
        self._write("ALB_TOKEN=1:x\nALB_SURFACE=\n")
        self.assertEqual(run.load_config(self.path)["ALB_SURFACE"], "")

    def test_a_real_looking_surface_is_accepted(self):
        """The refusal is a named list, not a heuristic. A pane id that merely
        looks unusual must not be rejected - a false refusal at install is the
        same class of harm as a false accept."""
        for value in ("%1", "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d", "main:0.1"):
            with self.subTest(value=value):
                self._write(f"ALB_TOKEN=1:x\nALB_SURFACE={value}\n")
                self.assertEqual(run.load_config(self.path)["ALB_SURFACE"], value)

    def test_an_unknown_setting_is_refused_not_ignored(self):
        """A dogfood install set ALB_NOTIFIER=tmux. Nothing read it, and the
        bridge reported success - so the operator believed a selection had
        happened that never did, and their deployment silently diverged from
        what the config said.

        A key that looks like it did something is worse than one that errors.
        """
        # ALB_NOTIFIER is a supported key now that the adapter exists, so this
        # uses one that is genuinely unread. The lesson is unchanged: the
        # dogfood set a key nothing read and believed it had taken effect.
        self._write("ALB_TOKEN=1:x\nALB_RETRIES=5\n")
        with self.assertRaises(run.ConfigError) as caught:
            run.load_config(self.path)
        self.assertIn("ALB_RETRIES", str(caught.exception))

    def test_the_error_lists_what_is_actually_supported(self):
        self._write("ALB_TOKEN=1:x\nALB_WHATEVER=1\n")
        with self.assertRaises(run.ConfigError) as caught:
            run.load_config(self.path)
        self.assertIn("ALB_SURFACE", str(caught.exception))

    def test_a_complete_config_loads(self):
        self._write("ALB_TOKEN=1:x\nALB_SURFACE=SURFACE-1\n")
        config = run.load_config(self.path)
        self.assertEqual(config["ALB_SURFACE"], "SURFACE-1")


class FakeTransport:
    def __init__(self):
        self.rung = []

    def deliver(self, surface, line):
        self.rung.append((surface, line))


class OneCycle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        for name in ("inbox", "processed", "state"):
            (self.root / name).mkdir()
        (self.root / "allowlist.json").write_text(
            json.dumps({"chats": ["111"]}), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _cycle(self, platform, transport):
        return run.run_once(platform, transport, "SURFACE-1", self.root)

    def test_a_permitted_message_becomes_a_letter_and_one_ring(self):
        transport = FakeTransport()
        self._cycle(FakePlatform([
            {"update_id": 1, "chat_id": "111", "text": "hello"}]), transport)
        self.assertEqual(len(list((self.root / "inbox").glob("*.md"))), 1)
        self.assertEqual(len(transport.rung), 1)

    def test_a_batch_rings_once_not_once_per_letter(self):
        """Coalescing. N letters, one ring: the recipient sweeps the inbox, so
        a ring per letter is noise that can outrun the reader."""
        transport = FakeTransport()
        self._cycle(FakePlatform([
            {"update_id": 1, "chat_id": "111", "text": "one"},
            {"update_id": 2, "chat_id": "111", "text": "two"},
            {"update_id": 3, "chat_id": "111", "text": "three"}]), transport)
        self.assertEqual(len(list((self.root / "inbox").glob("*.md"))), 3)
        self.assertEqual(len(transport.rung), 1)

    def test_with_no_surface_the_letter_lands_and_nothing_rings(self):
        """Degraded mode is a supported way to run, not a broken install: no
        multiplexer, mail on disk, no bell. The operator finds it by looking."""
        transport = FakeTransport()
        run.run_once(FakePlatform([
            {"update_id": 1, "chat_id": "111", "text": "hello"}]),
            transport, "", self.root)
        self.assertEqual(len(list((self.root / "inbox").glob("*.md"))), 1)
        self.assertEqual(transport.rung, [])

        # And it is RECORDED. A missing bell that leaves no trace is
        # indistinguishable from a broken one, which is the confusion the
        # whole ring-health file exists to prevent.
        record = json.loads((self.root / "state" / "ring-health.json").read_text())
        self.assertEqual(record["state"], "disabled")
        self.assertIn("ALB_SURFACE", record["reason"])

    def test_nothing_new_means_no_ring(self):
        transport = FakeTransport()
        self._cycle(FakePlatform([]), transport)
        self.assertEqual(transport.rung, [])

    def test_a_denied_sender_produces_no_ring(self):
        transport = FakeTransport()
        self._cycle(FakePlatform([
            {"update_id": 1, "chat_id": "999", "text": "let me in"}]), transport)
        self.assertEqual(transport.rung, [], "rang for a message that was denied")

    def test_a_conflict_stops_the_cycle_without_ringing(self):
        transport = FakeTransport()
        with self.assertRaises(loop.PlatformConflict):
            self._cycle(FakePlatform(raise_conflict=True), transport)
        self.assertEqual(transport.rung, [])

    def test_a_cycle_confirms_consumption_after_the_letters_are_durable(self):
        """Acking internally is not consuming. A cycle that ends without
        telling the platform has consumed nothing and will re-read everything
        on the next poll."""
        platform = FakePlatform([
            {"update_id": 1, "chat_id": "111", "text": "hello"}])
        self._cycle(platform, FakeTransport())
        self.assertEqual(platform.pending(), [],
                         "the cycle ended without telling the platform anything")

    def test_acking_without_confirming_consumes_nothing(self):
        """THE LIVE BUG, reproduced against the fake.

        This is the defect a real bot found after 98 green tests: a cycle that
        records a high-water mark and exits has told the platform NOTHING, so
        every update returns on the next poll. Persistence does not save this -
        it saves a restart. Only transmitting does.

        The fake can only show this because ack() records and confirm()
        transmits, as the platform does. A double that consumed on ack() would
        pass whether or not confirm was ever called.
        """
        platform = FakePlatform([{"update_id": 1, "chat_id": "111", "text": "hello"}])
        loop.poll_once(platform, self.root / "inbox", self.root / "delivered.json",
                       self.root / "allowlist.json")
        self.assertEqual(platform.staged, 1, "nothing was recorded")
        self.assertEqual(len(platform.pending()), 1,
                         "the fake consumed on ack, so it cannot show this bug")

    def test_a_conflict_confirms_nothing(self):
        platform = FakePlatform(raise_conflict=True)
        with self.assertRaises(loop.PlatformConflict):
            self._cycle(platform, FakeTransport())
        self.assertIsNone(platform.confirmed, "confirmed while yielding")

    def test_a_ring_failure_is_recorded_where_a_human_can_see_it(self):
        """The swallow that protects letters also hides ring death.

        A dead ring - missing binary, stale surface, changed permissions -
        would otherwise fail silently forever: mail lands, nothing pings. That
        is the no-bell state, which is a failure and not a tier. Letters stay
        authoritative; the failure just stops being invisible.
        """
        class BrokenTransport:
            def deliver(self, surface, line):
                raise RuntimeError("relay is dead")

        self._cycle(FakePlatform([
            {"update_id": 1, "chat_id": "111", "text": "hello"}]), BrokenTransport())
        record = json.loads((self.root / "state" / "ring-health.json").read_text())
        self.assertEqual(record["state"], "failing")
        self.assertIn("relay is dead", record["reason"])

    def test_a_working_ring_records_success(self):
        self._cycle(FakePlatform([
            {"update_id": 1, "chat_id": "111", "text": "hello"}]), FakeTransport())
        record = json.loads((self.root / "state" / "ring-health.json").read_text())
        self.assertEqual(record["state"], "ok")

    def test_confirm_failure_after_publish_still_rings_once(self):
        """Durable mail must get its one notify even if confirm then fails.
        Recovery/replay of the same update must not ring a second time."""
        class FailConfirmOnce(FakePlatform):
            def __init__(self, updates):
                super().__init__(updates)
                self.fail = True

            def confirm(self):
                if self.fail:
                    self.fail = False
                    raise TransientFailure("confirm failed")
                return super().confirm()

        platform = FailConfirmOnce([
            {"update_id": 1, "chat_id": "111", "text": "hello"}])
        transport = FakeTransport()
        with self.assertRaises(TransientFailure):
            self._cycle(platform, transport)
        self.assertEqual(len(list((self.root / "inbox").glob("*.md"))), 1)
        self.assertEqual(len(transport.rung), 1)
        self.assertFalse((self.root / "state" / "health.json").exists(),
                         "heartbeat after a failed confirm")
        # Replay: same letter, published=[], no second ring.
        self._cycle(platform, transport)
        self.assertEqual(len(list((self.root / "inbox").glob("*.md"))), 1)
        self.assertEqual(len(transport.rung), 1)
        self.assertTrue((self.root / "state" / "health.json").exists())

    def test_a_failure_later_in_the_batch_still_rings_the_letters_before_it(self):
        """A text then a photo arrive together and the photo host fails. The
        text is already on disk; the next cycle dedupes it to published=[],
        so a ring skipped now is never made. Ring what landed, then fail."""
        class PhotoFails(FakePlatform):
            def download_photo(self, file_id):
                raise TransientFailure("network: HTTP 502")

        platform = PhotoFails([
            {"update_id": 1, "chat_id": "111", "text": "look at this"},
            {"update_id": 2, "chat_id": "111", "media_kind": "photo",
             "photo_file_id": "abc"}])
        transport = FakeTransport()
        with self.assertRaises(TransientFailure):
            self._cycle(platform, transport)
        self.assertEqual(len(list((self.root / "inbox").glob("*.md"))), 1)
        self.assertEqual(len(transport.rung), 1, "the landed letter never rang")
        record = json.loads((self.root / "state" / "ring-health.json").read_text())
        self.assertEqual(record["state"], "ok")
        # The retry finds the text already delivered: no second ring for it.
        with self.assertRaises(TransientFailure):
            self._cycle(platform, transport)
        self.assertEqual(len(transport.rung), 1)

    def test_a_file_that_could_not_be_placed_is_not_confirmed(self):
        """Codex, 7 Dec: a failed promotion was swallowed, the update was
        confirmed, and the letter pointed at a file that was never placed.
        Now the cycle fails like a failed letter write: what landed rings,
        nothing is confirmed, and the next cycle places the file."""
        import errno
        from alb.media import store as media_store

        class Docs(FakePlatform):
            def download_document(self, file_id):
                return b"%PDF-1.7\n%%EOF\n"

        platform = Docs([{"update_id": 1, "chat_id": "111", "text": "",
                          "caption": "the quote", "media_kind": "document",
                          "document_file_id": "d", "document_name": "q.pdf"}])
        transport = FakeTransport()
        real = media_store.promote
        with mock.patch.object(media_store, "promote",
                               side_effect=OSError(errno.ENOSPC, "disk full")):
            with self.assertRaises(OSError):
                self._cycle(platform, transport)
        self.assertIsNone(platform.confirmed)
        self.assertEqual(len(transport.rung), 1, "the landed letter never rang")
        self._cycle(platform, transport)
        self.assertEqual(platform.confirmed, 1)
        self.assertEqual(len(transport.rung), 1, "the retry rang a second time")
        (path,) = list((self.root / "inbox").glob("*.md"))
        from alb.letter import store as letters
        letter = letters.resolve(path.parent, path.stem)
        self.assertEqual(media_store.load_content(
            self.root / "state", path.stem, letter.meta["media_asset_id"])[:5], b"%PDF-")
        self.assertIs(media_store.promote, real)

    def test_a_lost_staged_copy_is_confirmed_counted_and_kept(self):
        """The retry that finds the letter's staged copy gone cannot prove a
        fresh download is the same file, so it places nothing: it confirms,
        counts the letter as naming a missing file, keeps the fresh copy and
        does not ring again."""
        import errno
        import shutil
        from alb.letter import store as letters
        from alb.media import store as media_store

        class Docs(FakePlatform):
            def download_document(self, file_id):
                return b"%PDF-1.7\n%%EOF\n"

        platform = Docs([{"update_id": 1, "chat_id": "111", "text": "",
                          "caption": "", "media_kind": "document",
                          "document_file_id": "d", "document_name": "q.pdf"}])
        transport = FakeTransport()
        with mock.patch.object(media_store, "promote",
                               side_effect=OSError(errno.EIO, "rename failed")):
            with self.assertRaises(OSError):
                self._cycle(platform, transport)
        (path,) = list((self.root / "inbox").glob("*.md"))
        advertised = letters.resolve(path.parent, path.stem).meta["media_asset_id"]
        shutil.rmtree(self.root / "state" / "media" / "staging" / "1" / advertised)
        cycle = self._cycle(platform, transport)
        self.assertEqual(cycle.media_lost, 1)
        self.assertEqual(platform.confirmed, 1)
        self.assertEqual(len(transport.rung), 1)
        self.assertEqual(len(list((self.root / "state" / "media" / "staging").rglob("content"))), 1)

    def test_a_quiet_cycle_still_confirms_and_heartbeats(self):
        platform = FakePlatform([])
        self._cycle(platform, FakeTransport())
        self.assertEqual(platform.confirmed, None)
        self.assertTrue((self.root / "state" / "health.json").exists())

    def test_ring_failure_is_not_retried_on_the_next_cycle(self):
        class BrokenThenFine:
            def __init__(self):
                self.calls = 0
                self.rung = []

            def deliver(self, surface, line):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("relay is dead")
                self.rung.append((surface, line))

        transport = BrokenThenFine()
        platform = FakePlatform([
            {"update_id": 1, "chat_id": "111", "text": "hello"}])
        self._cycle(platform, transport)
        self.assertEqual(transport.calls, 1)
        self._cycle(platform, transport)
        self.assertEqual(transport.calls, 1, "replay retried a failed ring")

    def test_a_ring_failure_does_not_lose_the_letter(self):
        """Letters are authoritative; rings only accelerate. A dead notifier
        must not cost a message - the mail is already on disk."""
        class BrokenTransport:
            def deliver(self, surface, line):
                raise RuntimeError("relay is dead")

        self._cycle(FakePlatform([
            {"update_id": 1, "chat_id": "111", "text": "hello"}]), BrokenTransport())
        self.assertEqual(len(list((self.root / "inbox").glob("*.md"))), 1)
