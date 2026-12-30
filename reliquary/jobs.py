"""A long job over a vault: a thread of its own, and a state the page polls
(backup.py, care.py)."""
import shutil
import threading
import time


class State:
    """What the page sees of a job; each adds the counters it has."""

    def __init__(self, **more):
        self.running = self.stop = False
        self.done = self.total = 0
        self.error = self.finished = None
        self.__dict__.update(more)

    def snapshot(self):
        return dict(self.__dict__)


class Job:
    """work(state, …) on a thread, one run at a time. It counts in the state
    it got, looks at state.stop where it can be stopped, and what it raises
    is the error the page shows."""

    def __init__(self):
        self.state = self.fresh()
        self.thread = None

    def fresh(self, *args):
        """The state a run with these arguments begins with."""
        return State()

    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def start(self, *args):
        if self.running:
            return False
        self.state = self.fresh(*args)
        self.state.running = True
        self.thread = threading.Thread(target=self._run,
                                       args=(self.state, *args), daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.state.stop = True

    def wait(self, timeout=None):
        if self.thread:
            self.thread.join(timeout)

    def _run(self, state, *args):
        try:
            self.work(state, *args)
        except Exception as exc:  # noqa: BLE001 (shown on the page)
            state.error = str(exc) or exc.__class__.__name__
        finally:
            state.running = False
            state.finished = time.time()


def room_for(need, folder):
    """Stops a job that would fill the disk up."""
    free = shutil.disk_usage(folder).free
    if need > free:
        raise RuntimeError(f"Не хватает места: нужно {need / 2**30:.1f} ГБ, "
                           f"свободно {free / 2**30:.1f} ГБ")
