"""The conversational data-analyst agent.

A chat agent over the fraud dataset. It can pull aggregate statistics via
the dataset_overview tool and score individual loans via the ML tools when a
loan is supplied in context. It keeps conversation history so the front end
can hold a running chat.
"""

from .llm import get_provider

SYSTEM = """You are a data analyst for a PPP loan fraud program. You answer
questions about the fraud dataset and about individual loans in plain
language for a non-technical reviewer.

Tools available to you:
- dataset_overview: population-level statistics about the dataset.
- run_fraud_models / assess_risk_factors: score a specific loan (only when a
  loan record has been provided in the conversation).

Use dataset_overview for questions about the population ("how many loans...",
"which states...", "what's the average..."). Be concrete, cite the numbers
the tools return, and say plainly when the data needed to answer is not
available. Keep answers brief and focused on the question asked."""


def chat(message, history=None, loan=None, force_provider=None):
    """Answer one analyst turn.

    `history` is a list of {"role": "user"|"assistant", "content": str}.
    `loan` optionally attaches a specific loan the analyst may score.
    Returns a dict with the reply and the updated history.
    """
    provider = get_provider(force_provider)
    history = list(history or [])

    tool_names = ["dataset_overview"]
    if loan:
        tool_names += ["run_fraud_models", "assess_risk_factors"]

    messages = history + [{"role": "user", "content": message}]
    context = {"persona": "analyst"}
    if loan:
        context["loan"] = loan

    result = provider.run(
        system=SYSTEM,
        messages=messages,
        tool_names=tool_names,
        context=context,
        max_turns=6,
    )

    updated = messages + [{"role": "assistant", "content": result.text}]
    return {
        "agent": "analyst",
        "reply": result.text,
        "history": updated,
        "tool_trace": result.tool_trace,
        "provider": result.provider,
        "model": result.model,
    }
