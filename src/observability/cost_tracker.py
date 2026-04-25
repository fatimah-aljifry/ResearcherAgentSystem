import time
from dataclasses import dataclass, field
import structlog
from litellm import completion_cost

logger = structlog.get_logger(__name__)


@dataclass
class StepCost:
    step_number: int
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    duration_ms: float          # how long this LLM call took
    is_tool_call: bool = False


@dataclass
class QueryCost:
    query: str
    start_time: float = field(default_factory=time.time)   # when query started
    steps: list[StepCost] = field(default_factory=list)
    total_cost_usd: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_duration_ms: float = 0.0                         # cumulative step time
    end_time: float = 0.0                                  # set when query ends

    def add_step(self, step: StepCost):
        self.steps.append(step)
        self.total_cost_usd += step.cost_usd
        self.total_input_tokens += step.input_tokens
        self.total_output_tokens += step.output_tokens
        self.total_duration_ms += step.duration_ms         # accumulate time


class CostTracker:
    """Tracks token usage, cost, and wall-clock time across agent executions."""

    def __init__(self):
        self.queries: list[QueryCost] = []
        self._current_query: QueryCost | None = None

    def start_query(self, query: str):
        self._current_query = QueryCost(query=query)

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

    def end_query(self):
        if self._current_query:
            self._current_query.end_time = time.time()
            self.queries.append(self._current_query)
            self._current_query = None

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
