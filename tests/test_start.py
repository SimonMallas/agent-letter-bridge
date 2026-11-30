"""Start safety uses throwaway roots; it never polls a platform."""
import os
from pathlib import Path
import tempfile
import unittest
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


if __name__ == '__main__':
    unittest.main()
