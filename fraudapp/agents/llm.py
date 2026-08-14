"""Pluggable LLM layer for the fraud agents.

`get_provider()` returns a Claude-backed provider when an API key is present,
otherwise a deterministic mock. Both expose the same `run(...)` method and
both actually call the fraud tools, so every agent surface behaves the same
way whether or not credentials are configured.
"""

import json
from dataclasses import dataclass, field
from typing import List, Optional

from .config import agent_settings
from . import tools as tool_layer


@dataclass
class AgentResult:
    text: str
    tool_trace: List[dict] = field(default_factory=list)
    provider: str = "mock"
    model: Optional[str] = None
    stop_reason: str = "end_turn"

    def to_dict(self):
        return {
            "text": self.text,
            "tool_trace": self.tool_trace,
            "provider": self.provider,
            "model": self.model,
            "stop_reason": self.stop_reason,
        }


# --------------------------------------------------------------------------
# Claude-backed provider (real agentic tool-use loop)
# --------------------------------------------------------------------------
class ClaudeProvider:
    name = "claude"

    def __init__(self):
        import anthropic

        self._client = anthropic.Anthropic(api_key=agent_settings.anthropic_api_key)
        self._model = agent_settings.model
        self._effort = agent_settings.effort

    def _create(self, **kwargs):
        """Call the Messages API, degrading params for older models."""
        try:
            return self._client.messages.create(
                thinking={"type": "adaptive"},
                output_config={"effort": self._effort},
                **kwargs,
            )
        except Exception:
            # Older models may reject thinking/effort; retry plainly.
            return self._client.messages.create(**kwargs)

    def run(self, *, system, messages, tool_names, context=None, max_turns=8):
        schemas = tool_layer.schemas_for(tool_names)
        convo = [dict(m) for m in messages]
        trace = []

        for _ in range(max_turns):
            resp = self._create(
                model=self._model,
                max_tokens=8000,
                system=system,
                tools=schemas,
                messages=convo,
            )

            if resp.stop_reason == "refusal":
                return AgentResult(
                    text="The model declined to answer this request.",
                    tool_trace=trace,
                    provider=self.name,
                    model=self._model,
                    stop_reason="refusal",
                )

            convo.append({"role": "assistant", "content": resp.content})

            if resp.stop_reason == "pause_turn":
                # Server-tool pause: resend to resume.
                continue

            tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
            if not tool_uses:
                text = "".join(
                    b.text for b in resp.content if getattr(b, "type", None) == "text"
                )
                return AgentResult(
                    text=text.strip(),
                    tool_trace=trace,
                    provider=self.name,
                    model=self._model,
                    stop_reason=resp.stop_reason or "end_turn",
                )

            tool_results = []
            for tu in tool_uses:
                result = tool_layer.execute_tool(tu.name, tu.input)
                trace.append({"tool": tu.name, "input": tu.input, "result": result})
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": tu.id,
                        "content": json.dumps(result),
                    }
                )
            convo.append({"role": "user", "content": tool_results})

        return AgentResult(
            text="Reached the tool-use turn limit before finishing.",
            tool_trace=trace,
            provider=self.name,
            model=self._model,
            stop_reason="max_turns",
        )


# --------------------------------------------------------------------------
# Deterministic mock provider (no credentials required)
# --------------------------------------------------------------------------
class MockProvider:
    """Runs the real fraud tools and composes a persona-appropriate narrative.

    It is intentionally transparent -- the goal is a demo that always works,
    clearly labelled as the mock, not to imitate Claude's prose.
    """

    name = "mock"

    def run(self, *, system, messages, tool_names, context=None, max_turns=8):
        context = context or {}
        persona = context.get("persona", "investigator")
        loan = context.get("loan")
        trace = []

        models = risk = overview = None
        if loan and "run_fraud_models" in tool_names:
            models = tool_layer.execute_tool("run_fraud_models", {"loan": loan})
            trace.append({"tool": "run_fraud_models", "input": {"loan": "<loan>"}, "result": models})
        if loan and "assess_risk_factors" in tool_names:
            risk = tool_layer.execute_tool("assess_risk_factors", {"loan": loan})
            trace.append({"tool": "assess_risk_factors", "input": {"loan": "<loan>"}, "result": risk})
        if not loan and "dataset_overview" in tool_names:
            overview = tool_layer.execute_tool("dataset_overview", {})
            trace.append({"tool": "dataset_overview", "input": {}, "result": overview})

        text = self._compose(persona, messages, context, loan, models, risk, overview)
        return AgentResult(
            text=text,
            tool_trace=trace,
            provider=self.name,
            model=None,
            stop_reason="end_turn",
        )

    # -- narrative composition ------------------------------------------
    @staticmethod
    def _last_user(messages):
        for m in reversed(messages):
            if m.get("role") == "user":
                return m.get("content", "")
        return ""

    def _compose(self, persona, messages, context, loan, models, risk, overview):
        borrower = (loan or {}).get("BorrowerName", "the borrower")

        if persona == "analyst":
            question = self._last_user(messages)
            lines = ["[mock analyst -- set ANTHROPIC_API_KEY for a live Claude agent]"]
            lines.append(f'Question: "{question}"')
            if overview and overview.get("source") != "unavailable":
                lines.append(
                    f"The sampled dataset has {overview.get('rows_sampled')} rows "
                    f"across {overview.get('columns')} columns."
                )
                top_status = overview.get("top_LoanStatus")
                if top_status:
                    lines.append(f"Most common loan statuses: {top_status}.")
                mean = overview.get("initial_approval_mean")
                if mean is not None:
                    lines.append(f"Mean initial approval amount: ${mean:,.0f}.")
            elif overview:
                lines.append(overview.get("note", "Dataset unavailable."))
            return "\n".join(lines)

        if persona == "lead":
            findings = context.get("findings", [])
            verdicts = [f.get("verdict") for f in findings if f.get("verdict")]
            fraud = verdicts.count("Fraud")
            decision = "ESCALATE for review" if fraud * 2 >= len(verdicts) and verdicts else "CLEAR"
            lines = [
                "[mock lead synthesis -- set ANTHROPIC_API_KEY for a live Claude agent]",
                f"Reviewed {len(findings)} panel opinion(s) on {borrower}.",
            ]
            for f in findings:
                lines.append(f"  - {f.get('role')}: {f.get('verdict', 'n/a')}")
            lines.append(f"Final decision: {decision}.")
            return "\n".join(lines)

        # investigator / skeptic / compliance all reason over the same tools
        header = {
            "investigator": "[mock investigator]",
            "skeptic": "[mock skeptic]",
            "compliance": "[mock compliance reviewer]",
        }.get(persona, "[mock agent]")
        lines = [f"{header} -- set ANTHROPIC_API_KEY for a live Claude agent.",
                 f"Subject: {borrower}."]
        if models:
            lines.append(
                f"Model ensemble: {models['consensus']} "
                f"({models['fraud_votes']}/{models['model_count']} models flag fraud, "
                f"{models['agreement']}; source={models['source']})."
            )
        if risk:
            lines.append(
                f"Rule-based screen: {risk['risk_band']} risk (score {risk['risk_score']}/100)."
            )
            for flag in risk["flags"]:
                lines.append(f"  - {flag}")
        if persona == "skeptic":
            lines.append("Skeptic's note: several flags have benign explanations; treat as indicative, not conclusive.")
        elif persona == "compliance":
            lines.append("Compliance note: if escalated, preserve the record and document the specific flags cited.")
        return "\n".join(lines)


# --------------------------------------------------------------------------
# Factory
# --------------------------------------------------------------------------
_cached = {}


def get_provider(force=None):
    """Return the active provider. `force` can be 'claude' or 'mock'."""
    choice = force or agent_settings.provider_name
    if choice == "claude" and agent_settings.has_llm:
        if "claude" not in _cached:
            _cached["claude"] = ClaudeProvider()
        return _cached["claude"]
    if "mock" not in _cached:
        _cached["mock"] = MockProvider()
    return _cached["mock"]
