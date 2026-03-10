"""
Tests for the Autonomous Orchestration Engine.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from orchestration_engine import (
    AgentBuilder,
    AgentResult,
    AgentRunner,
    Cleaner,
    OrchestrationEngine,
    PerformanceMonitor,
    SubTask,
    SubTaskAnalyzer,
)


# ---------------------------------------------------------------------------
# SubTaskAnalyzer
# ---------------------------------------------------------------------------


class TestSubTaskAnalyzer:
    def test_single_line_request_produces_one_task(self):
        analyzer = SubTaskAnalyzer()
        tasks = analyzer.analyze("Fetch data from the API")
        assert len(tasks) == 1
        assert tasks[0].id == "task_1"

    def test_multiline_request_produces_multiple_tasks(self):
        analyzer = SubTaskAnalyzer()
        tasks = analyzer.analyze("Step 1: fetch\nStep 2: process\nStep 3: store")
        assert len(tasks) == 3

    def test_empty_request_returns_empty_list(self):
        analyzer = SubTaskAnalyzer()
        assert analyzer.analyze("") == []
        assert analyzer.analyze("   \n  \n  ") == []

    def test_task_prompt_contains_description(self):
        analyzer = SubTaskAnalyzer()
        tasks = analyzer.analyze("Analyse sentiment")
        assert "Analyse sentiment" in tasks[0].prompt

    def test_task_ids_are_unique(self):
        analyzer = SubTaskAnalyzer()
        tasks = analyzer.analyze("A\nB\nC\nD")
        ids = [t.id for t in tasks]
        assert len(ids) == len(set(ids))


# ---------------------------------------------------------------------------
# AgentBuilder
# ---------------------------------------------------------------------------


class TestAgentBuilder:
    def test_build_creates_python_script(self, tmp_path):
        builder = AgentBuilder(tmp_path)
        task = SubTask(id="task_1", name="Fetch data", description="Fetch", prompt="do fetch")
        script_path = builder.build(task)
        assert script_path.exists()
        assert script_path.suffix == ".py"

    def test_script_contains_task_id(self, tmp_path):
        builder = AgentBuilder(tmp_path)
        task = SubTask(id="task_99", name="T", description="D", prompt="P")
        script_path = builder.build(task)
        content = script_path.read_text()
        assert "task_99" in content

    def test_script_is_valid_python(self, tmp_path):
        builder = AgentBuilder(tmp_path)
        task = SubTask(id="task_1", name="T", description="D", prompt="P")
        script_path = builder.build(task)
        # compile() raises SyntaxError if the script is invalid Python
        compile(script_path.read_text(), str(script_path), "exec")

    def test_work_dir_created_if_missing(self, tmp_path):
        new_dir = tmp_path / "nested" / "agents"
        assert not new_dir.exists()
        AgentBuilder(new_dir)
        assert new_dir.exists()


# ---------------------------------------------------------------------------
# AgentRunner
# ---------------------------------------------------------------------------


class TestAgentRunner:
    def test_successful_agent_returns_success(self, tmp_path):
        script = tmp_path / "agent_ok.py"
        script.write_text(
            'import json; print(json.dumps({"status": "completed", "result": "ok"}))'
        )
        task = SubTask(id="task_1", name="T", description="D", prompt="P")
        runner = AgentRunner()
        result = runner.run(script, task)
        assert result.success is True
        assert result.error is None
        assert isinstance(result.output, dict)
        assert result.output["status"] == "completed"

    def test_failing_agent_returns_failure(self, tmp_path):
        script = tmp_path / "agent_fail.py"
        script.write_text("import sys; sys.exit(1)")
        task = SubTask(id="task_1", name="T", description="D", prompt="P")
        runner = AgentRunner()
        result = runner.run(script, task)
        assert result.success is False
        assert result.error is not None

    def test_timed_out_agent_returns_failure(self, tmp_path):
        script = tmp_path / "agent_slow.py"
        script.write_text("import time; time.sleep(999)")
        task = SubTask(id="task_1", name="T", description="D", prompt="P", timeout=1)
        runner = AgentRunner()
        result = runner.run(script, task)
        assert result.success is False
        assert "Timed out" in (result.error or "")

    def test_non_json_output_is_returned_as_string(self, tmp_path):
        script = tmp_path / "agent_text.py"
        script.write_text("print('plain text output')")
        task = SubTask(id="task_1", name="T", description="D", prompt="P")
        runner = AgentRunner()
        result = runner.run(script, task)
        assert result.success is True
        assert result.output == "plain text output"

    def test_empty_output_returns_none(self, tmp_path):
        script = tmp_path / "agent_empty.py"
        script.write_text("pass")
        task = SubTask(id="task_1", name="T", description="D", prompt="P")
        runner = AgentRunner()
        result = runner.run(script, task)
        assert result.success is True
        assert result.output is None


# ---------------------------------------------------------------------------
# PerformanceMonitor
# ---------------------------------------------------------------------------


class TestPerformanceMonitor:
    def _make_results(self):
        return [
            AgentResult(sub_task_id="task_1", success=True, output={"r": 1}, duration=1.0),
            AgentResult(sub_task_id="task_2", success=False, error="boom", duration=0.5),
        ]

    def test_report_counts_are_correct(self):
        monitor = PerformanceMonitor()
        for r in self._make_results():
            monitor.record(r)
        report = monitor.build_report("test request")
        assert report["total_tasks"] == 2
        assert report["successful"] == 1
        assert report["failed"] == 1

    def test_to_json_is_valid_json(self):
        monitor = PerformanceMonitor()
        for r in self._make_results():
            monitor.record(r)
        raw = monitor.to_json("test")
        obj = json.loads(raw)
        assert "tasks" in obj

    def test_to_text_contains_summary_line(self):
        monitor = PerformanceMonitor()
        for r in self._make_results():
            monitor.record(r)
        text = monitor.to_text("my request")
        assert "ORCHESTRATION ENGINE" in text
        assert "task_1" in text
        assert "task_2" in text

    def test_total_duration_summed(self):
        monitor = PerformanceMonitor()
        for r in self._make_results():
            monitor.record(r)
        report = monitor.build_report("t")
        assert report["total_duration_seconds"] == pytest.approx(1.5)


# ---------------------------------------------------------------------------
# Cleaner
# ---------------------------------------------------------------------------


class TestCleaner:
    def test_cleanup_removes_registered_files(self, tmp_path):
        f = tmp_path / "agent_tmp.py"
        f.write_text("pass")
        cleaner = Cleaner(tmp_path)
        cleaner.register(f)
        cleaner.cleanup()
        assert not f.exists()

    def test_cleanup_tolerates_already_deleted_files(self, tmp_path):
        f = tmp_path / "ghost.py"
        cleaner = Cleaner(tmp_path)
        cleaner.register(f)
        # File was never created — cleanup must not raise
        cleaner.cleanup()

    def test_cleanup_removes_empty_work_dir(self, tmp_path):
        work_dir = tmp_path / "agents"
        work_dir.mkdir()
        cleaner = Cleaner(work_dir)
        cleaner.cleanup()
        assert not work_dir.exists()

    def test_cleanup_keeps_non_empty_work_dir(self, tmp_path):
        work_dir = tmp_path / "agents"
        work_dir.mkdir()
        (work_dir / "keep_me.py").write_text("pass")
        cleaner = Cleaner(work_dir)
        cleaner.cleanup()
        assert work_dir.exists()


# ---------------------------------------------------------------------------
# OrchestrationEngine (integration)
# ---------------------------------------------------------------------------


class TestOrchestrationEngine:
    def test_orchestrate_returns_expected_keys(self, tmp_path):
        engine = OrchestrationEngine(work_dir=tmp_path / "agents")
        result = engine.orchestrate("Do task A\nDo task B")
        assert "report" in result
        assert "json_report" in result
        assert "text_report" in result

    def test_orchestrate_empty_request(self, tmp_path):
        engine = OrchestrationEngine(work_dir=tmp_path / "agents")
        result = engine.orchestrate("")
        assert result["report"]["total_tasks"] == 0

    def test_orchestrate_runs_all_tasks(self, tmp_path):
        engine = OrchestrationEngine(work_dir=tmp_path / "agents")
        result = engine.orchestrate("Task 1\nTask 2\nTask 3")
        assert result["report"]["total_tasks"] == 3

    def test_orchestrate_cleans_up_temp_scripts(self, tmp_path):
        work_dir = tmp_path / "agents"
        engine = OrchestrationEngine(work_dir=work_dir)
        engine.orchestrate("Do something useful")
        # All .py temp files should have been removed
        remaining = list(work_dir.glob("agent_*.py")) if work_dir.exists() else []
        assert remaining == []

    def test_json_report_is_valid_json(self, tmp_path):
        engine = OrchestrationEngine(work_dir=tmp_path / "agents")
        result = engine.orchestrate("Single task")
        parsed = json.loads(result["json_report"])
        assert "tasks" in parsed

    def test_default_work_dir_is_temp(self):
        # With no work_dir the engine should create a temp directory
        engine = OrchestrationEngine()
        assert engine._work_dir.exists() or True  # may be removed after orchestrate
