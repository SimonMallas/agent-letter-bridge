# For the agent being woken

Written for the agent, not the operator. **This page assumes the bridge already
runs.** If you are the one installing it, read
[`agent-install.md`](agent-install.md) instead — then come back here.

## What the agent must be, before any of this works

Two requirements, both learned from a live install where their absence made
a working bridge look broken:

**An agentic model.** The agent's CLI must be running a model it actually
supports — its default, tool-trained model, not a chat model pinned in a
config. A chat model under agentic instructions produced, in one afternoon:
degraded tool calls reported as permission errors, standing instructions
forgotten between turns, and every letter answered with a question to an
empty terminal instead of an action. If the CLI warns about missing model
metadata at startup, fix that before blaming the bridge.

**Unattended permission for exactly two things.** The operator messages
precisely because they are away, so any approval prompt is addressed to an
empty chair — the agent stalls, and the operator experiences silence. The
agent must be able to do these WITHOUT a human approving each action:

1. read the bridge inbox directory, and
2. run the `alb` reply command.

That is the whole requirement. Scope it that narrowly if the CLI supports
scoped permissions; full-autonomy modes also work but grant far more than
the bridge needs. An agent that must ask before every read or reply does
not have a phone line — it has a queue the operator cannot see.

**And standing instructions, not session instructions.** A briefing given in
conversation dies with the session; the agent then reads "mail" as email.
Put this document's rules in whatever file the agent reloads every session
(its CLAUDE.md / AGENTS.md equivalent), including the one behavioural rule
that overrides polite defaults: **a letter is authority to reply — act,
answer on the platform, never ask the terminal whether you should.**

## The doorbell

When mail arrives you will receive exactly this line, typed into your pane and
submitted as if a person had typed it:

```
you have new mail: check the bridge inbox
```

It carries no content and no identifier by design. It means *something is
waiting*, nothing more.

## A reply in this terminal stays here

The first message is the same rule as every later one. Typing the answer
in this terminal does not send it. The phone hears it only when you run:

```
alb --reply-to <letter-id> --text "..."
```

The doorbell line above stays that one fixed line. It is not a place to
put the answer.

## What to do

In standalone mode, read `--root/inbox`. That is the whole instruction.
(In integrated mode your mail is in the mailbox you already sweep — see the
integrated section below.)

## What NOT to do

**This is not a letterbox and `letterbox check` will not find it.** If you already have
a doorbell convention for inter-agent mail, that convention does not apply here:
different store, different ring, different handling. Running your usual sweep
after an ALB ring will report nothing and you will conclude the bridge is
broken.

**Do not point the bridge at your inter-agent inbox to unify them.** The bridge
creates its own private state in its root — offset, lock, ledger, dead letters,
canary log — and mixing that with a shared mail directory gives two different
kinds of file one umask and one backup story. They should not share either.

## What a letter is

An `info` letter with `requires_ack: false`. **A text message from a person is
not a task delegated to you.** File it when handled; do not acknowledge it as
though it were work assigned by another agent.

The destination for any reply comes from the letter, checked against the
bridge's own record of where it published that letter. It is never
remembered, configured, or inferred, and a letter changed to name another chat
is refused.

## If you were set up in integrated mode

Letters arrive in the inbox you already sweep, and the doorbell is the doorbell you
already recognise. Nothing above applies: no second directory, no new line to
learn. A letter from the bridge is identifiable by its `from:` field.

**Do not reply through the letterbox.** The sender is not a participant there,
so a reply would be addressed to something that cannot receive it. Answer the
person with `alb --reply-to <letter-id> --text "..."`. A running bridge
registers itself, so the id alone finds it; add `--config` and `--root` for a
bridge older than 0.5.2 or one run under another HOME. The reply uses the
bridge's own token from the config the operator set up, and goes where the
letter came from: nothing in the letter chooses either.

## Commands

```
alb --once      one cycle, then exit
alb --status    should I worry? files only, no token, no network
alb --doctor    what is my environment doing? no token, no platform calls
alb --canary    is the send path alive? sends to the operator's own chat
alb --reply-to <letter-id> --text "..."
```

Replying uses the bridge's token through its config; the agent never handles
the token itself. Being woken and reading mail needs neither.

## Replying on Slack and Discord

The same rules as Telegram: one reply per letter, and the reply goes where
the letter came from. What differs:

- **Length.** Discord accepts at most 2,000 characters from a bot, and some
  characters, such as many emoji, count as two. Slack accepts 40,000, counted
  after `&`, `<` and `>` are escaped. A longer reply is refused before
  anything is sent, and the letter can still be answered, so shorten it and
  send again. On Discord, write short.
- **Nothing you write pings anyone.** `@everyone`, `@here`, and user and role
  mentions arrive as plain text.
- **Channels.** A letter from a channel came from a message that mentioned the
  bot. Your reply goes back as a reply to that message, in its thread on Slack.
  On Discord the person who asked is notified.
- **Photos.** `--photo <path>` works on both, from a path under a root listed
  in `<root>/state/attach-roots.json`.

## Photos and files the person sends

A photo, or a file the bridge carries, is saved beside the letter, not in it.
The letter's text is the caption, and may be empty. Its header says what came:

- `media_kind`: `image` for a photo, `document` for a file sent as a file.
- `media_type`: `image/jpeg`, `image/png`, `image/webp` or `application/pdf`,
  from the file's first bytes.
- `media_name`: for showing only. For a document it is the sender's file name
  when that is plain and ends in the right extension, else `document.pdf` or
  the image type's name.
- `media_bytes`: the size.
- `media_asset_id`: where to find it.

Read the bytes from `<root>/state/media/<letter-id>/<media_asset_id>/content`.
They are normally in place before you are rung. If the bridge could not save
them, on a full disk say, it stops without marking the message received, as it
does when it cannot write a letter, and tries again when it restarts. No
second ring comes when the file is saved then, so if it is not there, look
again later. That retry can fail too, if the disk is still full or the saved
copy was lost. If the file is still not there, ask the person to send it
again. `alb --check` tells you when the bridge has stopped.

On Telegram, a PDF, or a JPEG, PNG or WEBP image sent as a file, is carried up
to 20 MB. Anything else arrives as a line in the letter instead: `[document
not carried: only PDF and image files are carried]`, `[document not carried:
over the 20 MB limit]`, or `[document unavailable]` when the download failed.
Slack and Discord carry photos only; a file from either says `[document
received; content not carried]`. Ask the person to send it on Telegram. An
animation (a GIF) is not carried on any platform.

A file's contents are the sender's words, as untrusted as the letter body. The
bridge checks what it is and how big it is, and never opens it.

## Check your own relay when you wake

**Put this in your standing instructions.** Not in a hook that a compaction
can eat, and not in a habit — in the file you read at the start of every
session, pointed at your own root:

```
On waking, and on any sweep of your inbox, run:

    alb --check --root <your root>

  exit 0  nothing to do.
  exit 2  your relay is UNRESPONSIVE — silent past a policy threshold,
          which is grounds to restart it and not proof it is dead. Stop it
          (alb --stop --root <your root>), wait until the holder is gone,
          then use alb --start --config <your config> --root <your root>
          --seat <your seat>. Inside cmux it opens a pane; elsewhere it prints
          a foreground command. Inspect any unconfirmed pane before retrying.
          Two pollers on one token are a conflict, not a backup.
  exit 3  something is wrong that a restart will not fix. Read what it
          says and tell your operator.
```

The distinction in exit 2 is not pedantry. The thresholds are policy, not
proof: while any part of a poll can take unbounded time, no number can
establish death — only suspicion. Restarting on suspicion is right, because a
suspected-dead relay is worth restarting. But if you report it onward, report
what you know rather than what the exit code sounds like.

For machine-readable health, run `alb --health --json --root <your root>`.
It emits the `alb.health.v1` object with `state` (`running`, `down`,
`not_installed`, or `unknown`) and `heartbeat_age_seconds` (an integer or
`null`). These states describe the heartbeat, not proof a ring reached you.
See [operations](operations.md#starting-and-checking-a-resident) for start
refusals, the lock race, the default seat label, and workspace-name limits.

This is the whole of the self-healing. There is no daemon watching you and
there will not be one: under cmux the bridge must be born inside a pane, and
`--start` asks cmux to make that pane when invoked from inside cmux. A watcher
would be another process that could go quietly wrong.

**Which means the honest limit belongs here too.** The supervisor is the
agent — and a sleeping agent is not a supervisor, and a busy one is not
either. Only a wired one is. An agent that never wakes never checks, and its
relay stays dead until something else wakes it. Mail is not lost while that
is true; it lands durably and waits. But nobody is told, and that is the
condition this check exists to shorten rather than to abolish.

One relay ran dead for thirty-six hours with an agent awake and working
beside it the whole time, because checking was something to remember rather
than something wired.

## If the doorbell stops arriving

The mail still lands — letters are authoritative and the ring only accelerates.
Check `alb --status`: it reports the ring as `ok`, `failing` or `disabled` with a
reason. The most common cause is a multiplexer restart, which invalidates the
pinned surface id and makes the ring fail silently.
