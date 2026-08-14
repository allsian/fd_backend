"""AI agent layer for the fraud detection backend.

This package turns the existing ML fraud models into *tools* that Claude
agents can call and reason over. Three surfaces are exposed:

* investigator  -- a single agent that investigates one loan end to end
* panel         -- a multi-agent review panel (investigator / skeptic /
                   compliance) whose findings a lead agent synthesizes
* analyst       -- a conversational agent over the fraud dataset

The LLM layer is pluggable: it uses Claude when an API key is present and
falls back to a deterministic mock so the demo always runs with no
credentials.
"""

from .config import agent_settings

__all__ = ["agent_settings"]
