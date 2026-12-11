# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

_BATCH = """\
import os
import signal
import subprocess
import sys
from pathlib import Path

child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
signal.signal(signal.SIGTERM, lambda *_: None)
here = Path.cwd()
(here / "ready.tmp").write_text(f"{os.getpid()} {child.pid}")
(here / "ready.tmp").replace(here / "ready")
child.wait()
"""

_DRIVER = """\
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch
from harness2.benchmarks import workbuddy as wb

root = Path(sys.argv[1])
jobs = root / "configs" / "jobs"
jobs.mkdir(parents=True)
launch = subprocess.Popen
started = []

def record(*args, **kwargs):
    proc = launch(*args, **kwargs)
    started.append(proc)
    communicate = proc.communicate

    def wait(*wait_args, **wait_kwargs):
        (root / "waiting").touch()
        return communicate(*wait_args, **wait_kwargs)

    proc.communicate = wait
    return proc

env = {"PATH": str(root) + os.pathsep + os.defpath}
with patch.object(wb.config, "wb_repo", return_value=root), \\
     patch.object(wb.config, "scrub_env", return_value=env), \\
     patch.object(wb.subprocess, "Popen", side_effect=record):
    try:
        wb.run_batch(wb.SUBSETS["office"], "oc", root / "rollouts",
                     "fixture", ["task-1"], None, 1, done=lambda _: False, timeout_s=30)
    except KeyboardInterrupt:
        if started[0].poll() is None:
            sys.exit("Harbor runner survived the interrupt")
        if list(jobs.glob("*.yaml")):
            sys.exit("temporary job definition survived the interrupt")
        sys.exit(0)
sys.exit("KeyboardInterrupt was not propagated")
"""


def _running(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except FileNotFoundError:
        return False


@unittest.skipUnless(sys.platform == "linux", "checks Linux process groups")
class WorkBuddyInterruptTests(unittest.TestCase):
    def test_interrupt_stops_harbor_batch_and_reaps_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            uv = root / "uv"
            uv.write_text(f"#!{sys.executable}\n" + _BATCH, encoding="utf-8")
            uv.chmod(0o755)
            ready = root / "ready"
            waiting = root / "waiting"
            runner_pid = None
            driver = subprocess.Popen(
                [sys.executable, "-c", _DRIVER, tmp],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                deadline = time.monotonic() + 10
                while not (ready.exists() and waiting.exists()) and time.monotonic() < deadline:
                    self.assertIsNone(driver.poll(), "driver exited before Harbor started")
                    time.sleep(0.01)
                self.assertTrue(ready.exists(), "Harbor did not start")
                self.assertTrue(waiting.exists(), "driver did not enter the Harbor wait")
                runner_pid, child_pid = map(int, ready.read_text().split())
                os.kill(driver.pid, signal.SIGINT)
                stdout, stderr = driver.communicate(timeout=15)
                self.assertEqual(driver.returncode, 0, stdout + stderr)
                self.assertFalse(_running(runner_pid), "Harbor runner survived")
                self.assertFalse(_running(child_pid), "Harbor trial survived")
            finally:
                if runner_pid is not None:
                    try:
                        os.killpg(runner_pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                if driver.poll() is None:
                    driver.kill()
                driver.communicate()
