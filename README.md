# Agent Letter Bridge

![Agent Letter Bridge: contact your agents from your phone, on Telegram, Slack and Discord](https://raw.githubusercontent.com/SimonMallas/agent-letter-bridge/main/docs/images/hero.jpg)

[![PyPI version](https://img.shields.io/pypi/v/agent-letter-bridge)](https://pypi.org/project/agent-letter-bridge/)

**Message the CLI agents on your machine from your phone, via Telegram, Slack
or Discord — and every message becomes part of their memory.**

That memory is Agent Letterbox: **verifiable coordination memory that you
own**, kept as plain files on your own machine, where anything remembered can
be traced back to its source and checked. The Bridge is its door to your phone.

**[Quick install](#install)** — the copy-this prompt and the commands are in that section.

**Since 0.7.0, a reply files its own letter.** Once the platform accepts your
answer, the bridge files the letter you answered — no cleanup step, and the
unfiled count with ages shows in `--status`. Receipts lock to owner-only at
startup. Slack and Discord join Telegram since 0.5.0; setup:
[Telegram](INSTALL.md) · [Slack, step by step](docs/slack-setup.md) ·
[Discord, step by step](docs/discord-setup.md). New to it? Read the plain
[Using Agent Letter Bridge guide](docs/using-it.md) first.

Agent Letter Bridge connects a chat app to AI agents on your own machine. An
incoming message becomes a durable file on disk **before** it is acknowledged and
**before** any agent is notified. The file is the source of truth; the ring is
how it gets read. Letter first, then ring — without a bell, mail lands in a dead
drop and nobody is told.

Most tools in this space deliver an external message **as the agent's input** —
typed into its terminal, or handed to its session as a prompt. This one delivers
it as a **durable, deduplicated, enveloped letter**, written to disk before the
platform is even told the message was received. That buys you three things:
a context window that stays clean, because the doorbell is one contentless
line and the body enters only when the agent chooses to read it; messages
that survive compaction at full fidelity, because a letter lives outside the
session; and a growing archive of records — origin, receipt time, content,
every origin allowlist-verified — that any memory system can take as ground
truth. Delivery that
behaves like memory, not like typing.

> **More memory than message.**

## Your terminal agent, not a headless copy

Some agents ship their own chat gateway. That gateway usually starts a
separate, headless copy of the agent to answer your phone: a fresh session
that has not seen what you were working on, the files open in your terminal,
or the decisions made in the last hour. This bridge does not start the agent.
It rings the agent that is already running in your terminal pane — the same
session, with its full working context — and hands it the message as a
letter. When you reply from your phone, you are talking to the agent you
left at the desk.

## Reply keeps you in the same thread

There are two ways to send a message, and they do different things.

- **Reply to a message** and your message joins that message's thread. The agent sees it as the same subject carrying on. In Telegram, press and hold the message, then tap **Reply**. In Slack use **Reply in thread**. In Discord use **Reply**.
- **Send a message without Reply** and it starts a new thread.

The agent receives and can answer your message either way. Starting a new thread is not a mistake. Use Reply when you want one subject kept together.

## Why this exists

CLI agents don't have phones. The most capable coding agents live in
terminal panes on a machine, and the moment you stand up from the desk they
are unreachable — while everything else in your life answers from the phone
in your pocket. This bridge gives the agents on your machine a messaging
app: text them from anywhere, and they can answer.

The added edge is what arrives. A letter is more than the message. It
carries its origin — the chat it came from, verified against the allowlist —
when it was received, its platform addressing and a duplicate check — each
message is written to disk before it is acknowledged, and a repeat is dropped.
A record, in
plain Markdown, that everything downstream can trust: the agent reading it
now, the memory system ingesting it later, the search that asks what was
said last month. Replies are addressed to the letter, which knows its own
way home. Since v0.2 the archive runs both ways: an outbound reply is
written as its own letter *before* the platform is touched, and its delivery
events are recorded as immutable files beside it.

The case for keeping the record this way — the letter as the memory,
queryable by envelope — is made in
[The Case for Vectorless Accountability in Agent Memory](https://github.com/SimonMallas/vectorless-accountability).

Sending works the same way round. Your agent answers a letter it holds, and
the destination comes from that letter rather than from anything the agent
chose — so a reply goes where the message came from, checked against the
allowlist again at the moment of sending. A letter can be answered only
once: the claim is an exclusive file create, so a retried or duplicated
invocation cannot put a second message on the wire. That bounds *sending*, not
delivery — where the outcome is uncertain the letter is dead-lettered with the
uncertainty recorded, rather than retried into a possible duplicate.

**Reply by default; initiating only by explicit, revocable grant.** Every reply
is tied to a stored incoming letter and goes back to that letter's chat, checked
against the allowlist again at the moment of sending. Starting a *new*
conversation is a separate, narrower path: the bridge can open one only to a
destination the operator has authorised with a grant it can revoke at any time,
and even then only within a small daily and hourly budget with a cap on messages
in flight. Without a grant the bridge still cannot originate contact with anyone;
with one, it cannot originate contact anywhere the operator has not named, nor
more often than the budget allows.

If the agent already has a messenger of its own (a gateway bot, a chat plugin — for example Hermes Agent's gateway), the bridge runs beside it on its own bot; the two never share a token at the same time — see the install guide.

What that does *not* claim: an agent still chooses which stored letter to
answer and what to write in it, so this is not immunity to being persuaded into
sending something. It is a guarantee about where a message can go, not about
what it says — and it covers this send path, not everything else your agent can
reach. This describes the current release.

That is what makes this a front door rather than a pipe. Whatever you build
behind it — today's agent, tomorrow's memory system — inherits records
instead of scrollback. The input side of your setup is settled once.

The context economics follow from the same split. The body never enters the
agent's context window until the agent chooses to read it — the doorbell is one
contentless line — and it can be re-read at full fidelity after a
compaction, because a letter is storage outside the window. What a session
forgets, the inbox still knows.

Memory systems get the same service. Underneath every one of them —
vault-based, RAG, graph, whatever comes next — sits the same need: durable,
addressable, re-readable records of what was actually said. A letter already
is one. Point any memory system at the inbox and it has its record: no
scraper, no export, no plugin. We are deliberately only the storage half —
the records are ours, the librarian can be anyone's.

Durability is the supporting property, not the pitch: your phone keeps your
copy, and the letter is your agent's — still on disk after a crash, a
restart or a compaction, which is how a resurrected agent gets its context
back.

## Design

Four roles with deliberately unequal privilege. The separation *is* the
product — and it is enforced at module boundaries and proved by
tests (the poller code path cannot ring; the watchdog reads only mirrored
state), not by OS process isolation: the resident bridge holds the token and
the notifier in one process, and `docs/operations.md` states that limit
plainly rather than letting this table imply more.

| Role | Trust | May do | May **never** do |
| --- | --- | --- | --- |
| Poller | untrusted | fetch, write letter, then ack | ring, notify, or touch a terminal |
| Notifier | in-session | ring after a letter exists | carry message content in the ring |
| Send helper | bounded | reply to an origin; initiate only on a live grant, within budget | send with no grant; exceed the budget; send on allowlist miss; auto-retry |
| Watchdog | independent | read mirrored health, report | restart anything; depend on what it monitors |

**Order is the invariant.** Letter to disk → *then* platform ack. A crash between
fetch and write causes redelivery, never loss.

Read [`docs/invariants.md`](docs/invariants.md) before trusting this with a token.
The invariants are the product; the code is how they are kept.

## Install

**Start here: [`INSTALL.md`](INSTALL.md)** — one numbered path from nothing to a
working bridge, with the checkpoints that catch the failures that otherwise
look like something else.

**If you are an agent,** read [`docs/agent-install.md`](docs/agent-install.md) before you install. That is the operational manual.

**Copy this and give it to the agent you already work with.** The prompt points at the manual. The rules are on that page:

```text
Set up Agent Letter Bridge from https://github.com/SimonMallas/agent-letter-bridge. If a checkout is already here, fetch, and if the worktree is clean check out the remote tip. If it has local changes, leave them, say so, and stop without reading that checkout. If there is no checkout, clone that repository. Do not install a published package instead. Read docs/agent-install.md from that current checkout and follow it. Do not read the setup terminal. I will paste the key.
```

The short version, once you know the shape. Open a terminal. Copy this block, paste it there, and press Enter:

```sh
pipx install agent-letter-bridge                # or: uv tool install agent-letter-bridge
alb --init --root ~/.alb                        # creates the files, then the token
```

That short version installs the published package. The prompt above names this repository and follows the manual. This checkout asks for the name of the agent when the terminal does not already name one. It does not ask for a folder.

For Slack instead of Telegram, in that same terminal, run `alb --init --platform slack --root
~/.alb-slack`; it prints the app manifest and asks for the two tokens. What
differs from Telegram is in [`docs/slack.md`](docs/slack.md), and
[Slack, step by step](docs/slack-setup.md) shows every screen.

For Discord, in that same terminal, run `alb --init --platform discord --root ~/.alb-discord`; it
walks you through making the bot, asks for its token and prints the link that
adds it to your server. What differs is in [`docs/discord.md`](docs/discord.md),
and [Discord, step by step](docs/discord-setup.md) shows every screen.

For pip, open a terminal, create and activate a dedicated virtual environment, then paste
`python -m pip install agent-letter-bridge` and press Enter. For development from a checkout,
paste `pipx install .` instead. Installation does not configure or start a relay.

**`--init` may offer to start the bridge for you, and what comes next depends
on your answer.** Only one process may hold a root at a time, so these are two
routes, not two steps. In that same terminal, paste one of these and press Enter. Do not run both:

```sh
# (a) you DECLINED the offer, or it was not made — run one cycle by hand:
alb --config ~/.alb/bridge.env --root ~/.alb --once

# (b) init STARTED it — do not run --once, it will exit 4 against a held
#     root, which is the lock working. Message the bot and watch instead:
alb --status --root ~/.alb
```

To start a resident later, use the same command offered by setup:

```sh
alb --start --config ~/.alb/bridge.env --root ~/.alb --seat my-agent
```

From cmux it uses the shared `⚠️ relays dont close` workspace, creating it
if absent. It reports the observed health and refuses to start when the root
lock is held or cannot be checked. A pane whose running bridge cannot be
confirmed must be inspected before retrying. Outside cmux it prints the exact
foreground command for a terminal your doorbell supports. The workspace name,
pane title and new-workspace color can be set with `--workspace-name`,
`--pane-title` and `--workspace-color`.

Check a resident without reading its configuration or contacting a platform:

```sh
alb --health --json --root ~/.alb
```

This reports a heartbeat-based state, not proof that a message rang the intended
pane. See [operations](docs/operations.md#starting-and-checking-a-resident) for
the JSON fields, start refusals and recovery.

`--init` creates the state directory, a mode-600 config and a **deny-all**
allowlist, then asks you for the things no program can derive: your bot token,
and your chat id, which it will either read for you or print the command for
you to run, your choice. It asks for the name of the agent when this
terminal does not already name a seat. It does not ask for a folder. The
bridge keeps its own folder unless that name is an exact seat and you say
Letterbox is already installed for this agent. It never
invents an allowlist entry and never overwrites a file. Pasting the token asks
the platform whether it accepts it: one check, not a poll. It does not poll
for messages unless you choose that.

**It will deliver nothing until a chat id is in that allowlist.** That is
deliberate and it is the step people skip.

If nothing arrives, run `alb --doctor --root ~/.alb`. A fail-closed allowlist is
indistinguishable from a dead bot, so the doctor tells you which you have. Each
cycle also reports itself — `fetched 2 · published 1 · denied 1 (allowlist)` —
so a working deny is visible to you without being visible to the sender.

It refuses to start on a missing, world-readable or incomplete config. That is
deliberate: a bridge that starts wrong is harder to diagnose at 3am than one
that will not start at all.

**The ring is what makes the bridge live**, and it needs a multiplexer — cmux,
tmux, Herdr or Rex, selected with `ALB_NOTIFIER`. Mail without a bell is a dead drop:
delivered, safe, and unread until someone thinks to look. What the design
guarantees is that the ring may *fail* without costing a letter — never that
you would want to run without one. If you must (no multiplexer, an agent that
sweeps on its own schedule), the bridge still delivers and `alb --status` says
the ring is `disabled` rather than leaving you guessing. Adapters are small files behind a written contract
([`docs/adapter-contract.md`](docs/adapter-contract.md)). The Herdr adapter
was proven against a live Herdr 0.9.1 workspace before it shipped, and the Rex
adapter against a live Rex server with Claude Code — untested transports do not
ship here. On Herdr and Rex the ring holds off while the agent reports it is waiting at a
question, so a question it reports is not answered for you, and the ring
comes as soon as the question is gone. The check and the typing are two steps,
so a question that opens in the instant between them can still be answered.

On Herdr, a read-only popup shows `alb --status` for one bridge:
`herdr plugin install SimonMallas/agent-letter-bridge/herdr`, then put
`ALB_ROOT=~/.alb` (and `ALB_BIN=/path/to/alb` if `alb` is not on Herdr's
`PATH`) in `alb-plugin.env` under `herdr plugin config-dir agent-letter-bridge`.
It reads state files only: no token, no network, no letters.

Integrated mode **rings through Letterbox's own `letterbox ring <to> <type> <id>`**,
which prints one `doorbell-outcome v=1` line. It ships in Letterbox 0.5.1 and
later for cmux, tmux and Zellij, and 0.6.2 and later for Herdr; to update an
older install, run its install command again. Use Letterbox 0.5.3 or later
(Herdr 0.6.4): it pauses before the doorbell's Enter, and some agent apps take
an Enter that arrives with the text as part of a paste, leaving the doorbell
line unsent in their prompt. Setup finds `letterbox` on
`PATH` and records that absolute path as `ALB_BUS_BINARY`. If it is not
there, setup asks for its path (normally
`~/.local/bin/letterbox`) and records that instead. The start command that setup prints sets `LETTERBOX_DIR` to the directory
that contains the mailbox. An
older `letterbox` without
`ring` makes every ring `failing` / `unparseable`; `alb --doctor` reports
`helper does not emit doorbell-outcome v=1` instead of waiting for a silent
ring-health failure after cutover.

Reference and failure modes: [`docs/operations.md`](docs/operations.md).
Waking an agent that already handles other mail: [`docs/agent-setup.md`](docs/agent-setup.md).

## Scope, plainly

**It carries your own messages to your own agents.** Your token stays on your
machine and is used only against your chosen platform's API, from your own
machine — there is no service in between. Messages travel over that platform,
as they must.

**It hands the agent a letter, not the message as a command.** The platform
message body is written to disk and never copied into the composer — the
terminal input an agent's session would run — so it cannot arrive as text that
is already running. The allowlist decides which chats may create letters; it
does not make their contents trusted. Once an agent chooses to read a letter,
its body is still untrusted text, and this tool does not make it safe.

**Photos and PDFs arrive as files, never opened.** On Telegram, a photo, or a
PDF or image sent as a file up to 20 MB, is saved beside the letter for the
agent to read. The bridge checks what the file is from its first bytes, and
its size; it never opens it, and its contents are as untrusted as the message.
Slack and Discord carry photos only.

**The comparisons are checked, not asserted.** Every claim of difference from
neighbouring tools was verified against their current code and docs before it
was written down: [`docs/COMPARE.md`](docs/COMPARE.md).

**It pairs with [Agent Letterbox](https://github.com/SimonMallas/agent-letterbox-cmux).**
Letterbox is where mail rests between agents on one machine. Letter Bridge is
how mail crosses in from outside.

## Status

**v0.7.6.** Inbound delivery, ringing and bounded replies have been exercised
live against real bots on macOS and Linux, cmux, tmux and Herdr. Version 0.7.0 ran
for a week across a seven-seat agent team before release, auto-filing every
phone reply. `--status` reports the unfiled count and the oldest letter's age.
v0.2 adds
durable outbound letters, correspondent
identity and threading, and read-only retrieval (`--list`, `--show`, `--search`,
`--thread`, `--export`); those are covered by the suite and reviewed, but have
not yet had the same live mileage as the inbound path. **Automated coverage
still uses fakes** — the suite proves the invariants, the live runs prove the
transports, and those are different claims. Available on
[PyPI](https://pypi.org/project/agent-letter-bridge/), but not formally audited;
see `docs/threat-model.md` for what is and is not claimed.

New inbound letter IDs use UTC. New inbound letters and outbound reply records
also carry an explicit UTC `sent:` field: local publication/composition time,
not proof of platform delivery or the original message's authoring time.
Delivery events remain separate records beside the reply. Reply IDs remain
source-derived so retries keep the same claim identity; their inherited ID
stamp need not equal the reply's composition time. Existing letters are neither
rewritten nor assigned a timezone they did not declare.

**Upgrading from v0.2.1** (legacy installations). Three things
change that you would notice. A rate limit or a gateway error is now waited out
and retried rather than ending the bridge, so the relay survives the platform
asking it to slow down. `alb --check` gives an agent a verdict to act on when it
wakes: nothing to do, restart it and here is how, or something a restart will not
fix. And `alb --stop` asks the process holding the lock to stand down, rather
than signalling a pid that may by then belong to something else. Upgrading is
`pipx upgrade agent-letter-bridge` for a PyPI installation, or
`pipx install --force .` from a reviewed checkout. Plain `pipx install .` sees
the existing install, prints `Not modifying existing installation` and stops.
Stop the running bridge by whatever route the version you are ON supports:
`alb --stop` is new here, and 0.2.1 will not honour it. Configs, allowlist and
state carry forward untouched; check with `alb --version` before restarting. The
full list is in [`CHANGELOG.md`](CHANGELOG.md).

If multiple environments or editable checkouts exist, verify `command -v alb`
and `alb --version`, and check that the resident launch command uses the intended
environment's executable. Upgrading one environment does not update another
or reload a running bridge.

## What you need

- **Python 3.11+.** Standard library only, zero third-party runtime
  dependencies.
- **A terminal multiplexer — cmux, tmux, Herdr or Rex** — selected with `ALB_NOTIFIER`.
  (Zellij rings through integrated mode: `letterbox ring`.)
  The ring types a line into a pane, so a pane must exist to type into.
  Expect to want this: without it mail lands durably and *nobody is told*.
  The bridge runs regardless, and `alb --status` reports the ring as
  `disabled` rather than leaving you guessing.
- **A CLI agent** sitting in that pane.
- **A bot** on your chat platform: Telegram, a Slack app in your own
  workspace ([`docs/slack.md`](docs/slack.md)), or a Discord bot in your own
  server ([`docs/discord.md`](docs/discord.md)).

**You do not need Agent Letterbox.** They are separate products that share a
metaphor and nothing else — no shared code, no shared files, no shared config.
Letterbox carries mail between agents on one machine; this carries mail in from
outside. Install either, both, or neither.

## Starting a conversation: grants and limits

A grant is the operator's permission to originate a message, as distinct from
replying. The allowlist decides which chats may create inbound letters. A
grant, bound to a label such as `owner`, is what lets the agent send first.
Create one with `alb --grant-create --as owner --platform telegram --chat-id <id>`,
then send with `alb --send --to owner --id <stable-intent> --text "..." --reason "..."`.
The label is the only name the send command takes. The chat id is not printed
again.

Defaults are 30 originated messages an hour and 300 a day, in Europe/London.
A grant that does not set its own numbers inherits those defaults. An override
keeps precedence. Change it in place:

```text
alb --grant-limits --as owner --per-hour 30 --per-day 300
alb --grant-list
```

`--grant-list` prints each label, its grant id, and the effective `per_hour`
and `per_day`. It does not print a chat id or a token. Limits are integers
from 1 to 1000, and the daily limit cannot be below the hourly one.

Replies are not rationed. One reply is allowed for each inbound message, and
that reply does not consume the originate limits.

When a limit is reached the command refuses before anything is sent, and names
which limit it was:

```text
alb: capacity refused: hourly limit 30 reached (30 sent this hour); clears at 09:00 Europe/London
alb: capacity refused: daily limit 300 reached (300 sent today); clears at 00:00 Europe/London
alb: capacity refused: queued limit 5 reached (5 waiting)
```

The count is how many were already sent or are already waiting, not the
message that was just refused. If the hour and the day are both full, both
are named: the next hour opening does not show a day that stays closed until
midnight. The clock times are the next hour and the next local midnight. A
queued refusal has no clock reset; it clears when one of those waiting sends
settles.

## Requirements

Python 3.11+, standard library only. **Zero third-party runtime dependencies** —
by design, and enforced in CI. macOS (launchd) and Linux (systemd user units).
**Windows is a declared gap**, not a promise.

## Licence

MIT — see [LICENSE](LICENSE).
