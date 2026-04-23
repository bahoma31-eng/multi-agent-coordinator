#!/usr/bin/env python3
"""
Immortal Orchestrator Agent
============================
Autonomous Orchestration Engine that:
  1. Analyzes complex user requests and decomposes them into sub-tasks.
  2. Dynamically generates temporary Python sub-agent scripts, each with its
     own system prompt and specialized logic.
  3. Launches sub-agents in isolated sub-processes.
  4. Aggregates JSON reports produced by sub-agents into a final result.
  5. Self-cleans all temporary scripts and intermediate files.

The orchestrator is designed to be robust: if a sub-agent fails, the
orchestrator logs the failure and continues processing the remaining tasks.

Usage
-----
    # Interactive mode (uses a built-in mock planner – no API key required)
    python orchestrator.py

    # Supply your own OpenAI-compatible API key via environment variable
    export OPENAI_API_KEY="sk-..."
    python orchestrator.py

    # Non-interactive: pass the task directly
    python orchestrator.py --task "Research the top 3 Python web frameworks"
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import uuid
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("orchestrator")

# ---------------------------------------------------------------------------
# Constants / configuration
# ---------------------------------------------------------------------------
OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"

# Each role in the pipeline uses a dedicated model so that cost, capability,
# and latency can be tuned independently.
#
# Role              Env variable                      Default
# ──────────────    ──────────────────────────────    ──────────────
# Planner           ORCHESTRATOR_PLANNER_MODEL        gpt-4o
# Sub-agents        ORCHESTRATOR_AGENT_MODEL          gpt-4o-mini
# Aggregator        ORCHESTRATOR_AGGREGATOR_MODEL     gpt-4o
PLANNER_MODEL    = os.environ.get("ORCHESTRATOR_PLANNER_MODEL",    "gpt-4o")
AGENT_MODEL      = os.environ.get("ORCHESTRATOR_AGENT_MODEL",      "gpt-4o-mini")
AGGREGATOR_MODEL = os.environ.get("ORCHESTRATOR_AGGREGATOR_MODEL", "gpt-4o")

AGENT_TIMEOUT = int(os.environ.get("AGENT_TIMEOUT", "60"))  # seconds per sub-agent
MAX_RETRIES = int(os.environ.get("AGENT_MAX_RETRIES", "2"))


def get_model_info() -> dict[str, str]:
    """Return a mapping of role → model name for the current configuration."""
    return {
        "planner":    PLANNER_MODEL,
        "sub-agents": AGENT_MODEL,
        "aggregator": AGGREGATOR_MODEL,
    }


# ---------------------------------------------------------------------------
# AI Planner
# ---------------------------------------------------------------------------

def _call_ai(messages: list[dict], api_key: str | None, model: str | None = None) -> str:
    """Call an OpenAI-compatible chat endpoint and return the assistant reply."""
    import urllib.request
    import urllib.error

    if not api_key:
        raise ValueError("No API key provided.")

    payload = json.dumps({
        "model": model or PLANNER_MODEL,
        "messages": messages,
        "temperature": 0.3,
    }).encode()

    req = urllib.request.Request(
        OPENAI_API_URL,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
            return data["choices"][0]["message"]["content"]
    except urllib.error.URLError as exc:
        raise RuntimeError(f"AI API request failed: {exc}") from exc


def _mock_plan(task: str) -> list[dict]:
    """
    Fallback planner used when no API key is available.
    Returns a simple single sub-task that echoes the user's request.
    """
    return [
        {
            "name": "general_task_agent",
            "description": task,
            "system_prompt": (
                "You are a helpful assistant. "
                "Perform the following task and return a JSON object "
                "with keys 'status' (ok/error) and 'result' (your findings)."
            ),
            "task": task,
        }
    ]


def plan_tasks(task: str, api_key: str | None) -> list[dict]:
    """
    Use the AI planner to decompose *task* into a list of sub-task dicts.
    Each dict contains:
      - name          : snake_case identifier for the agent
      - description   : one-line description of the sub-task
      - system_prompt : system prompt for the sub-agent
      - task          : the exact instruction to pass the sub-agent
    """
    if not api_key:
        logger.info("No API key found – using built-in mock planner.")
        return _mock_plan(task)

    system = textwrap.dedent("""\
        You are an expert task planner for an autonomous multi-agent system.
        Given a complex user request, decompose it into 2-5 focused sub-tasks.
        Respond ONLY with a valid JSON array where each element has:
          "name"          : snake_case short identifier (no spaces)
          "description"   : one sentence describing the sub-task
          "system_prompt" : a clear system prompt for a specialized AI agent
          "task"          : the exact instruction the agent should execute
        Do not include markdown fences or any text outside the JSON array.
    """)

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": task},
    ]

    try:
        raw = _call_ai(messages, api_key, model=PLANNER_MODEL)
        subtasks = json.loads(raw)
        if not isinstance(subtasks, list):
            raise ValueError("Planner did not return a JSON array.")
        logger.info("Planner produced %d sub-task(s).", len(subtasks))
        return subtasks
    except Exception as exc:
        logger.warning("AI planner failed (%s) – falling back to mock planner.", exc)
        return _mock_plan(task)


# ---------------------------------------------------------------------------
# Agent Factory
# ---------------------------------------------------------------------------

SUBAGENT_TEMPLATE = textwrap.dedent("""\
    #!/usr/bin/env python3
    \"\"\"Auto-generated sub-agent: {name}\"\"\"
    import json, os, sys, textwrap, urllib.request, urllib.error

    REPORT_PATH = {report_path!r}
    API_KEY     = os.environ.get("OPENAI_API_KEY", "")
    MODEL       = os.environ.get("ORCHESTRATOR_AGENT_MODEL", {model!r})
    API_URL     = {api_url!r}

    SYSTEM_PROMPT = textwrap.dedent({system_prompt!r})
    TASK          = {task!r}


    def call_ai(messages):
        if not API_KEY:
            return "No API key – mock result for: " + TASK
        payload = json.dumps({{"model": MODEL, "messages": messages,
                               "temperature": 0.5}}).encode()
        req = urllib.request.Request(
            API_URL, data=payload,
            headers={{"Content-Type": "application/json",
                      "Authorization": f"Bearer {{API_KEY}}"}},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())["choices"][0]["message"]["content"]


    def run():
        messages = [
            {{"role": "system", "content": SYSTEM_PROMPT}},
            {{"role": "user",   "content": TASK}},
        ]
        try:
            result = call_ai(messages)
            report = {{"status": "ok", "agent": {name!r}, "result": result}}
        except Exception as exc:
            report = {{"status": "error", "agent": {name!r}, "error": str(exc)}}

        with open(REPORT_PATH, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)


    if __name__ == "__main__":
        run()
""")


def generate_agent_script(
    subtask: dict,
    work_dir: Path,
) -> tuple[Path, Path]:
    """
    Write a sub-agent Python script and return (script_path, report_path).
    """
    uid = uuid.uuid4().hex[:8]
    name = subtask.get("name", "agent") + f"_{uid}"
    script_path = work_dir / f"{name}.py"
    report_path = work_dir / f"{name}_report.json"

    source = SUBAGENT_TEMPLATE.format(
        name=name,
        report_path=str(report_path),
        model=AGENT_MODEL,
        api_url=OPENAI_API_URL,
        system_prompt=subtask.get("system_prompt", "You are a helpful assistant."),
        task=subtask.get("task", ""),
    )

    script_path.write_text(source, encoding="utf-8")
    logger.debug("Generated sub-agent script: %s", script_path)
    return script_path, report_path


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------

def run_agent(script_path: Path, report_path: Path, env: dict) -> dict:
    """
    Launch *script_path* in a sub-process and wait for its report.
    Returns the parsed report dict (or an error dict on failure).
    """
    attempt = 0
    while attempt < MAX_RETRIES:
        attempt += 1
        logger.info("Launching %s (attempt %d/%d)…", script_path.name, attempt, MAX_RETRIES)
        try:
            result = subprocess.run(
                [sys.executable, str(script_path)],
                capture_output=True,
                text=True,
                timeout=AGENT_TIMEOUT,
                env=env,
            )

            if result.returncode != 0:
                logger.warning(
                    "Agent %s exited with code %d.\nSTDERR: %s",
                    script_path.name, result.returncode, result.stderr.strip(),
                )
                if attempt < MAX_RETRIES:
                    time.sleep(1)
                    continue
                return {
                    "status": "error",
                    "agent": script_path.stem,
                    "error": result.stderr.strip() or "Non-zero exit code",
                }

            if report_path.exists():
                with open(report_path, encoding="utf-8") as fh:
                    return json.load(fh)

            return {
                "status": "error",
                "agent": script_path.stem,
                "error": "Agent exited successfully but produced no report file.",
            }

        except subprocess.TimeoutExpired:
            logger.warning("Agent %s timed out after %ds.", script_path.name, AGENT_TIMEOUT)
            if attempt < MAX_RETRIES:
                time.sleep(1)
                continue
            return {"status": "error", "agent": script_path.stem, "error": "Timeout"}

        except Exception as exc:
            logger.error("Unexpected error running %s: %s", script_path.name, exc)
            return {"status": "error", "agent": script_path.stem, "error": str(exc)}

    return {"status": "error", "agent": script_path.stem, "error": "All retries exhausted."}


# ---------------------------------------------------------------------------
# Report Aggregator
# ---------------------------------------------------------------------------

def aggregate_reports(subtasks: list[dict], reports: list[dict], api_key: str | None) -> str:
    """
    Synthesize the individual sub-agent reports into a final human-readable
    summary.  Uses the AI API when available; falls back to plain text.
    """
    if not api_key:
        lines = ["=== Final Report ===\n"]
        for i, (subtask, report) in enumerate(zip(subtasks, reports), 1):
            lines.append(f"Sub-task {i}: {subtask.get('description', 'N/A')}")
            if report.get("status") == "ok":
                lines.append(f"  Result: {report.get('result', '')}\n")
            else:
                lines.append(f"  ERROR:  {report.get('error', 'Unknown error')}\n")
        return "\n".join(lines)

    context = json.dumps(
        [{"sub_task": st.get("description"), "report": r} for st, r in zip(subtasks, reports)],
        ensure_ascii=False, indent=2,
    )
    messages = [
        {
            "role": "system",
            "content": (
                "You are a technical report writer. "
                "Synthesize the following sub-agent reports into a single, clear, "
                "structured final report for the user. Use concise headings and "
                "bullet points where appropriate."
            ),
        },
        {"role": "user", "content": context},
    ]
    try:
        return _call_ai(messages, api_key, model=AGGREGATOR_MODEL)
    except Exception as exc:
        logger.warning("AI aggregator failed (%s) – using plain-text fallback.", exc)
        return aggregate_reports(subtasks, reports, None)


# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------

def cleanup(work_dir: Path) -> None:
    """Remove all files inside *work_dir* and the directory itself."""
    if not work_dir.exists():
        return
    for item in work_dir.iterdir():
        try:
            item.unlink()
            logger.debug("Deleted: %s", item)
        except OSError as exc:
            logger.warning("Could not delete %s: %s", item, exc)
    try:
        work_dir.rmdir()
        logger.info("Cleaned up temporary working directory: %s", work_dir)
    except OSError as exc:
        logger.warning("Could not remove working directory %s: %s", work_dir, exc)


# ---------------------------------------------------------------------------
# Orchestrator core
# ---------------------------------------------------------------------------

def orchestrate(task: str) -> str:
    """
    Main orchestration pipeline.
    Returns the final aggregated report as a string.
    """
    api_key: str | None = os.environ.get("OPENAI_API_KEY") or None

    # 1. Create an isolated working directory for this session.
    work_dir = Path(tempfile.mkdtemp(prefix="orchestrator_"))
    logger.info("Working directory: %s", work_dir)

    try:
        # 2. Analyze the task and produce a list of sub-tasks.
        logger.info("Analyzing task…")
        subtasks = plan_tasks(task, api_key)

        # 3. Generate sub-agent scripts.
        agent_scripts: list[tuple[Path, Path]] = []
        for subtask in subtasks:
            script_path, report_path = generate_agent_script(subtask, work_dir)
            agent_scripts.append((script_path, report_path))

        # 4. Execute sub-agents (sequentially; parallelism can be added later).
        env = {**os.environ}  # inherit current environment (passes API key, etc.)
        reports: list[dict[str, Any]] = []
        for subtask, (script_path, report_path) in zip(subtasks, agent_scripts):
            logger.info("Running agent for: %s", subtask.get("description", ""))
            report = run_agent(script_path, report_path, env)
            reports.append(report)
            status_icon = "✓" if report.get("status") == "ok" else "✗"
            logger.info("%s Agent %s finished.", status_icon, script_path.name)

        # 5. Aggregate reports into final output.
        logger.info("Aggregating reports…")
        final_report = aggregate_reports(subtasks, reports, api_key)

        return final_report

    finally:
        # 6. Always clean up, even if something went wrong.
        cleanup(work_dir)


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Immortal Orchestrator Agent – "
            "decomposes a task, spawns specialized sub-agents, "
            "aggregates their reports, and self-cleans."
        )
    )
    parser.add_argument(
        "--task", "-t",
        type=str,
        default=None,
        help="Task to orchestrate. If omitted, the program reads from stdin.",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable debug-level logging.",
    )
    parser.add_argument(
        "--show-models",
        action="store_true",
        help="Print the AI models currently configured for each agent role and exit.",
    )
    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    if args.show_models:
        print("\nConfigured AI models per agent role")
        print("=" * 40)
        for role, model in get_model_info().items():
            print(f"  {role:<12} {model}")
        print()
        print("Override via environment variables:")
        print("  ORCHESTRATOR_PLANNER_MODEL    – model used to decompose the task")
        print("  ORCHESTRATOR_AGENT_MODEL      – model used by each sub-agent")
        print("  ORCHESTRATOR_AGGREGATOR_MODEL – model used to synthesize the final report")
        print()
        return

    if args.task:
        task = args.task.strip()
    else:
        print("Enter the task for the Orchestrator Agent (Ctrl+D or Ctrl+Z to submit):")
        task = sys.stdin.read().strip()

    if not task:
        print("No task provided. Exiting.")
        sys.exit(1)

    print("\n" + "=" * 60)
    print("  IMMORTAL ORCHESTRATOR AGENT")
    print("=" * 60)
    print(f"Task: {task}\n")

    final_report = orchestrate(task)

    print("\n" + "=" * 60)
    print("  FINAL REPORT")
    print("=" * 60)
    print(final_report)
    print("=" * 60 + "\n")


if __name__ == "__main__":
    main()
