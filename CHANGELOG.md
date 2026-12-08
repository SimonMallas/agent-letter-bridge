# Changelog

All notable changes to this project are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.7.6] — 2026-12-08

- `ALB_NOTIFIER=rex` rings a Rex block (pane). Set `ALB_SURFACE` to the full block id from `rex block ls --short=false`, or `$REX_BLOCK` in the agent's pane; a label is refused. Before typing, the ring reads the block's program status and refuses an agent that reports itself blocked at a permission prompt or a question (`agent_blocked`), so a question the agent reports is not answered; an agent that reports no status is rung as cmux and tmux ring it. The status read and the submit are two calls: a question that opens between them can still receive the line, and its Enter can answer it. The check narrows that window but cannot close it. The line is sent with `rex send --submit` (paste and Enter as one input), so this needs Rex 1.0.2 or later, which the Rex app 1.0.1 ships. A missing block is `block_not_found` and no server is `server_not_running`, and `alb --status` names the reason. Every call passes `--autostart=false`, so a ring never starts a Rex server. `ALB_REX_SERVER` pins the server. `alb --init` lists the Rex blocks on the default Rex server next to cmux and tmux panes, each by its full id and labelled with its session; paste your agent's block and the notifier follows, as for tmux. It never picks one. Each Rex pane in that list says what it runs (for example `running claude-code`, from the same status the ring reads), and the pane setup itself runs in is marked `(this terminal)` and refused, because on Rex that terminal becomes the bridge. A whole list line pasted back is read as its first word, accepted only when that is exactly an id in the list. When the list was shown and no listed id was pasted, setup says to re-run and paste the pane id, not to give an agent's name. The agent manual gives the command that opens the setup pane from inside Rex, directly below the agent: `rex run --split=below -b "$REX_BLOCK" --label bridge-setup --keep-open --env PATH -- alb --init --root ~/.alb`.
- A ring refused because the agent was at a question (`agent_blocked`, on Herdr and Rex) is now held and tried again each poll cycle, and rings once the agent is past the question. Before, that letter got no bell until the next message arrived. Every letter refused that way is kept, so an older unread letter still gets its bell when only a newer one was read; once all have been read, nothing is rung. Nothing else is held: a ring that may have typed its line is never repeated, and a bridge that stops during a ring of held letters reports it as unconfirmed on restart rather than ringing again. The hold is kept in `state/ring-held.json`, so it survives a restart.
- Setup starts the bridge in its own terminal again when the bell is the folder helper or the notifier is tmux, Herdr or Rex. Since 0.7.5 the start command carried `--start`, which outside cmux only prints a command, and setup refused to start here whenever it did, so this path never ran from a real install: the person was left with a printed command. The terminal now runs that command without `--start`, keeping `LETTERBOX_DIR` when it is set; if that start fails, the command it prints is that same one. Inside cmux nothing changes. When the bridge is not started there, a Rex or Herdr install is told to run it in a pane it leaves open, not to use cmux.
- The Telegram token step says to paste once, press Enter once and wait for Accepted, and says when it is checking the token. A blank paste is asked again, with what to do. After three blanks setup stops before writing any file and says to tell the agent the token did not go in. Before, a blank wrote a config with no token, and a rerun kept that file, so a good second paste was checked and never saved. A root already holding a `bridge.env` with no token setup can read now stops setup before its first question and before the folder's mode is set; it changes and removes nothing, and says to run setup again with a new root. A `bridge.env` or `allowlist.json` that is a link, dangling or not, or anything but a plain file stops setup the same way. When setup creates either file, it creates a new file only, exclusively and without following a link at that name, with the mode set on the open file, so creating one never writes through a link that appeared after the check. Before, a dangling `bridge.env` link counted as absent and the token was written to wherever it pointed. These checks hold only at those moments, and setup does not pin the root folder or the folders above it; the threat model now says so. A process that can replace one of these files, the root or a folder above it while setup runs can still redirect what setup writes, so a root belongs only in a folder no other user can write to, below folders no other user can rename or replace.
- The pane list stands apart, with what to paste straight after it: the id of the agent's pane, which is the first word of its line (the whole line works too). It says that a wrong pick sends the line to that pane, shows a made-up id of the listed kind so the id is clear, says when a line marks setup's own terminal, and points at the line that names the agent's program when one does. INSTALL.md shows the list and which id to paste, and no longer says to copy the id into `bridge.env` by hand.
- On Telegram, a PDF, or a JPEG, PNG or WEBP image sent as a file, now reaches the agent, saved beside the letter as a photo is, at `<root>/state/media/<letter-id>/<asset-id>/content`. Before, every file arrived as `[document received; content not carried]`, which Slack and Discord still say. The letter's header says `media_kind: document`, the type and the size, and gives the sender's file name only when it is plain and ends in the extension of the type; otherwise it says `document.pdf` or the image type's name. The name is never used as a path. What a file is comes from its first bytes, never from its name or the type the sender's app claimed; anything else, including Word files and archives, arrives as `[document not carried: only PDF and image files are carried]`. The limit is 20 MB, Telegram's own for a bot: a file Telegram says is larger is not downloaded, and a download that runs past it is stopped (`[document not carried: over the 20 MB limit]`). A failed download lands the letter with `[document unavailable]`; one Telegram asks to retry is retried, as for photos. An animation (a GIF), which Telegram sends with a file beside it, says `[animation received; content not carried]` and is not downloaded. Only an allowed chat's file is downloaded. The bridge never opens, parses or runs a file. Photos keep their 10 MB limit. The agent guide now says where a photo or file is saved and which headers describe it, which it never said before, and the threat model says a carried file is as untrusted as the message.
- A photo the bridge cannot save, on a full disk say, is no longer marked received with `[photo unavailable]`. The bridge stops without acknowledging it, as it does when it cannot write a letter, and the photo is saved when the message comes again. The same holds for a file. A photo or file that was saved but could not be put in place beside its letter (moved or synced to disk) was likewise marked received, and the letter named a file that was not there; now that stops the bridge too, the letter's ring still goes out, and the next start puts the file in place. A retry that fails again keeps the saved copy for the next one. If the copy the letter names is missing or damaged, no retry can put it in place: the message is let go, since holding it would stop every message behind it, the cycle report says `file not saved N (ask for it again)`, and every saved copy is kept under `<root>/state/media/staging`, including the one the retry downloaded again. A fresh download is never put in the letter's place, because the letter records nothing that proves it is the same file.
- Straight after `alb --stop`, `alb --status` said `bridge : ok ... (running <version> ...)` and exited 0, because the bridge's last word, that it had stood down, was still fresh. It now says `bridge : stopped`, with why, names the version that last ran, and exits 1. A stand-down later than the heartbeat limit also says `stopped`, not `stale`. `alb --check` after a requested stop said the bridge had yielded a contested token and might never have run here; it now says it was asked to stop. Its exit code is unchanged (3, investigate).
- Each photo or file left an empty folder behind under `<root>/state/media/staging`. The folder is now removed once the file is in place, and only when it is empty.
- Setup's lists of chats and panes show each name with any character that is not plainly printable, such as an escape sequence, as `?`. A Telegram chat title or a pane label is written by whoever named it, and was printed to the terminal as it came.

## [0.7.5] — 2026-12-03

- `alb --start` now says when the cmux workspace has no room for another pane and prints a foreground command and a new-tab command to use, where it previously said only that pane creation was not confirmed. It still makes one attempt and never types into an existing pane.
- The Discord adapter's User-Agent reports `source` for an uninstalled checkout, where it previously reported a stale 0.5.0.
- The README now names the project's category and brings its release and status wording up to date.

## [0.7.4] — 2026-12-01

- `alb --health --json --root ROOT` is a bounded, read-only machine interface for an explicitly configured relay root. It reports `running`, `down`, `not_installed`, or `unknown` with a heartbeat age, without reading bridge configuration or contacting a platform.
- `alb --start` is the single safe resident-start path. From cmux it creates a labelled relay pane in the shared relays workspace and confirms the root lock remains held; elsewhere it prints the exact foreground command. It never starts a second poller from a stale heartbeat.
- When `LETTERBOX_DIR` is set for `alb --start`, the generated resident command carries that directory into the new pane.


- A helper at the installer path that fails its check stops setup the same way as one on PATH. It does not ask for the key, and it does not say Letterbox is missing. A missing helper still continues. A config that is not text counts as no token, and setup does not crash. The stop screen no longer says the bridge keeps its own folder.
- When Letterbox is on PATH and it fails its check, setup stops. It does not ask for the key, and it does not say to type the name again. The next step is to update Letterbox and run init again. A missing Letterbox still keeps the bridge's own folder and continues.
- A helper on PATH that fails its check is not used, and this run keeps the bridge's own folder. A token the platform refused, then a blank paste, is not a finished install. When the bridge is already running, the closing screen points at status. One cycle stays the route only when nothing is running. Whether a token is saved is read from the file the bridge will read, so a blank token still says to put one in bridge.env.

## [0.7.3] — 2026-11-23

- The screen before this terminal becomes the bridge no longer says whether, and it does not print a command. It says this terminal is the bridge, to leave it open, and that closing it stops the bridge. Those lines are flushed before the process is replaced, so a pipe keeps them. A plain terminal with no Letterbox still only prints the command. Zellij and Rex start in this terminal only when the bell is the folder helper.
- When a chat is allowed and this terminal can reach the bell, finishing the questions starts the bridge in this terminal. The folder helper, tmux, and Herdr take that path, so the person does not have to say they finished. Inside cmux, enter still starts a pane of its own. An empty allowlist still does not start. A cmux bell from outside cmux still only prints the command. The files remain the signal only when the wizard cannot start.
- An existing checkout is not treated as current. The copy-this prompt fetches, and a clean worktree checks out the remote tip before the manual is read. Local changes are left where they are, the person is told, and that checkout is not installed from. The manual says the same, and says not to merge or rebase.
- The chat question keeps the words read and print. Read is marked recommended, and pressing enter takes it. That is one check, and it does not take the messages. Print still prints the command and does not contact the platform. A stray yes does not take the recommended path. The screen still says one answer contacts the platform and the other does not.
- The install manual no longer tells the installing agent to decline the start, or to wait until the person comes back. When the wizard cannot start the bridge, the files in the chosen root are the signal to start the printed command in a pane that stays open, not as a child of the agent's own session. Inside cmux, enter on the existing start question starts it when a chat is allowed. The chat question stays, because one answer contacts the platform and the other does not. The screen says that in plain words. Typing read still looks the chat up, and typing print still prints the command.
- The install manual tells the installing agent that hand-over is only the next thing the person does. Before the key, that is the waiting terminal and the paste. Once the name has been accepted, the agent does not say the wizard may ask for a pane. Seat and join stay on the page for the agent.
- The setup screens say agent where they used to say seat, and they do not say join. Yes means messages go to that agent's folder. When no folder is known, the screen says before the key that the bridge may stay stopped until something can tell you a message arrived. The line that said a poller with nothing to ping is not an install now says the bridge will not be started, because nothing is set up to tell you a message arrived. What the answers do is unchanged.
- The readme opens with a Quick install jump to the install section. That section still holds the copy-this prompt and the commands. The section stays where it is.
- The copy-this prompt is a short pointer. It names the public repository, clones it when this checkout is not already present, refuses a published package, and follows the operational manual. The prompt does not override that page. Rules that had lived only in the long prompt now sit on the manual: install this checkout, pick a new root when the usual one is already in use, leave a running bridge untouched, and the installer does not send the first answer.
- When the terminal does not already name a seat, setup asks for the name of the agent and does not ask for a folder. An exact seat can be joined. A blank, a typo, or a name that is not a seat does not create one and does not match a nearby name. The bridge then keeps its own folder. The folder is the one the terminal was given, or the folder Letterbox's own setup already recorded, and nothing else. The helper path is not asked: `letterbox` on PATH is recorded, otherwise the one installer path, and if neither is usable this run does not join. There is still no seat flag. The copy-this prompt stops for a folder, a path, or a helper path, and leaves the name question in the setup terminal.
- The install page, the readme, and the using guide carry one prompt a person can copy to the agent they already work with. The prompt is the whole ask. It installs this checkout, does not ask for a folder, a seat, a name, or a path, and stops if setup asks for one. An agent who opens the page is sent to the operational manual. A terminal that does not name a seat is not asked to pick a mode.
- A terminal that does not name a seat, and was not given a Letterbox folder that already lists seats, is not asked for a folder or a name. The bridge keeps its own folder. Joining an existing mailbox still needs a terminal that already names that seat, or a folder that lists seats and no seat name. There is still no seat flag.
- The install page, the readme's short version, and the Slack and Discord first-time starts say to open a terminal, copy the command block, paste it, and press Enter. Later blocks on the install page use that one instruction. Reference examples were left as they were.
- Setup pages no longer say how long the install takes. The Slack manifest copy is its own step, in the setup page, the Slack page, the agent install brief, and the text `alb --init` prints: copy from the first `{` to the last `}` before any screenshot, then paste that copy.
- The agent install brief no longer treats the first letter's `alb --reply-to` as an unasked send. `--canary`, and `--reply-to` when no letter has asked, still send and stay forbidden. The install is not complete until the human confirms that answer is on the phone. `--status` and `--doctor` are unchanged. A sent receipt is not that confirmation. The bridge still does not send the answer itself.
- On the token-file path, a failure to ask the platform is not worded as a refusal. A 401 or 404 still says the platform did not accept the token. The token is not saved in either case.
- Pasting a Telegram token asks the platform once, with getMe, whether it accepts that token. Accepted means the platform accepted it. A 401 or 404 is a refusal and is not saved. A failure to ask is not a refusal, the details are not shown, and the token is not saved. getMe does not read messages. The chat read is still a separate choice and still sends no offset. A reply typed only in the terminal does not reach the phone. The phone hears the answer when `alb --reply-to` sends it, including the first message. The bridge does not send that answer itself. Slack and Discord setup are unchanged.
- A server-started paste pane does not inherit the seat. The agent install brief has the seat terminal pass `LETTERBOX_AGENT`, `LETTERBOX_DIR`, and `PATH` into that pane by reference. There is still no seat flag. Assigning a name is still forbidden. If the paste terminal asks for a folder, a seat, or a helper path, the agent stops. A Rex `rex session new` pane was measured not to inherit. This page still does not add a Rex open command.
- The agent install brief's path, when the person is here, is a terminal already running `alb --init`, waiting for a paste and enter. The agent does not read that terminal. `--token-file` remains for when that terminal cannot be opened, and for Slack and Discord. A carried seat is not asked for a folder, a name, or a cmux/tmux pane. The ring on that path is the letterbox helper. This page does not add a Rex notifier or a Rex open command.
- When the terminal already names a seat (`LETTERBOX_AGENT`, and that name is a child of `LETTERBOX_DIR` with an inbox), setup uses it and does not ask for a folder or a name. A name that is not a seat stops setup instead of asking. There is no flag for a seat. The agent install brief leads with that path.
- When `LETTERBOX_DIR` already holds seats (a child folder with an inbox), setup lists them and does not pick one. Pressing enter on that question is yes. A read that comes back with no chat can be tried again in the same run. The closing line names the seat, or says there is none. Choosing the bridge's own folder after those seats were listed does not say the only next step is a cmux pane.
- First run says when a pasted bot token was accepted by this machine: echo stays off, the prompt says nothing will appear, and the next line thanks you, gives the character count, says the platform has not been asked, and names the next step. A paste that is not one token (digits, a colon, about 35 characters) is asked again and is not saved.
- A token read from a file is held to the same one-token shape as a paste. A file that is not one token is not written into the config, and the error names only the character count.
- After each step the wizard says that step is done and what comes next. There is no "step N of M", because the path branches. The last lines say the bridge is not working yet, and that it is working only once it is running and a message from you shows up. The opening question and the pane question are written for someone setting this up for the first time. A paste does not contact the platform.
- A platform answer of 401 or 404 is reported as an unrecognised token and is not written into the config. The read can be tried again in the same run. Other read failures no longer print the exception, and the fallback command keeps a placeholder rather than the token.
- The closing screen marks the stranger-message check as optional and ends on messaging the bot yourself, plus the start command. That command sets `LETTERBOX_DIR` from the mailbox directory when there is one.
- Integrated setup records the doorbell helper it checked as an absolute `ALB_BUS_BINARY`, including when that helper was already on `PATH`.
- `alb --doctor` points an empty allowlist at INSTALL.md step 4, and its cmux line says whether the command is on `PATH`, not which surface rings.

## [0.7.2] — 2026-11-16

- Several platform bridges with separate state roots may publish into one mailbox. New inbound deduplication qualifies each source id with its platform, so equal raw IDs from different platforms do not suppress one another. An old unqualified legacy letter never silently matches a qualified update; it can yield a visible duplicate rather than withholding new mail. The candidate also records the raw update key in its private ledger, so a normal rollback to 0.7.1 remains deduplicated while that state is retained; losing the ledger before rollback can still duplicate a redelivery.
- **Reply keeps a subject together; sending without Reply starts a new thread.** A follow-up joins a thread only when the person uses the platform reply gesture on a stored message (on Telegram: press and hold the message, then tap **Reply**); consecutive messages are no longer implicitly grouped. Replies to an agent outbound message resolve that outbound letter from the outbox and inherit its source thread. Native Slack and Discord thread routing is unchanged. Existing letters and legacy `threads.json` are left untouched.

## [0.7.1] — 2026-11-10

- A letter that lands before a later item in the same batch fails (for example a photo host returning an error) now rings. Before, the cycle stopped before its ring, and the next cycle saw the letter as already delivered, so it never rang.
- `--list`, `--show`, `--thread` and `--search` skip a `.md` file in the mailbox that is not a letter (a name with a space, an AppleDouble file, or bytes that are not UTF-8) instead of crashing.
- A stray file in `state/receipts`, such as `.DS_Store`, no longer stops the bridge from starting or a retyped `--reply-to` from running.

## [0.7.0] — 2026-11-08

- After `alb --reply-to` records a reply as sent (a durable `sent` receipt), it files the letter that reply answered. The reply must name the same letter, seat and platform route. If the receipt is ambiguous, refused, deferred or missing, or filing fails, the letter stays unfiled and the CLI says so; the reply is not resent. This works in a standalone root and in the configured Letterbox seat's own mailbox. It doesn't sweep older answered letters. A sent receipt is not proof that a person read the reply.
- `alb file <id> --root <root>` files a standalone relay letter by hand. In an integrated mailbox it refuses and points to `letterbox file`.
- `alb --status` reports the unfiled letters in the seat's own inbox: the count, which inbox, the oldest age in minutes, hours or days, how many have no sent time, and the next step for filing them. It says `unknown` rather than a misleading zero when it can't tell.
- At startup the Bridge makes its own legacy `state/receipts` folder owner-only (exactly 0755 to 0700) and prints a line when it does. Folders inside it are not changed, so letters answered before the upgrade still need filing by hand. Other modes on a folder you own are left alone with a notice, and sending, polling and replying carry on; auto-filing still refuses receipt state with group or other access. A wrong owner, a symlink at `state` or `state/receipts`, a non-directory or an unreadable path stops startup and names the path. The root itself may be a symlink.

## [0.5.3] — 2026-10-26

### Fixed

Slack setup names the bot after the agent it reaches (`letterbox-builder`)
instead of calling every bot `letterbox`. A person with two apps saw two
identical names and had to guess which agent each one reached.

Setup starts the bridge only on an explicit yes. Any answer other than `n`
used to count as yes, so a stray answer meant for an earlier question (an agent
driving setup sent a user id) started a bridge the operator had declined.

The bridge waits 15s for `letterbox ring`, up from 10s. Letterbox 0.5.3 and
Herdr 0.6.4 pause before the doorbell's Enter (default 2s, up to 5s), and a
slow but healthy ring must not be reported as unconfirmed.

`alb --status` counts a reply the platform accepted as evidence that the
send path works. It used to say "canary: never run - the send path is
unproven" right after replies had gone out.

`alb --status` says a ring was "typed into the agent's pane" instead of
"delivered". That is what the helper can know: not that the agent's app
submitted the line, or that anyone read it. A ring recorded by an older bridge
keeps its "delivered" wording until the upgraded bridge rings.

The bridge refuses a mail root that is not the recipient's own mailbox.
Pointed at a whole letterbox (`~/.agent-letterbox` instead of
`~/.agent-letterbox/builder`), it wrote letters to a folder no agent reads, and
the ring failed with only "unparseable". It now stops on its first cycle,
before taking any message, and names the mailbox it expected.

`alb --status` names the version and Python of the bridge that is running, as
the bridge itself recorded them, and notes when the `alb` you ran is a
different version. An agent that upgraded its bridge into a new venv could not
tell which install was running, because another `alb` came first on PATH.

`alb --doctor`, run while the bridge on the same root is up, names that process
as this bridge. It used to say another bridge may be holding the bot and then
name the bridge itself. Two processes on one root are still a warning.

The agent install guide has an upgrade path for a bridge already in service
(find the running install, install beside it, stop, start the new one the same
way, no re-init), says how to move an existing bridge onto a Letterbox, and
says never to start the bridge as a background task of the agent's own
session, where it stops when the session ends. It says how to find the pane the
old bridge ran in and how to type the start command into it, to hand the
human the command when the agent cannot reach the multiplexer, what to do when
that pane closed with the old bridge, and how to tell a service from a bridge
started in the background; that a Letterbox update does not reach a ring
helper pinned to a copy; and to set `LETTERBOX_DIR` before `register` when the
agent's Letterbox is not the default one. Both install guides say to use an
installed `python3.11` or newer by name when `python3` is older (on a Mac,
`python3` is often Apple's 3.9).

## [0.5.2] — 2026-10-25

### Fixed

An agent can answer the person who wrote with `alb --reply-to <letter-id>
--text "..."` and no other flags. A running bridge records its root, config
and mailbox in a private per-user registry (0700 folder, 0600 file, locked
writes), and `--reply-to` finds the one bridge whose mailbox holds that
letter, addressed from its sender to its recipient. Zero or several owners is
a refusal that names no path. A reply, with or without flags, now goes only
to the chat this bridge recorded when it published the letter: a letter
edited or replaced to name another permitted chat is refused rather than
sent. A letter published before the bridge kept that record (before 0.2.0)
has none to check, and is bounded by the allowlist alone, as before. Before this, an agent that had not been handed
`--config` and `--root` answered with `letterbox reply`, which cannot reach a
phone, and the answer never left its terminal. Explicit flags work as before.

## [0.5.1] — 2026-10-24

### Fixed

Integrated mode now rings through the public Letterbox editions. The default
doorbell helper is `letterbox`, the command every edition installs, instead of
a helper name no public edition ships; setup looks for `letterbox` on `PATH`,
and `alb --doctor` probes it when `ALB_BUS_BINARY` is unset. When the helper
fails the setup probe, setup and `alb --doctor` now name the Letterbox versions
that ship `letterbox ring` (0.5.1 for cmux, tmux and Zellij; 0.6.2 for Herdr)
and how to update, instead of saying no edition ships it. A config that sets
`ALB_BUS_BINARY` is unchanged.

## [0.5.0] — 2026-10-18

### Added

Slack, as a second platform beside Telegram, selected with
`ALB_PLATFORM=slack`. A Slack direct message, or a channel message that
@mentions the bot, becomes the same durable letter a Telegram message does,
and replies, initiated sends, photos, the allowlist, the claim ledger and the
ambiguous-outcome rule work as they do for Telegram. The bridge connects over
Slack's Socket Mode with its own standard-library WebSocket client, so the core
still has no third-party runtime dependency. Messages sent while the bridge
was off are recovered from Slack history when it reconnects. The receiving
object holds both Slack tokens and has no send path; sending uses the bot
token alone. `alb --init --platform slack` prints the app manifest and walks
through the two tokens and the allowlist pair. `--status`, `--check` and
`--doctor` warn about allowlist entries written as bare Slack IDs and about a
second connection on the same Slack app. Telegram configs, state, letters and
output are unchanged. See [`docs/slack.md`](docs/slack.md).

Discord, as a third platform, selected with `ALB_PLATFORM=discord`. A Discord
direct message, or a server message that @mentions the bot, becomes the same
durable letter. The bridge connects over the Discord Gateway with the same
standard-library WebSocket client, which now lives in `alb.adapters.websocket`
and is shared by both. No privileged intent is used, so the bot is given only
messages addressed to it. Discord does not retry missed events beyond a short
Gateway resume, so a message sent while the bridge was off is recovered from
channel history when it connects.
Agent text cannot ping anyone: every send sets `allowed_mentions` to nothing.
`alb --init --platform discord` walks through making the bot, takes the
token, and prints an invite link built from the token with no network call.
`--status`, `--check` and `--doctor` know a Discord bridge. The privacy scan
refuses Discord-token-shaped strings. See [`docs/discord.md`](docs/discord.md).

Step-by-step setup guides with screenshots for Slack and Discord
([`docs/slack-setup.md`](docs/slack-setup.md),
[`docs/discord-setup.md`](docs/discord-setup.md)), and the agent install and
reply notes cover both platforms.

## [0.4.4] — 2026-09-30

### Added

A Herdr plugin in `herdr/`: one action opens a popup with `alb --status`
(heartbeat, canary, last ring) for the root named by `ALB_ROOT` in the
plugin's `alb-plugin.env`. The file is parsed, never sourced; the popup loads
no token, makes no network call and strips C0 and C1 control characters.

## [0.4.3] — 2026-09-30

### Added

`ALB_NOTIFIER=herdr` rings a Herdr agent pane with `herdr agent prompt`.
Herdr refuses a pane that is not a detected agent and an agent waiting at a
dialog before typing anything; ring health records its code
(`agent_blocked`, `agent_not_found`, `server_not_running`). An optional
`ALB_HERDR_SOCKET` pins the Herdr server. `alb --init` does not discover
Herdr panes yet: set `ALB_NOTIFIER` and `ALB_SURFACE` by hand.

## [0.4.2] — 2026-09-25

### Changed

Originating through a grant defaults to 30 messages an hour and 300 a day.
A grant with no limit override inherits those numbers; an override still wins.
`alb --grant-limits` sets the override. `alb --grant-list` prints the
effective hour and day limits and still does not print a chat id or token.
A capacity refusal names the hourly, daily, or queued limit and, for the
clock limits, when that window next opens in Europe/London. If the hour and
the day are both full, both are named. The count is what was already sent.
Replies to an inbound letter are not counted against these limits.

## [0.4.1] — 2026-09-24

### Fixed

New inbound letter IDs use UTC rather than the host's local timezone. The ID
and explicit UTC `sent:` metadata use the same clock snapshot. Outbound reply
records also carry UTC `sent:` metadata while retaining their source-derived
claim IDs. This field records local publication/composition, not transport
delivery or the original platform message's authoring time. Existing letters
remain unchanged; their historical timezone cannot be inferred from this fix.

### Changed

Package metadata includes project links and supported-platform classifiers.
The README links to PyPI and documents package-index installation. The build
backend is pinned; runtime dependencies remain empty. Source distributions use
an explicit public-source allow-list, excluding worktree pointers and unrelated
local build files. Archive inspection validates directory and regular-member
names, types and metadata, checks container comments and raw metadata records,
and constrains wheel members to the package and its metadata directory. Inspection
limits refuse rather than report incomplete inspection as clean. CI compares clean
and deliberately dirty worktree builds before installing the inspected wheel.

## [0.4.0] — 2026-09-17

### Changed

Integrated rings parse one `doorbell-outcome v=1` stdout line (tokens only).
Retry only `helper_timeout`. Dual-capable receiver permitted-lines accept the
old doorbell line and `from <sender>`. Fixtures vendored; CI never fetches.

**Integrated rings require a doorbell helper with a `ring <to> <type> <id>`
command that prints one `doorbell-outcome v=1` line.** Letterbox 0.4.0
defines that format and its fixtures; no public Letterbox edition ships a
`ring` dispatcher yet. `--doctor` and setup inspect the helper and
report "helper does not emit doorbell-outcome v=1" instead of a silent
failing ring-health after cutover. Do not deploy this Bridge onto a seat
whose helper still prints prose.

`vendor/doorbell-outcome-source.json` pins the canonical fixture source:
cmux commit `47b818a63a862094f87eff0b8926ae4a6759a35b`,
`conformance/doorbell-outcome-v1/`, with per-file SHA256s. The zellij
edition carries no conformance snapshot yet; vendoring there is a later
explicit step.

## [0.3.2] — 2026-09-16

### Fixed

Newly durable inbound mail now gets its bounded doorbell attempt before
platform confirmation. A confirmation failure can no longer skip that
attempt and leave the saved letter silent on a deduplicated replay.

Notifications remain coalesced per new batch. Replayed updates do not ring
again, and a failed notification attempt does not prevent confirmation.
The completed-cycle heartbeat still follows successful confirmation.

This does not add a persistent notification queue or retry previously
missed notifications. Transport acceptance is not proof of agent handling.

## [0.3.1] — 2026-09-14

Small live traps on the phone path.

### Added

**`--reply-to --photo`.** A reply may carry an image under the same
allowlisted-file and preflight rules as `--send --photo`. Still one reply
per inbound letter. Non-allowlisted paths are refused before the claim.
A hard link whose directory entry sits inside an attach root is sendable
even if the inode is also linked outside; `attach-roots.json` is the
trust boundary, not the path check. Listing `/` allows everything.

**`--init --token-file <path>`.** Agent-driven token handoff: a mode-600
file is read and deleted. Empty or whitespace-only files, and tokens that
contain whitespace, are refused and the file is kept. The token never
appears in argv or in the wizard transcript. The rest of the wizard is
unchanged.

**Ring-health on `--check` / `--status`.** Last doorbell-ring outcome and
its age are shown from `ring-health.json` next to `health.json`, so a ring
that has been dead for days is visible without an inbound.

### Changed

**msgindex writes are locked.** `message-index.json` is updated under an
exclusive flock, through a unique temp name, so two writers cannot drop an
entry.

**Grants no longer pin POLICY by equality.** A grant carries binding
identity and optional `overrides`. Validation checks that the binding
matches; limits follow current POLICY unless overridden. Changing a POLICY
limit does not invalidate existing grants. Overrides are operator-set in
the 0700 grants directory / 0600 grant files and may exceed POLICY; that
directory is the trust boundary. There is no CLI for overrides.

**Vocabulary.** Docs and comments in this repo say the doorbell rings.

**Install line for new users is `pipx install agent-letter-bridge`.**
Checkout `pipx install .` remains the developer path.

## [0.3.0] — 2026-09-10

Two capabilities that were deliberately absent in the reply-only bridge, each
added without loosening the guarantee that bounded it.

### Added

**Initiating send, gated by an explicit, revocable grant.** Until now the
bridge could only answer a letter it already held — there was no way for an
agent to start a conversation to a phone, by design. It can now, but only to a
destination the operator has explicitly authorised with a *grant*
(`alb --grant-create --as <owner> --platform telegram --chat-id <id>`), and a
grant can be listed (`--grant-list`) and revoked (`--grant-disable`) at any
time. With no grant, an initiating send fails closed. This narrows the old
flat "no first-send command exists" guarantee to one that is still a guarantee:
the bridge cannot originate contact anywhere the operator has not named, and a
destination can be cut off without touching the code.

**Initiating sends are budgeted, not open-ended.** Even with a grant an agent
cannot flood a phone. Each destination admits only a small, refundable daily
and hourly allowance with a cap on messages in flight; a send refused for
budget is refused before anything leaves the machine. A send is idempotent on a
caller-supplied intent id (`alb --send --id <intent>`), so a crash or a retry
settles as exactly one message — or, when the outcome is genuinely unknown, as
an explicitly ambiguous one that consumes its budget rather than risking a
silent double-send.

**Images, in and out.** An outbound reply or send may carry a photo from an
allowlisted directory (`<root>/state/attach-roots.json` is a JSON object
`{"roots": ["/absolute/dir", ...]}`; default deny), checked for real file type
and sane dimensions before it leaves. An inbound photo becomes part of the letter as an opaque media
reference plus its metadata — never a raw filesystem path, chat id, or original
filename — so the archive gains the fact of the image without leaking where it
lives. Photos stored before 0.3.0 have no `.ready` marker: after upgrade, stop
the bridge and run `alb --grandfather-media --root <root>` once per seat.
An unreadable existing media root is a failed grandfather (exit 1), not a
successful empty run. The command takes the same root lock as the bridge:
if a bridge is running it refuses (naming that pid) and writes nothing.

## [0.2.5] — 2026-09-07

Both of these were found by the first installation done for real, on a seat
that had never had one, after the whole install path had already been audited
against fixtures.

**`init` could start a bridge from a different installation than the one that
ran it.** The autostart command was the bare word `alb`, handed to a new
shell, which resolves it from `PATH`. An operator who deliberately installed
into a dedicated environment, and ran `init` from it, got a resident running
whichever copy `PATH` found first — a different installation, possibly a
different version, and on a machine with several bridges, one shared with
another of them. The command now names the running installation absolutely:
the console script beside the interpreter, quoted as one argv so a path
containing a space survives the shell — a root with a space was rejected by
argument parsing, and an interpreter with one failed to execute at all, both
ordinary where a home directory carries somebody's name. What is printed and
what the pane runs are still the same bytes.

The bridge is started as `<interpreter> -I -m alb`. The isolation flag is the
guarantee, not the absolute path: without it the launched process still honours
`PYTHONPATH`, the user site directory and its own working directory, any of
which can supply a different `alb`. The console script was friendlier to read
and could not carry this — it is a shebang into an interpreter that will honour
all three.

The check is one of **identity, not availability**, and it is made under the
same isolation the launch uses. Asking whether an
interpreter can import `alb` establishes that some copy is reachable, not that
it is the one running setup — an environment holding an older copy answers yes,
and the command then starts that older copy. The interpreter is asked where its
`alb` actually comes from, and the answer is compared with the code running
`init`. Version strings are not compared, because two builds can agree about
their name and differ. Proving identity under conditions the launch does not
apply proves nothing about the launch: an approval obtained with `PYTHONPATH`
stripped, for a command that honours it, describes a context that never
happens.

Where no command can be named that a fresh shell would resolve to this
installation, `init` declines to start one and says why. Offering
`<interpreter> -m alb` instead does not work for a source checkout: that
process can import the package only because of the path it was started with,
and a new shell inherits none of it. An autostart that reliably fails is worse
than no offer.

**The start warning reads the allowlist that was saved**, not the answers
given during setup. On a re-run those differ, and both directions were wrong:
an existing deny-all file is kept — correctly, nothing is clobbered — but if
setup had read a chat id it did not save, it reported delivery as possible and
offered to start; while an existing, populated allowlist was warned about as
deny-all. The gate on disk after keep-or-write is the one that gets read, and a
file that cannot be parsed counts as denying.

The question is now asked of the allowlist itself rather than answered beside
it. Setup used its own truthiness test, which read `{"chats": "42"}` and
`{"chats": 42}` as permissive where the gate requires a non-empty list — so the
gate denied everyone while setup offered to start. The gate was never weakened;
there were two definitions of an allowlist, and now there is one.

**Starting a bridge with a deny-all allowlist is now a deliberate answer
rather than the default.** The gate is unchanged and still denies everyone
until a chat id is added — that part worked exactly as intended, which is what
made it confusing: a bridge reported as running, messages sent, nothing
delivered, and no error anywhere to explain it. The offer now states plainly
that nothing will arrive, and defaults to no. An operator who means it can
still say yes.

## [0.2.4] — 2026-09-06

Two things a person installing this would have been misled by.

**The setup wizard told a correct install it was not an install.** It gated
on a terminal pane being chosen, but an integrated install does not ring
through a pane — it rings through the letterbox's own doorbell, and the
runtime asks for a pane only when there isn't one. So a correct install was
told "a poller with nothing to ping is not an install" and refused a start,
while working deployments ran exactly that configuration with a working
doorbell. The wizard now recognises the helper as the ring it is, and stops
asking integrated installs to pin a pane id that nothing ever reads.

**The single-consumer probe now compares bots rather than process names.**
The platform allows one consumer per token, so what matters is which bot a
process holds. The probe matched on the executable's name alone, and so
reported other relays that hold different bots and cannot compete. It now
reads the identifying half of each candidate's token — never the secret half,
which is dropped before any value is returned — and reports a process unless
its bot is positively known to be a different one. An unreadable config is
reported rather than cleared: being unable to prove a conflict is not the
same as proving there is none.

**A local network fault was reported as a Telegram outage.** Every transient
that was not a rate limit was recorded as `upstream_5xx`, so a dropped wifi
connection sent operators looking for a platform incident. `network` was
already in the vocabulary and nothing emitted it. It does now, matched on the
message prefix so a gateway error that merely contains the word cannot claim
the code.

> 0.2.2 and 0.2.3 were never published. Upgrading from 0.2.1 brings all three
> sets of changes at once, which is why the notes below cover more than one
> version.

## [0.2.3] — unreleased

The relay stops needing a person to notice it died - it needs an agent that wakes and asks.

An agent asks `alb --check` when it wakes: exit 0 nothing to do, 2 the
relay has been silent past a policy threshold, which is grounds to restart
it rather than proof it is dead, and here is how; 3 something a restart
will not fix. The allowance follows the state rather than one number for
everything, because a bridge waiting out a rate limit is quiet BECAUSE it
is behaving, and a bridge that has just started has not finished a poll
yet. Both used to read as dead.

`alb --stop` asks the running bridge to stand down and signals nothing.
A request names the exact run it was meant for, so one written for a
bridge that then crashes cannot stop the next bridge to start.

Failures reach a log file as well as the terminal, timestamped, so "is
it down" and "since when" have different answers. A broken log can never
stop the bridge.

The install refuses to finish without a bell. Pane discovery asks every
multiplexer present and the notifier follows the pane the operator picks,
so an id we never showed cannot be accepted and silently pointed at a
multiplexer that is not there.

## [0.2.2] — unreleased, canary only

**Not a release.** The version exists so a running bridge can say which code
it is, because a canary you cannot identify proves nothing.

Recoverable platform conditions stop being terminal. 429 and 5xx on fetch and
confirm are waited out rather than died on, honouring Telegram's documented
`parameters.retry_after` as a floor; 401 and 403 stay fatal, and 409 still
yields. A throttled send becomes `Throttled` rather than a permanent refusal,
keeps its claim, survives a restart as a deferred state rather than being
dead-lettered as ambiguous, and can be finished by retyping the same reply.

Three further defects were found and fixed in the same work, each after the
previous fix's gates were green: receipt ordering was lexical and broke past
nine events; resume was check-then-act, so two resumers could both send; and
the lock added to fix that built its path from unvalidated caller text.

## [0.2.1] — 2026-09-04

Package metadata correction. 0.2.0 shipped with `version = "0.1.1"` in
`pyproject.toml`, so `alb --version` reported the previous release on a tree
tagged v0.2.0 — a stranger could not tell which world they had cloned. The tag
stands as published;
this release makes the metadata tell the truth.

Also in this release: the README no longer describes the ring as something that
"only makes it faster" — letter first, then ring, and without a bell mail lands
in a dead drop and nobody is told. The Design section no longer dates its
isolation claim to v0.1.

## [0.2.0] — 2026-09-04

Durable outbound, correspondent identity and threading, and read-only
retrieval. First release published to a public repository.

### The letter is the claim

An outbound reply is written as a letter — created `O_EXCL` — **before** the
platform is touched. That create *is* the claim on the work, so a crash between
send and record cannot produce a silent double-send: the second attempt finds
the letter already there. Delivery events are immutable numbered files rather
than appended lines, so a crash mid-write cannot tear the record. Startup
reconciliation finds anything left in flight with no terminal event,
dead-letters it, and says so.

### Identity and threading

Correspondents are provenance, not participants: `from` and `to` remain
routable agent ids. Replies resolve on the exact `(platform, origin,
message_id)` triple in both directions — no prefix matching. One thread per
correspondent, stamped inside publish.

### Retrieval

`--list`, `--show`, `--search`, `--thread`, `--export`. Read-only, standard
library, no config and no token: reading your own records never needs a
credential.

### Coverage

The invariants are pinned by mutation testing. Automated coverage still uses
fakes — the suite proves the invariants, live runs prove the transports, and
those are different claims. The inbound path has real live mileage; the paths
added here are covered and reviewed but newer.

## [0.1.1] — 2026-09-02

First complete release (0.1.0 tagged earlier the same day; 0.1.1 lands the
findings of a full-repo consistency review —
init writes the pasted pane id before the resident offer reads the config,
claims scoped to what the envelope actually records, roles-not-processes
stated honestly, integrated `--mail-root` documented with its true shape, and
one voice across package metadata, CLI help and docs). Private until the
repository owner flips it; the version marks "finished", not "published".

### Highlights since the pre-release notes below
- `alb --init`: interactive setup that owns every boilerplate step — 0700
  state directory, mode-600 config, DENY-ALL allowlist — asks only what no
  program can derive, never overwrites, never invents an allowlist entry,
  never touches the network unless explicitly asked, and ends by starting
  the bridge in its own cmux pane (or printing the exact command when it
  cannot).
- Integrated mode (`--mail-root`): letters delivered into a mailbox the
  bridge does not own, private state strictly separated, ring through the
  mailbox's own doorbell helper with the outcome parsed rather than assumed.
  A missing mailbox is refused, never invented.
- Cycle report: `fetched N · published N · denied N (allowlist)` — the deny
  visible to the operator while the sender still hears silence; duplicates
  counted apart from denials. Counts, never identities.
- Refusals grown from live installs: placeholder `ALB_SURFACE` values
  refused by name; unknown config keys refused; `--version` answers without
  a state directory.
- Two install routes: `INSTALL.md` for people, `docs/agent-install.md` as a
  brief for a CLI agent installing on someone's behalf — the latter hardened
  against the ways an install actually goes wrong.
- `docs/COMPARE.md`: the field, checked against each tool's current code and
  docs, our own limitations stated first, every citation dated.
- Verified live: a full phone → letter → doorbell → read → reply loop, and an
  install performed end-to-end by a CLI agent working from the docs.

### Proven by
Invariants pinned by mutation testing — each proved by disabling it and
watching the suite go red — privacy and dependency gates in pre-commit and
CI, and the live runs above.

### Added
- Durable-letter store: atomic publish, two-fence parsing, exact-id resolution,
  path-shaped identifiers refused, delivered-ids ledger with a durable
  update-id lookup behind it.
- Fail-closed allowlist, deny-all by default, enforced at both inbound and send.
- Untrusted poller: letter to disk, then acknowledge. Denied senders produce
  silence and are still consumed.
- Notifier: fixed content-free line to one explicitly identified surface.
- Bounded outbound: replies only to a stored letter, claim before send,
  ambiguous outcomes dead-letter and are never retried.
- Watchdog reporting, and `alb --status` as the single should-I-worry surface.
- `alb --doctor`: local single-consumer probe, daemon-context checks, and an
  explicit statement of what it cannot prove.
- `alb --canary`: proves the send path through the real send helper.
- Telegram and cmux adapters. `examples/` unit files for launchd and systemd.
- Mutation gate: every invariant is disabled in turn and the suite must go red.
- Privacy enforcement from the first commit, in hooks and CI.

### Notes
- The ring requires a multiplexer. There is no notifier that works without one.
- Verified live against a sacrificial bot. (Superseded above.)
