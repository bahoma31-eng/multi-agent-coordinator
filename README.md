# multi-agent-coordinator

A multi-agent system built around a single **Immortal Orchestrator Agent** –
an Autonomous Orchestration Engine written in Python.

## Overview

The orchestrator lives in one file (`orchestrator.py`) and acts as a central
brain that:

1. **Analyzes** a complex user request and decomposes it into focused
   sub-tasks.
2. **Generates** temporary Python sub-agent scripts on-the-fly. Each script
   contains its own system prompt and specialized logic for the sub-task.
3. **Executes** those sub-agents in isolated sub-processes (via `subprocess`).
4. **Aggregates** the JSON reports produced by each sub-agent into a single
   final report.
5. **Self-cleans** all temporary scripts and intermediate files when done.

The orchestrator is robust: if a sub-agent fails, the orchestrator logs the
failure and continues processing the remaining tasks without crashing.

## Requirements

- Python 3.10+
- No third-party packages are required (all HTTP calls use `urllib` from the
  standard library).
- *(Optional)* Set `OPENAI_API_KEY` in your environment to enable AI-powered
  task planning and report synthesis.

## Quick Start

```bash
# Clone the repository
git clone https://github.com/bahoma31-eng/multi-agent-coordinator.git
cd multi-agent-coordinator

# Run in interactive mode (mock planner, no API key needed)
python orchestrator.py

# Pass a task directly via the CLI
python orchestrator.py --task "Research the top 3 Python web frameworks"

# Enable AI-powered planning (requires an OpenAI-compatible API key)
export OPENAI_API_KEY="sk-..."
python orchestrator.py --task "Summarise the latest news on quantum computing"
```

## Environment Variables

| Variable                        | Default       | Description                                          |
|---------------------------------|---------------|------------------------------------------------------|
| `OPENAI_API_KEY`                | *(empty)*     | API key for OpenAI-compatible endpoints              |
| `ORCHESTRATOR_PLANNER_MODEL`    | `gpt-4o`      | Model used by the Planner to decompose the task      |
| `ORCHESTRATOR_AGENT_MODEL`      | `gpt-4o-mini` | Model used by each generated Sub-Agent               |
| `ORCHESTRATOR_AGGREGATOR_MODEL` | `gpt-4o`      | Model used by the Aggregator to write the final report |
| `AGENT_TIMEOUT`                 | `60`          | Seconds before a sub-agent is considered hung        |
| `AGENT_MAX_RETRIES`             | `2`           | Number of retry attempts per sub-agent               |

Use `--show-models` to print the currently active model configuration at any time:

```bash
python orchestrator.py --show-models
```

## Architecture

```
User Request
     │
     ▼
┌─────────────────────────────┐
│   Immortal Orchestrator     │  orchestrator.py (always running)
│                             │
│  1. plan_tasks()            │  ← AI planner (or mock fallback)
│  2. generate_agent_script() │  ← writes temp *.py files
│  3. run_agent()             │  ← subprocess per sub-agent
│  4. aggregate_reports()     │  ← reads *.json reports
│  5. cleanup()               │  ← deletes temp files
└─────────────────────────────┘
          ↕ JSON reports
┌──────────────────────────────────────┐
│  Sub-Agent 1 │ Sub-Agent 2 │  …      │  (temporary, auto-deleted)
└──────────────────────────────────────┘
```

## Running Tests

```bash
python -m pytest tests/ -v
```
