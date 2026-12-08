# Install

A single path from nothing to a working bridge, in order.

**Open a terminal and leave it open.** Every command block on this page goes in that terminal. Copy the block, paste it, and press Enter.

If you want to know *why* any step is the way it is, every step links into
[`docs/operations.md`](docs/operations.md). This page only tells you what to do.

**Using Slack or Discord instead of Telegram?** Steps 3 and 4 differ: follow
[Slack, step by step](docs/slack-setup.md) or
[Discord, step by step](docs/discord-setup.md), which walk through every
screen with screenshots. [`docs/slack.md`](docs/slack.md) and
[`docs/discord.md`](docs/discord.md) cover what differs from Telegram. Every
other step applies as written.

**If you are an agent,** read [`docs/agent-install.md`](docs/agent-install.md) before you install. That is the operational manual.

**Copy this and give it to the agent you already work with.** The prompt points at the manual. The rules are on that page:

```text
Set up Agent Letter Bridge from https://github.com/SimonMallas/agent-letter-bridge. If a checkout is already here, fetch, and if the worktree is clean check out the remote tip. If it has local changes, leave them, say so, and stop without reading that checkout. If there is no checkout, clone that repository. Do not install a published package instead. Read docs/agent-install.md from that current checkout and follow it. Do not read the setup terminal. I will paste the key.
```

---

## Step 0 — Where the letters go

A terminal that does not already name a seat asks for the name of the agent.
It does not ask for a folder. A blank name does not join. A name that is not
already a seat does not create one and does not match a nearby name. The
bridge keeps its own folder. Joining one needs that exact name, and a yes
that Letterbox is already installed for this agent.

| | **Standalone** | **Integrated** |
| --- | --- | --- |
| Your agent's mail today | nothing, or only this | already has an inter-agent inbox |
| Letters land in | a directory this bridge owns | the inbox it already sweeps |
| The doorbell | a new line it must learn | the doorbell it already knows |
| You must teach the agent | yes — one line, one path | no |
| Setup asks you for | the name of the agent, then the token, then which chat is yours | the token, then which chat is yours, when this terminal already names the seat |

**If this terminal does not already name a seat, setup asks for the name of the agent.**
A name that is not an exact seat leaves the bridge standalone. It owns
everything it touches, so it cannot disturb something already running.
You can switch later by running init again and giving the exact name.

Init does **not** work out the mode by looking: an inbox on disk is not you
asking for letters to be put in it. Step 4 is what it actually asks.

Steps marked **[integrated]** or **[standalone]** apply to one mode only.
Everything else applies to both.

---

## Step 1 — Four things before you install anything

Each of these is decided by the questions in Step 4, and each is painful to
change afterwards, so settle them now.

**1. Python 3.11 or newer.**

```sh
python3 --version
```

Older? On a Mac, `python3` is often Apple's 3.9 even when a newer Python is
installed: try `python3.12 --version` and `python3.11 --version`, and if one
works, use that name in place of `python3` below (with pipx:
`pipx install --python python3.12 …`).

Still older, or "command not found"? Install Python 3.11+ first — from
[python.org](https://www.python.org/downloads/), `brew install python@3.12`, or
`uv python install 3.12`. Nothing else is required: this tool has **zero
third-party runtime dependencies**.

**2. The source, and an installer.** Everything below runs from inside the
checkout, and the upgrade path later needs the same source again:

```sh
git clone https://github.com/SimonMallas/agent-letter-bridge.git
cd agent-letter-bridge
```

You also need `pipx` ([installation](https://pipx.pypa.io/stable/installation/))
or `uv` ([installation](https://docs.astral.sh/uv/getting-started/installation/)).
Either is fine; the commands below show both.

**3. Your mode, from Step 0.** Standalone and integrated read *different
settings* — the table in Step 6 shows which. They are not interchangeable, and
setup refuses a half-changed route rather than inventing one.

**4. Where it will actually run.** The bridge is a process that has to stay up:
a terminal pane you leave open, or a service. This is not a detail for later,
because the ring depends on it. A cmux ring must be started **inside** cmux;
tmux has no such rule; and integrated mode runs your doorbell helper *in the
bridge's own context*, so whatever the helper needs, the bridge needs. Deciding
this afterwards is how a bridge ends up delivering mail in silence.

---

## Step 2 — Install the tool

New users:

```sh
pipx install agent-letter-bridge
```

From a repository checkout (developer path):

```sh
pipx install .          # or: uv tool install .
```

**Check it:**

```sh
alb --help
```

**Expect:** the usage text. If `alb` is not found, your shell cannot see pipx's
bin directory — run `pipx ensurepath` and open a new terminal.

> **Planning to run it as a background service?** Use a dedicated venv instead,
> because a launchd/systemd unit needs an absolute path that belongs to you
> rather than to a tool's internal layout:
> ```sh
> python3 -m venv ~/.alb/venv && ~/.alb/venv/bin/pip install .
> ```
> Then point the unit at `~/.alb/venv/bin/alb`. Examples in [`examples/`](examples/).
> Do this at the end, once the bridge works by hand.

---

## Step 3 — Make the bot and get its token

In Telegram, message **@BotFather**, send `/newbot`, and follow the prompts.
It returns a token like `123456789:AAH...`.

**If you inherited this bot from anything — another tool, an old script, a
teammate — revoke and re-issue the token now** (`/revoke` in BotFather, or
`/token` for a fresh one). The platform allows exactly one consumer per token.
Proving nothing else is holding an old token is the one thing nobody can do;
re-issuing makes it true by construction.

**This step cannot be automated and never will be.** BotFather is a
conversation you are in.

Then message your new bot once — anything, "hello" is fine. You need a message
to exist for the next step. Reply to a message to keep the next message in that message's thread; sending without Reply starts a new thread. The agent receives either way. To carry
on a subject later, press and hold that message in Telegram, then tap **Reply**;
you never have to use Reply for the agent to receive your message.

---

## Step 4 — Run `alb --init`

```sh
alb --init --root ~/.alb
```

This does every remaining piece of setup that is typing rather than judgement:
creates the state directory `0700`, writes `bridge.env` at `0600`, and writes
`allowlist.json` at `0600` **denying everyone**.

If this terminal already names a seat (`LETTERBOX_AGENT` is set, and that
name is a child of `LETTERBOX_DIR` with an inbox), init uses that seat and
does not ask for a name. That is the path when an agent you are already
working with runs init here.

If this terminal does not name a seat, init asks for the name of the agent.
It does not ask for a folder or a helper path. A blank name does not join.
A name that is not already a seat does not create one and does not match a
nearby name. Enter on "is Letterbox already installed for this agent" means
yes, and yes joins that seat only. No keeps the bridge's own folder. The
name is not saved unless it joined. There is no seat flag. The agent does
not pass the name.

The folder is the one this terminal was given. If it was not given one,
init reads only the folder Letterbox's own setup has already recorded, and
only when that record exists. It does not search the machine, and it does
not use the working directory.

It records the letterbox helper it found on `PATH` as an absolute
`ALB_BUS_BINARY`. If `letterbox` is not on `PATH`, it tries the one path
the installer uses. If neither is usable, it does not ask for a path and
it does not join. Re-run when `letterbox` is on `PATH`.

It then asks three things:

**1. Your bot token.** Nothing is shown as you paste. Paste it once and press
enter. That paste asks the platform once whether it accepts the token.
Accepted means the platform accepted it. Setup gives the character count
and names the next step. A refusal is not saved. If the platform could not
be asked, that is not a refusal, the details are not shown, and the token
is not saved. It does not show the token again. It is never accepted as a command-line argument — a flag would
put your token in shell history. An agent installing for you opens a
terminal that is already waiting at that paste. You paste and press enter.
You may be asked the name of the agent. You are not asked for a folder or
a helper path. You write a file only when that
terminal cannot be opened.

**2. How your chat is allowed.** Your messages will not arrive until it is.
Two ways. One contacts the platform. The other does not. `read` is recommended.

| | what happens |
| --- | --- |
| `read` | recommended. Pressing enter means this. One check with your token. It does not take your messages. |
| `print` | the command is printed, and nothing is asked from here. This step does not poll. |

Reading sends no offset, so your messages stay queued for the bridge.
`print` is the path that does not contact the platform.

**3. Your agent's pane, for the ring.** When this terminal already
named a seat, this question is not asked. Init says there is no pane to
pick, and the ring is the letterbox helper. Otherwise it lists the panes it
can see. On Rex the list looks like this (your ids will differ):

```text
Panes I can see:
  block:1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d  [rex] work shell, running claude-code
  block:9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f  [rex] work bridge-setup (this terminal)
```

Paste the id of the pane your agent is in: the first word of its line, here
the line that says `running claude-code`. Pasting the whole line works too.
Not the line marked `(this terminal)`: that is setup itself, and setup
refuses it. **It will not pick one** — a listing can't tell which pane holds
your agent, and a ring typed into the wrong pane lands in someone else's
session. On a new install, setup writes the id you paste into `bridge.env`
as `ALB_SURFACE`; you do not edit the file. On a rerun, a pane id already in
`bridge.env` is kept and setup says so. If the pane you pick is a different
kind from the one kept, setup does not call the ring set up.

### What it will not do

It never invents an allowlist entry, never overwrites a file that already
exists, and never polls for messages unless you choose `read`. Pressing enter
chooses `read`. Pasting the
token asks the platform once whether it accepts that token. It never picks a
pane or a mailbox for you. Re-running it on a working bridge is safe: it keeps
what is there and tells you what it kept.

### Checkpoint

```sh
alb --doctor --root ~/.alb
```

If you chose `print`, this will say **nothing will be delivered** — correct, and
the allowlist is still empty. Add your chat id to `~/.alb/allowlist.json`:

```json
{"chats": ["YOUR_CHAT_ID"]}
```

then run `--doctor` again and expect `DELIVERY: 1 chat(s) permitted`.

**Do not skip this.** A correctly-working fail-closed allowlist is
**indistinguishable from a dead bot** — both produce silence. `--doctor` is the
only thing that tells you which one you have.

It never contacts Telegram and never polls. It does read local files, including
configs that hold a credential, to work out which bot each bridge is set up for
— it keeps the bot id and never prints the secret half. What it reports is what
those files say now, which is not proof of what a running process loaded.

---

## Step 5 — What `init` wrote, if you want to change it later

`~/.alb/bridge.env`, mode `600`:

| Key | Meaning | Default |
| --- | --- | --- |
| `ALB_TOKEN` | your bot token | **required** |
| `ALB_SURFACE` | the pane to ring on | **standalone only.** Required there for a ring, and init will not start a poller without one. Integrated mode never reads it — see the per-mode table in Step 6 |
| `ALB_NOTIFIER` | `cmux`, `tmux`, `herdr` or `rex` | `cmux` |
| `ALB_REX_SERVER` | **[rex]** the Rex server to ring on: a host label or address, as `rex -S` takes it | the default server |
| `ALB_HERDR_SOCKET` | **[herdr]** the Herdr server, when more than one session runs: the `socket` column of `herdr session list` | resolved from the bridge's own environment |
| `ALB_TO` | who the letter is addressed to | `agent` |
| `ALB_FROM` | who the letter is from | `telegram-bridge` |
| `ALB_MAIL_ROOT` | **[integrated]** the inbox to deliver into | none |
| `ALB_BUS_BINARY` | **[integrated]** your doorbell helper | `letterbox` |

An unknown key — including a typo like `ALB_NOTIFER` — is **refused by name**
rather than ignored. So is an `ALB_SURFACE` still set to a placeholder from
this document: a fake pane id fails silently forever, because ring failures are
deliberately swallowed so a dead notifier never costs a letter.

`chmod 600` is not advisory either — the bridge refuses to start on a
world-readable config. A bridge that starts wrong is harder to diagnose at 3am
than one that will not start at all.

---

## Step 6 — The ring: do this unless you have a reason not to

The ring types a line into your agent's terminal pane so it notices mail
immediately — **it is what makes the bridge feel alive.** Without it, letters
land durably and sit unread until something sweeps: a dead drop, not a dead
loss. The design's promise is narrower than "optional": the ring may *fail*
without costing a letter. Skip it only if your agent checks its own mail on a
schedule; `alb --status` reports the ring as `disabled` with a reason, so a
missing bell is never confused with a broken one.

**Which settings your mode actually uses.** Setting one the other mode reads
is the quiet way to end up with a config that looks configured and rings
nothing:

| | standalone | integrated |
| --- | --- | --- |
| `ALB_TOKEN` | required | required |
| `ALB_MAIL_ROOT`, `ALB_TO` | not used | **required** — they are one route, and setup refuses half of each |
| `ALB_SURFACE` | **required for a ring** | **not read.** Do not set it; nothing will ever consult it |
| `ALB_NOTIFIER` | `cmux` (default), `tmux`, `herdr` or `rex` | not used |
| `ALB_BUS_BINARY` | not used | the doorbell helper, if it is not on `PATH` |

Where the bridge may RUN differs too. A standalone cmux ring must be started
inside cmux; a tmux ring has no such rule. Integrated mode runs the helper *in
the bridge's own context*, so whatever the helper needs, the bridge needs — if
it reaches a cmux pane, the bridge must be inside cmux as well.

Check that in two steps, because they are two different facts. `alb --status`
reports what the helper RETURNED — `delivered` means the call succeeded, not
that the pane you meant received anything. Watching the intended pane while a
message arrives is the only thing that shows the second.

**Setup sets the ring for you.** `alb --init` lists your panes in Step 4,
and the id you paste there is written to `bridge.env`. You do not add these
keys by hand on an install.

The one time to edit them is to re-pin after a multiplexer restart (below),
when the pane id has changed. List the panes again:

```sh
cmux --id-format uuids tree --all                                       # cmux
tmux list-panes -a -F '#{pane_id} #{session_name}:#{window_index}.#{pane_index}'   # tmux
herdr agent list                                                        # herdr
rex block ls -A --short=false                                           # rex
```

A running bridge read `bridge.env` once, when it started, and keeps ringing
the old id until it starts again. Editing the file alone changes nothing.
So re-pin in this order:

1. `alb --status --root ~/.alb`. If the bridge is running, stop it with
   `alb --stop --root ~/.alb`. If that returns non-zero or times out, stop
   here and do not start another: an unconfirmed stop is not a stop. If the
   multiplexer restart already ended it, there is nothing to stop.
2. Change only the id on the existing `ALB_SURFACE=` line in
   `~/.alb/bridge.env`, to the id of the pane your agent is in now, of the
   same kind as before. Leave every other line as it is. If you are an
   agent, the person names the pane: you may list panes, but you do not
   choose one.
3. Start the bridge once, where it ran before: the same kind of pane, or the
   same service. A cmux ring still has to start inside cmux.
4. Message the bot and watch the pane. `alb --status` says what the bridge
   tried; only the line arriving in the pane proves the re-pin.

**Paste a real id.** Placeholder values are refused by name, because a fake
pane id is the one wrong setting that produces no error anywhere: ring
failures are swallowed on purpose so a dead notifier never costs a letter.
A bridge with no `ALB_SURFACE` still delivers, and `alb --status` reports the
ring as `disabled`, but setup does not count that as an install: mail that
nothing announces is a dead drop.

**[integrated] Skip `ALB_SURFACE` entirely.** Your doorbell helper resolves the
recipient's pane itself. Set `ALB_TO` to the agent's exact participant name
instead — that is who the doorbell is addressed to.

> **Re-pin this after any multiplexer restart.** A restart invalidates pinned
> pane ids, and the ring then fails **silently** — by design, so that a dead
> notifier never costs you a letter.

---

## Step 7 — First run, and the tests that matter

**[integrated]** `alb --init` already wrote `ALB_MAIL_ROOT` into your config, so no
extra flag is needed. If you ever pass `--mail-root` by hand, give it the
directory that CONTAINS the inbox (the mailbox), not the inbox itself — the
bridge creates `inbox/` and `processed/` inside it.

**First, which route are you on?** Only one process may hold a root at a time.
If `--init` offered to start the bridge and you said yes, it is running now and
`--once` will exit `4` — that is the lock doing its job, not a fault. Check
before you type anything:

```sh
alb --status --root ~/.alb
```

- **Nothing running** — the checks below use `--once`, exactly as written.
- **Already running** — skip every `--once` in this section. Message your bot
  and watch the inbox fill instead; `--status` reports each cycle. To go back to
  one-shot checks, stop it first with `alb --stop --root ~/.alb`, and **if that
  returns non-zero or times out, do not start anything else** — a stop that was
  not confirmed is not a stop.

```sh
alb --config ~/.alb/bridge.env --root ~/.alb --once
```

**Expect:** a line like `alb: fetched 0 · published 0`. `--once` runs a single
cycle and reports what it did, so a run that found nothing still says so.

### Test 1 — a listed sender produces a letter

Message your bot, then:

```sh
alb --config ~/.alb/bridge.env --root ~/.alb --once
ls ~/.alb/inbox/          # [integrated] ls the agent's inbox instead
```

**Expect:** `alb: fetched 1 · published 1`, and one `.md` file containing your
message.

The first poll after setup will publish **every** message Telegram was
holding, not just the last one. Three real hellos become three letters in
one cycle. That is catch-up, not echo, and not the bot talking to itself.

**Nothing there?** Run `alb --doctor --root ~/.alb`. Nearly always the
allowlist (Step 3) or a token another process is already polling (Step 3).

### Test 2 — an unlisted sender produces silence

Have someone else message the bot, or temporarily put a wrong id in the
allowlist and message it yourself.

**Expect:** no new letter, no error, and `alb: fetched 1 · published 0 · denied
1 (allowlist)`.

The *sender* gets total silence — that is the security property. You, at the
terminal, get told the gate did it. Those two things being different is
deliberate: an operator who cannot tell a working deny from a dead bridge
eventually widens the allowlist to find out.

**Restore the allowlist afterwards.**

### Test 3 — the ring, if you set one up

Message your bot and **watch the pane — an idle one, with nothing half-typed
in its composer** (the doorbell submits whatever is already there along with
itself; that is documented behaviour, not a bug to discover on camera). You should see, typed as if by a
person:

```
you have new mail: check the bridge inbox
```

**[integrated]** you will see your own doorbell line instead.

**This test cannot be skipped or inferred.** Ring failures are deliberately
swallowed so a dead notifier never costs a letter — which means **a broken ring
is silent**. Mail landing with no bell is a failure state, not a quieter mode of
working. Only a real ring proves the transport.

### Then leave it running

**If `init` already started it, it is running — skip this section.** Check
first; starting a second one against the same root exits `4`, and against the
same bot it is a `409` at the platform:

```sh
alb --status --root ~/.alb
```

Otherwise: `--once` was a test. It exits. If you stop here, the next message
from your phone sits at Telegram and **no bell rings**. That is not a broken
ring; it is an install that was never turned on.

```sh
alb --config ~/.alb/bridge.env --root ~/.alb
```

Make it a service with the templates in [`examples/`](examples/), using the
dedicated-venv path from Step 2. Prove it: send a message *without* running
`--once` again. Only that is a live bell.

**If you use cmux, the bridge process must be born inside cmux to ring.**
cmux refuses connections from processes it did not start, and a LaunchAgent is
one of those — mail lands, the ring records `no_live_surface`, and the usual
fix people reach for (a longer timeout) is not the cause. This applies in
integrated mode too: being *addressed to* a cmux pane does not put the bridge
*inside* cmux. So under cmux the working shape is the bridge running in its own
dedicated pane; launchd gives you durable mail only. Proven live on the first
outside install, both ways round. Details and the (discouraged) workaround:
the comment at the top of [`examples/launchd.plist`](examples/launchd.plist).

**If you are sitting in the agent's pane** (you installed this onto
yourself): the doorbell arrives after the letter is written, not with it.
If you read and file the letter in that window, you will then get a doorbell
for mail that is already gone. Wait for the doorbell before sweeping. Do not
treat that delay as a failed ring.

---

## Step 8 — Tell the agent

**[standalone] Do this before the first real message.** The transport working is
not the same as the agent recognising the doorbell. An agent that already handles
mail will receive the ALB doorbell, fail to match it, run its usual sweep, find
nothing, and reasonably conclude the bridge is broken — when everything worked.

Give your agent [`docs/agent-setup.md`](docs/agent-setup.md) — in the file it
reloads every session (its CLAUDE.md / AGENTS.md equivalent), not just pasted
into a conversation that will be forgotten. Its opening section also states
what the agent must BE: an agentic model, with unattended permission to read
the inbox and run the reply command. An agent that must ask a human before
each action has no phone line — the human is away; that is the premise.

**[integrated]** The mailbox and the doorbell are ones the agent already
knows, so there is no new grammar to teach — but it still does not know this
tool exists. Give it three things:

```sh
alb --config ~/.alb/bridge.env --root ~/.alb --reply-to <letter-id> --text "..."
alb --check --root ~/.alb
alb --stop  --root ~/.alb
```

- **Reply** takes its destination from the letter; the agent never picks one,
  and a letter can be answered once.
- **Check** is what it runs when it wakes: `0` nothing to do, `2` silent past
  the threshold and here is how to restart it, `3` something a restart will not
  fix.
- **Stop** asks the holder to stand down. **If it returns non-zero or times
  out, do not start a replacement** — an unconfirmed stop is not a stop, and
  two pollers on one token is the thing it exists to prevent.

Note both flags: integrated installs keep letters in the agent's mailbox and
private state under the root, so the reply command needs `--config` and
`--root` together.

---

## Step 9 — Optional: a second agent

**One bot per agent.** This is not a preference — the platform permits exactly
one consumer per token, so sharing a bot between two agents is a conflict, not
a configuration. Each agent needs:

- its own bot and token (Step 3)
- its own state directory (Step 3)
- its own pane id, or its own `ALB_TO` in integrated mode
- its own running bridge

Repeat Steps 3–7 with a different directory, e.g. `~/.alb/grok`.

---

## Starting a conversation: grants and limits

Replying uses `alb --reply-to` and is not counted against a quota. Starting
a conversation is different: it needs a grant, which is operator permission
to originate, bound to a label rather than typed as a chat id.

```text
alb --config ~/.alb/bridge.env --root ~/.alb \
    --grant-create --as owner --platform telegram --chat-id <id>
alb --config ~/.alb/bridge.env --root ~/.alb \
    --send --to owner --id <stable-intent> --text "..." --reason "..."
```

The defaults are 30 an hour and 300 a day. A grant without its own numbers
inherits them. Set an override with `alb --grant-limits --as owner --per-hour 30 --per-day 300`.
`alb --grant-list` shows the effective limits and does not show the chat id
or token. A refusal looks like `alb: capacity refused: hourly limit 30 reached (30 sent this hour); clears at 09:00 Europe/London`,
and the same shape names a daily or queued limit.

## Did it work?

| Check | Command | Healthy |
| --- | --- | --- |
| Should I worry? | `alb --status --root ~/.alb` | ring `ok` or `disabled`, no dead letters |
| What is wrong? | `alb --doctor --root ~/.alb` | allowlist present, config readable |
| Can it send? | `alb --canary --config ~/.alb/bridge.env --root ~/.alb` | a message arrives in your own chat |

Both read files, and neither proves a live process. `--status` reports what the
last cycle wrote; `--doctor` reports that a lock FILE exists, which a crashed
bridge also leaves behind. **The only proof that the whole path works is
watching it work**: send a message and see the letter land and the bell ring.

`--status` and `--doctor` make no network call and never contact Telegram.
`--doctor` does read local configs, which hold a credential, to work out
which bot each bridge is set up for; it keeps only the bot id. Safe to run
any time, including on a machine you are not sure about.

---

## If something is wrong

| Symptom | Almost always |
| --- | --- |
| Mail arrives, no ring | pane id stale after a multiplexer restart — re-pin and restart (Step 6) |
| Nothing arrives at all | allowlist missing or wrong id — run `--doctor` (Step 3) |
| `409 Conflict` | something else is polling this token — re-issue it (Step 3, the bot) |
| Refuses to start | config not `600`, or an unknown/misspelled key (Step 5) |
| Agent gets the doorbell, finds nothing | it was never told about the bridge (Step 8) |

Deeper failures, unit files, moving machines and the 3am page:
[`docs/operations.md`](docs/operations.md).
