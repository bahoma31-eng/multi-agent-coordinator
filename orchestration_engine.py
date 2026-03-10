"""
Autonomous Orchestration Engine
================================
A self-operating management system that acts as a central "master mind" with
decision-making authority, dynamic tool generation, and programmatic resource
management.

The engine does NOT execute tasks directly.  Instead it engineers specialised
temporary agents for every sub-task, runs them in isolated processes, collects
their results, and then cleans up all ephemeral artefacts.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
)
logger = logging.getLogger("orchestration_engine")


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class SubTask:
    """Represents a single unit of work extracted from a complex request."""

    id: str
    name: str
    description: str
    prompt: str
    dependencies: list[str] = field(default_factory=list)
    timeout: int = 60  # seconds


@dataclass
class AgentResult:
    """Result produced by an ephemeral agent after completing its sub-task."""

    sub_task_id: str
    success: bool
    output: Any = None
    error: str | None = None
    duration: float = 0.0
    retries: int = 0


# ---------------------------------------------------------------------------
# Sub-task analysis
# ---------------------------------------------------------------------------


class SubTaskAnalyzer:
    """Decomposes a complex request into a list of :class:`SubTask` objects.

    In a production system this component would call an LLM.  Here we provide
    a rule-based reference implementation so the engine works without any
    external API key while still demonstrating the full pipeline.
    """

    def analyze(self, request: str) -> list[SubTask]:
        """Return a list of sub-tasks derived from *request*."""
        # Each line that starts with a recognisable verb becomes its own task.
        tasks: list[SubTask] = []
        lines = [l.strip() for l in request.strip().splitlines() if l.strip()]
        if not lines:
            return []

        for i, line in enumerate(lines):
            task_id = f"task_{i + 1}"
            tasks.append(
                SubTask(
                    id=task_id,
                    name=f"Sub-task {i + 1}",
                    description=line,
                    prompt=self._build_prompt(line),
                )
            )

        logger.info("Decomposed request into %d sub-task(s).", len(tasks))
        return tasks

    @staticmethod
    def _build_prompt(description: str) -> str:
        return (
            f"You are a specialised AI agent.  Your sole responsibility is:\n"
            f"  {description}\n\n"
            f"Complete this task and write your result as a JSON object to "
            f"stdout with at least the keys 'status' and 'result'."
        )


# ---------------------------------------------------------------------------
# Agent builder
# ---------------------------------------------------------------------------

_AGENT_TEMPLATE = textwrap.dedent(
    """\
    # Auto-generated temporary agent – managed by the Autonomous Orchestration Engine.
    # Task ID : {task_id}
    # Task    : {task_name}
    import json, sys, os, time

    PROMPT = {prompt_repr}

    def run():
        # ----------------------------------------------------------------
        # Replace this stub with a real LLM call when an API key is
        # available.  The engine expects a JSON object on stdout that
        # includes at least "status" and "result".
        # ----------------------------------------------------------------
        result = {{
            "status": "completed",
            "task_id": {task_id_repr},
            "task_name": {task_name_repr},
            "result": f"Agent executed successfully for: {{PROMPT[:80]}}...",
            "timestamp": time.time(),
        }}
        print(json.dumps(result))

    if __name__ == "__main__":
        run()
    """
)


class AgentBuilder:
    """Generates self-contained Python scripts for each :class:`SubTask`."""

    def __init__(self, work_dir: Path) -> None:
        self.work_dir = work_dir
        self.work_dir.mkdir(parents=True, exist_ok=True)

    def build(self, sub_task: SubTask) -> Path:
        """Write a temporary agent script and return its :class:`Path`."""
        script_name = f"agent_{sub_task.id}_{uuid.uuid4().hex[:8]}.py"
        script_path = self.work_dir / script_name

        code = _AGENT_TEMPLATE.format(
            task_id=sub_task.id,
            task_name=sub_task.name,
            prompt_repr=repr(sub_task.prompt),
            task_id_repr=repr(sub_task.id),
            task_name_repr=repr(sub_task.name),
        )
        script_path.write_text(code, encoding="utf-8")
        logger.info("Built agent script: %s", script_path.name)
        return script_path


# ---------------------------------------------------------------------------
# Agent runner
# ---------------------------------------------------------------------------


class AgentRunner:
    """Executes agent scripts in isolated sub-processes and collects results."""

    MAX_RETRIES = 2

    def run(self, script_path: Path, sub_task: SubTask) -> AgentResult:
        """Run *script_path* and return an :class:`AgentResult`."""
        last_error: str | None = None

        for attempt in range(self.MAX_RETRIES + 1):
            start = time.monotonic()
            try:
                proc = subprocess.run(
                    [sys.executable, str(script_path)],
                    capture_output=True,
                    text=True,
                    timeout=sub_task.timeout,
                )
                duration = time.monotonic() - start

                if proc.returncode != 0:
                    last_error = (
                        f"Non-zero exit code {proc.returncode}. "
                        f"stderr: {proc.stderr.strip()}"
                    )
                    logger.warning(
                        "Agent %s exited with code %d (attempt %d/%d).",
                        sub_task.id,
                        proc.returncode,
                        attempt + 1,
                        self.MAX_RETRIES + 1,
                    )
                    continue

                output = self._parse_output(proc.stdout)
                logger.info(
                    "Agent %s completed in %.2fs (attempt %d).",
                    sub_task.id,
                    duration,
                    attempt + 1,
                )
                return AgentResult(
                    sub_task_id=sub_task.id,
                    success=True,
                    output=output,
                    duration=duration,
                    retries=attempt,
                )

            except subprocess.TimeoutExpired:
                duration = time.monotonic() - start
                last_error = f"Timed out after {sub_task.timeout}s"
                logger.warning(
                    "Agent %s timed out (attempt %d/%d).",
                    sub_task.id,
                    attempt + 1,
                    self.MAX_RETRIES + 1,
                )
            except (OSError, ValueError) as exc:
                duration = time.monotonic() - start
                last_error = str(exc)
                logger.error(
                    "OS/value error running agent %s (attempt %d): %s",
                    sub_task.id,
                    attempt + 1,
                    exc,
                )

        # All retries exhausted
        return AgentResult(
            sub_task_id=sub_task.id,
            success=False,
            error=last_error,
            retries=self.MAX_RETRIES,
        )

    @staticmethod
    def _parse_output(raw: str) -> Any:
        """Try to deserialise JSON; fall back to the raw string."""
        raw = raw.strip()
        if not raw:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw


# ---------------------------------------------------------------------------
# Performance monitor / report collector
# ---------------------------------------------------------------------------


class PerformanceMonitor:
    """Aggregates :class:`AgentResult` objects into structured reports."""

    def __init__(self) -> None:
        self._results: list[AgentResult] = []

    def record(self, result: AgentResult) -> None:
        self._results.append(result)

    def build_report(self, request_summary: str) -> dict[str, Any]:
        successful = [r for r in self._results if r.success]
        failed = [r for r in self._results if not r.success]
        total_duration = sum(r.duration for r in self._results)

        report = {
            "request_summary": request_summary,
            "total_tasks": len(self._results),
            "successful": len(successful),
            "failed": len(failed),
            "total_duration_seconds": round(total_duration, 4),
            "tasks": [
                {
                    "sub_task_id": r.sub_task_id,
                    "success": r.success,
                    "retries": r.retries,
                    "duration_seconds": round(r.duration, 4),
                    "output": r.output,
                    "error": r.error,
                }
                for r in self._results
            ],
        }
        return report

    def to_json(self, request_summary: str, indent: int = 2) -> str:
        return json.dumps(self.build_report(request_summary), indent=indent, ensure_ascii=False)

    def to_text(self, request_summary: str) -> str:
        report = self.build_report(request_summary)
        lines = [
            "=" * 60,
            "  ORCHESTRATION ENGINE – FINAL REPORT",
            "=" * 60,
            f"Request : {report['request_summary']}",
            f"Tasks   : {report['total_tasks']}  "
            f"(✓ {report['successful']} / ✗ {report['failed']})",
            f"Duration: {report['total_duration_seconds']}s",
            "-" * 60,
        ]
        for task in report["tasks"]:
            status = "✓ OK  " if task["success"] else "✗ FAIL"
            lines.append(
                f"  [{status}] {task['sub_task_id']}  "
                f"({task['duration_seconds']:.2f}s, "
                f"{task['retries']} retr.)"
            )
            if task["error"]:
                lines.append(f"         ERROR: {task['error']}")
        lines.append("=" * 60)
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------


class Cleaner:
    """Removes temporary agent scripts after they have been executed."""

    def __init__(self, work_dir: Path) -> None:
        self.work_dir = work_dir
        self._registered: list[Path] = []

    def register(self, path: Path) -> None:
        self._registered.append(path)

    def cleanup(self) -> None:
        removed = 0
        for path in self._registered:
            try:
                if path.exists():
                    path.unlink()
                    removed += 1
                    logger.debug("Removed temporary script: %s", path.name)
            except OSError as exc:
                logger.warning("Could not remove %s: %s", path, exc)
        logger.info("Cleanup complete – removed %d temporary file(s).", removed)
        self._registered.clear()

        # Remove work directory if it is now empty
        try:
            if self.work_dir.exists() and not any(self.work_dir.iterdir()):
                self.work_dir.rmdir()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Orchestration Engine (public API)
# ---------------------------------------------------------------------------


class OrchestrationEngine:
    """Central Autonomous Orchestration Engine.

    Usage::

        engine = OrchestrationEngine()
        report = engine.orchestrate("Step 1: fetch data\\nStep 2: analyse data")
        print(report["text"])
    """

    def __init__(self, work_dir: Path | str | None = None) -> None:
        if work_dir is None:
            work_dir = Path(tempfile.mkdtemp(prefix="orch_agents_"))
        self._work_dir = Path(work_dir)

        self._analyzer = SubTaskAnalyzer()
        self._builder = AgentBuilder(self._work_dir)
        self._runner = AgentRunner()
        self._monitor = PerformanceMonitor()
        self._cleaner = Cleaner(self._work_dir)

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def orchestrate(self, request: str) -> dict[str, Any]:
        """Run the full orchestration pipeline for *request*.

        Returns a dict with keys:

        * ``"json_report"`` – machine-readable JSON string
        * ``"text_report"`` – human-readable summary
        * ``"report"``      – raw report dict
        """
        logger.info("=== Orchestration started ===")
        start = time.monotonic()

        sub_tasks = self._analyzer.analyze(request)
        if not sub_tasks:
            logger.warning("No sub-tasks found in the request.")
            return self._empty_result(request)

        for sub_task in sub_tasks:
            script_path = self._builder.build(sub_task)
            self._cleaner.register(script_path)
            result = self._runner.run(script_path, sub_task)
            self._monitor.record(result)

        summary = request.splitlines()[0][:80] if request else "(empty)"
        report = self._monitor.build_report(summary)
        json_report = json.dumps(report, indent=2, ensure_ascii=False)
        text_report = self._monitor.to_text(summary)

        elapsed = time.monotonic() - start
        logger.info(
            "=== Orchestration finished in %.2fs – %d task(s) completed. ===",
            elapsed,
            len(sub_tasks),
        )

        self._cleaner.cleanup()

        return {
            "report": report,
            "json_report": json_report,
            "text_report": text_report,
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _empty_result(request: str) -> dict[str, Any]:
        report: dict[str, Any] = {
            "request_summary": request[:80],
            "total_tasks": 0,
            "successful": 0,
            "failed": 0,
            "total_duration_seconds": 0,
            "tasks": [],
        }
        return {
            "report": report,
            "json_report": json.dumps(report, indent=2, ensure_ascii=False),
            "text_report": "No sub-tasks were generated for the given request.",
        }


# ---------------------------------------------------------------------------
# CLI entry-point
# ---------------------------------------------------------------------------


def _cli() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Autonomous Orchestration Engine – run a multi-agent pipeline."
    )
    parser.add_argument(
        "request",
        nargs="?",
        help="The complex request to orchestrate (or omit to read from stdin).",
    )
    parser.add_argument(
        "--work-dir",
        default=None,
        help="Directory used for temporary agent scripts (default: auto temp dir).",
    )
    parser.add_argument(
        "--output",
        choices=["json", "text", "both"],
        default="both",
        help="Output format for the final report.",
    )
    args = parser.parse_args()

    if args.request:
        request = args.request
    else:
        request = sys.stdin.read()

    engine = OrchestrationEngine(work_dir=args.work_dir)
    result = engine.orchestrate(request)

    if args.output in ("json", "both"):
        print(result["json_report"])
    if args.output in ("text", "both"):
        print(result["text_report"])


if __name__ == "__main__":
    _cli()
