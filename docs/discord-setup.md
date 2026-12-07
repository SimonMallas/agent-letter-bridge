# Discord, step by step

This page walks you through connecting the bridge to Discord for the first
time, one screen at a time. You need:

- the bridge installed (`pipx install agent-letter-bridge`; see
  [`INSTALL.md`](../INSTALL.md), Steps 1–2);
- a Discord server where you can add bots. A server of your own works: in
  Discord, choose **+** at the bottom of the server list, then **Create My
  Own**;
- a terminal pane open next to your agent, inside cmux or tmux. The bridge
  rings that agent's pane when mail arrives.

You will copy one token out of Discord. It is a password. Paste it only into
the terminal where setup asks for it, and never into a chat, a document or a
screenshot.

---

## 1. Start setup in your terminal

Copy this, paste it into that terminal, and press Enter.

```sh
alb --init --platform discord --root ~/.alb-discord
```

With no agent named, setup asks for the name of the agent and not for a folder:

```text
Name of the agent.
One word, the name that agent already uses.
Leave it blank and the bridge keeps its own folder.
A name that is not already an agent here does not create one,
and it does not match a nearby name.
No name was given, so this run does not use an agent.
The bridge will keep its own folder.
Setup did not look for a folder.
It will not ask you for a folder.
The bridge may stay stopped until something can tell you a message arrived.
```

Setup then lists the
steps below and waits for the token. Leave the terminal where it is.

## 2. Make the application

Open <https://discord.com/developers/applications> in your browser and sign
in if it asks.

![Discord Developer Portal, Applications page, with the New Application button](images/discord/d01-applications.png)

Choose **New Application**.

![Create a new app dialog: name Letterbox, terms box ticked, Create](images/discord/d02-name.png)

Give it a name, for example `Letterbox`, tick the box to agree to Discord's
terms, then **Create**.

## 3. Set up the bot and copy its token

![Installation page with Install Link set to None and Save Changes offered](images/discord/d03a-install-link-none.png)

First, in the left-hand menu, choose **Installation**. Under **Install Link**,
choose **None**, then **Save Changes**. Discord will not let you make the bot
private (next step) while it still has an install link. If you skip this, it
says "Private application cannot have a default authorization link".

![Bot page: Public Bot off and all three Privileged Gateway Intents off](images/discord/d03-bot-page.png)

Then, in the left-hand menu, choose **Bot**. On that page:

1. Turn **Public Bot** off. Otherwise anyone who has your bot's link could
   add it to their own server.
2. Scroll to **Privileged Gateway Intents** and leave all three **off**. The
   bridge needs none of them, and with them off the bot cannot read channel
   messages that are not addressed to it.
3. Choose **Save Changes** if Discord offers it.

![Reset Bot's Token? dialog with the Yes, do it! button](images/discord/d04-reset-token.png)

Scroll back up and choose **Reset Token**, then **Yes, do it!** Discord may
ask for your password or a code.

![The new token, blurred here, with the Copy button under it](images/discord/d05-token-shown.png)

Discord shows the token **once**. Choose **Copy**, go back to the terminal,
and paste it at:

```text
  bot token (not echoed):
```

Nothing appears when you paste. That is on purpose: the token is a password,
so the terminal does not show it. Press **Enter**.

## 4. Add the bot to your server

Setup now prints a link made for your bot:

```text
4. Add the bot to your server. Open this link, pick the
   server, then Authorize:

   https://discord.com/oauth2/authorize?client_id=…&scope=bot&permissions=…
```

![Discord's add-to-server screen with the server picker open; other server names blurred](images/discord/d06-authorize.png)

Open the link. Pick your server under **Add to server**, then **Continue**.

![The permissions screen: View Channels, Send Messages, Send Messages in Threads, Attach Files, Read Message History](images/discord/d07-permissions.png)

Discord lists what the bot may do: view channels, send messages, send
messages in threads, read message history and attach files. Nothing else.
Choose **Authorize**. Discord may then ask you to prove you are human; tick
the box.

## 5. Tell the bridge who you are

The bridge delivers a message only when it comes from someone on its
**allowlist**. It starts with nobody on it. Setup offers to find your entry:

```text
  read  - you paste your user ID; I check the token and open
          the DM channel with you. Nothing is sent.
  print - I tell you where to find them. I never touch the
          network.
  read or print:
```

Type `read` and press **Enter**. Setup asks for your user ID. To copy it:

![User Settings, Developer page, with Developer Mode switched on](images/discord/d08-developer-mode.png)

1. In Discord, open **User Settings** (the gear next to your name at the
   bottom left). Near the bottom of the list, choose **Developer** and turn
   on **Developer Mode**. (In older versions of Discord it is under
   **Advanced**.)

![Right-click menu on your name in the member list, with Copy User ID](images/discord/d09-copy-user-id.png)

2. Close settings. In your server's member list (the people icon at the top
   right shows it), right-click your own name and choose **Copy User ID**.

Paste it into the terminal and press **Enter**. Setup checks the token, opens
the DM between you and the bot, and writes that pair, *this DM* and *you*,
as your allowlist entry.

## 6. Connect the bell

Setup lists the terminal panes it can see and asks for your pane id:

```text
  your pane id:
```

Paste the id of the pane your agent is in: the first word of its line (the
whole line works too). Setup will not guess: if you pick the wrong pane, the
line it types goes there instead.
Inside cmux, setup then offers to start the bridge in its own pane;
press **Enter** to start it. If the allowlist is still empty, it asks first,
and the answer it assumes is no. With tmux, Herdr or Rex, the setup terminal
becomes the bridge without a question: leave it open. If the allowlist is
still empty there, it does not start, and setup prints the command to run in
a pane you leave open once your id is in.

## 7. Test it

![A DM to the bot and the agent's reply under it](images/discord/d10-first-dm.png)

In Discord, click the bot in your server's member list, type a message in the
**Message @Letterbox** box on its card, and press **Enter**. That opens your
DM with the bot. Within a few seconds your agent's pane rings and the message
is a letter on disk. Ask your agent to reply; the reply appears in the same
DM. **Reply** to a message keeps your next message in that message's thread;
sending without Reply starts a new thread. The agent receives either way, and a
new thread is not a mistake—use Reply when you want one subject kept together.

If nothing arrives:

- `alb --config ~/.alb-discord/bridge.env --root ~/.alb-discord --status`
  says whether the bridge is running and whether your allowlist can deliver.
- `alb --doctor --root ~/.alb-discord` names the most likely reason.

Silence with no error is usually the allowlist doing its job. Check that the
message came from the DM and the person setup wrote down.

---

## Optional: use it in a channel

![Right-click menu on a channel, with Copy Channel ID](images/discord/d11-channel-id.png)

1. Right-click the channel and choose **Copy Channel ID** (Developer Mode
   must be on).
2. Add a second entry to `~/.alb-discord/allowlist.json` for that channel
   and you. Your user ID is the second half of the entry setup already
   wrote:

   ```json
   {"chats": ["<your DM>/<you>", "<the channel>/<you>"]}
   ```

![In a channel: a plain message the bot never sees, an @mention, and the agent's reply to it](images/discord/d12-mention.png)

3. Mention the bot: `@Letterbox can you check the build?` The reply arrives
   as a reply to your message. Replying to the bot's message counts as
   mentioning it, so you can carry on the conversation that way.

One channel entry covers the threads in that channel. To let a teammate reach
the agent there, add their own pair for it.

## What to know

- **One bot serves one bridge.** For a second agent, make a second
  application the same way.
- **While the bridge is off**, messages wait in Discord's history and the
  bridge catches up when it starts again. The limits are in
  [`discord.md`](discord.md).
- **In a channel**, the bot reads only messages that mention it.
