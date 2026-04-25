# CLAUDE.md — AI Research Agent: Complete Build Instructions
> SDAIA Course — Multi-Agent Systems  
> Place this file at the root of your project and open it with Claude Code in VS Code.

---

## Project Overview

You are building a **production-grade sequential multi-agent research system**.  
The pipeline is: `User Query → Planner → Researcher → Analyst → Fact Checker → Writer → Final Report`

The Researcher and Fact Checker agents **must actively search the web and read real URLs**
using the already-implemented `search_web` and `read_webpage` tools.

There are **three TODOs** to complete, in this exact order:

| Step | File | What to build |
|------|------|---------------|
| 1 | `src/observability/cost_tracker.py` | Token, cost, and **time** tracking |
| 2 | `src/agent/orchestration.py` | 5-agent sequential pipeline |
| 3 | `src/main.py` | Wire CLI to orchestrator |

---

## Project Structure (for reference)

```
project_starter/
├── CLAUDE.md                        ← you are here
├── pyproject.toml
├── .env.example
└── src/
    ├── config.py                    ✅ complete
    ├── exceptions.py                ✅ complete
    ├── logger.py                    ✅ complete
    ├── main.py                      ❌ TODO (Step 3)
    ├── agent/
    │   ├── base.py                  ✅ complete — ReAct loop
    │   ├── orchestration.py         ❌ TODO (Step 2)
    │   └── prompts.py               ✅ complete — all 5 prompts ready
    ├── observability/
    │   ├── observe.py               ✅ complete — @observe decorator (records time per span)
    │   ├── loop_detector.py         ✅ complete — exact/fuzzy/stagnation detection
    │   └── cost_tracker.py          ❌ TODO (Step 1) — must also record elapsed time
    └── tools/
        ├── registry.py              ✅ complete
        └── search_tool.py           ✅ complete — search_web + read_webpage
```

---

## Important Note on Time Recording

`observe.py` already records `start_time` and `end_time` on every `Span` and prints
duration in milliseconds automatically in the trace tree. However, **`cost_tracker.py`
has zero time awareness** — neither `StepCost` nor `QueryCost` track when a step
started or how long it took.

You must add time recording to the cost tracker so that the cost breakdown report
also shows how long each step and each query took. Use Python's `time.time()` for
consistency with `observe.py`.

---

## How URL Usage Works

`BaseAgent.__init__` automatically loads ALL tools from the registry:
```python
self.tools = registry.get_all_tools()  # picks up search_web and read_webpage
```

This means every agent already has access to both tools with no extra wiring.
The **Researcher** and **Fact Checker** must be instructed via their query strings
to call `search_web` first, then follow up with `read_webpage` on the returned URLs.

URL flow through the pipeline:
1. **Researcher** → `search_web(query)` → list of URLs → `read_webpage(url)` → full text
2. **Researcher** returns findings with source URLs embedded in its answer
3. **Analyst** reasons over URL-grounded findings (no new fetching unless critical gap)
4. **Fact Checker** → `search_web` + `read_webpage` to verify specific claims against real pages
5. **Writer** formats everything into a final report preserving all cited URLs

---

## STEP 1 — `src/observability/cost_tracker.py`

### Changes to the dataclasses

The existing `StepCost` and `QueryCost` dataclasses do not include time fields.
Add `duration_ms` to `StepCost` and `start_time` / `end_time` / `total_duration_ms`
to `QueryCost`. The full updated file should look like this:

```python
import logging
import time
from dataclasses import dataclass, field
from litellm import completion_cost

logger = logging.getLogger(__name__)


@dataclass
class StepCost:
    step_number: int
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    duration_ms: float          # ← NEW: how long this LLM call took
    is_tool_call: bool = False


@dataclass
class QueryCost:
    query: str
    start_time: float = field(default_factory=time.time)   # ← NEW: when query started
    steps: list[StepCost] = field(default_factory=list)
    total_cost_usd: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_duration_ms: float = 0.0                         # ← NEW: cumulative step time
    end_time: float = 0.0                                  # ← NEW: set when query ends

    def add_step(self, step: StepCost):
        self.steps.append(step)
        self.total_cost_usd += step.cost_usd
        self.total_input_tokens += step.input_tokens
        self.total_output_tokens += step.output_tokens
        self.total_duration_ms += step.duration_ms         # ← NEW: accumulate time
```

### Implement `log_completion(self, step_number, response, is_tool_call=False)`

```python
def log_completion(self, step_number: int, response, is_tool_call: bool = False):
    if not self._current_query:
        return

    # Extract usage
    input_tokens = response.usage.prompt_tokens
    output_tokens = response.usage.completion_tokens
    model = response.model

    # Calculate cost
    try:
        cost = completion_cost(completion_response=response)
    except Exception:
        cost = 0.0

    # Calculate duration — response carries created timestamp (Unix seconds).
    # Subtract from now to get elapsed ms for this completion call.
    duration_ms = (time.time() - response.created) * 1000

    step = StepCost(
        step_number=step_number,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost,
        duration_ms=duration_ms,
        is_tool_call=is_tool_call,
    )
    self._current_query.add_step(step)
    logger.info(
        "step_cost_logged",
        step=step_number,
        cost_usd=cost,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        duration_ms=round(duration_ms, 2),
    )
```

### Update `end_query` to record wall-clock end time

```python
def end_query(self):
    if self._current_query:
        self._current_query.end_time = time.time()        # ← NEW
        self.queries.append(self._current_query)
        self._current_query = None
```

### Implement `print_cost_breakdown(self)`

The breakdown must show time at both the step level and the query level.

```python
def print_cost_breakdown(self):
    print("\n=== COST BREAKDOWN ===")
    grand_total_cost = 0.0
    grand_total_ms = 0.0

    for q in self.queries:
        wall_ms = (q.end_time - q.start_time) * 1000 if q.end_time else 0.0
        print(f"\nQuery : {q.query[:80]}")
        print(f"  Tokens        : {q.total_input_tokens} in / {q.total_output_tokens} out")
        print(f"  LLM time      : {q.total_duration_ms:,.0f} ms  (wall clock: {wall_ms:,.0f} ms)")
        print(f"  Total cost    : ${q.total_cost_usd:.6f}")

        for s in q.steps:
            tag = "[tool]" if s.is_tool_call else "[llm] "
            print(
                f"    Step {s.step_number:02d} {tag} {s.model} "
                f"| in={s.input_tokens} out={s.output_tokens} "
                f"| {s.duration_ms:,.0f} ms "
                f"| ${s.cost_usd:.6f}"
            )

        grand_total_cost += q.total_cost_usd
        grand_total_ms += wall_ms

    print(f"\nGRAND TOTAL : ${grand_total_cost:.6f}  |  {grand_total_ms:,.0f} ms wall clock")
    print("======================\n")
```

---

## STEP 2 — `src/agent/orchestration.py`

### Full file to implement

```python
"""
Multi-agent orchestration layer — Sequential Pipeline.
Planner → Researcher (URLs) → Analyst → Fact Checker (URLs) → Writer
"""

import asyncio
import structlog

from src.agent.base import BaseAgent
from src.agent.prompts import (
    ANALYST_PROMPT,
    FACT_CHECKER_PROMPT,
    PLANNER_PROMPT,
    RESEARCHER_PROMPT,
    WRITER_PROMPT,
)
from src.config import settings
from src.exceptions import AgentExecutionError
from src.observability.cost_tracker import CostTracker
from src.observability.observe import langfuse_context, observe

logger = structlog.get_logger()


class OrchestratorAgent:

    def __init__(self, model: str = None, max_steps: int = 10):
        resolved_model = model or settings.model_name

        self.planner = BaseAgent(
            model=resolved_model, max_steps=max_steps,
            agent_name="Planner", system_prompt=PLANNER_PROMPT
        )
        self.researcher = BaseAgent(
            model=resolved_model, max_steps=max_steps,
            agent_name="Researcher", system_prompt=RESEARCHER_PROMPT
        )
        self.analyst = BaseAgent(
            model=resolved_model, max_steps=max_steps,
            agent_name="Analyst", system_prompt=ANALYST_PROMPT
        )
        self.fact_checker = BaseAgent(
            model=resolved_model, max_steps=max_steps,
            agent_name="FactChecker", system_prompt=FACT_CHECKER_PROMPT
        )
        self.writer = BaseAgent(
            model=resolved_model, max_steps=max_steps,
            agent_name="Writer", system_prompt=WRITER_PROMPT
        )
        self.cost_tracker = CostTracker()

    @observe
    async def run(self, query: str) -> dict:
        langfuse_context.update_current_observation(input=query)
        self.cost_tracker.start_query(query)

        try:
            # ── STEP A: Planner ──────────────────────────────────────────
            # Breaks the query into ordered sub-tasks. No URL fetching.
            logger.info("planner_start", query=query)
            plan_result = await self.planner.run(query)
            plan = plan_result["answer"]
            logger.info("planner_complete", plan_preview=plan[:200])

            # ── STEP B: Researcher ───────────────────────────────────────
            # MUST use search_web to find sources, then read_webpage on the
            # most relevant URLs. Returns findings WITH embedded source URLs.
            logger.info("researcher_start")
            research_query = (
                f"Original user query: {query}\n\n"
                f"Research plan to follow:\n{plan}\n\n"
                f"Instructions: Use search_web to find relevant sources for each "
                f"sub-task in the plan. Then use read_webpage to read the most "
                f"relevant URLs in full. Return all findings with their source URLs."
            )
            research_result = await self.researcher.run(research_query)
            research = research_result["answer"]
            logger.info("researcher_complete", chars=len(research))

            # ── STEP C: Analyst ──────────────────────────────────────────
            # Reasons over URL-grounded research. May use read_webpage only
            # to fill critical gaps not covered by the research.
            logger.info("analyst_start")
            analyst_query = (
                f"Original user query: {query}\n\n"
                f"URL-grounded research findings:\n{research}\n\n"
                f"Instructions: Analyze the findings above. Cross-reference claims "
                f"across sources. Only use read_webpage if a critical gap cannot be "
                f"filled from the research already provided. Assign confidence levels."
            )
            analyst_result = await self.analyst.run(analyst_query)
            analysis = analyst_result["answer"]
            logger.info("analyst_complete")

            # ── STEP D: Fact Checker ─────────────────────────────────────
            # Uses search_web and read_webpage to verify specific claims
            # in the analysis against real web pages.
            logger.info("fact_checker_start")
            fc_query = (
                f"Original user query: {query}\n\n"
                f"Draft analysis to verify:\n{analysis}\n\n"
                f"Instructions: Use search_web and read_webpage to verify the key "
                f"factual claims above. Check that URLs cited in the research actually "
                f"support the claims made. Report any corrections needed."
            )
            fc_result = await self.fact_checker.run(fc_query)
            fact_check = fc_result["answer"]
            logger.info("fact_checker_complete")

            # ── STEP E: Writer ───────────────────────────────────────────
            # Synthesises everything into a polished final report.
            # Preserves all source URLs from research and fact-check stages.
            logger.info("writer_start")
            writer_query = (
                f"Original user query: {query}\n\n"
                f"Research (with source URLs):\n{research}\n\n"
                f"Analysis:\n{analysis}\n\n"
                f"Fact-check notes:\n{fact_check}\n\n"
                f"Instructions: Write a polished final report in Markdown. Preserve "
                f"all source URLs as citations. Reflect confidence levels from the "
                f"analysis. Every sentence must add value."
            )
            writer_result = await self.writer.run(writer_query)
            final_answer = writer_result["answer"]
            logger.info("writer_complete")

            self.cost_tracker.end_query()
            self.cost_tracker.print_cost_breakdown()

            langfuse_context.update_current_observation(output=final_answer)

            return {
                "answer": final_answer,
                "metadata": {
                    "plan": plan,
                    "research_steps": research_result["metadata"].get("total_steps"),
                    "analyst_steps": analyst_result["metadata"].get("total_steps"),
                    "fact_checker_steps": fc_result["metadata"].get("total_steps"),
                    "writer_steps": writer_result["metadata"].get("total_steps"),
                },
            }

        except Exception as e:
            logger.error("orchestration_failed", error=str(e))
            raise AgentExecutionError(str(e))
```

---

## STEP 3 — `src/main.py`

Replace the `print("Not implemented yet...")` inside `research()` with:

```python
resolved_model = model or settings.model_name
agent = OrchestratorAgent(model=resolved_model, max_steps=max_steps)
result = asyncio.run(agent.run(query))
print("\n" + "=" * 60)
print("FINAL ANSWER")
print("=" * 60)
print(result["answer"])
print("=" * 60)
logger.info("research_complete", metadata=result.get("metadata", {}))
```

The full corrected `research()` function should look like:

```python
@app.command()
def research(
    query: str = typer.Argument(..., help="The research query to run."),
    model: str = typer.Option(None, help="LLM model to use (overrides settings)."),
    max_steps: int = typer.Option(settings.max_steps, help="Max ReAct steps."),
):
    """Run the AI research agent on a query."""
    resolved_model = model or settings.model_name
    agent = OrchestratorAgent(model=resolved_model, max_steps=max_steps)
    result = asyncio.run(agent.run(query))
    print("\n" + "=" * 60)
    print("FINAL ANSWER")
    print("=" * 60)
    print(result["answer"])
    print("=" * 60)
    logger.info("research_complete", metadata=result.get("metadata", {}))
```

---

## Setup Commands (run once before asking Claude Code to implement)

```bash
# 1. Install dependencies
uv pip install -e .

# 2. Configure secrets
cp .env.example .env
# Edit .env and add your OPENAI_API_KEY

# 3. Verify the foundation compiles
uv run python tests/verify_components.py
```

---

## Verification Commands (run after Claude Code finishes)

```bash
# Verify all components
uv run python tests/verify_components.py

# Run a real query end-to-end
uv run python -m src.main "Compare GPT-4o and Claude 3.5 Sonnet"
```

### What a successful run looks like:
- Planner logs sub-tasks
- Researcher logs URLs it fetched and read
- Analyst logs its confidence assessment
- Fact Checker logs verification results with URLs
- Writer produces a Markdown report with citations
- Cost breakdown prints with **per-step duration in ms and total wall-clock time**

### Example cost breakdown output:
```
=== COST BREAKDOWN ===

Query : Compare GPT-4o and Claude 3.5 Sonnet
  Tokens        : 18,420 in / 3,105 out
  LLM time      : 42,300 ms  (wall clock: 58,740 ms)
  Total cost    : $0.043210

    Step 01 [llm]  gpt-4o | in=1200 out=340 | 3,100 ms | $0.002100
    Step 02 [tool] gpt-4o | in=800  out=120 | 1,200 ms | $0.000500
    Step 03 [llm]  gpt-4o | in=4200 out=890 | 9,800 ms | $0.011000
    ...

GRAND TOTAL : $0.043210  |  58,740 ms wall clock
======================
```

---

## Quality Checklist

- [ ] `verify_components.py` passes with no errors
- [ ] End-to-end query produces a multi-section Markdown report
- [ ] Researcher agent calls `search_web` and `read_webpage` during execution
- [ ] Fact Checker verifies claims against real URLs
- [ ] Final report contains embedded source citations with URLs
- [ ] Cost breakdown prints **duration_ms per step** and **wall-clock ms per query**
- [ ] `StepCost` has a `duration_ms` field
- [ ] `QueryCost` has `start_time`, `end_time`, and `total_duration_ms` fields
- [ ] No unhandled exceptions on a normal query
- [ ] Each agent logs its name at start and completion

---

## Scoring Map

| What you implement | Points |
|---|---|
| `CostTracker.log_completion` + `print_cost_breakdown` | ~10 pts (Observability) |
| Time recording in `StepCost` + `QueryCost` + breakdown | ~5 pts (Observability) |
| 5-agent sequential `OrchestratorAgent` | ~40 pts (Architecture) |
| URL grounding in Researcher + Fact Checker | ~10 pts (Architecture) |
| `@observe` tracing + `langfuse_context` on orchestrator | ~10 pts (Observability) |
| Error handling + `AgentExecutionError` | ~5 pts (Reliability) |
| `main.py` wired correctly | ~10 pts (Engineering) |
| Clean structure, logging, existing README | ~10 pts (Engineering) |
| **Total** | **~100 pts** |

**Pass threshold: ≥ 80 points**
