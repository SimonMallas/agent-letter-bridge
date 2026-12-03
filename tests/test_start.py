"""Start safety uses throwaway roots; it never polls a platform."""
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from alb.bridge import singleton, start


class LockObservation(unittest.TestCase):
    def test_free_held_and_released(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(start.lock_state(root), 'free')
            with singleton.hold(root):
                self.assertEqual(start.lock_state(root), 'held')
            self.assertEqual(start.lock_state(root), 'free')

    def test_unsafe_or_absent_root_is_unknown(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(start.lock_state(Path(root) / 'missing'), 'unknown')
            lock = Path(root) / 'bridge.lock'
            os.mkfifo(lock)
            self.assertEqual(start.lock_state(root), 'unknown')
            lock.unlink()
            lock.symlink_to(Path(root) / 'missing')
            self.assertEqual(start.lock_state(root), 'unknown')


class Placement(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = self.root / 'bridge.env'
        self.config.write_text('unused in this test')
        self.cache = self.root / 'cache'
        self.calls = []

    def fake(self, argv, timeout=5):
        self.calls.append(argv)
        if '--health' in argv:
            return '{"schema":"alb.health.v1","state":"down","heartbeat_age_seconds":300}'
        if argv[1:4] == ['--json', 'tree', '--all']:
            return '{"windows":[{"workspaces":[{"title":"⚠️ relays dont close","ref":"workspace:7"}]}]}'
        if argv[1] == 'new-split':
            return 'OK pane:8 surface:9'
        return 'OK'

    def test_held_root_never_creates_a_pane_even_with_stale_health(self):
        with singleton.hold(self.root):
            rc, messages = start.start(self.root, self.config, '/python', seat='alpha', in_cmux=True, call=self.fake, cache_dir=self.cache)
        self.assertEqual(rc, 0)
        self.assertIn('down', messages[0])
        self.assertIn('already held', messages[1])
        self.assertEqual(len(self.calls), 1)

    def test_existing_workspace_and_confirmed_holder(self):
        observations = iter(['free', 'held', 'held'])
        rc, messages = start.start(self.root, self.config, '/python', seat='alpha', in_cmux=True,
                                   call=self.fake, observe=lambda _: next(observations), cache_dir=self.cache,
                                   sleep=lambda _: None)
        self.assertEqual(rc, 0, messages)
        self.assertTrue(any(x[1] == 'new-split' for x in self.calls))
        self.assertFalse(any(x[1] == 'new-workspace' for x in self.calls))
        self.assertIn('surface:9', messages[-1])
        self.assertTrue(any('⚠️ alpha relay dont close' in x for x in self.calls))

    def test_no_cmux_prints_shell_safe_command(self):
        rc, messages = start.start(self.root, self.config, '/some path/python', seat='alpha', in_cmux=False,
                                   call=self.fake, cache_dir=self.cache)
        self.assertEqual(rc, 0)
        self.assertIn("'/some path/python'", messages[-1])
        self.assertEqual(len(self.calls), 1)

    def test_no_cmux_missing_config_refuses_without_a_command(self):
        self.config.unlink()
        rc, messages = start.start(self.root, self.config, '/python', seat='alpha', in_cmux=False,
                                   call=self.fake, cache_dir=self.cache)
        self.assertEqual(rc, 1)
        self.assertIn('unavailable', messages[-1])
        self.assertFalse(any('-m alb' in item for item in messages))

    def test_duplicate_workspaces_are_not_treated_as_missing(self):
        def call(argv, timeout=5):
            return '{"windows":[{"workspaces":[{"title":"relays","ref":"workspace:1"},{"title":"relays","ref":"workspace:2"}]}]}'
        with self.assertRaises(start.StartError):
            start.workspace_ref('relays', call)

    def test_new_workspace_tree_may_be_temporarily_empty(self):
        snapshots = iter([
            '{"windows":[{"workspaces":[]}]}',
            '{"windows":[{"workspaces":[{"ref":"workspace:7","panes":[]}]}]}',
            '{"windows":[{"workspaces":[{"ref":"workspace:7","panes":[{"surfaces":[{"ref":"surface:9"}]}]}]}]}',
        ])
        pauses = []
        self.assertEqual(start.initial_surface('workspace:7', lambda _: next(snapshots), pauses.append), 'surface:9')
        self.assertEqual(pauses, [0.2, 0.2])

    def test_new_workspace_ambiguous_surface_is_never_retried(self):
        output = '{"windows":[{"workspaces":[{"ref":"workspace:7","panes":[{"surfaces":[{"ref":"surface:8"},{"ref":"surface:9"}]}]}]}]}'
        pauses = []
        with self.assertRaises(start.StartError):
            start.initial_surface('workspace:7', lambda _: output, pauses.append)
        self.assertEqual(pauses, [])

    def test_missing_workspace_is_created_colored_and_titled(self):
        def call(argv, timeout=5):
            self.calls.append(argv)
            if '--health' in argv:
                return '{"schema":"alb.health.v1","state":"unknown","heartbeat_age_seconds":null}'
            if '--json' in argv:
                trees = sum(item[0] == 'cmux' and '--json' in item for item in self.calls)
                if trees == 1:
                    return '{"windows":[{"workspaces":[]}]}'
                return '{"windows":[{"workspaces":[{"ref":"workspace:7","panes":[{"surfaces":[{"ref":"surface:9"}]}]}]}]}'
            if argv[1] == 'new-workspace':
                return 'OK workspace:7'
            if argv[1] == 'new-split':
                return 'OK pane:8 surface:9'
            return 'OK'
        observations = iter(['free', 'held', 'held'])
        rc, messages = start.start(self.root, self.config, '/python', seat='alpha', in_cmux=True,
                                   call=call, observe=lambda _: next(observations), cache_dir=self.cache,
                                   sleep=lambda _: None)
        self.assertEqual(rc, 0, messages)
        self.assertTrue(any(x[1] == 'new-workspace' for x in self.calls))
        self.assertFalse(any(x[1] == 'new-split' for x in self.calls))
        self.assertTrue(any('set-color' in x and 'Red' in x for x in self.calls))
        self.assertTrue(any(x[1] == 'rename-tab' and 'surface:9' in x for x in self.calls))

    def test_ambiguous_pane_creation_is_not_retried(self):
        def call(argv, timeout=5):
            if argv[1] == 'new-split':
                raise start.StartError('timeout')
            return self.fake(argv, timeout)
        rc, messages = start.start(self.root, self.config, '/python', seat='alpha', in_cmux=True,
                                   call=call, cache_dir=self.cache)
        self.assertEqual(rc, 1)
        self.assertIn('inspect cmux', messages[-1])

    def test_full_workspace_explains_safe_fallback_without_retry(self):
        self.config.write_text('TOKEN=secret-canary')
        def call(argv, timeout=5):
            if argv[1] == 'new-split':
                self.calls.append(argv)
                with patch('subprocess.run', return_value=SimpleNamespace(
                        returncode=1, stdout='', stderr='Error: no_space: No space for new pane\n')):
                    return start._call(argv)
            return self.fake(argv, timeout)
        rc, messages = start.start(self.root, self.config, '/python', seat='alpha', in_cmux=True,
                                   call=call, cache_dir=self.cache)
        self.assertEqual(rc, 1)
        self.assertEqual(sum(item[1] == 'new-split' for item in self.calls), 1)
        self.assertFalse(any(item[1] in ('new-surface', 'send', 'send-key') for item in self.calls))
        output = '\n'.join(messages)
        self.assertIn('no_space: No space for new pane', output)
        self.assertIn('workspace is full', output)
        self.assertIn('existing relay pane', output)
        self.assertIn('-m alb --config', output)
        self.assertIn('cmux new-surface --type terminal --workspace WORKSPACE_REF --pane PANE_REF', output)
        self.assertNotIn('secret-canary', output)

    def test_split_error_types_are_distinct_and_stderr_is_not_exposed(self):
        import subprocess
        outcomes = [
            (subprocess.TimeoutExpired('secret-canary', 5), 'request timed out'),
            (OSError('secret-canary'), 'program could not be started'),
            (SimpleNamespace(returncode=7, stdout='', stderr='secret-canary'), 'exit 7'),
        ]
        for outcome, expected in outcomes:
            with self.subTest(expected=expected):
                self.calls.clear()
                def call(argv, timeout=5):
                    if argv[1] == 'new-split':
                        self.calls.append(argv)
                        with patch('subprocess.run', side_effect=outcome if isinstance(outcome, Exception) else None,
                                   return_value=outcome if not isinstance(outcome, Exception) else None):
                            return start._call(argv)
                    return self.fake(argv, timeout)
                rc, messages = start.start(self.root, self.config, '/python', seat='alpha', in_cmux=True,
                                           call=call, cache_dir=self.cache)
                self.assertEqual(rc, 1)
                self.assertEqual(sum(item[1] == 'new-split' for item in self.calls), 1)
                self.assertIn(expected, messages[-1])
                self.assertNotIn('secret-canary', '\n'.join(messages))

    def test_created_pane_with_unconfirmed_lock_is_not_success(self):
        rc, messages = start.start(self.root, self.config, '/python', seat='alpha', in_cmux=True,
                                   call=self.fake, observe=lambda _: 'free', cache_dir=self.cache, timeout=0)
        self.assertEqual(rc, 1)
        self.assertIn('could not be confirmed', messages[-1])

    def test_parallel_start_is_refused(self):
        with start.launch_guard(self.cache):
            rc, messages = start.start(self.root, self.config, '/python', seat='alpha', call=self.fake,
                                       cache_dir=self.cache)
        self.assertEqual(rc, 1)
        self.assertIn('in progress', messages[-1])
        self.assertEqual(len(self.calls), 1)

class InstallerHandoff(unittest.TestCase):
    def test_installer_invokes_shared_start_with_mailbox_and_title(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from alb.setup import wizard
        with patch('subprocess.run', return_value=SimpleNamespace(returncode=0, stdout='confirmed', stderr='')) as invoke:
            self.assertEqual(wizard._start_pane('⚠️ alpha relay dont close',
                             "LETTERBOX_DIR='/tmp/my box' /venv/bin/python -I -m alb --start --config /x/config --root /x"), 'confirmed')
        args, kwargs = invoke.call_args
        self.assertIn('--start', args[0])
        self.assertEqual(args[0][-2:], ['--pane-title', '⚠️ alpha relay dont close'])
        self.assertEqual(kwargs['env']['LETTERBOX_DIR'], '/tmp/my box')

    def test_cli_start_calls_resident_with_explicit_paths(self):
        import contextlib
        import io
        from unittest.mock import patch
        from alb import cli
        with tempfile.TemporaryDirectory() as root, \
             patch('alb.setup.wizard._origin_for', return_value='candidate'), \
             patch('alb.setup.wizard._same_installation', return_value=True), \
             patch('alb.setup.wizard._cmux_born', return_value=True), \
             patch('alb.bridge.start.start', return_value=(0, ['health: unknown', 'root lock held'])) as invoke, \
             contextlib.redirect_stdout(io.StringIO()) as out:
            rc = cli.main(['--start', '--root', root, '--config', root + '/bridge.env', '--seat', 'alpha'])
        self.assertEqual(rc, 0)
        self.assertIn('health: unknown', out.getvalue())
        self.assertEqual(invoke.call_args.kwargs['seat'], 'alpha')
        self.assertTrue(invoke.call_args.kwargs['in_cmux'])

    def test_cli_rejects_start_with_another_action(self):
        import contextlib
        import io
        from alb import cli
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(['--start', '--stop', '--root', '/tmp/x', '--config', '/tmp/x/bridge.env'])

@unittest.skipUnless(os.environ.get('ALB_TEST_REAL_CMUX') == '1', 'opt-in real cmux integration')
class RealCmuxPlacement(unittest.TestCase):
    def test_first_workspace_is_one_titled_pane(self):
        import json
        import subprocess
        import uuid
        name = 'alb scratch ' + uuid.uuid4().hex
        self.assertIsNone(start.workspace_ref(name))
        ref = None
        try:
            ref, surface = start.create_pane(name, 'alb scratch relay', 'printf test')
            deadline = start.time.monotonic() + 2
            matches = []
            while start.time.monotonic() < deadline:
                tree = json.loads(start._call(['cmux', '--json', 'tree', '--all']))
                matches = [w for window in tree['windows'] for w in window['workspaces'] if w['ref'] == ref]
                if matches and any(s.get('title') == 'alb scratch relay' for p in matches[0]['panes'] for s in p['surfaces']):
                    break
                start.time.sleep(0.1)
            self.assertEqual(len(matches), 1)
            surfaces = [s for p in matches[0]['panes'] for s in p['surfaces']]
            self.assertEqual(len(surfaces), 1)
            self.assertEqual(surfaces[0]['ref'], surface)
            self.assertEqual(surfaces[0]['title'], 'alb scratch relay')
        finally:
            if not ref:
                for _ in range(10):
                    try:
                        ref = start.workspace_ref(name)
                    except start.StartError:
                        ref = None
                    if ref:
                        break
                    start.time.sleep(0.2)
            if ref:
                subprocess.run(['cmux', 'workspace', 'close', '--workspace', ref, '--force'],
                               capture_output=True, timeout=5, check=True)


if __name__ == '__main__':
    unittest.main()
