"""
Tests for the Immortal Orchestrator Agent (orchestrator.py).

All tests run without an AI API key; they exercise the mock-planner path
and the full orchestration pipeline end-to-end.
"""

import json
import sys
import tempfile
import textwrap
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Make sure the repo root is on the path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import orchestrator


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_subtask(name="test_agent", task="Do something useful"):
    return {
        "name": name,
        "description": f"A test sub-task: {task}",
        "system_prompt": "You are a test assistant.",
        "task": task,
    }


# ---------------------------------------------------------------------------
# plan_tasks
# ---------------------------------------------------------------------------

class TestPlanTasks:
    def test_returns_mock_plan_without_api_key(self):
        subtasks = orchestrator.plan_tasks("Some complex task", api_key=None)
        assert isinstance(subtasks, list)
        assert len(subtasks) >= 1
        first = subtasks[0]
        assert "name" in first
        assert "task" in first

    def test_mock_plan_contains_original_task(self):
        task = "Analyze the performance of a web server"
        subtasks = orchestrator.plan_tasks(task, api_key=None)
        assert any(task in st.get("task", "") or task in st.get("description", "")
                   for st in subtasks)

    def test_falls_back_to_mock_when_ai_fails(self):
        with patch("orchestrator._call_ai", side_effect=RuntimeError("no network")):
            subtasks = orchestrator.plan_tasks("Some task", api_key="fake-key")
        assert isinstance(subtasks, list)
        assert len(subtasks) >= 1

    def test_parses_valid_ai_response(self):
        ai_response = json.dumps([
            {"name": "a", "description": "d", "system_prompt": "s", "task": "t"}
        ])
        with patch("orchestrator._call_ai", return_value=ai_response):
            subtasks = orchestrator.plan_tasks("task", api_key="fake-key")
        assert subtasks[0]["name"] == "a"

    def test_falls_back_when_ai_returns_non_array(self):
        with patch("orchestrator._call_ai", return_value='{"key": "value"}'):
            subtasks = orchestrator.plan_tasks("task", api_key="fake-key")
        assert isinstance(subtasks, list)


# ---------------------------------------------------------------------------
# generate_agent_script
# ---------------------------------------------------------------------------

class TestGenerateAgentScript:
    def test_creates_script_file(self, tmp_path):
        subtask = make_subtask()
        script_path, report_path = orchestrator.generate_agent_script(subtask, tmp_path)
        assert script_path.exists()
        assert script_path.suffix == ".py"

    def test_script_contains_system_prompt(self, tmp_path):
        subtask = make_subtask()
        subtask["system_prompt"] = "UNIQUE_SYSTEM_PROMPT_XYZ"
        script_path, _ = orchestrator.generate_agent_script(subtask, tmp_path)
        assert "UNIQUE_SYSTEM_PROMPT_XYZ" in script_path.read_text()

    def test_script_contains_task(self, tmp_path):
        subtask = make_subtask(task="UNIQUE_TASK_CONTENT_ABC")
        script_path, _ = orchestrator.generate_agent_script(subtask, tmp_path)
        assert "UNIQUE_TASK_CONTENT_ABC" in script_path.read_text()

    def test_report_path_embedded_in_script(self, tmp_path):
        subtask = make_subtask()
        script_path, report_path = orchestrator.generate_agent_script(subtask, tmp_path)
        assert str(report_path) in script_path.read_text()

    def test_generates_unique_names(self, tmp_path):
        subtask = make_subtask()
        p1, _ = orchestrator.generate_agent_script(subtask, tmp_path)
        p2, _ = orchestrator.generate_agent_script(subtask, tmp_path)
        assert p1 != p2


# ---------------------------------------------------------------------------
# run_agent  (uses a real subprocess executing a minimal script)
# ---------------------------------------------------------------------------

class TestRunAgent:
    def _make_good_script(self, tmp_path: Path) -> tuple[Path, Path]:
        report_path = tmp_path / "report.json"
        script = textwrap.dedent(f"""\
            import json
            with open({str(report_path)!r}, "w") as f:
                json.dump({{"status": "ok", "agent": "test", "result": "done"}}, f)
        """)
        script_path = tmp_path / "good_agent.py"
        script_path.write_text(script)
        return script_path, report_path

    def _make_bad_script(self, tmp_path: Path) -> tuple[Path, Path]:
        report_path = tmp_path / "bad_report.json"
        script = textwrap.dedent("""\
            import sys
            sys.exit(1)
        """)
        script_path = tmp_path / "bad_agent.py"
        script_path.write_text(script)
        return script_path, report_path

    def _make_timeout_script(self, tmp_path: Path) -> tuple[Path, Path]:
        report_path = tmp_path / "timeout_report.json"
        script = textwrap.dedent("""\
            import time
            time.sleep(9999)
        """)
        script_path = tmp_path / "timeout_agent.py"
        script_path.write_text(script)
        return script_path, report_path

    def test_successful_agent_returns_ok_report(self, tmp_path):
        script_path, report_path = self._make_good_script(tmp_path)
        import os
        report = orchestrator.run_agent(script_path, report_path, env=dict(os.environ))
        assert report["status"] == "ok"
        assert report["result"] == "done"

    def test_failing_agent_returns_error_report(self, tmp_path):
        script_path, report_path = self._make_bad_script(tmp_path)
        import os
        report = orchestrator.run_agent(script_path, report_path, env=dict(os.environ))
        assert report["status"] == "error"

    def test_timeout_returns_error_report(self, tmp_path):
        script_path, report_path = self._make_timeout_script(tmp_path)
        import os
        original_timeout = orchestrator.AGENT_TIMEOUT
        orchestrator.AGENT_TIMEOUT = 1
        try:
            report = orchestrator.run_agent(script_path, report_path, env=dict(os.environ))
        finally:
            orchestrator.AGENT_TIMEOUT = original_timeout
        assert report["status"] == "error"
        assert "Timeout" in report["error"]


# ---------------------------------------------------------------------------
# aggregate_reports
# ---------------------------------------------------------------------------

class TestAggregateReports:
    def test_plain_text_fallback_no_api_key(self):
        subtasks = [make_subtask(name="a", task="Do A"), make_subtask(name="b", task="Do B")]
        reports = [
            {"status": "ok", "agent": "a", "result": "Result A"},
            {"status": "error", "agent": "b", "error": "Something went wrong"},
        ]
        text = orchestrator.aggregate_reports(subtasks, reports, api_key=None)
        assert "Result A" in text
        assert "Something went wrong" in text

    def test_uses_ai_when_available(self):
        subtasks = [make_subtask()]
        reports = [{"status": "ok", "agent": "test", "result": "done"}]
        with patch("orchestrator._call_ai", return_value="AI Final Report"):
            text = orchestrator.aggregate_reports(subtasks, reports, api_key="fake-key")
        assert text == "AI Final Report"

    def test_falls_back_when_ai_aggregator_fails(self):
        subtasks = [make_subtask()]
        reports = [{"status": "ok", "agent": "test", "result": "done"}]
        with patch("orchestrator._call_ai", side_effect=RuntimeError("err")):
            text = orchestrator.aggregate_reports(subtasks, reports, api_key="fake-key")
        assert "done" in text


# ---------------------------------------------------------------------------
# cleanup
# ---------------------------------------------------------------------------

class TestCleanup:
    def test_removes_files_and_directory(self, tmp_path):
        (tmp_path / "script.py").write_text("pass")
        (tmp_path / "report.json").write_text("{}")
        orchestrator.cleanup(tmp_path)
        assert not tmp_path.exists()

    def test_handles_nonexistent_directory(self):
        path = Path(tempfile.mkdtemp()) / "nonexistent"
        orchestrator.cleanup(path)  # should not raise


# ---------------------------------------------------------------------------
# Full orchestration (integration-style, no API key)
# ---------------------------------------------------------------------------

class TestOrchestrate:
    def test_returns_string(self):
        report = orchestrator.orchestrate("List the planets in the solar system")
        assert isinstance(report, str)
        assert len(report) > 0

    def test_cleans_up_temp_dir(self):
        """After orchestrate(), the working directory must be gone."""
        captured_work_dir: list[Path] = []
        original_cleanup = orchestrator.cleanup

        def spy_cleanup(work_dir):
            captured_work_dir.append(work_dir)
            original_cleanup(work_dir)

        with patch("orchestrator.cleanup", side_effect=spy_cleanup):
            orchestrator.orchestrate("Simple test task")

        assert captured_work_dir, "cleanup() was never called"
        assert not captured_work_dir[0].exists(), "Working directory was not deleted"

    def test_survives_agent_failure(self):
        """Orchestrator should not raise even when every sub-agent fails."""
        with patch("orchestrator.run_agent", return_value={"status": "error", "agent": "x",
                                                            "error": "Boom"}):
            report = orchestrator.orchestrate("A task that always fails")
        assert isinstance(report, str)
