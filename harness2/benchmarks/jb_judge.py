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

"""JobBench deliverable extraction and scoring through the upstream judge."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from .. import config

_MAX_CHARS_PER_FILE = 200_000


_VISION_EXTS = {"png", "jpg", "jpeg", "gif", "webp"}


_MAX_VISION = 8


_EXTRACT_DRIVER = """\
import importlib.util, json, sys
from pathlib import Path

judge_py, run_dir = sys.argv[1], Path(sys.argv[2])
spec = importlib.util.spec_from_file_location("_jb_judge_extractor", judge_py)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
files = {}
for f in sorted(p for p in run_dir.rglob("*") if p.is_file()):
    rel = str(f.relative_to(run_dir))
    try:
        files[rel] = str(mod.convert_file_to_text(f))
    except Exception as exc:                       # per-file tool failure, recorded in place
        files[rel] = f"(extraction failed: {type(exc).__name__}: {exc})"
print(json.dumps({
    "files": files,
    "flat": str(mod.extract_all_file_contents(run_dir)),
    "images": [str(p) for p in mod.collect_image_paths(run_dir)],
}))
"""


_EXTRACT_CACHE: dict[str, dict] = {}


def _extractor_lacks_deps(got: dict) -> bool:
    """True when judge.py's extractor ran without its optional file readers."""
    return any(
        isinstance(v, str) and v.startswith("[ERROR:") and "not available" in v
        for v in (got.get("files") or {}).values()
    )


_JUDGE_FAILURE_PREFIXES = (
    "opus judge failed",
    "failed after",
    "failed to get judge response",
    "judge raised an exception:",
)


def _has_events(p: Path) -> bool:
    """True when the file holds at least one JSON event line."""
    try:
        with Path(p).open(encoding="utf-8", errors="replace") as fh:
            return any(ln.lstrip().startswith("{") for ln in fh)
    except OSError:
        return False


def _judge_failed(got: dict) -> bool:
    """True when the JUDGE failed (a transport error, or an error-only report), as
    opposed to the run merely scoring badly."""
    err = got.get("error")
    if isinstance(err, str) and err.strip() and not (got.get("rubrics") or got.get("details")):
        return True
    for key in ("overall_reasoning", "reasoning", "error"):
        v = got.get(key)
        if isinstance(v, str) and "judge failed" in v.lower():
            return True
    reasons = (
        (r.get("result") or {}).get("overall_reasoning") or r.get("overall_reasoning")
        for r in (got.get("rubrics") or got.get("details") or [])
        if isinstance(r, dict)
    )
    return any(str(v or "").lower().startswith(_JUDGE_FAILURE_PREFIXES) for v in reasons)


def _parse_details(got: dict) -> dict | None:
    """Weighted total_score / max_score, with a labelled unweighted fallback."""
    try:
        results = [r.get("result") or {} for r in got.get("rubrics") or []]
        n_c = sum(int(r.get("criteria_count") or 0) for r in results)
        n_p = sum(int(r.get("criteria_passed") or 0) for r in results)
        total = float(got.get("total_score") or 0)
        mx = float(got.get("max_score") or 0)
    except (TypeError, ValueError):
        return None
    if not mx:
        if n_c <= 0:
            return None
        return {
            "n_passed": n_p,
            "n_criteria": n_c,
            "all_pass": n_p == n_c,
            "metric": "unweighted-fallback",
        }
    return {
        "n_passed": total,
        "n_criteria": mx,
        "all_pass": bool(n_c > 0 and n_p == n_c),
        "metric": "weighted",
        "criteria_passed": n_p,
        "criteria_count": n_c,
        "judge_model": str(got.get("judge_model") or ""),
    }


class JudgeMixin:
    """Deliverable and score methods of JobBenchAdapter."""

    store: Path
    _dataset_task: Callable[[str], Path]
    delivered: Callable[[Path], bool]

    def _extract(self, run_dir: Path) -> dict:
        """The judge's own extractor in a subprocess; raw text reads as the visible fallback."""
        key = str(Path(run_dir).resolve())
        hit = _EXTRACT_CACHE.get(key)
        if hit is not None:
            return hit
        judge_py = config.jb_repo() / "eval" / "judge.py"
        py = config.JB_JUDGE_PYTHON if config.JB_JUDGE_PYTHON.is_file() else Path(sys.executable)
        got: dict | None = None
        if judge_py.is_file():
            try:
                r = subprocess.run(
                    [str(py), "-c", _EXTRACT_DRIVER, str(judge_py), key],
                    capture_output=True,
                    text=True,
                    timeout=900,
                    env=config.scrub_env(),
                )
                if r.returncode == 0:
                    got = json.loads(r.stdout)
                    if isinstance(got, dict) and _extractor_lacks_deps(got):
                        got = None
            except (subprocess.SubprocessError, OSError, json.JSONDecodeError):
                got = None
        if not isinstance(got, dict) or "files" not in got:
            print(
                f"  [jb] judge extractor unavailable for {key}; serving raw text reads", flush=True
            )
            got = self._raw_extract(Path(run_dir))
        _EXTRACT_CACHE[key] = got
        return got

    @staticmethod
    def _raw_extract(d: Path) -> dict:
        files: dict[str, str] = {}
        parts: list[str] = []
        images: list[str] = []
        for f in sorted(p for p in d.rglob("*") if p.is_file()):
            rel = str(f.relative_to(d))
            if f.suffix.lower().lstrip(".") in _VISION_EXTS:
                images.append(str(f))
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                text = f"(unreadable: {exc})"
            files[rel] = text
            clipped = (
                text
                if len(text) <= _MAX_CHARS_PER_FILE
                else text[:_MAX_CHARS_PER_FILE]
                + f"\n... [Content truncated at {_MAX_CHARS_PER_FILE} characters]"
            )
            parts.append(f"=== FILE: {f.name} ===\n{clipped}\n")
        return {"files": files, "flat": "\n".join(parts), "images": images[:_MAX_VISION]}

    def deliverable_files(self, run_dir: Path) -> dict[str, str]:
        """filename -> extracted text, via the judge's own per-file reader."""
        d = Path(run_dir)
        return dict(self._extract(d)["files"]) if d.is_dir() else {}

    def deliverable_images(self, run_dir: Path) -> list[Path]:
        d = Path(run_dir)
        return [Path(p) for p in self._extract(d)["images"]] if d.is_dir() else []

    def deliverable_text(self, run_dir: Path) -> str:
        """The deliverable CONTENTS (the judge's flat rendering), not just the names."""
        d = Path(run_dir)
        return str(self._extract(d)["flat"]) if d.is_dir() else ""

    def _details_candidates(self, task_id: str, label: str) -> tuple[Path | None, Path]:
        """(reporting judge, configured judge) detail files, in serving order."""
        er = self.store / task_id / "eval_result"
        safe = config.JB_JUDGE_MODEL.split("/")[-1].replace(".", "-")
        pattern = config.JB_REPORTING_JUDGE_DETAILS
        reporting = (er / pattern.format(label=label)) if pattern else None
        return (reporting, er / f"eval_{label}" / f"{safe}_judge.json")

    def _read_details(self, details: Path) -> dict | None:
        if not details.is_file():
            return None
        try:
            got = json.loads(details.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(got, dict):
            return None
        if _judge_failed(got):
            q = details.with_name(details.name + ".judge_failed")
            try:
                os.replace(details, q)
            except OSError as exc:
                print(
                    f"  [jb] could not quarantine judge-failed details {details}: {exc}", flush=True
                )
            return None
        rubrics, tc = got.get("rubrics"), got.get("total_count")
        if isinstance(rubrics, list) and isinstance(tc, int) and tc > 0 and len(rubrics) < tc:
            print(
                f"  [jb] partial judge details ({len(rubrics)}/{tc} rubrics) at {details}; "
                f"not served, judge will resume",
                flush=True,
            )
            return None
        return got

    def _no_output_score(self, task_id: str) -> dict | None:
        """A run that delivered nothing is a real zero, built from the rubric weights."""
        rp = self._dataset_task(task_id) / "RUBRICS.json"
        try:
            rubrics = json.loads(rp.read_text(encoding="utf-8")).get("rubrics") or []
        except (OSError, json.JSONDecodeError, AttributeError):
            return None
        mx, n_c = 0.0, 0
        for r in rubrics:
            if not isinstance(r, dict):
                continue
            mx += float(r.get("weight") or 0)
            crit = r.get("criterion", [])
            n_c += 1 if isinstance(crit, str) else len(list(crit))
        if not mx:
            return None
        return {
            "n_passed": 0.0,
            "n_criteria": mx,
            "all_pass": False,
            "metric": "weighted",
            "criteria_passed": 0,
            "criteria_count": n_c,
            "no_output": True,
        }

    def _run_judge(self, task_id: str, label: str, run_dir: Path) -> bool:
        """Invoke the upstream judge CLI in a subprocess; False on any failure."""
        judge_py = config.jb_repo() / "eval" / "judge.py"
        rubrics = self._dataset_task(task_id) / "RUBRICS.json"
        for need, what in ((judge_py, "upstream judge"), (rubrics, "task rubrics")):
            if not need.is_file():
                print(f"  [jb] {what} missing ({need}); judge not run", flush=True)
                return False
        py = config.JB_JUDGE_PYTHON
        if not py.is_file():
            print(
                f"  [jb] judge interpreter missing ({py}); run scripts/setup_benchmark.py jb "
                f"to a python with pandas/openpyxl/python-docx/mammoth/pdfplumber -- judge "
                f"not run (None, never 0)",
                flush=True,
            )
            return False
        api_base = config.JB_JUDGE_API_BASE
        try:
            token = (
                config.JB_JUDGE_API_KEY
                or subprocess.run(
                    ["gcloud", "auth", "application-default", "print-access-token"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                ).stdout.strip()
            )
        except (subprocess.SubprocessError, OSError):
            token = ""
        if not token:
            print(
                "  [jb] no Vertex access token (gcloud auth print-access-token); judge not run",
                flush=True,
            )
            return False
        _reporting, own = self._details_candidates(task_id, label)
        own.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(py),
            str(judge_py),
            "--output-dir",
            str(run_dir),
            "--rubrics-file",
            str(rubrics),
            "--details-file",
            str(own),
            "--judge-model",
            config.JB_JUDGE_MODEL,
            "--api-base",
            api_base,
            "--max-workers",
            "8",
            "--max-retries",
            "3",
            "--timeout-per-rubric",
            "240",
            "--evaluated-model",
            label,
        ]
        env = {
            **config.scrub_env(),
            "JUDGE_API_KEY": token,
            "JUDGE_REASONING_EFFORT": config.JB_JUDGE_REASONING_EFFORT,
            "VERTEXAI_LOCATION": config.VERTEX_REGION,
        }
        try:
            r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=1800)
        except (subprocess.SubprocessError, OSError) as exc:
            print(f"  [jb] judge subprocess failed for {label}: {exc}", flush=True)
            return False
        if r.returncode != 0:
            print(f"  [jb] judge exited {r.returncode} for {label}: {r.stderr[-300:]}", flush=True)
            return False
        return True

    def score(self, run_dir: Path, task_id: str) -> dict | None:
        """Judge one run. None means the judge FAILED, which is not a zero."""
        run_dir = Path(run_dir)
        label = run_dir.name
        reporting, own = self._details_candidates(task_id, label)
        for details in (reporting, own):
            if details is None:
                continue
            got = self._read_details(details)
            if got is not None:
                return _parse_details(got)
        if not self.delivered(run_dir):
            return self._no_output_score(task_id)
        if not self._run_judge(task_id, label, run_dir):
            return None
        got = self._read_details(own)
        return _parse_details(got) if got is not None else None
