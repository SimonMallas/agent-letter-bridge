"""The install pages carry one prompt a person can copy to an agent."""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

PROMPT = """\
Set up Agent Letter Bridge from https://github.com/SimonMallas/agent-letter-bridge. If a checkout is already here, fetch, and if the worktree is clean check out the remote tip. If it has local changes, leave them, say so, and stop without reading that checkout. If there is no checkout, clone that repository. Do not install a published package instead. Read docs/agent-install.md from that current checkout and follow it. Do not read the setup terminal. I will paste the key.
"""


class TheInstallPrompt(unittest.TestCase):
    def pages(self):
        return {
            "readme": (ROOT / "README.md").read_text(),
            "install": (ROOT / "INSTALL.md").read_text(),
            "using": (ROOT / "docs" / "using-it.md").read_text(),
        }

    def test_the_three_pages_carry_the_same_prompt(self):
        for name, text in self.pages().items():
            with self.subTest(name):
                self.assertIn(PROMPT, text)
                self.assertNotIn("tell me each thing you need", text)

    def test_an_agent_who_opens_the_install_page_is_sent_to_the_manual(self):
        for name in ("readme", "install"):
            text = self.pages()[name]
            with self.subTest(name):
                self.assertIn("If you are an agent,", text)
                self.assertIn("docs/agent-install.md", text)
                self.assertIn("operational manual", text)

    def test_the_prompt_names_the_repository_and_does_not_override_the_page(self):
        self.assertIn("If a checkout is already here, fetch, and if the worktree is clean check out the remote tip.", PROMPT)
        self.assertIn("If it has local changes, leave them, say so, and stop without reading that checkout.", PROMPT)
        self.assertIn("If there is no checkout, clone that repository.", PROMPT)
        self.assertIn("Do not install a published package instead.", PROMPT)
        self.assertIn("Read docs/agent-install.md from that current checkout and follow it.", PROMPT)
        self.assertIn("Do not read the setup terminal.", PROMPT)
        self.assertNotIn("Clone that repository if you do not already have this checkout.", PROMPT)
        self.assertNotIn("If you do not have that checkout, stop.", PROMPT)
        self.assertNotIn("If a line below disagrees", PROMPT)

    def test_rules_that_left_the_prompt_sit_on_the_manual(self):
        manual = (ROOT / "docs" / "agent-install.md").read_text()
        for line in (
            "Follow this page. A pasted prompt does not override it.",
            "https://github.com/SimonMallas/agent-letter-bridge",
            "Do not install a published package instead.",
            "An existing checkout is not current until you fetch.",
            "If the worktree has local changes, leave them.",
            "Do not install from that checkout.",
            "Do not merge and do not rebase.",
            "If this shell does not already have both variables, leave them off the",
            "If a bridge is already using `~/.alb`, pick a new root, tell the person the path, and do not ask them to choose it.",
            "Leave any bridge that is already running untouched.",
            "The installer does not send that answer.",
            "Do not read that terminal.",
            "The name of the agent is the one question you leave there.",
            "or for a helper path, stop",
            "On Slack or Discord",
            "What you say to the person at hand-over is only the next thing they do.",
            "do not say the wizard may ask for a pane",
            "What you say to the person is only the next thing they do.",
            "Do not tell them to come back when the terminal finishes.",
            "Before the key, say only this: the terminal is waiting",
            "When a chat is allowed, the wizard starts the bridge before it returns.",
            "this same terminal becomes the bridge.",
            "or the notifier is tmux, Herdr or Rex, this same terminal becomes the bridge.",
            "Zellij starts here only when the install uses that helper.",
            "A plain terminal with no Letterbox still only prints the command.",
            "When the wizard cannot start the bridge, the files in the root you chose are what tell you to start it.",
            "The first letter is the wake.",
            "Enter takes `read`.",
        ):
            with self.subTest(line):
                self.assertIn(line, manual)
        self.assertNotIn("Tell them to decline", manual)
        self.assertNotIn("a plain terminal use that helper path", manual)
        self.assertNotIn("I am opening a terminal that will ask you to paste the bot token", manual)
        self.assertNotIn("Setup can read your chat id itself", manual)
        self.assertNotIn("There is no Rex notifier", manual)
        self.assertIn(
            'rex run --split=below -b "$REX_BLOCK" --label bridge-setup --keep-open'
            ' --env PATH -- alb --init --root ~/.alb',
            manual)
        self.assertIn("Do not use `rex session new`", manual)
        self.assertIn("key goes there, not into this chat", manual)
        self.assertNotIn("this repo does not ship that command", manual)

    def test_the_readme_jumps_to_install_before_that_section(self):
        readme = self.pages()["readme"]
        self.assertIn("[Quick install](#install)", readme)
        self.assertLess(
            readme.index("[Quick install](#install)"),
            readme.index("## Install"),
        )

    def test_the_install_page_does_not_ask_the_person_to_pick_a_mode(self):
        install = self.pages()["install"]
        self.assertNotIn("does the agent you are waking already receive mail", install)
        self.assertNotIn("that inbox's path, and the agent's name", install)
        readme = self.pages()["readme"]
        self.assertNotIn("whether your agent already has a mailbox", readme)


    def test_the_install_page_shows_which_pane_line_to_paste(self):
        """Simon, run 3 (7 Dec): a picture of the pane step would help. The
        page shows the list as setup prints it and says which id to paste.
        It used to say to copy the id into bridge.env by hand, which setup
        no longer needs and calls "not a supported install"."""
        install = " ".join(self.pages()["install"].split())
        self.assertIn("Panes I can see:", install)
        self.assertIn("[rex] work shell, running claude-code", install)
        self.assertIn("(this terminal)", install)
        self.assertIn("Paste the id of the pane your agent is in", install)
        self.assertIn("Pasting the whole line works too.", install)
        self.assertIn("you do not edit the file", install)
        self.assertNotIn("Copy the id into `bridge.env`", install)

    def test_the_install_page_edits_the_ring_only_to_re_pin(self):
        """Codex, 7 Dec: Step 6 still said to add ALB_SURFACE and
        ALB_NOTIFIER by hand, listed only cmux and tmux, and called a
        bell-less bridge fully supported. Setup writes the ring; the hand
        edit is the re-pin after a restart, of the existing line."""
        import sys
        if str(ROOT / "src") not in sys.path:
            sys.path.insert(0, str(ROOT / "src"))
        from alb.bridge.run import NOTIFIERS
        install = " ".join(self.pages()["install"].split())
        self.assertNotIn("Add the id to `~/.alb/bridge.env`", install)
        self.assertNotIn("is fully supported and reports itself", install)
        self.assertIn("Setup sets the ring for you.", install)
        self.assertIn("Change only the id on the existing `ALB_SURFACE=` line", install)
        self.assertIn("setup does not count that as an install", install)
        listed = "`" + "`, `".join(NOTIFIERS[:-1]) + "` or `" + NOTIFIERS[-1] + "`"
        self.assertIn("| `ALB_NOTIFIER` | " + listed + " | `cmux` |", install)
        self.assertIn("On a rerun, a pane id already in `bridge.env` is kept", install)

    def test_the_agent_guide_says_where_a_photo_or_file_is_saved(self):
        """7 Dec: no page told an agent where a person's photo lands, and
        files now land there too. The path and headers must match the store."""
        import sys
        if str(ROOT / "src") not in sys.path:
            sys.path.insert(0, str(ROOT / "src"))
        from alb.media import inspect
        guide = " ".join((ROOT / "docs" / "agent-setup.md").read_text(encoding="utf-8").split())
        self.assertIn("`<root>/state/media/<letter-id>/<media_asset_id>/content`", guide)
        for header in ("media_kind", "media_type", "media_name", "media_bytes",
                       "media_asset_id"):
            self.assertIn(f"`{header}`", guide)
        for media_type in (inspect.JPEG, inspect.PNG, inspect.WEBP, inspect.PDF):
            self.assertIn(f"`{media_type}`", guide)
        self.assertEqual(inspect.MAX_DOCUMENT_BYTES, 20 * 1024 * 1024)
        self.assertIn("up to 20 MB", guide)

    def test_a_re_pin_restarts_the_bridge(self):
        """Codex, 7 Dec: the bridge reads bridge.env once at start, so an
        edit alone leaves a running bridge ringing the old id. The re-pin
        stops it first, edits, starts it once, and watches the pane."""
        install = " ".join(self.pages()["install"].split())
        section = install[install.index("Setup sets the ring for you."):]
        section = section[:section.index("**Paste a real id.**")]
        self.assertIn("keeps ringing the old id until it starts again", section)
        stop = section.index("alb --stop --root ~/.alb")
        edit = section.index("Change only the id on the existing `ALB_SURFACE=` line")
        start = section.index("Start the bridge once, where it ran before")
        watch = section.index("only the line arriving in the pane proves the re-pin")
        self.assertLess(stop, edit)
        self.assertLess(edit, start)
        self.assertLess(start, watch)
        self.assertIn("do not start another", section)

    def test_the_slack_and_discord_guides_say_how_the_bridge_starts(self):
        for name in ("discord-setup.md", "slack-setup.md"):
            page = " ".join((ROOT / "docs" / name).read_text(encoding="utf-8").split())
            self.assertIn("the setup terminal becomes the bridge without a question", page)
            self.assertIn("the answer it assumes is no", page)
            self.assertNotIn("In tmux it prints the command", page)
            self.assertNotIn("Then it offers to start the bridge in its own pane.", page)


if __name__ == "__main__":
    unittest.main()
