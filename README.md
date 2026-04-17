# multi-agent-coordinator

An **Autonomous Orchestration Engine** – a self-operating management system
that acts as a central "master mind" with decision-making authority, dynamic
tool generation, and programmatic resource management.

## Architecture

```
OrchestrationEngine
├── SubTaskAnalyzer   – decomposes a complex request into sub-tasks
├── AgentBuilder      – generates isolated Python scripts per sub-task
├── AgentRunner       – executes each script in a separate subprocess
├── PerformanceMonitor– aggregates results into JSON / text reports
└── Cleaner           – removes all temporary artefacts after execution
```

## Quick start

```bash
pip install -r requirements.txt

# Pass a multi-line request via the CLI
python orchestration_engine.py "Step 1: fetch data
Step 2: process data
Step 3: store results"

# Pipe a request from stdin
echo "Analyse sentiment of customer reviews" | python orchestration_engine.py

# Choose output format  (json | text | both)
python orchestration_engine.py --output json "Run diagnostics"
```

## Programmatic usage

```python
from orchestration_engine import OrchestrationEngine

engine = OrchestrationEngine()
result = engine.orchestrate("Task A\nTask B\nTask C")

print(result["text_report"])   # human-readable summary
print(result["json_report"])   # machine-readable JSON
```

## Running tests

```bash
python -m pytest tests/ -v
```

## Key design properties

| Property | Detail |
|---|---|
| **Fault isolation** | Each sub-task runs in its own subprocess; failure of one agent does not stop the engine |
| **Automatic retries** | Failed agents are retried up to `MAX_RETRIES` times before being marked as failed |
| **Self-cleanup** | All temporary agent scripts are deleted after execution |
| **Extensible** | `SubTaskAnalyzer` can be subclassed to call an LLM for intelligent decomposition |
| **Structured output** | Final report is available as both JSON and human-readable text |
