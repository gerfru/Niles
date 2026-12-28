"""Live pytest counts for the full local run, separate from private logs."""

import os
import subprocess
import time


def run_pytest(args, *, cwd, env, log):
    # pytest captures stdout and stderr. Keep a separate channel for counts only.
    with os.fdopen(os.dup(2), "w") as stream:
        fd = stream.fileno()
        return subprocess.run(  # noqa: S603 - fixed local pytest invocation
            [*args, "-p", "evaluation.progress"],
            cwd=cwd,
            env=dict(env, NILES_PROGRESS_FD=str(fd)),
            pass_fds=(fd,),
            stdout=log,
            stderr=subprocess.STDOUT,
        ).returncode


def pytest_collection_finish(session):
    if session.items:
        session.config.pluginmanager.register(Progress(len(session.items), int(os.environ["NILES_PROGRESS_FD"])))


class Progress:
    def __init__(self, total, fd):
        self.total = total
        self.fd = fd
        self.done = 0
        self.start = time.monotonic()
        self.show(self.start)

    def pytest_runtest_logfinish(self):
        self.done += 1
        now = time.monotonic()
        if self.done == self.total or os.isatty(self.fd) or now - self.last >= 10:
            self.show(now)

    def show(self, now):
        self.last = now
        minutes, seconds = divmod(int(now - self.start), 60)
        end = "\r" if self.done < self.total and os.isatty(self.fd) else "\n"
        text = f"Tests: {self.done}/{self.total} ({100 * self.done // self.total} %) · {minutes:02}:{seconds:02}"
        os.write(self.fd, (text + end).encode())
