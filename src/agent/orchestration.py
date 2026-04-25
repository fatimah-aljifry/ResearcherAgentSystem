"""
Multi-agent orchestration layer — Sequential Pipeline.
Planner → Researcher (URLs) → Analyst → Fact Checker (URLs) → Writer
"""

import asyncio
import structlog

import src.tools.search_tool  # noqa: F401 — registers search_web and read_webpage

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

        self.cost_tracker = CostTracker()

        self.planner = BaseAgent(
            model=resolved_model, max_steps=max_steps,
            agent_name="Planner", system_prompt=PLANNER_PROMPT,
            cost_tracker=self.cost_tracker,
        )
        self.researcher = BaseAgent(
            model=resolved_model, max_steps=max_steps,
            agent_name="Researcher", system_prompt=RESEARCHER_PROMPT,
            cost_tracker=self.cost_tracker,
            force_tools=True,
        )
        self.analyst = BaseAgent(
            model=resolved_model, max_steps=max_steps,
            agent_name="Analyst", system_prompt=ANALYST_PROMPT,
            cost_tracker=self.cost_tracker,
        )
        self.fact_checker = BaseAgent(
            model=resolved_model, max_steps=max_steps,
            agent_name="FactChecker", system_prompt=FACT_CHECKER_PROMPT,
            cost_tracker=self.cost_tracker,
            force_tools=True,
        )
        self.writer = BaseAgent(
            model=resolved_model, max_steps=max_steps,
            agent_name="Writer", system_prompt=WRITER_PROMPT,
            cost_tracker=self.cost_tracker,
        )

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
