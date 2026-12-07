"""Untrusted inbound poller.

Least privilege in the system. It may fetch from the platform, write a letter,
and acknowledge - nothing else. It may not ring, notify, execute or send, and
that incapability is proved against this source by test, not merely intended.

ORDER IS THE INVARIANT: letter to disk, THEN acknowledge. Acking an update
whose letter never landed loses the message permanently once the platform's
retention window passes. That is the single defect this project exists to fix.
"""
import json
import os
import pathlib
import sys
import time

from alb.allowlist import gate
from alb.letter import store
from alb import msgindex
from alb.outbound import store as outbound_store
from alb.media import inspect as media_inspect
from alb.media import store as media_store


class PlatformConflict(Exception):
    """Another consumer holds this token.

    A conflict is a YIELD, not an error: the losing consumer exits cleanly so
    the holder keeps running. Never fight for the token. Note that a clean exit
    under a restart-on-crash-only policy stays down by design - state that
    wherever this is used.
    """


def _thread_of(searched, letter_id):
    """Return a stored letter's local thread, or None when it is unavailable.

    A message-index hit is only a platform reference. It joins a local thread
    only after the referenced inbound or outbound letter is actually found.
    """
    threads = set()
    for directory in searched:
        try:
            stored = store.resolve(directory, letter_id)
            threads.add(stored.meta.get("thread") or letter_id)
        except (store.NoSuchLetter, store.MalformedLetter,
                store.UnsafeIdentifier, OSError, UnicodeError):
            # A message-index hit names a candidate, not an authorization to
            # let a corrupt or unreadable target suppress new incoming mail.
            continue
    # A filing overlap can expose the same thread in two directories. Different
    # threads for one indexed id are ambiguous, not a link chosen by search order.
    return threads.pop() if len(threads) == 1 else None


def _stamp_thread(inbox, letter_id, thread):
    """The one sanctioned rewrite: thread is stamped at PUBLISH time, before
    anyone has been told the letter exists - the letter is not yet anyone's
    record. After the doorbell, letters are never rewritten; this runs inside
    the same publish step, pre-ack, pre-ring."""
    path = pathlib.Path(inbox) / f"{letter_id}.md"
    text = path.read_text(encoding="utf-8")
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line == "thread:" or line.startswith("thread: "):
            lines[i] = f"thread: {thread}"
            break
    else:
        return
    tmp = pathlib.Path(str(path) + ".tmp")
    # Born 0600 like every letter (grok's must-fix: a umask-governed write
    # here made the stamped letter 0644 - same class as the state files this
    # build already caught once).
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    os.replace(tmp, path)


# Codes an operator can act on. A reason is never free text: this file is read
# by things that log and display it, and a message carrying a chat id or a body
# would put correspondence into a health file that nothing treats as private.
REASONS = frozenset({"throttled_429", "upstream_5xx", "network", "starting",
                     "conflict", "requested"})


def _write_heartbeat(path, state="running", reason=None,
                     generation=None):
    """Written after every completed poll, and whenever the loop is still
    going round without completing one.

    Freshness equals liveness: a supervisor judges this process from outside,
    without its cooperation. If only busy polls wrote it, a quiet bridge would
    read as a dead one - and if only COMPLETED polls write it, so would two
    other healthy states. A bridge that has just started has not finished a
    poll yet, and a bridge correctly backing off from a rate limit will not
    finish one for minutes. Both were reading as dead, which is how a fix for
    restarts becomes a cause of them.

    So the file answers two questions rather than one: `heartbeat` says I am
    alive, `state` says what kind of alive. A reader that wants "did work
    complete" checks the state; a reader that wants "is it there" checks the
    timestamp, and neither is misled by the other.
    """
    path = pathlib.Path(path)
    tmp = path.with_suffix(".tmp")
    # Created 0600 rather than chmod'd afterwards, so the contents are never
    # briefly readable by anyone else.
    from alb.cli import _version
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        # And WHO is alive. An upgrade into a new venv left another install's
        # alb on PATH, so "installed" could not be told from "running".
        payload = {"heartbeat": time.time(), "state": state,
                   "version": _version(), "python": sys.executable}
        if generation:
            # WHICH run this is. A stand-down that cannot say which run made
            # it cannot answer for any particular one, and recency is a proxy
            # for identity rather than identity itself.
            payload["generation"] = generation
        if reason is not None:
            # Bounded, never the caller's text - see REASONS.
            payload["reason"] = reason if reason in REASONS else "unknown"
        fh.write(json.dumps(payload))
    os.replace(tmp, path)


class Cycle(list):
    """The published letter ids, plus what happened to everything else.

    A list subclass rather than a new return type: every caller already treats
    this as the letters published, and a report is not a reason to change what
    a cycle returns.

    The counts exist for the OPERATOR, and only the operator. A denied sender
    still gets silence - that is the security property and it is untouched.
    What changes is that the person at the terminal can tell a working deny
    from a dead bridge, because those look identical today and the only lever
    that looks relevant is the allowlist. An operator who cannot see the gate
    working eventually removes it.

    Counts are NUMBERS, never identities. A denied chat id would be a record of
    everyone who messaged the bot: a log the operator never asked for, about
    people who never consented to it.
    """

    fetched = 0
    published = 0
    denied = 0
    duplicate = 0
    # Letters whose photo or file could not be put in place on any retry:
    # they name a file that is not there.
    media_lost = 0


def _join_marker(text, marker):
    text = text or ""
    return f"{text}\n{marker}".strip() if text else marker


def _inbound_text_and_media(platform, state, item):
    """Caption/text plus opaque media extra. Failed photo download still lands."""
    caption = item.get("caption") or ""
    text = item.get("text") or ""
    body = text or caption
    extra = {}
    kind = item.get("media_kind") or ""
    file_id = item.get("photo_file_id") or ""
    downloader = getattr(platform, "download_photo", None)
    if kind == "photo" and file_id and callable(downloader):
        try:
            data = downloader(file_id)
        except Exception as exc:  # noqa: BLE001
            from alb.adapters.errors import TransientFailure
            if isinstance(exc, TransientFailure):
                raise
            extra["media_status"] = "fetch-failed"
            extra["media_kind"] = "image"
            return _join_marker(body, "[photo unavailable]"), extra
        # A local write failure, such as a full disk, is not caught: like a
        # letter that cannot be written, the update must not be acked.
        try:
            asset = media_store.stage_inbound(state, item["update_id"], data)
        except media_inspect.MediaError:
            extra["media_status"] = "fetch-failed"
            extra["media_kind"] = "image"
            return _join_marker(body, "[photo unavailable]"), extra
        extra["media_asset_id"] = asset["asset_id"]
        extra["media_kind"] = "image"
        extra["media_type"] = asset["media_type"]
        extra["media_bytes"] = str(asset["bytes"])
        extra["media_name"] = asset["name"]
        return body, extra
    fetch_document = getattr(platform, "download_document", None)
    doc_id = item.get("document_file_id") or ""
    if kind == "document" and doc_id and callable(fetch_document):
        return _inbound_document(fetch_document, state, item, body, doc_id)
    if kind in ("photo", "voice", "sticker", "animation", "document"):
        return _join_marker(body, f"[{kind} received; content not carried]"), extra
    return body, extra


def _place_on_retry(state, update_id, letter_id, advertised, meta, fresh):
    """Put a redelivered letter's photo or file in place, by what is on disk.

    The copy the letter names is placed, staged or already moved. If it is
    gone, but this redelivery downloaded the file again with the type and
    size the letter gives, that fresh copy is placed under the letter's id.
    An OSError leaves before the staging is discarded, so the next retry
    still has every copy. Returns False only when neither copy exists: then
    no retry can bring the file back, and holding the update would stop
    every message behind it.
    """
    try:
        media_store.promote(state, update_id, letter_id, advertised)
        return True
    except media_store.MediaError:
        pass
    fresh_id = fresh.get("media_asset_id")
    if not fresh_id or any(fresh.get(key) != meta.get(key)
                           for key in ("media_kind", "media_type", "media_bytes")):
        return False
    try:
        media_store.adopt_staged(state, update_id, fresh_id, advertised, letter_id)
        media_store.promote(state, update_id, letter_id, advertised)
    except media_store.MediaError:
        return False
    return True


_OVER_LIMIT = "[document not carried: over the 20 MB limit]"
_NOT_CARRIED_TYPE = "[document not carried: only PDF and image files are carried]"


def _inbound_document(fetch_document, state, item, body, doc_id):
    """A document, carried like a photo: staged, then promoted with the letter.

    The declared size is checked before any download, and the adapter caps
    the stream too, because a declared size can be missing or wrong. What the
    file is comes from its bytes. A retryable failure is not acked; any other
    failure still lands the letter, with a marker, as a photo's does.
    """
    from alb.adapters.errors import TransientFailure
    size = item.get("document_size")
    if isinstance(size, int) and size > media_inspect.MAX_DOCUMENT_BYTES:
        return _join_marker(body, _OVER_LIMIT), {}
    try:
        data = fetch_document(doc_id)
    except TransientFailure:
        raise
    except media_inspect.DocumentTooLarge:
        return _join_marker(body, _OVER_LIMIT), {}
    except media_inspect.MediaError:
        return _join_marker(body, _NOT_CARRIED_TYPE), {}
    except Exception:  # noqa: BLE001 - a failed fetch still lands the letter
        return (_join_marker(body, "[document unavailable]"),
                {"media_status": "fetch-failed", "media_kind": "document"})
    # A local write failure, such as a full disk, is not caught: like a
    # letter that cannot be written, the update must not be acked.
    try:
        asset = media_store.stage_inbound(state, item["update_id"], data,
                                          document_name=item.get("document_name") or "")
    except media_inspect.DocumentTooLarge:
        return _join_marker(body, _OVER_LIMIT), {}
    except media_inspect.MediaError:
        return _join_marker(body, _NOT_CARRIED_TYPE), {}
    return body, {
        "media_asset_id": asset["asset_id"],
        "media_kind": "document",
        "media_type": asset["media_type"],
        "media_bytes": str(asset["bytes"]),
        "media_name": asset["name"],
    }


def poll_once(platform, inbox, ledger, allowlist_path, health_path=None,
              processed=None, sender="telegram-bridge", recipient="agent",
              state=None, into=None):
    """Fetch pending updates and durably record the permitted ones.

    Returns the ids of letters published, which may be fewer than the updates
    fetched: a denied sender produces silence, and a redelivered update
    produces nothing.

    `into`, when given, is the Cycle the ids are added to as each letter lands,
    so a caller still holds the letters already on disk if a later item raises.
    """
    # Letters travel: an inbox is swept. The durable dedup lookup must cover
    # everywhere they land, or a late redelivery republishes a letter that was
    # already handled.
    searched = [inbox] + ([processed] if processed else [])
    # An agent reply is stored in the mailbox outbox. A person can use the
    # platform reply gesture on that agent message, so local thread resolution
    # must search it too. It is not part of inbound deduplication.
    thread_sources = searched + [pathlib.Path(inbox).parent / "outbox"]
    # W2: correspondent identity, threading, and the message-id index all
    # live in private state. Derived from the ledger's home when not given,
    # so existing callers keep working and everything private stays together.
    state = pathlib.Path(state) if state else pathlib.Path(ledger).parent
    # A platform that does not name itself is the Telegram bridge. Slack and
    # Discord set name, and that name is what the index and correspondent use.
    name = getattr(platform, "name", "telegram")

    result = into if into is not None else Cycle()
    for item in platform.fetch(offset=None):
        result.fetched += 1
        chat_id = item.get("chat_id")

        # Fail-closed. A denied sender produces no letter, no error and no
        # trace. Silence is the deny path succeeding.
        #
        # But a deny MUST still consume the update. The platform offset is a
        # single high-water mark, not a per-message acknowledgement: an update
        # left unacked stays at the head of the queue forever, so one stranger's
        # message would wedge the bridge and no permitted mail behind it would
        # ever arrive. Silence must not mean stuck.
        if gate.allows(allowlist_path, chat_id):
            text, extra_media = _inbound_text_and_media(platform, state, item)
            message_id = str(item.get("message_id", "") or "")
            # Telegram letters start from this dict. A platform that brought
            # its own provenance replaces it, so those letters do not gain
            # telegram fields.
            extra = {
                "telegram_update_id": item["update_id"],
            }
            if "provenance" in item:
                extra = dict(item["provenance"])
                reply_thread = item.get("reply_thread") or ""
                if reply_thread:
                    extra["reply_thread"] = reply_thread
            extra.update(extra_media)
            if "provenance" not in item and message_id:
                extra["telegram_message_id"] = message_id
            # Gate 0: the external principal is provenance, never a routable
            # participant. Stable opaque key, derived once, store-authoritative.
            extra["correspondent"] = outbound_store.correspondent_key(
                state, chat_id, platform=name)

            # Platform reply-to resolves through the exact-triple index only.
            # A hit fills re: and joins THAT letter's thread; a miss changes
            # nothing - exact match or nothing, never fuzzy.
            reply_target = ""
            rt_mid = str(item.get("reply_to_message_id", "") or "")
            if rt_mid:
                reply_target = msgindex.lookup(state, name, chat_id,
                                               rt_mid) or ""
            if reply_target:
                target_thread = _thread_of(thread_sources, reply_target)
                if target_thread is not None:
                    extra["re"] = reply_target
                    extra["thread"] = target_thread
                else:
                    # The index alone is not a durable local link. A missing
                    # target roots a fresh message without inventing re/thread.
                    reply_target = ""

            letter_id = store.publish_once(
                inbox,
                ledger,
                str(item["update_id"]),
                text,
                store.envelope(
                    sender=sender,
                    recipient=recipient,
                    extra=extra,
                ),
                searched=searched,
                platform=name,
            )
            if letter_id is not None:
                result.append(letter_id)
                result.published += 1
                if extra.get("media_asset_id"):
                    # Not caught: the letter names a file that is not in place,
                    # so the update must not be acked. It comes again, and the
                    # retry below decides by what is on disk.
                    media_store.promote(state, item["update_id"], letter_id,
                                        extra["media_asset_id"])
                if message_id:
                    msgindex.record(state, name, chat_id, message_id,
                                    letter_id)
                # Ordinary messages root themselves. Only a resolved platform
                # reply gesture creates a local link; /new is ordinary body
                # text and old threads.json state is deliberately untouched.
                _stamp_thread(inbox, letter_id,
                              extra["thread"] if reply_target else letter_id)
            else:
                # Already published, and dedup said so. Counted apart from a
                # deny: both publish nothing, but only one of them is the
                # allowlist, and an operator sent to the allowlist to explain a
                # number the allowlist did not cause will widen it for nothing.
                result.duplicate += 1
                found = store.find_by_update(str(item["update_id"]), searched, platform=name)
                if found is not None:
                    try:
                        stored = store.resolve(found.parent, found.stem)
                    except (store.MalformedLetter, store.NoSuchLetter,
                            store.UnsafeIdentifier, OSError):
                        stored = None
                    advertised = (stored.meta.get("media_asset_id")
                                  if stored is not None else "")
                    if advertised and not _place_on_retry(
                            state, item["update_id"], found.stem, advertised,
                            stored.meta, extra_media):
                        result.media_lost += 1
                    media_store.discard_staging(state, item["update_id"])
        else:
            result.denied += 1

        # ONLY NOW, and for denied updates too. For a permitted update the
        # letter is on disk, so the platform may forget it. For a denied one
        # there is deliberately nothing to keep.
        platform.ack(item["update_id"])

    # Only after a poll actually completed. A yielding or crashing poller must
    # not claim liveness on its way out - that would hide the handover.
    if health_path is not None:
        _write_heartbeat(health_path)

    return result
