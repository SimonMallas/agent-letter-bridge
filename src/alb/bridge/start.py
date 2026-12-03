"""Safe observations and cmux placement for starting a resident bridge."""
import contextlib
import errno
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import time


def lock_state(root):
    """Return free, held, or unknown without changing the Bridge lock.

    A held lock, not a heartbeat or recorded PID, forbids another poller.
    Unreadable or unsafe lock paths are unknown and must never authorize one.
    """
    path = Path(root) / 'bridge.lock'
    try:
        fd = os.open(path, os.O_RDWR | os.O_NONBLOCK | getattr(os, 'O_NOFOLLOW', 0))
    except FileNotFoundError:
        return 'free' if Path(root).is_dir() else 'unknown'
    except OSError:
        return 'unknown'
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return 'unknown'
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            return 'held' if exc.errno in (errno.EAGAIN, errno.EACCES) else 'unknown'
        fcntl.flock(fd, fcntl.LOCK_UN)
        return 'free'
    finally:
        os.close(fd)

DEFAULT_WORKSPACE = '⚠️ relays dont close'
DEFAULT_COLOR = 'Red'


class StartError(Exception):
    """A start could not be safely confirmed."""

    def __init__(self, message, kind=None):
        super().__init__(message)
        self.kind = kind


def _call(argv, timeout=5):
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise StartError('request timed out', kind='timeout') from exc
    except OSError as exc:
        raise StartError('program could not be started', kind='spawn') from exc
    if result.returncode:
        # Surface only a known cmux error code and fixed wording. Arbitrary
        # stderr may include command lines, environment values or secrets.
        if argv[0] == 'cmux' and (result.stderr or '').strip() == 'Error: no_space: No space for new pane':
            raise StartError('no_space: No space for new pane', kind='no_space')
        raise StartError(f'request refused (exit {result.returncode}; details withheld)', kind='refused')
    return result.stdout.strip()


def health(executable, root, call=_call):
    """Observe the same public health command used by other consumers."""
    try:
        data = json.loads(call([executable, '-I', '-m', 'alb', '--health', '--json', '--root', str(root)]))
        if data.get('schema') != 'alb.health.v1' or data.get('state') not in ('running', 'down', 'not_installed', 'unknown'):
            raise ValueError('unexpected health output')
        age = data.get('heartbeat_age_seconds')
        if age is not None and (type(age) is not int or age < 0):
            raise ValueError('invalid heartbeat age')
        return data['state'], age
    except (StartError, ValueError, TypeError, AttributeError):
        return 'unknown', None


def workspace_ref(name, call=_call):
    """Look in all windows; ambiguous or unreadable is not absence."""
    try:
        tree = json.loads(call(['cmux', '--json', 'tree', '--all']))
        windows = tree['windows']
        if not isinstance(windows, list):
            raise ValueError('invalid windows')
        found = []
        for window in windows:
            workspaces = window['workspaces']
            if not isinstance(workspaces, list):
                raise ValueError('invalid workspaces')
            for workspace in workspaces:
                if workspace['title'] == name:
                    ref = workspace['ref']
                    if not re.fullmatch(r'workspace:[0-9]+', ref):
                        raise ValueError('invalid workspace reference')
                    found.append(ref)
        if len(found) > 1:
            raise StartError('more than one workspace has the requested name')
        return found[0] if found else None
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise StartError('cannot inspect cmux workspaces') from exc


def created_ref(output, kind):
    match = re.search(r'(?<![A-Za-z0-9_])' + kind + r':[0-9]+(?![0-9])', output)
    if not match:
        raise StartError(f'cmux did not report the new {kind}; check before retrying')
    return match.group(0)


def initial_surface(workspace, call=_call, sleep=time.sleep, attempts=10):
    """Wait briefly for a newly created workspace, but never guess at ambiguity."""
    for attempt in range(attempts):
        try:
            tree = json.loads(call(['cmux', '--json', 'tree', '--all']))
            matches = [w for window in tree['windows'] for w in window['workspaces']
                       if w['ref'] == workspace]
            if len(matches) > 1:
                raise ValueError('ambiguous workspace')
            surfaces = [s['ref'] for w in matches for p in w['panes'] for s in p['surfaces']]
            if len(surfaces) > 1:
                raise ValueError('ambiguous initial surface')
            if surfaces:
                if not re.fullmatch(r'surface:[0-9]+', surfaces[0]):
                    raise ValueError('invalid initial surface')
                return surfaces[0]
        except (StartError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise StartError('workspace was created but its pane cannot be identified; inspect it before retrying') from exc
        if attempt + 1 < attempts:
            sleep(0.2)
    raise StartError('workspace was created but its pane cannot be identified; inspect it before retrying')


def create_pane(workspace, title, command, color=DEFAULT_COLOR, call=_call):
    """Place one pane; report uncertain side effects rather than retrying."""
    ref = workspace_ref(workspace, call)
    if ref is None:
        try:
            output = call(['cmux', 'new-workspace', '--name', workspace, '--command', command, '--focus', 'false'])
        except StartError as exc:
            raise StartError('workspace creation was not confirmed; inspect cmux before retrying') from exc
        ref = created_ref(output, 'workspace')
        try:
            call(['cmux', 'workspace-action', '--action', 'set-color', '--workspace', ref, '--color', color])
        except StartError as exc:
            raise StartError('workspace was created but its color could not be set; inspect it before retrying') from exc
        try:
            surface = created_ref(output, 'surface')
        except StartError:
            surface = initial_surface(ref, call)
    else:
        try:
            output = call(['cmux', 'new-split', 'down', '--workspace', ref, '--command', command, '--focus', 'false'])
        except StartError as exc:
            raise StartError(f'pane creation was not confirmed ({exc}); inspect cmux and the root lock before retrying',
                             kind=exc.kind) from exc
        surface = created_ref(output, 'surface')
    try:
        call(['cmux', 'rename-tab', '--workspace', ref, '--surface', surface, '--title', title])
    except StartError as exc:
        raise StartError('bridge pane was created but could not be titled; check it before retrying') from exc
    return ref, surface


def _safe_text(value, label):
    if not value or len(value) > 160 or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise StartError(f'invalid {label}')
    return value


def poll_command(executable, root, config, mail_root=None, environ=None):
    """A shell-safe command for THIS interpreter, with no token in the command."""
    env = os.environ if environ is None else environ
    argv = [executable, '-I', '-m', 'alb', '--config', str(config), '--root', str(root)]
    if mail_root:
        argv += ['--mail-root', str(Path(mail_root).expanduser().absolute())]
    command = shlex.join(argv)
    if env.get('LETTERBOX_DIR'):
        directory = str(Path(env['LETTERBOX_DIR']).expanduser().absolute())
        command = 'LETTERBOX_DIR=' + shlex.quote(directory) + ' ' + command
    return command


def _start(root, config, executable, *, seat, mail_root=None,
          workspace=DEFAULT_WORKSPACE, title=None, color=DEFAULT_COLOR,
          in_cmux=False, call=_call, observe=lock_state, clock=time.monotonic,
          sleep=time.sleep, timeout=10, observed_health=None):
    """Return truthful messages and status; never stop a running holder."""
    root = Path(root).expanduser().absolute()
    config = Path(config).expanduser().absolute()
    seat = _safe_text(seat, 'seat name')
    workspace = _safe_text(workspace, 'workspace name')
    if workspace == 'Agent Grid':
        raise StartError('the agent workspace cannot be used for a relay')
    title = _safe_text(title or f'⚠️ {seat} relay dont close', 'pane title')
    color = _safe_text(color, 'workspace color')
    state, age = observed_health if observed_health is not None else health(executable, root, call)
    messages = [f'health: {state}' + (f' (heartbeat {age}s ago)' if age is not None else '')]
    holder = observe(root)
    if holder == 'held':
        messages.append('The root lock is already held; nothing started.')
        return 0, messages
    if holder != 'free':
        messages.append('Cannot determine whether this root is in use; nothing started.')
        return 1, messages
    if not config.is_file():
        messages.append('The configured bridge file is unavailable; nothing started.')
        return 1, messages
    command = poll_command(executable, root, config, mail_root)
    if not in_cmux:
        messages.append('Run this command in a terminal your doorbell supports, and leave it open:')
        messages.append(command)
        return 0, messages
    try:
        ref, surface = create_pane(workspace, title, command, color, call)
    except StartError as exc:
        messages.append(str(exc))
        if exc.kind == 'no_space':
            messages.append('The workspace is full. Close an idle pane there, or run this foreground command in the existing relay pane:')
            messages.append(command)
            messages.append('Alternatively, after checking the target workspace and pane, replace WORKSPACE_REF and PANE_REF below to create a separate terminal tab:')
            messages.append('cmux new-surface --type terminal --workspace WORKSPACE_REF --pane PANE_REF --command '
                            + shlex.quote(command) + ' --focus false')
        return 1, messages
    deadline = clock() + timeout
    while clock() < deadline:
        observed = observe(root)
        if observed == 'held':
            sleep(0.5)
            if observe(root) == 'held':
                messages.append(f'The root lock remained held after creating {surface} in {ref}; keep that pane open.')
                return 0, messages
        elif observed == 'unknown':
            break
        sleep(0.1)
    messages.append(f'Created {surface} in {ref}, but a running bridge could not be confirmed; inspect it before retrying.')
    return 1, messages


@contextlib.contextmanager
def launch_guard(cache_dir=None):
    """Serialize workspace creation and starts across roots for this user."""
    directory = Path(cache_dir) if cache_dir else Path.home() / '.cache' / 'agent-letter-bridge'
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise StartError('start coordination directory is unsafe')
        fd = os.open(directory / 'start.lock', os.O_RDWR | os.O_CREAT | os.O_NONBLOCK | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise StartError('start coordination lock is unsafe')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise StartError('another start is in progress; check before retrying') from exc
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
    except OSError as exc:
        raise StartError('cannot safely coordinate the start') from exc


def start(*args, cache_dir=None, **kwargs):
    state, age = health(args[2], Path(args[0]).expanduser().absolute(), kwargs.get('call', _call))
    summary = f'health: {state}' + (f' (heartbeat {age}s ago)' if age is not None else '')
    try:
        with launch_guard(cache_dir):
            return _start(*args, observed_health=(state, age), **kwargs)
    except StartError as exc:
        return 1, [summary, str(exc)]
