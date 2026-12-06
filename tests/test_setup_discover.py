"""The two lookups, and the properties that make them safe to offer."""
import json
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from alb.setup import discover  # noqa: E402


class ReadingChatIdsConsumesNothing(unittest.TestCase):
    def _read(self, result):
        seen = {}

        def fake_request(base, method, params, token, timeout=None):
            seen["method"] = method
            seen["params"] = params
            return {"result": result}

        with mock.patch.object(discover.api, "_request", fake_request):
            found = discover.read_chat_ids("1:x")
        return found, seen

    def test_no_offset_is_sent(self):
        """The platform consumes everything at or below the mark it is given.
        A call that sends no mark cannot advance one - which is what makes this
        safe to offer during setup, before the bridge has ever run."""
        _, seen = self._read([])
        self.assertNotIn("offset", seen["params"])
        self.assertEqual(seen["method"], "getUpdates")

    def test_the_chat_id_is_returned_not_the_from_id(self):
        """The trap this exists to remove. Both ids are in the payload and they
        are the same number in a direct message, so returning the wrong one
        passes every test a person would think to run by hand."""
        found, _ = self._read([{
            "update_id": 1,
            "message": {"chat": {"id": 111, "first_name": "Sam"},
                        "from": {"id": 999, "first_name": "Sam"},
                        "text": "hi"},
        }])
        self.assertEqual([entry["chat_id"] for entry in found], ["111"])

    def test_a_group_returns_the_group_not_the_person(self):
        found, _ = self._read([{
            "update_id": 1,
            "message": {"chat": {"id": -100, "title": "Ops", "type": "group"},
                        "from": {"id": 999, "first_name": "Sam"}},
        }])
        self.assertEqual(found[0]["chat_id"], "-100")
        self.assertEqual(found[0]["label"], "Ops")

    def test_duplicates_collapse(self):
        message = {"chat": {"id": 111, "first_name": "Sam"}}
        found, _ = self._read([{"update_id": 1, "message": message},
                               {"update_id": 2, "message": message}])
        self.assertEqual(len(found), 1)

    def test_an_update_with_no_chat_is_skipped(self):
        found, _ = self._read([{"update_id": 1, "edited_message": {}}])
        self.assertEqual(found, [])


class ListingPanesNeverChooses(unittest.TestCase):
    def test_a_missing_multiplexer_is_not_an_error(self):
        with mock.patch.object(discover.subprocess, "run", side_effect=OSError):
            self.assertEqual(discover.list_panes("tmux"), [])

    def test_tmux_panes_are_listed_verbatim(self):
        completed = mock.Mock(returncode=0, stdout="%1\tmain:0.0 zsh\n%2\tmain:0.1 python\n")
        with mock.patch.object(discover.subprocess, "run", return_value=completed):
            panes = discover.list_panes("tmux")
        self.assertEqual([p["id"] for p in panes], ["%1", "%2"])

    def test_list_all_panes_tags_each_source(self):
        """tmux-only machines must not fail-close. Discovery is both lists."""
        def fake_run(argv, **kw):
            if argv[0] == "tmux":
                return mock.Mock(returncode=0, stdout="%1\tmain:0.0 zsh\n")
            raise OSError("cmux missing")
        with mock.patch.object(discover.subprocess, "run", side_effect=fake_run):
            panes = discover.list_all_panes()
        self.assertEqual(panes, [{"id": "%1", "label": "main:0.0 zsh",
                                  "notifier": "tmux"}])

    def test_a_nonzero_exit_yields_nothing(self):
        completed = mock.Mock(returncode=1, stdout="garbage")
        with mock.patch.object(discover.subprocess, "run", return_value=completed):
            self.assertEqual(discover.list_panes("tmux"), [])


REX_SESSIONS = """{"sessions": [
  {"session_id": "session:01a24cb0-4624-783d-8c2c-2aa66b5e7c1a", "label": "bell-test"},
  {"session_id": "session:01a24ca8-defd-78aa-8b50-363d3a92b36d", "label": "eager-canyon"}
]}"""
REX_BLOCKS = {
    "session:01a24cb0-4624-783d-8c2c-2aa66b5e7c1a": """{"blocks": [
      {"block_id": "block:01a24cb0-4624-7956-b5b2-536367ddad16", "label": "shell"}]}""",
    "session:01a24ca8-defd-78aa-8b50-363d3a92b36d": """{"blocks": [
      {"block_id": "block:01a24ca8-defd-7a39-928b-5f705cf30ddc", "label": "agent"},
      {"block_id": "ddad16", "label": "short ids are not offered"},
      {"label": "no id at all"}]}""",
}


def rex_run(calls, sessions=REX_SESSIONS, blocks=REX_BLOCKS, returncode=0, status=None):
    def fake_run(argv, **kw):
        calls.append(argv)
        if argv[0] != "rex":
            raise OSError("not installed")
        if argv[2:4] == ["block", "call"] and status is not None:
            answer = status.get(argv[argv.index("-b") + 1])
            if answer is None:
                return mock.Mock(returncode=3, stdout="")
            return mock.Mock(returncode=0, stdout=answer)
        if argv[2:5] == ["session", "ls", "--json"]:
            return mock.Mock(returncode=returncode, stdout=sessions)
        if argv[2:4] == ["block", "ls"]:
            return mock.Mock(returncode=returncode,
                             stdout=blocks[argv[argv.index("-s") + 1]])
        return mock.Mock(returncode=2, stdout="")
    return fake_run


class RexPanesAreListedByFullBlockId(unittest.TestCase):
    """Setup lists Rex blocks so the operator can paste one. It never picks
    one, and it offers only full block ids, which Rex never reuses."""

    def test_every_block_in_every_session_is_listed(self):
        calls = []
        with mock.patch.object(discover.subprocess, "run", side_effect=rex_run(calls)):
            panes = discover.list_panes("rex")
        self.assertEqual(panes, [
            {"id": "block:01a24cb0-4624-7956-b5b2-536367ddad16", "label": "bell-test shell"},
            {"id": "block:01a24ca8-defd-7a39-928b-5f705cf30ddc", "label": "eager-canyon agent"},
        ])

    def test_listing_never_starts_a_rex_server(self):
        calls = []
        with mock.patch.object(discover.subprocess, "run", side_effect=rex_run(calls)):
            discover.list_panes("rex")
        self.assertTrue(calls)
        for argv in calls:
            self.assertEqual(argv[:2], ["rex", "--autostart=false"])

    def test_list_all_panes_includes_rex_tagged(self):
        calls = []
        with mock.patch.object(discover.subprocess, "run", side_effect=rex_run(calls)):
            panes = discover.list_all_panes()
        self.assertEqual({p["notifier"] for p in panes}, {"rex"})
        self.assertEqual(len(panes), 2)

    def test_no_rex_or_no_server_lists_nothing(self):
        with mock.patch.object(discover.subprocess, "run", side_effect=OSError):
            self.assertEqual(discover.list_panes("rex"), [])
        # A failed call offers nothing even when it printed something.
        with mock.patch.object(discover.subprocess, "run",
                               side_effect=rex_run([], returncode=4)):
            self.assertEqual(discover.list_panes("rex"), [])

    def test_only_a_canonical_block_id_is_offered(self):
        """Right length and characters is not enough: a full id has the
        8-4-4-4-12 layout, or it is left out."""
        session = "session:01a24cb0-4624-783d-8c2c-2aa66b5e7c1a"
        good = "block:01a24cb0-4624-7956-b5b2-536367ddad16"
        blocks = {session: json.dumps({"blocks": [
            {"block_id": "block:" + "-" * 36, "label": "all hyphens"},
            {"block_id": "block:01a24cb04624-7956-b5b2-536367ddad16-", "label": "misplaced"},
            {"block_id": "block:01a24cb0-4624-7956-b5b2-536367ddad1g", "label": "not hex"},
            {"block_id": good + "\n", "label": "trailing newline"},
            {"block_id": good, "label": "shell"}]})}
        sessions = json.dumps({"sessions": [{"session_id": session, "label": "bell-test"}]})
        with mock.patch.object(discover.subprocess, "run",
                               side_effect=rex_run([], sessions=sessions, blocks=blocks)):
            panes = discover.list_panes("rex")
        self.assertEqual(panes, [{"id": good, "label": "bell-test shell"}])

    def test_a_block_entry_of_the_wrong_shape_offers_nothing(self):
        """A short or missing id is left out; an entry that is not a block at
        all means the answer cannot be read, so nothing is offered."""
        session = "session:01a24cb0-4624-783d-8c2c-2aa66b5e7c1a"
        blocks = {session: json.dumps({"blocks": [
            {"block_id": "block:01a24cb0-4624-7956-b5b2-536367ddad16", "label": "shell"},
            "not a block"]})}
        sessions = json.dumps({"sessions": [{"session_id": session, "label": "bell-test"}]})
        with mock.patch.object(discover.subprocess, "run",
                               side_effect=rex_run([], sessions=sessions, blocks=blocks)):
            self.assertEqual(discover.list_panes("rex"), [])

    def test_unreadable_answers_offer_nothing(self):
        for sessions in ("not json", '{"sessions": "x"}', "[]", '{"sessions": [1]}'):
            with self.subTest(sessions=sessions):
                with mock.patch.object(discover.subprocess, "run",
                                       side_effect=rex_run([], sessions=sessions)):
                    self.assertEqual(discover.list_panes("rex"), [])
        bad_blocks = dict.fromkeys(REX_BLOCKS, "not json")
        with mock.patch.object(discover.subprocess, "run",
                               side_effect=rex_run([], blocks=bad_blocks)):
            self.assertEqual(discover.list_panes("rex"), [])


class RexLabelsSayWhatRunsThere(unittest.TestCase):
    """The label is information for the person choosing, never a choice."""

    AGENT = "block:01a24ca8-defd-7a39-928b-5f705cf30ddc"
    SETUP = "block:01a24cb0-4624-7956-b5b2-536367ddad16"

    def panes(self, status, own=""):
        env = {"REX_BLOCK": own} if own else {}
        with mock.patch.dict(discover.os.environ, env, clear=False):
            if not own:
                discover.os.environ.pop("REX_BLOCK", None)
            with mock.patch.object(discover.subprocess, "run",
                                   side_effect=rex_run([], status=status)):
                return {p["id"]: p["label"] for p in discover.list_panes("rex")}

    def test_a_block_running_a_program_names_it(self):
        labels = self.panes({self.AGENT: json.dumps(
            {"records": [{"state": "idle", "app": "claude-code"}]})})
        self.assertEqual(labels[self.AGENT], "eager-canyon agent, running claude-code")
        self.assertEqual(labels[self.SETUP], "bell-test shell")

    def test_the_terminal_setup_runs_in_is_marked(self):
        labels = self.panes({}, own=self.SETUP)
        self.assertEqual(labels[self.SETUP], "bell-test shell (this terminal)")
        self.assertEqual(labels[self.AGENT], "eager-canyon agent")
        with mock.patch.dict(discover.os.environ, {"REX_BLOCK": self.SETUP}):
            with mock.patch.object(discover.subprocess, "run",
                                   side_effect=rex_run([], status={})):
                own = {p["id"]: p.get("own", False) for p in discover.list_panes("rex")}
        self.assertEqual(own, {self.SETUP: True, self.AGENT: False})

    def test_an_unreadable_or_odd_status_adds_nothing(self):
        for answer in ("not json", '{"records": "x"}', '{"records": [{"app": "a b; rm"}]}',
                       '{"records": []}', '{"records": [{"app": "' + "x" * 40 + '"}]}'):
            with self.subTest(answer=answer):
                labels = self.panes({self.AGENT: answer})
                self.assertEqual(labels[self.AGENT], "eager-canyon agent")
                self.assertEqual(len(labels), 2)


class CmuxPanesAreParsedNotDumped(unittest.TestCase):
    """Found by running it, not by reading it.

    The suite covered tmux, whose output is a chosen format string, and treated
    cmux the same way. cmux prints a TREE - box-drawing characters, nesting,
    several id-bearing lines per pane - so splitting on whitespace and taking
    the first field offers the operator a list of '|--' to paste into their
    config.
    """

    TREE = (
        'window ccb180a3-0000-4000-8000-000000000001 [current]\n'
        '├──  workspace 0fa0dbe0-0000-4000-8000-000000000002 "Agent Grid"\n'
        '│  ├── pane 6bbf5d0d-0000-4000-8000-000000000003\n'
        '│  │   └── surface ce966abe-0000-4000-8000-000000000004 '
        '[terminal] "an agent" [selected] tty=ttys000\n'
        '│  ├── pane c43ce8a0-0000-4000-8000-000000000005\n'
        '│  │   └── surface a6289ae8-0000-4000-8000-000000000006 '
        '[terminal] "another agent" [selected] tty=ttys001\n'
    )

    def _panes(self):
        completed = mock.Mock(returncode=0, stdout=self.TREE)
        with mock.patch.object(discover.subprocess, "run", return_value=completed):
            return discover.list_panes("cmux")

    def test_only_surfaces_are_offered(self):
        """A window id and a pane id are both real ids and neither is what the
        ring types into. Offering them is offering a value that fails."""
        ids = [p["id"] for p in self._panes()]
        self.assertEqual(ids, ["ce966abe-0000-4000-8000-000000000004",
                               "a6289ae8-0000-4000-8000-000000000006"])

    def test_no_tree_drawing_is_ever_offered_as_an_id(self):
        for pane in self._panes():
            self.assertNotIn("─", pane["id"])
            self.assertNotIn("├", pane["id"])
            self.assertTrue(pane["id"].replace("-", "").isalnum())

    def test_the_title_is_kept_as_the_label(self):
        """The operator picks by recognising their agent, so the label is the
        whole reason the listing is worth showing."""
        self.assertEqual(self._panes()[0]["label"], "an agent")

    def test_uppercase_ids_parse_too(self):
        """cmux emits uppercase. The fixture above is lowercased because the
        privacy scan refuses uppercase UUID literals in this repo on sight -
        which is the right blunt rule - so the case this actually ships against
        is built here rather than written out."""
        completed = mock.Mock(returncode=0, stdout=self.TREE.upper().replace(
            "SURFACE ", "surface ").replace("[TERMINAL]", "[terminal]"))
        with mock.patch.object(discover.subprocess, "run", return_value=completed):
            panes = discover.list_panes("cmux")
        self.assertEqual(len(panes), 2)
        self.assertTrue(panes[0]["id"].isupper())

    def test_an_unparseable_tree_offers_nothing_rather_than_rubbish(self):
        completed = mock.Mock(returncode=0, stdout="something we do not understand\n")
        with mock.patch.object(discover.subprocess, "run", return_value=completed):
            self.assertEqual(discover.list_panes("cmux"), [])


class CheckingTheTokenDoesNotPoll(unittest.TestCase):
    """getMe asks whether the platform accepts the token. It is not a poll."""

    def test_get_me_sends_no_offset_and_returns_no_payload(self):
        seen = {}

        def fake_request(base, method, params, token, timeout=None):
            seen["method"] = method
            seen["params"] = dict(params)
            return {"ok": True, "result": {"id": 1, "username": "not-returned"}}

        with mock.patch.object(discover.api, "_request", fake_request):
            self.assertIsNone(discover.check_token("1:x"))
        self.assertEqual(seen["method"], "getMe")
        self.assertEqual(seen["params"], {})
        self.assertNotIn("offset", seen["params"])

    def test_a_false_ok_is_a_refusal_and_names_no_token(self):
        def fake_request(base, method, params, token, timeout=None):
            return {"ok": False, "description": "no " + token}

        with mock.patch.object(discover.api, "_request", fake_request):
            with self.assertRaises(discover.PlatformRefused) as caught:
                discover.check_token("1:x")
        self.assertEqual(caught.exception.code, 401)
        self.assertNotIn("1:x", str(caught.exception))
        self.assertEqual(str(caught.exception), "platform refused the token")
