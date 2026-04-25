# AI Agents — Researcher Project 



---

## Structure

```
project_starter/
├── pyproject.toml           # Dependencies
├── .env.example             # Environment variable template
└── src/
    ├── config.py            # Pydantic settings 
    ├── exceptions.py        # Custom exceptions 
    ├── logger.py            # Structured logging 
    ├── main.py              # Typer CLI 
    ├── agent/
    │   ├── base.py          # BaseAgent — ReAct loop implemented 
    │   ├── orchestration.py # OrchestratorAgent — entirely  
    │   └── prompts.py       # System prompts for example roles 
    ├── observability/
    │   ├── observe.py       # @observe decorator & langfuse_context
    │   ├── loop_detector.py # LoopDetector 
    │   └── cost_tracker.py  # CostTracker 
    └── tools/
        ├── registry.py      # ToolRegistry 
        └── search_tool.py   # search_web + read_webpage 
```

---

## Setup

```bash
# 1. Install dependencies
uv pip install -e .

# 2. Configure secrets
cp .env.example .env
# Edit .env and add your OPENAI_API_KEY (or another provider key)

# 3. Verify the foundation
uv run python tests/verify_components.py
```

---


## Quick Reference

```bash
uv pip install -e .                   # install dependencies
uv run python tests/verify_components.py # verify components
uv run python -m src.main "..."       # run query
```

Available prompts in `src/agent/prompts.py`:
- `DEFAULT_SYSTEM_PROMPT`
- `RESEARCHER_PROMPT`
- `ANALYST_PROMPT`
- `WRITER_PROMPT`
- `FACT_CHECKER_PROMPT`
- `PLANNER_PROMPT`
