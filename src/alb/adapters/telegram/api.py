"""Telegram Bot API adapter — the only place that talks to the platform.

Every platform-specific decision lives here so the core stays transport
neutral. In particular this is where an HTTP outcome is CLASSIFIED, and that
classification is the whole safety property of the send path:

  - a definite refusal means the message was not sent, so new text is safe
  - an ambiguous outcome means it may have been sent, so a retry could
    double-post - a human decides, never the code

Telegram's sendMessage has no idempotency key. That is why ambiguity cannot be
resolved by trying again.
"""
import json
import os
import pathlib
import urllib.error
import urllib.parse
import urllib.request

from alb.adapters.errors import FetchFailed, TransientFailure
from alb.poller import loop
from alb.send import reply

# A wait longer than this is not a wait, it is an outage, and obeying it
# would park the bridge for hours on a number we did not choose.
MAX_RETRY_AFTER = 3600


def _sane(seconds):
    try:
        seconds = int(str(seconds).strip())
    except (TypeError, ValueError):
        return None
    return seconds if 0 < seconds <= MAX_RETRY_AFTER else None


def _retry_after(exc):
    """Seconds the platform asked us to wait, if it named a number.

    Telegram documents this in the JSON error body as parameters.retry_after,
    NOT as an HTTP header - so the body is read first and the header is only a
    fallback. Reading the header alone passes a test that fabricates one and
    finds nothing in production, which is a green suite over a floor that is
    never applied.

    Read defensively throughout: a missing, malformed, oversized or absurd
    response must degrade to plain backoff rather than raise, because a crash
    while classifying an error loses the classification entirely and turns a
    survivable condition back into a dead bridge.
    """
    try:
        raw = exc.read(8192)
    except Exception:  # noqa: BLE001 - never fail while handling a failure
        raw = None
    if raw:
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
            params = payload.get("parameters") if isinstance(payload, dict) else None
            if isinstance(params, dict):
                seconds = _sane(params.get("retry_after"))
                if seconds is not None:
                    return seconds
        except Exception:  # noqa: BLE001 - same reason
            pass
    try:
        return _sane((exc.headers or {}).get("Retry-After"))
    except Exception:  # noqa: BLE001 - same reason
        return None


BASE = "https://api.telegram.org"
TIMEOUT = 30


def _request(base, method, params, token, timeout=TIMEOUT):
    """Perform one API call. Separated so tests never touch the network."""
    url = f"{base}/bot{token}/{method}"
    data = urllib.parse.urlencode(params).encode("utf-8")
    with urllib.request.urlopen(url, data=data, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _request_bytes(base, method, token, body, content_type, timeout=TIMEOUT):
    url = f"{base}/bot{token}/{method}"
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", content_type)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _multipart(fields, files):
    import secrets
    boundary = secrets.token_hex(16)
    chunks = []
    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        chunks.append(str(value).encode("utf-8") + b"\r\n")
    for name, (filename, content, ctype) in files.items():
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            f'Content-Disposition: form-data; name="{name}"; '
            f'filename="{filename}"\r\n'.encode())
        chunks.append(f"Content-Type: {ctype}\r\n\r\n".encode())
        chunks.append(content)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return boundary, b"".join(chunks)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise FetchFailed("redirect refused")


def _largest_photo_id(message):
    """Largest Telegram photo size (by file_size, then pixel area)."""
    photos = message.get("photo") or []
    if not isinstance(photos, list) or not photos:
        return ""
    def key(item):
        if not isinstance(item, dict):
            return (0, 0)
        area = int(item.get("width") or 0) * int(item.get("height") or 0)
        return (int(item.get("file_size") or 0), area)
    best = max(photos, key=key)
    file_id = best.get("file_id") if isinstance(best, dict) else ""
    return file_id if isinstance(file_id, str) else ""


def _document_fields(message):
    """file_id, declared size and file name of a document, each checked for
    type; anything odd reads as empty. The size is the sender's app's claim,
    used only to refuse early; the download is capped on its own."""
    doc = message.get("document")
    if not isinstance(doc, dict):
        return "", 0, ""
    file_id = doc.get("file_id")
    size = doc.get("file_size")
    name = doc.get("file_name")
    return (file_id if isinstance(file_id, str) else "",
            size if isinstance(size, int) and not isinstance(size, bool) and size > 0 else 0,
            name if isinstance(name, str) else "")


def _media_kind(message):
    if message.get("photo"):
        return "photo"
    if message.get("voice"):
        return "voice"
    if message.get("sticker"):
        return "sticker"
    # Before document: an animation arrives with a document beside it, and
    # is not carried, so it must not be downloaded as one.
    if message.get("animation"):
        return "animation"
    if message.get("document"):
        return "document"
    return ""


class Telegram:
    """A single-consumer inbound reader and a bounded outbound sender."""

    def __init__(self, token, base=BASE, poll_timeout=25, offset_path=None):
        self._token = token
        self._base = base
        self._poll_timeout = poll_timeout
        self._offset_path = pathlib.Path(offset_path) if offset_path else None
        self._acked = self._load_offset()

    def _load_offset(self):
        """The high-water mark must OUTLIVE THE PROCESS.

        Kept only in memory, a restart re-reads everything the platform still
        retains: old messages are re-delivered, and a denied sender wedges the
        queue again on every start.
        """
        if not self._offset_path or not self._offset_path.is_file():
            return None
        try:
            return int(json.loads(self._offset_path.read_text(encoding="utf-8"))["acked"])
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            # An unreadable mark is not evidence of consumption. Start from
            # what the platform still holds: the delivered-ids ledger prevents
            # duplicate letters, so re-reading is safe, while wrongly assuming
            # consumption would lose messages.
            return None

    def _save_offset(self):
        if not self._offset_path or self._acked is None:
            return
        tmp = pathlib.Path(f"{self._offset_path}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"acked": self._acked}))
        os.replace(tmp, self._offset_path)

    def __repr__(self):
        # The token must never reach a log line, an error message or a repr.
        return "<Telegram bot>"

    # -- inbound ---------------------------------------------------------

    def fetch(self, offset=None):
        # The platform consumes everything at or below the mark, so the value
        # sent is the NEXT wanted id, not the last one seen.
        params = {"timeout": self._poll_timeout}
        if self._acked is not None:
            params["offset"] = self._acked + 1

        try:
            payload = _request(self._base, "getUpdates", params, self._token)
        except urllib.error.HTTPError as exc:
            if exc.code == 409:
                # Another consumer holds this token. Yield; never fight for it.
                raise loop.PlatformConflict("another consumer holds this token") from None
            if exc.code == 429 or exc.code >= 500:
                # The platform asking for time, or failing at its own gateway.
                # Neither is a verdict about us and both clear on their own.
                raise TransientFailure(f"getUpdates deferred: HTTP {exc.code}",
                                       _retry_after(exc)) from None
            raise FetchFailed(f"getUpdates failed: HTTP {exc.code}") from None
        except OSError as exc:
            # OSError, not just URLError. A read timeout raised deep in the SSL
            # layer arrives as a bare TimeoutError and is NOT wrapped, so
            # classifying only URLError let it escape as a traceback and kill
            # the bridge - found by running the installed binary on a slow
            # network. URLError, TimeoutError and ConnectionError are all
            # OSError, and every one of them means the same thing here: the
            # network did not cooperate, wait and try again.
            raise TransientFailure(f"network: {exc}") from None

        updates = []
        for item in payload.get("result", []):
            message = item.get("message") or {}
            # Edits, reactions and channel posts arrive here too. NOT publishing
            # them is correct; DROPPING them is not. A dropped update is never
            # acked, so the high-water mark never passes it and it re-arrives on
            # every poll indefinitely - the same wedge a denied sender caused.
            #
            # They are surfaced with no chat, so the fail-closed allowlist
            # denies them and the poller consumes them without writing a letter.
            # Consuming is the other half of skipping.
            updates.append({
                "update_id": item["update_id"],
                "chat_id": str(message.get("chat", {}).get("id", "")) if message else "",
                "text": message.get("text", "") or "",
                "caption": message.get("caption", "") or "",
                "photo_file_id": _largest_photo_id(message),
                "media_kind": _media_kind(message),
                **dict(zip(("document_file_id", "document_size", "document_name"),
                           _document_fields(message))),
                # W2: the platform's chat-scoped message id, and the id of the
                # message this one replies to. Both feed the private
                # exact-triple index; neither is identity.
                "message_id": str(message.get("message_id", "") or ""),
                "reply_to_message_id": str(
                    (message.get("reply_to_message") or {}).get("message_id", "")
                    or ""),
            })
        return updates

    def ack(self, update_id):
        """Stage the high-water mark IN MEMORY ONLY.

        Deliberately not persisted here. Persisting a mark the platform has not
        accepted is silent loss: the file says consumed, the platform still
        holds the updates, and the next start transmits an offset that makes
        the platform skip messages nobody ever received.

        Recording, transmitting and persisting are three different things and
        must happen in that order. See confirm().
        """
        if self._acked is None or update_id > self._acked:
            self._acked = update_id

    def confirm(self):
        """Tell the platform what has been handled.

        A run that ends without this has consumed NOTHING, however many letters
        it wrote - the updates return on the next poll. Only safe to call once
        every letter in the batch is durably on disk, which is why the caller
        does it at the end of a cycle rather than the adapter doing it inline.
        """
        if self._acked is None:
            return
        try:
            _request(self._base, "getUpdates",
                     {"offset": self._acked + 1, "timeout": 0, "limit": 1}, self._token)
            # Persist ONLY what the platform has now accepted. A crash between
            # the platform accepting and this write is safe: the letters are
            # durable, and a stale local mark only re-reads, which the
            # delivered-ids ledger makes harmless.
            self._save_offset()
        except urllib.error.HTTPError as exc:
            # Classified exactly as in fetch(). Unclassified, a conflict here
            # escapes as a raw HTTPError and the process dies with a traceback
            # instead of the clean yield the conflict path exists to provide -
            # and the operator is told the wrong thing.
            if exc.code == 409:
                raise loop.PlatformConflict("another consumer holds this token") from None
            if exc.code == 429 or exc.code >= 500:
                raise TransientFailure(f"confirm deferred: HTTP {exc.code}",
                                       _retry_after(exc)) from None
            raise FetchFailed(f"confirm failed: HTTP {exc.code}") from None
        except OSError as exc:
            # The offset stays unpersisted, so the next start re-reads. Safe:
            # the ledger prevents duplicate letters.
            raise TransientFailure(f"network: {exc}") from None

    # -- outbound --------------------------------------------------------

    def download_photo(self, file_id):
        """Bytes from Telegram only. URL is constructed here; never a local path."""
        from alb.media import inspect as media_inspect
        data = self._download(file_id, "photo", media_inspect.MAX_BYTES,
                              FetchFailed("photo too large"))
        media_inspect.detect(data)
        return data

    def download_document(self, file_id):
        """A document's bytes, by the same route as a photo, with the document
        limit and the document type check. Refused before the download when
        Telegram says the file is over the limit."""
        from alb.media import inspect as media_inspect
        limit = media_inspect.MAX_DOCUMENT_BYTES
        data = self._download(file_id, "document", limit,
                              media_inspect.DocumentTooLarge("document too large"))
        media_inspect.detect_document(data)
        return data

    def _download(self, file_id, what, limit, too_large):
        try:
            payload = _request(self._base, "getFile", {"file_id": file_id}, self._token)
        except urllib.error.HTTPError as exc:
            if exc.code == 429 or exc.code >= 500:
                raise TransientFailure(f"getFile deferred: HTTP {exc.code}",
                                       _retry_after(exc)) from None
            raise FetchFailed(f"{what} download refused") from None
        except OSError as exc:
            raise TransientFailure(f"network: {exc}") from None
        result = (payload or {}).get("result") or {}
        file_path = result.get("file_path")
        if (not isinstance(file_path, str) or not file_path
                or "://" in file_path or file_path.startswith("/")
                or ".." in file_path.split("/")):
            raise FetchFailed(f"{what} download refused")
        declared = result.get("file_size")
        if isinstance(declared, int) and declared > limit:
            raise too_large
        url = f"{self._base}/file/bot{self._token}/{urllib.parse.quote(file_path)}"
        req = urllib.request.Request(url, method="GET")
        opener = urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(req, timeout=TIMEOUT) as response:
                chunks = []
                total = 0
                while True:
                    piece = response.read(64 * 1024)
                    if not piece:
                        break
                    total += len(piece)
                    if total > limit:
                        raise too_large
                    chunks.append(piece)
        except urllib.error.HTTPError as exc:
            if exc.code == 429 or exc.code >= 500:
                raise TransientFailure(f"file deferred: HTTP {exc.code}",
                                       _retry_after(exc)) from None
            raise FetchFailed(f"{what} download refused") from None
        except OSError as exc:
            raise TransientFailure(f"network: {exc}") from None
        return b"".join(chunks)

    def send_photo(self, chat_id, data, caption=""):
        from alb.media import inspect as media_inspect
        media_type, _w, _h = media_inspect.preflight(data, caption or "")
        filename = media_inspect.display_name(media_type)
        fields = {"chat_id": str(chat_id)}
        if caption:
            fields["caption"] = caption
        boundary, body = _multipart(fields, {
            "photo": (filename, data, media_type),
        })
        try:
            payload = _request_bytes(
                self._base, "sendPhoto", self._token, body,
                f"multipart/form-data; boundary={boundary}")
            return str(((payload or {}).get("result") or {}).get("message_id", ""))
        except (urllib.error.HTTPError, OSError) as exc:
            self._outbound_failure(exc)

    def send(self, chat_id, text):
        try:
            payload = _request(self._base, "sendMessage",
                               {"chat_id": chat_id, "text": text}, self._token)
            # The platform's message id, previously discarded. It feeds the
            # outbound delivery events and (W2) the reply-linkage index -
            # never the letter, which was durable before this call returned.
            return str(((payload or {}).get("result") or {}).get("message_id", ""))
        except (urllib.error.HTTPError, OSError) as exc:
            self._outbound_failure(exc)

    def _outbound_failure(self, exc):
        if isinstance(exc, urllib.error.HTTPError):
            if exc.code >= 500:
                # The server may have accepted it before failing. Unknown.
                raise reply.AmbiguousOutcome(f"server error HTTP {exc.code}") from None
            if exc.code == 429:
                # NOT a refusal. Throttling happens before the platform reads
                # the request, so the message provably was not sent - the one
                # case where a retry cannot double-post. Closing the letter
                # here recorded a temporary state as a permanent verdict.
                raise reply.Throttled(f"throttled with HTTP {exc.code}",
                                      _retry_after(exc)) from None
            # Other 4xx: the platform definitely did not send it, and would
            # not if asked again.
            raise reply.DefiniteRefusal(f"refused with HTTP {exc.code}") from None
        else:
            # The POST may have arrived and only the response been lost. This
            # is the textbook ambiguous case and must never be auto-retried.
            # OSError for the same reason as fetch: a bare timeout is not a
            # URLError, and treating it as fatal would be worse than treating
            # it as unknown.
            raise reply.AmbiguousOutcome(f"network failure: {exc}") from None
