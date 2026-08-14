"""The fraud investigator agent.

A single agent that investigates one PPP loan end to end: it calls the ML
ensemble and the rule-based screen, weighs them, and returns a reasoned
verdict with the specific factors behind it.
"""

from .llm import get_provider

SYSTEM = """You are a fraud investigator for a PPP (Paycheck Protection Program) loan program.
You are given a single loan record. Investigate it rigorously:

1. Call run_fraud_models to get the ML ensemble's view of the loan.
2. Call assess_risk_factors to get the transparent rule-based red flags.
3. Weigh the two together. The ML consensus and the rule-based screen are
   independent signals -- note where they agree and where they diverge.

Then give a clear verdict. Structure your answer as:
- VERDICT: one of "Likely fraud", "Needs review", or "Likely legitimate".
- CONFIDENCE: low / medium / high, with a one-line justification.
- KEY FACTORS: the 2-4 concrete signals that drove your verdict.
- RECOMMENDATION: the next action a human analyst should take.

Be concise and specific. Cite actual numbers from the tools. Do not invent
facts beyond what the tools return."""


def _verdict_from_text(text, models):
    """Best-effort structured verdict for the API payload."""
    lowered = text.lower()
    if "likely fraud" in lowered:
        return "Fraud"
    if "likely legitimate" in lowered:
        return "No Fraud"
    if models and models.get("consensus"):
        return models["consensus"]
    return "Needs review"


def investigate(loan, force_provider=None):
    """Investigate one loan. Returns a structured result dict."""
    provider = get_provider(force_provider)
    borrower = loan.get("BorrowerName", "this borrower")
    result = provider.run(
        system=SYSTEM,
        messages=[
            {
                "role": "user",
                "content": (
                    f"Investigate this PPP loan for {borrower} and give your "
                    f"verdict. Loan record follows as JSON:\n{loan}"
                ),
            }
        ],
        tool_names=["run_fraud_models", "assess_risk_factors"],
        context={"persona": "investigator", "loan": loan},
        max_turns=6,
    )

    models = next(
        (t["result"] for t in result.tool_trace if t["tool"] == "run_fraud_models"),
        None,
    )
    return {
        "agent": "investigator",
        "borrower": borrower,
        "verdict": _verdict_from_text(result.text, models),
        "analysis": result.text,
        "tool_trace": result.tool_trace,
        "provider": result.provider,
        "model": result.model,
    }
