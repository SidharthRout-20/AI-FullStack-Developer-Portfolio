"""Safarnaama's LLM tasks, registered with appcore's router when the package is imported."""

from __future__ import annotations

from appcore.llm.classify import Complexity, TaskProfile, register_tasks

S, M, C = Complexity.SIMPLE, Complexity.STANDARD, Complexity.COMPLEX

# The task prefix stays "tripweaver" (Safarnaama's former name) so quota history and logs remain continuous.
register_tasks(
    {
        "tripweaver.understand": TaskProfile(S, "extraction", "json", signals=False),
        # A multi-day plan is long JSON: room for it and light reasoning, so the reply isn't cut off before the JSON
        # ends. These are output caps, not throttles: the router reads each model's real limits from Groq's response
        # headers (a paid Groq plan's higher tokens-a-minute apply by themselves), and a cut-off reply keeps its
        # complete days and asks only for the missing ones (service._full_plan). Claude (the control room's paid
        # switch) isn't held to these: its replies get up to CLAUDE_MAX_TOKENS (16k, thinking included).
        "tripweaver.plan": TaskProfile(C, "planning", "json", max_output_tokens=6500, reasoning_effort="low"),
        "tripweaver.replan": TaskProfile(C, "planning", "json", max_output_tokens=5000, reasoning_effort="low"),
        # The travel guide (stays, food, things to do, fares, costs per stop): long JSON, like a re-plan.
        "tripweaver.guide": TaskProfile(C, "planning", "json", max_output_tokens=5000, reasoning_effort="low"),
        "tripweaver.companion": TaskProfile(M, "travel_assistance", "json"),
        "tripweaver.specialities": TaskProfile(M, "recommendation", "json"),
        "tripweaver.next_ideas": TaskProfile(M, "recommendation", "json"),
        "tripweaver.receipt": TaskProfile(S, "image_extraction", "json"),
    },
    {"tripweaver": 2},
)
