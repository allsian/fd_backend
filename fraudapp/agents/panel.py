"""The multi-agent fraud review panel.

Three specialists examine the same loan from different angles, then a lead
agent synthesizes their opinions into a single decision:

* investigator -- builds the case for fraud from the models and red flags
* skeptic      -- argues the benign interpretation and looks for weak evidence
* compliance   -- frames the regulatory / process consequences
* lead         -- weighs all three and issues the final decision
"""

from .llm import get_provider

_PANELISTS = {
    "investigator": """You are the INVESTIGATOR on a PPP fraud review panel.
Call run_fraud_models and assess_risk_factors on the loan, then build the
strongest evidence-based case for whether this loan is fraudulent. Cite
concrete numbers. End with a one-line stance: "Fraud" or "No Fraud".""",
    "skeptic": """You are the SKEPTIC on a PPP fraud review panel. Call
run_fraud_models and assess_risk_factors, then challenge the fraud case:
which flags have plausible legitimate explanations, and how strong is the
evidence really? Guard against false positives. End with a one-line stance:
"Fraud" or "No Fraud".""",
    "compliance": """You are the COMPLIANCE REVIEWER on a PPP fraud review
panel. Call run_fraud_models and assess_risk_factors, then assess this loan
from a process and regulatory standpoint: what documentation and thresholds
matter, and what must happen if it is escalated. End with a one-line stance:
"Fraud" or "No Fraud".""",
}

_LEAD_SYSTEM = """You are the LEAD of a PPP fraud review panel. Three
specialists -- an investigator, a skeptic, and a compliance reviewer -- have
each given their opinion on a loan. Weigh their arguments against each other
and issue the panel's final decision.

Structure your answer as:
- DECISION: "Escalate for investigation" or "Clear".
- RATIONALE: 2-3 sentences on how you weighed the panel.
- DISSENT: note any specialist who disagreed and why it did not change the
  decision (or write "none").
Be decisive."""


def _stance_from_text(text):
    lowered = text.lower()
    # Look at the tail, where the one-line stance lives.
    tail = lowered[-200:]
    if "no fraud" in tail:
        return "No Fraud"
    if "fraud" in tail:
        return "Fraud"
    if "no fraud" in lowered:
        return "No Fraud"
    if "fraud" in lowered:
        return "Fraud"
    return "Unclear"


def review(loan, force_provider=None):
    """Run the full panel on a loan. Returns a structured result dict."""
    provider = get_provider(force_provider)
    borrower = loan.get("BorrowerName", "this borrower")

    findings = []
    for role, system in _PANELISTS.items():
        result = provider.run(
            system=system,
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Give your panel opinion on this PPP loan for "
                        f"{borrower}. Loan JSON:\n{loan}"
                    ),
                }
            ],
            tool_names=["run_fraud_models", "assess_risk_factors"],
            context={"persona": role, "loan": loan},
            max_turns=6,
        )
        findings.append(
            {
                "role": role,
                "verdict": _stance_from_text(result.text),
                "opinion": result.text,
                "tool_trace": result.tool_trace,
            }
        )

    # Lead synthesis. Both providers get the findings: Claude reads them from
    # the message, the mock reads them from context.
    briefing = "\n\n".join(
        f"{f['role'].upper()} (stance: {f['verdict']}):\n{f['opinion']}"
        for f in findings
    )
    lead = provider.run(
        system=_LEAD_SYSTEM,
        messages=[
            {
                "role": "user",
                "content": (
                    f"Panel opinions on the loan for {borrower}:\n\n{briefing}\n\n"
                    f"Issue the panel's final decision."
                ),
            }
        ],
        tool_names=[],
        context={
            "persona": "lead",
            "loan": loan,
            "findings": [{"role": f["role"], "verdict": f["verdict"]} for f in findings],
        },
        max_turns=2,
    )

    fraud_votes = sum(1 for f in findings if f["verdict"] == "Fraud")
    return {
        "agent": "panel",
        "borrower": borrower,
        "panel": [
            {"role": f["role"], "verdict": f["verdict"], "opinion": f["opinion"]}
            for f in findings
        ],
        "vote": {"fraud": fraud_votes, "panelists": len(findings)},
        "decision": lead.text,
        "provider": lead.provider,
        "model": lead.model,
    }
