"""Inbound photo carry + outbound allowlisted sendPhoto."""
import errno
import json
import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from fake_platform import FakePlatform  # noqa: E402
from alb.grant import store as grants  # noqa: E402
from alb.initiate import destinations, send as initiate  # noqa: E402
from alb.letter import store as letters  # noqa: E402
from alb.media import attach, inspect, store as media_store  # noqa: E402
from alb.poller import loop  # noqa: E402
from alb.send import reply  # noqa: E402

# 1×1 RGBA PNG. Magic + IHDR only; no ALB decode.
PNG_1x1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class PhotoPlatform(FakePlatform):
    def __init__(self, updates, data=None, fail=False):
        super().__init__(updates)
        self.data = data
        self.fail = fail
        self.downloads = 0

    def download_photo(self, file_id):
        self.downloads += 1
        if self.fail:
            raise RuntimeError("synthetic download failure")
        return self.data


def photo_update(uid, chat, caption="", file_id="file-1"):
    return {
        "update_id": uid, "chat_id": chat, "text": "",
        "caption": caption, "photo_file_id": file_id, "media_kind": "photo",
    }


class Inspect(unittest.TestCase):
    def test_png_magic_and_geometry(self):
        kind, w, h = inspect.preflight(PNG_1x1, "")
        self.assertEqual(kind, inspect.PNG)
        self.assertEqual((w, h), (1, 1))

    def test_gif_is_refused(self):
        with self.assertRaises(inspect.MediaError):
            inspect.detect(b"GIF89a" + b"\x00" * 20)


class Inbound(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.inbox = self.root / "inbox"
        self.inbox.mkdir()
        self.ledger = self.root / "delivered.json"
        self.allow = self.root / "allowlist.json"
        self.allow.write_text(json.dumps({"chats": ["111"]}), encoding="utf-8")
        self.state = self.root / "state"
        self.state.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, platform):
        return loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                              state=self.state)

    def test_photo_only_is_not_a_blank_letter(self):
        platform = PhotoPlatform([photo_update(1, "111")], data=PNG_1x1)
        ids = self._run(platform)
        self.assertEqual(len(ids), 1)
        letter = letters.resolve(self.inbox, ids[0])
        self.assertTrue(letter.meta.get("media_asset_id"))
        self.assertEqual(letter.meta.get("media_kind"), "image")
        self.assertEqual(letter.meta.get("media_type"), "image/png")
        blob = (self.inbox / f"{ids[0]}.md").read_text(encoding="utf-8")
        self.assertNotIn("file-1", blob)
        self.assertNotIn(str(self.state / "media"), blob)
        data = media_store.load_content(
            self.state, ids[0], letter.meta["media_asset_id"])
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(platform.staged, 1)

    def test_caption_is_preserved(self):
        platform = PhotoPlatform(
            [photo_update(1, "111", caption="see this")], data=PNG_1x1)
        ids = self._run(platform)
        letter = letters.resolve(self.inbox, ids[0])
        self.assertEqual(letter.body, "see this")

    def test_failed_download_lands_a_marker_and_acks(self):
        platform = PhotoPlatform([photo_update(1, "111", caption="x")], fail=True)
        ids = self._run(platform)
        self.assertEqual(len(ids), 1)
        letter = letters.resolve(self.inbox, ids[0])
        self.assertIn("[photo unavailable]", letter.body)
        self.assertIn("x", letter.body)
        self.assertEqual(letter.meta.get("media_status"), "fetch-failed")
        self.assertFalse(letter.meta.get("media_asset_id"))
        self.assertEqual(platform.staged, 1)

    def test_voice_gets_honesty_marker(self):
        item = {"update_id": 2, "chat_id": "111", "text": "", "caption": "",
                "media_kind": "voice", "photo_file_id": ""}
        ids = self._run(FakePlatform([item]))
        letter = letters.resolve(self.inbox, ids[0])
        self.assertIn("[voice received; content not carried]", letter.body)

    def test_denied_photo_is_silence(self):
        platform = PhotoPlatform([photo_update(1, "999")], data=PNG_1x1)
        ids = self._run(platform)
        self.assertEqual(list(ids), [])
        self.assertEqual(list(self.inbox.glob("*.md")), [])
        self.assertEqual(platform.staged, 1)


class Outbound(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.outbox = self.root / "outbox"
        self.allow = self.root / "allowlist.json"
        self.allow.write_text(json.dumps({"chats": ["fixture-chat"]}), encoding="utf-8")
        rec = grants.create(self.state, "telegram", "fixture-chat")
        destinations.bind(self.state, "owner", rec["grant_id"])
        self.allowed = self.root / "allowed"
        self.allowed.mkdir()
        (self.state / "attach-roots.json").write_text(
            json.dumps({"roots": [str(self.allowed)]}), encoding="utf-8")
        self.png = self.allowed / "pic.png"
        self.png.write_bytes(PNG_1x1)

    def tearDown(self):
        self.tmp.cleanup()

    def test_outside_root_is_refused_before_send(self):
        outside = self.root / "secret.png"
        outside.write_bytes(PNG_1x1)
        with self.assertRaises(inspect.MediaError):
            attach.read_allowed(self.state, str(outside))

    def test_hard_link_inside_root_to_outside_is_accepted_by_design(self):
        """attach-roots.json is the trust boundary, not the inode. A hard
        link whose directory entry sits inside an allowlisted root is
        sendable even if the same inode is also linked outside. Do not
        'fix' this by refusing nlink>1."""
        outside = self.root / "secret.png"
        outside.write_bytes(PNG_1x1)
        inside = self.allowed / "alias.png"
        os.link(outside, inside)
        data = attach.read_allowed(self.state, str(inside))
        self.assertEqual(data[:8], PNG_1x1[:8])

    def test_symlink_is_refused(self):
        link = self.allowed / "link.png"
        link.symlink_to(self.png)
        with self.assertRaises(inspect.MediaError):
            attach.read_allowed(self.state, str(link))

    def test_send_photo_uses_staged_bytes_not_path(self):
        class Sender:
            def __init__(self):
                self.calls = []

            def send(self, chat_id, text):
                raise AssertionError("sendMessage used for a photo")

            def send_photo(self, chat_id, data, caption=""):
                self.calls.append((chat_id, data[:8], caption))
                return "99"

        sender = Sender()
        oid = initiate.send_initiated(
            sender, self.state, self.outbox, self.allow,
            label="owner", intent_id="pic-1", text="caption here",
            reason="dogfood photo", seat="fixture-agent",
            photo_path=str(self.png))
        self.assertEqual(sender.calls, [("fixture-chat", PNG_1x1[:8], "caption here")])
        blob = (self.outbox / f"{oid}.md").read_text(encoding="utf-8")
        self.assertNotIn(str(self.png), blob)
        self.assertNotIn("fixture-chat", blob)
        self.assertIn("media_asset_id:", blob)
        self.png.write_bytes(b"mutated")
        staged = media_store.load_outbound(self.state, oid)
        self.assertEqual(staged[:8], PNG_1x1[:8])

    def test_resume_refuses_altered_staged_bytes(self):
        class Sender:
            def __init__(self):
                self.calls = []
                self.throttle = True

            def send(self, chat_id, text):
                self.calls.append(("text", text))
                return "1"

            def send_photo(self, chat_id, data, caption=""):
                self.calls.append(("photo", bytes(data)))
                if self.throttle:
                    raise reply.Throttled("synthetic throttle", retry_after=1)
                return "2"

        sender = Sender()
        kwargs = dict(label="owner", intent_id="photo-probe", text="caption",
                      reason="synthetic probe", seat="fixture-agent",
                      photo_path=str(self.png))
        with self.assertRaises(reply.Throttled):
            initiate.send_initiated(sender, self.state, self.outbox, self.allow,
                                    **kwargs)
        content = list((self.state / "media").glob("*/*/content"))
        self.assertEqual(len(content), 1)
        content[0].write_bytes(PNG_1x1 + b"tamper")
        sender.throttle = False
        with self.assertRaises(initiate.AuthorityRefused):
            initiate.send_initiated(sender, self.state, self.outbox, self.allow,
                                    **kwargs)
        self.assertEqual(sender.calls[-1][0], "photo")
        self.assertNotIn(("text", "caption"), sender.calls)

    def test_resume_refuses_missing_staged_image(self):
        class Sender:
            def __init__(self):
                self.calls = []
                self.throttle = True

            def send(self, chat_id, text):
                self.calls.append(("text", text))
                return "1"

            def send_photo(self, chat_id, data, caption=""):
                self.calls.append(("photo", bytes(data)))
                if self.throttle:
                    raise reply.Throttled("synthetic throttle", retry_after=1)
                return "2"

        sender = Sender()
        kwargs = dict(label="owner", intent_id="photo-probe-2", text="caption",
                      reason="synthetic probe", seat="fixture-agent",
                      photo_path=str(self.png))
        with self.assertRaises(reply.Throttled):
            initiate.send_initiated(sender, self.state, self.outbox, self.allow,
                                    **kwargs)
        for path in (self.state / "media").glob("*/*/content"):
            path.unlink()
        sender.throttle = False
        with self.assertRaises(initiate.AuthorityRefused):
            initiate.send_initiated(sender, self.state, self.outbox, self.allow,
                                    **kwargs)
        self.assertNotIn(("text", "caption"), sender.calls)


class InboundPromote(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.inbox = self.root / "inbox"
        self.inbox.mkdir()
        self.ledger = self.root / "delivered.json"
        self.allow = self.root / "allowlist.json"
        self.allow.write_text(json.dumps({"chats": ["111"]}), encoding="utf-8")
        self.state = self.root / "state"
        self.state.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_dedup_retry_promotes_staged_asset(self):
        from unittest import mock
        platform = PhotoPlatform([photo_update(1, "111")], data=PNG_1x1)
        real = media_store.promote

        def crash_first(state, update_id, letter_id, asset_id=None):
            raise RuntimeError("after durable letter, before asset promotion")

        with mock.patch.object(media_store, "promote", side_effect=crash_first):
            with self.assertRaises(RuntimeError):
                loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                               state=self.state)
        paths = list(self.inbox.glob("*.md"))
        self.assertEqual(len(paths), 1)
        letter = letters.resolve(self.inbox, paths[0].stem)
        result = loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                                state=self.state)
        self.assertEqual(result.duplicate, 1)
        data = media_store.load_content(
            self.state, paths[0].stem, letter.meta["media_asset_id"])
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")

    def test_retry_download_fail_still_promotes_stored_asset(self):
        from unittest import mock
        platform = PhotoPlatform([photo_update(1, "111")], data=PNG_1x1)

        def crash_first(state, update_id, letter_id, asset_id=None):
            raise RuntimeError("after durable letter, before asset promotion")

        with mock.patch.object(media_store, "promote", side_effect=crash_first):
            with self.assertRaises(RuntimeError):
                loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                               state=self.state)
        paths = list(self.inbox.glob("*.md"))
        self.assertEqual(len(paths), 1)
        letter = letters.resolve(self.inbox, paths[0].stem)
        advertised = letter.meta["media_asset_id"]
        platform.fail = True
        result = loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                                state=self.state)
        self.assertEqual(result.duplicate, 1)
        data = media_store.load_content(self.state, paths[0].stem, advertised)
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(platform.staged, 1)

    def test_transient_photo_download_does_not_ack(self):
        from alb.adapters.telegram.api import TransientFailure

        class Boom(PhotoPlatform):
            def download_photo(self, file_id):
                raise TransientFailure("synthetic 429", retry_after=1)

        platform = Boom([photo_update(1, "111")])
        with self.assertRaises(TransientFailure):
            loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                           state=self.state)
        self.assertIsNone(platform.staged)
        self.assertEqual(list(self.inbox.glob("*.md")), [])

    def test_transient_subclass_propagates(self):
        from alb.adapters.telegram.api import TransientFailure

        class Retryable(TransientFailure):
            pass

        class Boom(PhotoPlatform):
            def download_photo(self, file_id):
                raise Retryable("synthetic subclass deferral")

        platform = Boom([photo_update(1, "111")])
        with self.assertRaises(Retryable):
            loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                           state=self.state)
        self.assertIsNone(platform.staged)
        self.assertEqual(list(self.inbox.glob("*.md")), [])

    def test_foreign_class_named_transientfailure_is_marked(self):
        class TransientFailure(Exception):
            pass

        class Boom(PhotoPlatform):
            def download_photo(self, file_id):
                raise TransientFailure("not the adapter type")

        platform = Boom([photo_update(1, "111")])
        ids = loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                             state=self.state)
        self.assertEqual(len(ids), 1)
        letter = letters.resolve(self.inbox, ids[0])
        self.assertEqual(letter.meta.get("media_status"), "fetch-failed")
        self.assertEqual(platform.staged, 1)

    def test_discard_staging_refuses_path_shaped_ids(self):
        media = self.state / "media"
        canary_dir = media / "kept-letter" / ("aa" * 16)
        canary_dir.mkdir(parents=True)
        canary = canary_dir / "content"
        canary.write_bytes(b"KEEP")
        staging = media / "staging" / "1"
        staging.mkdir(parents=True)
        (staging / "x").write_text("staged")
        for bad in ("..", "", "../1", "1/../2", "abc", "-1"):
            with self.assertRaises(media_store.MediaError):
                media_store.discard_staging(self.state, bad)
            self.assertEqual(canary.read_bytes(), b"KEEP")
            self.assertTrue(staging.exists())
        media_store.discard_staging(self.state, "1")
        self.assertFalse(staging.exists())
        self.assertEqual(canary.read_bytes(), b"KEEP")

    def test_duplicate_redelivery_clears_staging(self):
        platform = PhotoPlatform([photo_update(1, "111")], data=PNG_1x1)
        loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                       state=self.state)
        loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                       state=self.state)
        staging = self.state / "media" / "staging"
        leftover = list(staging.rglob("*")) if staging.exists() else []
        self.assertEqual(leftover, [])

    def test_empty_staged_content_does_not_ack(self):
        from unittest import mock
        platform = PhotoPlatform([photo_update(1, "111")], data=PNG_1x1)

        def crash_first(state, update_id, letter_id, asset_id=None):
            raise RuntimeError("after durable letter, before asset promotion")

        with mock.patch.object(media_store, "promote", side_effect=crash_first):
            with self.assertRaises(RuntimeError):
                loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                               state=self.state)
        paths = list(self.inbox.glob("*.md"))
        letter = letters.resolve(self.inbox, paths[0].stem)
        advertised = letter.meta["media_asset_id"]
        content = (self.state / "media" / "staging" / "1" / advertised / "content")
        content.unlink()
        self.assertTrue(content.parent.is_dir())
        platform.fail = True
        result = loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                                state=self.state)
        self.assertEqual(result.duplicate, 1)
        self.assertEqual(platform.staged, 1)

    def test_retry_still_fsyncs_visible_dest(self):
        from unittest import mock
        from alb.initiate import durable
        platform = PhotoPlatform([photo_update(1, "111")], data=PNG_1x1)
        real = durable.fsync_dir

        def boom(path):
            path = pathlib.Path(path)
            if path.parent.name == "media" and path.name not in ("staging", "media"):
                raise OSError("injected dest fsync")
            return real(path)

        # 7 Dec: a failed fsync used to be swallowed and the update acked,
        # leaving the letter naming a file never made durable. Now it is not
        # acked, and the retry, finding the folder already visible, must
        # still fsync it and mark it ready.
        with mock.patch.object(media_store.durable, "fsync_dir", side_effect=boom):
            with self.assertRaises(OSError):
                loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                               state=self.state)
        self.assertIsNone(platform.staged)
        (path,) = list(self.inbox.glob("*.md"))
        letter = letters.resolve(self.inbox, path.stem)
        advertised = letter.meta["media_asset_id"]
        with self.assertRaises(media_store.MediaError):
            media_store.load_content(self.state, path.stem, advertised)
        with mock.patch.object(media_store.durable, "fsync_dir",
                               side_effect=real) as fsync:
            result = loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                                    state=self.state)
        self.assertEqual(result.duplicate, 1)
        self.assertEqual(platform.staged, 1)
        self.assertIn(self.state / "media" / path.stem,
                      [pathlib.Path(c.args[0]) for c in fsync.call_args_list])
        data = media_store.load_content(self.state, path.stem, advertised)
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")

    def test_load_content_refuses_empty_bytes(self):
        dest = self.state / "media" / "letter-x" / ("ab" * 16)
        dest.mkdir(parents=True)
        (dest / "content").write_bytes(b"")
        (dest / ".ready").write_bytes(b"")
        with self.assertRaises(media_store.MediaError):
            media_store.load_content(self.state, "letter-x", "ab" * 16)

    def test_mark_ready_fsyncs_dir_when_marker_already_exists(self):
        from unittest import mock
        dest = self.state / "media" / "letter-x" / ("ab" * 16)
        dest.mkdir(parents=True)
        (dest / "content").write_bytes(PNG_1x1)
        (dest / ".ready").write_bytes(b"")
        seen = []
        real = media_store.durable.fsync_dir

        def track(path):
            seen.append(pathlib.Path(path))
            return real(path)

        with mock.patch.object(media_store.durable, "fsync_dir", side_effect=track):
            media_store._mark_ready(dest)
        self.assertIn(dest.resolve(), [p.resolve() for p in seen])

    def test_grandfather_marks_pre_marker_assets(self):
        dest = self.state / "media" / "letter-x" / ("ab" * 16)
        dest.mkdir(parents=True)
        (dest / "content").write_bytes(PNG_1x1)
        with self.assertRaises(media_store.MediaError):
            media_store.load_content(self.state, "letter-x", "ab" * 16)
        self.assertEqual(media_store.count_pre_marker(self.state), 1)
        marked, skipped, failed = media_store.grandfather_ready(self.state)
        self.assertEqual((marked, failed), (1, 0))
        self.assertEqual(
            media_store.load_content(self.state, "letter-x", "ab" * 16)[:8],
            PNG_1x1[:8])
        self.assertEqual(media_store.count_pre_marker(self.state), 0)

    def test_count_pre_marker_does_not_write(self):
        dest = self.state / "media" / "letter-x" / ("ab" * 16)
        dest.mkdir(parents=True)
        (dest / "content").write_bytes(PNG_1x1)
        self.assertEqual(media_store.count_pre_marker(self.state), 1)
        self.assertFalse((dest / ".ready").exists())

    def test_grandfather_refuses_symlinked_letter_dir(self):
        media = self.state / "media"
        media.mkdir(parents=True, exist_ok=True)
        real = self.state / "outside-letter" / ("ab" * 16)
        real.mkdir(parents=True)
        (real / "content").write_bytes(PNG_1x1)
        link = media / "letter-x"
        link.symlink_to(self.state / "outside-letter")
        marked, skipped, failed = media_store.grandfather_ready(self.state)
        self.assertEqual(marked, 0)
        self.assertGreaterEqual(failed, 1)
        self.assertFalse((real / ".ready").exists())

    def test_grandfather_existing_marker_still_runs_barrier(self):
        from unittest import mock
        dest = self.state / "media" / "letter-x" / ("ab" * 16)
        dest.mkdir(parents=True)
        (dest / "content").write_bytes(PNG_1x1)
        (dest / ".ready").write_bytes(b"")
        seen = []
        real = media_store.durable.fsync_dir

        def track(path):
            seen.append(pathlib.Path(path).resolve())
            return real(path)

        with mock.patch.object(media_store.durable, "fsync_dir", side_effect=track):
            marked, skipped, failed = media_store.grandfather_ready(self.state)
        self.assertEqual((marked, failed), (1, 0))
        self.assertIn(dest.resolve(), seen)

    def test_grandfather_isolates_one_asset_failure(self):
        from unittest import mock
        a = self.state / "media" / "letter-a" / ("aa" * 16)
        b = self.state / "media" / "letter-b" / ("bb" * 16)
        for dest in (a, b):
            dest.mkdir(parents=True)
            (dest / "content").write_bytes(PNG_1x1)
        real = media_store._mark_ready

        def boom(path):
            if pathlib.Path(path).name == "aa" * 16:
                raise OSError(errno.EACCES, "injected")
            return real(path)

        with mock.patch.object(media_store, "_mark_ready", side_effect=boom):
            marked, skipped, failed = media_store.grandfather_ready(self.state)
        self.assertEqual(failed, 1)
        self.assertEqual(marked, 1)
        self.assertTrue((b / ".ready").exists())
        self.assertFalse((a / ".ready").exists())

    def _eacces_on_media_iterdir(self):
        from unittest import mock
        media = (self.state / "media").resolve()
        real = pathlib.Path.iterdir

        def boom(path):
            if pathlib.Path(path).resolve() == media:
                raise OSError(errno.EACCES, "injected")
            return real(path)

        return mock.patch.object(pathlib.Path, "iterdir", boom)

    def test_grandfather_unreadable_root_is_failed(self):
        dest = self.state / "media" / "letter-x" / ("ab" * 16)
        dest.mkdir(parents=True)
        (dest / "content").write_bytes(PNG_1x1)
        from alb import cli
        with self._eacces_on_media_iterdir():
            marked, skipped, failed = media_store.grandfather_ready(self.state)
            rc = cli.main(["--grandfather-media", "--root", str(self.root)])
        self.assertEqual((marked, skipped, failed), (0, 0, 1))
        self.assertEqual(rc, 1)
        self.assertFalse((dest / ".ready").exists())

    def test_grandfather_absent_root_is_noop(self):
        self.assertFalse((self.state / "media").exists())
        from alb import cli
        marked, skipped, failed = media_store.grandfather_ready(self.state)
        rc = cli.main(["--grandfather-media", "--root", str(self.root)])
        self.assertEqual((marked, skipped, failed), (0, 0, 0))
        self.assertEqual(rc, 0)

    def test_count_pre_marker_unreadable_root_is_not_zero(self):
        dest = self.state / "media" / "letter-x" / ("ab" * 16)
        dest.mkdir(parents=True)
        (dest / "content").write_bytes(PNG_1x1)
        with self._eacces_on_media_iterdir():
            n = media_store.count_pre_marker(self.state)
        self.assertIsNone(n)

    def _hold_lock_in_child(self):
        import subprocess
        import time
        script = (
            "import sys, time;"
            "sys.path.insert(0, %r);" % str(ROOT / "src") +
            "from alb.bridge import singleton;"
            "ctx = singleton.hold(%r);" % str(self.root) +
            "ctx.__enter__();"
            "time.sleep(300)")
        child = subprocess.Popen([sys.executable, "-c", script])
        for _ in range(100):
            lock = self.root / "bridge.lock"
            if lock.is_file() and lock.read_text(encoding="utf-8"):
                break
            time.sleep(0.05)
        else:
            child.kill()
            child.wait(timeout=5)
            self.fail("child never recorded the lock")
        return child

    def test_grandfather_refuses_while_bridge_holds_lock(self):
        import io
        from contextlib import redirect_stderr
        from alb import cli
        dest = self.state / "media" / "letter-x" / ("ab" * 16)
        dest.mkdir(parents=True)
        (dest / "content").write_bytes(PNG_1x1)
        child = self._hold_lock_in_child()
        err = io.StringIO()
        try:
            with redirect_stderr(err):
                rc = cli.main(["--grandfather-media", "--root", str(self.root)])
        finally:
            child.kill()
            child.wait(timeout=5)
        self.assertNotEqual(rc, 0)
        self.assertFalse((dest / ".ready").exists())
        self.assertIn(str(child.pid), err.getvalue())

    def test_grandfather_migrates_then_releases_lock(self):
        from alb import cli
        from alb.bridge import singleton
        dest = self.state / "media" / "letter-x" / ("ab" * 16)
        dest.mkdir(parents=True)
        (dest / "content").write_bytes(PNG_1x1)
        rc = cli.main(["--grandfather-media", "--root", str(self.root)])
        self.assertEqual(rc, 0)
        self.assertTrue((dest / ".ready").exists())
        self.assertIsNone(singleton.running_pid(self.root))
        with singleton.hold(self.root):
            pass


class ReplyPhoto(unittest.TestCase):
    """--reply-to --photo: same allowlist + preflight as --send --photo."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.inbox = self.root / "inbox"
        self.inbox.mkdir()
        self.outbox = self.root / "outbox"
        self.allow = self.root / "allowlist.json"
        self.allow.write_text(json.dumps({"chats": ["111"]}), encoding="utf-8")
        self.allowed = self.root / "allowed"
        self.allowed.mkdir()
        (self.state / "attach-roots.json").write_text(
            json.dumps({"roots": [str(self.allowed)]}), encoding="utf-8")
        self.png = self.allowed / "pic.png"
        self.png.write_bytes(PNG_1x1)
        self.letter_id = letters.publish(
            self.inbox, "see this", {"telegram_chat_id": "111"})

    def tearDown(self):
        self.tmp.cleanup()

    def test_allowlisted_photo_goes_out_as_send_photo(self):
        class Sender:
            def __init__(self):
                self.calls = []

            def send(self, chat_id, text):
                raise AssertionError("sendMessage used for a photo reply")

            def send_photo(self, chat_id, data, caption=""):
                self.calls.append((chat_id, data[:8], caption))
                return "77"

        sender = Sender()
        rid = reply.send_reply(
            sender, self.inbox, self.state, self.allow, self.letter_id,
            "caption", outbox=self.outbox, photo_path=str(self.png))
        self.assertEqual(sender.calls, [("111", PNG_1x1[:8], "caption")])
        self.assertTrue((self.outbox / f"{rid}.md").is_file())
        blob = (self.outbox / f"{rid}.md").read_text(encoding="utf-8")
        self.assertNotIn(str(self.png), blob)
        self.assertEqual(media_store.load_outbound(self.state, rid)[:8], PNG_1x1[:8])

    def test_non_allowlisted_file_is_refused_before_claim(self):
        outside = self.root / "secret.png"
        outside.write_bytes(PNG_1x1)

        class Sender:
            def send(self, chat_id, text):
                raise AssertionError("must not send")

            def send_photo(self, chat_id, data, caption=""):
                raise AssertionError("must not send photo")

        with self.assertRaises(inspect.MediaError):
            reply.send_reply(
                Sender(), self.inbox, self.state, self.allow, self.letter_id,
                "x", outbox=self.outbox, photo_path=str(outside))
        self.assertEqual(list(self.outbox.glob("*.md")), [])

    def test_second_reply_still_already_claimed(self):
        class Sender:
            def send_photo(self, chat_id, data, caption=""):
                return "1"

            def send(self, chat_id, text):
                return "2"

        reply.send_reply(
            Sender(), self.inbox, self.state, self.allow, self.letter_id,
            "one", outbox=self.outbox, photo_path=str(self.png))
        with self.assertRaises(reply.AlreadyClaimed):
            reply.send_reply(
                Sender(), self.inbox, self.state, self.allow, self.letter_id,
                "two", outbox=self.outbox)


if __name__ == "__main__":
    unittest.main()


# The smallest file that is a PDF by its first bytes. The bridge never parses
# a document; it only checks what the bytes say they are.
PDF_SMALL = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


class DocPlatform(FakePlatform):
    """A platform that can fetch a document, as Telegram's adapter does."""

    def __init__(self, updates, data=None, error=None):
        super().__init__(updates)
        self.data = data
        self.error = error
        self.downloads = 0

    def download_document(self, file_id):
        self.downloads += 1
        if self.error is not None:
            raise self.error
        return self.data


def doc_update(uid, chat, name="report.pdf", size=0, caption="", file_id="doc-1"):
    return {
        "update_id": uid, "chat_id": chat, "text": "", "caption": caption,
        "photo_file_id": "", "media_kind": "document",
        "document_file_id": file_id, "document_size": size, "document_name": name,
    }


class InboundDocument(unittest.TestCase):
    """Simon, 6 Dec: a PDF sent on Telegram arrived as "[document received;
    content not carried]". A document now reaches the agent the way a photo
    does: saved under the bridge's state, never opened or run."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.inbox = self.root / "inbox"
        self.inbox.mkdir()
        self.ledger = self.root / "delivered.json"
        self.allow = self.root / "allowlist.json"
        self.allow.write_text(json.dumps({"chats": ["111"]}), encoding="utf-8")
        self.state = self.root / "state"
        self.state.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, platform):
        return loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                              state=self.state)

    def _letter(self, platform):
        ids = self._run(platform)
        self.assertEqual(len(ids), 1)
        return ids[0], letters.resolve(self.inbox, ids[0])

    def _nothing_stored(self, letter_id):
        self.assertFalse((self.state / "media" / letter_id).exists())

    def test_a_pdf_arrives_as_a_file_the_agent_can_read(self):
        platform = DocPlatform([doc_update(1, "111", caption="the quote")],
                               data=PDF_SMALL)
        letter_id, letter = self._letter(platform)
        self.assertEqual(letter.body, "the quote")
        self.assertEqual(letter.meta.get("media_kind"), "document")
        self.assertEqual(letter.meta.get("media_type"), "application/pdf")
        self.assertEqual(letter.meta.get("media_name"), "report.pdf")
        self.assertEqual(letter.meta.get("media_bytes"), str(len(PDF_SMALL)))
        data = media_store.load_content(self.state, letter_id,
                                        letter.meta["media_asset_id"])
        self.assertEqual(data, PDF_SMALL)
        blob = (self.inbox / f"{letter_id}.md").read_text(encoding="utf-8")
        self.assertNotIn("doc-1", blob)
        self.assertNotIn("not carried", blob)
        self.assertEqual(platform.staged, 1)

    def test_nothing_is_left_behind_in_staging_once_placed(self):
        """Run 3 test, 7 Dec: every photo or file left an empty
        staging/<update>/ folder behind, one per message, forever."""
        platform = DocPlatform([doc_update(1, "111")], data=PDF_SMALL)
        self._letter(platform)
        staging = self.state / "media" / "staging"
        self.assertEqual(list(staging.iterdir()) if staging.exists() else [], [])

    def test_a_file_named_pdf_that_is_not_a_pdf_is_not_carried(self):
        platform = DocPlatform([doc_update(1, "111", name="invoice.pdf")],
                               data=b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 64)
        letter_id, letter = self._letter(platform)
        self.assertIn("[document not carried: only PDF and image files are carried]",
                      letter.body)
        self.assertFalse(letter.meta.get("media_asset_id"))
        self._nothing_stored(letter_id)
        self.assertEqual(platform.staged, 1)

    def test_a_document_over_the_limit_is_never_downloaded(self):
        platform = DocPlatform(
            [doc_update(1, "111", size=inspect.MAX_DOCUMENT_BYTES + 1)], data=PDF_SMALL)
        letter_id, letter = self._letter(platform)
        self.assertEqual(platform.downloads, 0)
        self.assertIn("[document not carried: over the 20 MB limit]", letter.body)
        self._nothing_stored(letter_id)

    def test_a_download_that_runs_over_the_limit_is_not_carried(self):
        """The declared size can be missing or wrong; the stream is capped too."""
        platform = DocPlatform([doc_update(1, "111")],
                               error=inspect.DocumentTooLarge("document too large"))
        letter_id, letter = self._letter(platform)
        self.assertIn("[document not carried: over the 20 MB limit]", letter.body)
        self._nothing_stored(letter_id)

    def test_a_failed_document_download_lands_a_marker_and_acks(self):
        platform = DocPlatform([doc_update(1, "111", caption="x")],
                               error=RuntimeError("synthetic download failure"))
        letter_id, letter = self._letter(platform)
        self.assertIn("[document unavailable]", letter.body)
        self.assertIn("x", letter.body)
        self.assertEqual(letter.meta.get("media_status"), "fetch-failed")
        self.assertEqual(letter.meta.get("media_kind"), "document")
        self.assertFalse(letter.meta.get("media_asset_id"))
        self.assertEqual(platform.staged, 1)

    def test_a_transient_document_failure_is_not_acked(self):
        from alb.adapters.telegram.api import TransientFailure
        platform = DocPlatform([doc_update(1, "111")],
                               error=TransientFailure("synthetic 429", retry_after=1))
        with self.assertRaises(TransientFailure):
            self._run(platform)
        self.assertIsNone(platform.staged)
        self.assertEqual(list(self.inbox.glob("*.md")), [])

    def test_an_image_sent_as_a_file_is_carried(self):
        platform = DocPlatform([doc_update(1, "111", name="screen.png")], data=PNG_1x1)
        letter_id, letter = self._letter(platform)
        self.assertEqual(letter.meta.get("media_kind"), "document")
        self.assertEqual(letter.meta.get("media_type"), "image/png")
        self.assertEqual(letter.meta.get("media_name"), "screen.png")

    def test_the_sender_s_file_name_is_kept_only_when_it_is_plain(self):
        kept = ("Quote (v2).pdf", "report.PDF", "a_b-c 1.pdf")
        replaced = ("../../etc/passwd.pdf", "a\nb.pdf", "x" * 120 + ".pdf",
                    "report.exe", "report.pdf.exe", ".hidden.pdf", "", "notes",
                    "photo.png", "a:b.pdf", "a/b.pdf", "a..b.pdf")
        for uid, name in enumerate(kept + replaced, start=1):
            with self.subTest(name=name):
                inbox = self.root / f"inbox-{uid}"
                inbox.mkdir()
                ids = loop.poll_once(DocPlatform([doc_update(uid, "111", name=name)],
                                                 data=PDF_SMALL),
                                     inbox, self.root / f"ledger-{uid}.json",
                                     self.allow, state=self.state)
                got = letters.resolve(inbox, ids[0]).meta.get("media_name")
                self.assertEqual(got, name if name in kept else "document.pdf")

    def test_an_image_file_over_the_photo_limit_is_carried(self):
        data = _jpeg_of(11 * 1024 * 1024)
        letter_id, letter = self._letter(
            DocPlatform([doc_update(1, "111", name="scan.jpg")], data=data))
        self.assertEqual(letter.meta.get("media_type"), "image/jpeg")
        self.assertEqual(letter.meta.get("media_name"), "scan.jpg")
        self.assertEqual(media_store.load_content(
            self.state, letter_id, letter.meta["media_asset_id"]), data)

    def test_a_document_from_someone_not_allowed_is_never_downloaded(self):
        """Only an allowed chat's file is fetched, so a stranger cannot make
        the bridge download anything. Their message is consumed in silence."""
        platform = DocPlatform([doc_update(1, "999")], data=PDF_SMALL)
        self.assertEqual(list(self._run(platform)), [])
        self.assertEqual(platform.downloads, 0)
        self.assertEqual(platform.staged, 1)
        self.assertFalse((self.state / "media").exists())

    def test_a_platform_that_cannot_fetch_documents_still_says_so(self):
        """Slack and Discord carry photos only, for now."""
        ids = self._run(FakePlatform([doc_update(1, "111")]))
        letter = letters.resolve(self.inbox, ids[0])
        self.assertIn("[document received; content not carried]", letter.body)

    def test_an_animation_is_named_and_never_downloaded(self):
        item = dict(doc_update(1, "111"), media_kind="animation")
        platform = DocPlatform([item], data=PDF_SMALL)
        letter_id, letter = self._letter(platform)
        self.assertIn("[animation received; content not carried]", letter.body)
        self.assertEqual(platform.downloads, 0)

    def test_a_document_retry_promotes_the_stored_file(self):
        from unittest import mock
        platform = DocPlatform([doc_update(1, "111")], data=PDF_SMALL)

        def crash_first(state, update_id, letter_id, asset_id=None):
            raise RuntimeError("after durable letter, before asset promotion")

        with mock.patch.object(media_store, "promote", side_effect=crash_first):
            with self.assertRaises(RuntimeError):
                self._run(platform)
        paths = list(self.inbox.glob("*.md"))
        self.assertEqual(len(paths), 1)
        letter = letters.resolve(self.inbox, paths[0].stem)
        result = self._run(platform)
        self.assertEqual(result.duplicate, 1)
        data = media_store.load_content(self.state, paths[0].stem,
                                        letter.meta["media_asset_id"])
        self.assertEqual(data, PDF_SMALL)


class InspectDocument(unittest.TestCase):
    def test_a_pdf_is_known_by_its_first_bytes(self):
        self.assertEqual(inspect.detect_document(PDF_SMALL), inspect.PDF)

    def test_images_keep_their_own_check(self):
        self.assertEqual(inspect.detect_document(PNG_1x1), inspect.PNG)

    def test_anything_else_is_refused(self):
        for data in (b"", b"PK\x03\x04" + b"\x00" * 30, b"#!/bin/sh\necho hi\n",
                     b" %PDF-1.7\n", b"GIF89a" + b"\x00" * 20):
            with self.subTest(data=data[:8]):
                with self.assertRaises(inspect.MediaError):
                    inspect.detect_document(data)

    def test_over_the_limit_is_refused_as_too_large(self):
        from unittest import mock
        with mock.patch.object(inspect, "MAX_DOCUMENT_BYTES", 16):
            with self.assertRaises(inspect.DocumentTooLarge):
                inspect.detect_document(PDF_SMALL)


def _jpeg_of(size):
    """Bytes that are a JPEG by their first bytes, of an exact size."""
    return b"\xff\xd8\xff" + b"\x00" * (size - 3)


class ImageFilesUpToTheDocumentLimit(unittest.TestCase):
    """Codex, 7 Dec: an image sent as a file between 10 and 20 MB was refused
    as an unsupported type, because the photo check's 10 MB cap ran first."""

    MIB = 1024 * 1024

    def test_an_image_file_is_carried_up_to_20_mb(self):
        for size in (10 * self.MIB, 10 * self.MIB + 1, 20 * self.MIB):
            with self.subTest(size=size):
                self.assertEqual(inspect.detect_document(_jpeg_of(size)), inspect.JPEG)

    def test_an_image_file_over_20_mb_is_too_large(self):
        with self.assertRaises(inspect.DocumentTooLarge):
            inspect.detect_document(_jpeg_of(20 * self.MIB + 1))

    def test_a_photo_keeps_its_10_mb_cap(self):
        self.assertEqual(inspect.detect(_jpeg_of(10 * self.MIB)), inspect.JPEG)
        with self.assertRaises(inspect.MediaError):
            inspect.detect(_jpeg_of(10 * self.MIB + 1))


class SavingFailsLocally(unittest.TestCase):
    """Codex, 7 Dec: a file the bridge cannot save is a failed durable write,
    like a letter that cannot be written (test_poller's THE INVARIANT). The
    update must not be acked, so it comes again and the file is saved then."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self.inbox = self.root / "inbox"
        self.inbox.mkdir()
        self.ledger = self.root / "delivered.json"
        self.allow = self.root / "allowlist.json"
        self.allow.write_text(json.dumps({"chats": ["111"]}), encoding="utf-8")
        self.state = self.root / "state"
        self.state.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, platform):
        return loop.poll_once(platform, self.inbox, self.ledger, self.allow,
                              state=self.state)

    def _full_disk(self):
        from unittest import mock
        return mock.patch.object(media_store, "_write_content",
                                 side_effect=OSError(errno.ENOSPC, "No space left on device"))

    def test_a_document_that_cannot_be_saved_is_not_acked(self):
        platform = DocPlatform([doc_update(1, "111")], data=PDF_SMALL)
        with self._full_disk():
            with self.assertRaises(OSError):
                self._run(platform)
        self.assertIsNone(platform.staged)
        self.assertEqual(list(self.inbox.glob("*.md")), [])
        ids = self._run(platform)
        letter = letters.resolve(self.inbox, ids[0])
        self.assertEqual(media_store.load_content(
            self.state, ids[0], letter.meta["media_asset_id"]), PDF_SMALL)

    def test_a_photo_that_cannot_be_saved_is_not_acked(self):
        platform = PhotoPlatform([photo_update(1, "111")], data=PNG_1x1)
        with self._full_disk():
            with self.assertRaises(OSError):
                self._run(platform)
        self.assertIsNone(platform.staged)
        self.assertEqual(list(self.inbox.glob("*.md")), [])

    def _promote_fails(self, times, error):
        from unittest import mock
        real = media_store.promote
        calls = {"n": 0}

        def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] <= times:
                raise error
            return real(*args, **kwargs)
        return mock.patch.object(media_store, "promote", side_effect=flaky)

    def test_a_failed_promotion_is_not_acked_and_the_retry_places_the_file(self):
        for error in (OSError(errno.ENOSPC, "No space left on device"),
                      OSError(errno.EIO, "fsync failed")):
            with self.subTest(error=error):
                self.tearDown()
                self.setUp()
                platform = DocPlatform([doc_update(1, "111")], data=PDF_SMALL)
                with self._promote_fails(1, error):
                    with self.assertRaises(OSError):
                        self._run(platform)
                    self.assertIsNone(platform.staged)
                    paths = list(self.inbox.glob("*.md"))
                    self.assertEqual(len(paths), 1)
                    result = self._run(platform)
                self.assertEqual(result.duplicate, 1)
                self.assertEqual(platform.staged, 1)
                letter = letters.resolve(self.inbox, paths[0].stem)
                self.assertEqual(media_store.load_content(
                    self.state, paths[0].stem, letter.meta["media_asset_id"]), PDF_SMALL)

    def test_a_reply_to_a_file_whose_first_placing_failed_still_threads(self):
        """Review, 8 Dec: a failed promotion left before the message was
        indexed and the thread stamped, and the retry only placed the file,
        so a phone reply to that message started a new thread."""
        platform = DocPlatform([dict(doc_update(1, "111"), message_id=701)],
                               data=PDF_SMALL)
        with self._promote_fails(1, OSError(errno.EIO, "rename failed")):
            with self.assertRaises(OSError):
                self._run(platform)
            self._run(platform)
        (path,) = list(self.inbox.glob("*.md"))
        platform.updates.append({"update_id": 2, "chat_id": "111",
                                 "text": "about that file", "message_id": 702,
                                 "reply_to_message_id": 701})
        (reply_id,) = self._run(platform)
        self.assertEqual(letters.resolve(self.inbox, reply_id).meta.get("re"),
                         path.stem)

    def test_a_retry_that_fails_again_keeps_the_staged_file(self):
        platform = DocPlatform([doc_update(1, "111")], data=PDF_SMALL)
        error = OSError(errno.ENOSPC, "No space left on device")
        with self._promote_fails(2, error):
            with self.assertRaises(OSError):
                self._run(platform)
            with self.assertRaises(OSError):
                self._run(platform)
            self.assertIsNone(platform.staged)
            self.assertTrue((self.state / "media" / "staging" / "1").is_dir(),
                            "a failed retry threw away the only copy")
            result = self._run(platform)
        self.assertEqual(result.duplicate, 1)
        paths = list(self.inbox.glob("*.md"))
        letter = letters.resolve(self.inbox, paths[0].stem)
        self.assertEqual(media_store.load_content(
            self.state, paths[0].stem, letter.meta["media_asset_id"]), PDF_SMALL)

    def _fail_first_then_lose_the_staged_copy(self, platform):
        """First poll: the letter lands, promotion fails, nothing is acked.
        Then only the advertised staged copy is removed."""
        with self._promote_fails(1, OSError(errno.EIO, "rename failed")):
            with self.assertRaises(OSError):
                self._run(platform)
        (path,) = list(self.inbox.glob("*.md"))
        advertised = letters.resolve(self.inbox, path.stem).meta["media_asset_id"]
        import shutil
        shutil.rmtree(self.state / "media" / "staging" / "1" / advertised)
        return path.stem, advertised

    def _staged_files(self):
        return sorted((self.state / "media" / "staging").rglob("content"))

    def test_a_lost_staged_copy_is_counted_and_the_fresh_copy_kept(self):
        """Codex, 7 Dec: the retry downloads the file again, the lost original
        made promotion fail, and the clean-up deleted the fresh copy too.
        Putting a fresh copy in the letter's place would need proof it is the
        same file, which the letter does not record. So nothing is put in its
        place, the letter is counted as naming a missing file, and every
        staged copy is kept."""
        platform = DocPlatform([doc_update(1, "111")], data=PDF_SMALL)
        letter_id, advertised = self._fail_first_then_lose_the_staged_copy(platform)
        result = self._run(platform)
        self.assertEqual(result.duplicate, 1)
        self.assertEqual(result.media_lost, 1)
        self.assertEqual(platform.staged, 1)
        self.assertFalse((self.state / "media" / letter_id / advertised).exists())
        (kept,) = self._staged_files()
        self.assertEqual(kept.read_bytes(), PDF_SMALL)

    def test_a_different_file_of_the_same_size_is_never_put_in_its_place(self):
        platform = DocPlatform([doc_update(1, "111")], data=PDF_SMALL)
        letter_id, advertised = self._fail_first_then_lose_the_staged_copy(platform)
        changed = PDF_SMALL.replace(b"1 0 obj", b"2 0 obj")
        self.assertEqual(len(changed), len(PDF_SMALL))
        platform.data = changed
        result = self._run(platform)
        self.assertEqual(result.media_lost, 1)
        with self.assertRaises(media_store.MediaError):
            media_store.load_content(self.state, letter_id, advertised)

    def test_a_damaged_staged_copy_and_the_fresh_one_are_both_kept(self):
        platform = DocPlatform([doc_update(1, "111")], data=PDF_SMALL)
        with self._promote_fails(1, OSError(errno.EIO, "rename failed")):
            with self.assertRaises(OSError):
                self._run(platform)
        (path,) = list(self.inbox.glob("*.md"))
        advertised = letters.resolve(self.inbox, path.stem).meta["media_asset_id"]
        damaged = self.state / "media" / "staging" / "1" / advertised / "content"
        damaged.write_bytes(b"")
        result = self._run(platform)
        self.assertEqual(result.media_lost, 1)
        self.assertEqual(platform.staged, 1)
        self.assertTrue(damaged.exists())
        self.assertEqual([p.read_bytes() for p in self._staged_files()
                          if p != damaged], [PDF_SMALL])

    def test_a_damaged_placed_copy_is_counted_and_left_alone(self):
        platform = DocPlatform([doc_update(1, "111")], data=PDF_SMALL)
        with self._promote_fails(1, OSError(errno.EIO, "fsync failed")):
            with self.assertRaises(OSError):
                self._run(platform)
        (path,) = list(self.inbox.glob("*.md"))
        advertised = letters.resolve(self.inbox, path.stem).meta["media_asset_id"]
        staged = self.state / "media" / "staging" / "1" / advertised
        placed = self.state / "media" / path.stem / advertised
        placed.parent.mkdir(parents=True)
        os.rename(staged, placed)
        (placed / "content").write_bytes(b"")
        result = self._run(platform)
        self.assertEqual(result.media_lost, 1)
        self.assertTrue((placed / "content").exists())
        self.assertEqual([p.read_bytes() for p in self._staged_files()], [PDF_SMALL])

    def test_nothing_left_to_place_is_consumed_and_counted(self):
        """No staged copy and no fresh download: no retry can bring the file
        back, and holding the update would stop every message behind it. The
        operator is told how many letters name a file that is not there."""
        platform = DocPlatform([doc_update(1, "111")], data=PDF_SMALL)
        letter_id, advertised = self._fail_first_then_lose_the_staged_copy(platform)
        platform.error = RuntimeError("the file is no longer on Telegram")
        result = self._run(platform)
        self.assertEqual(result.duplicate, 1)
        self.assertEqual(result.media_lost, 1)
        self.assertEqual(platform.staged, 1)

    def test_a_promotion_refused_at_first_publish_is_not_acked(self):
        """Codex, 7 Dec: every MediaError at first publish was taken to mean
        nothing was staged, and acked, while a good staged copy remained."""
        from unittest import mock
        platform = DocPlatform([doc_update(1, "111")], data=PDF_SMALL)
        with mock.patch.object(media_store, "promote",
                               side_effect=media_store.MediaError("asset missing")):
            with self.assertRaises(media_store.MediaError):
                self._run(platform)
        self.assertIsNone(platform.staged)
        result = self._run(platform)
        self.assertEqual(result.duplicate, 1)
        self.assertEqual(result.media_lost, 0)
        (path,) = list(self.inbox.glob("*.md"))
        letter = letters.resolve(self.inbox, path.stem)
        self.assertEqual(media_store.load_content(
            self.state, path.stem, letter.meta["media_asset_id"]), PDF_SMALL)

