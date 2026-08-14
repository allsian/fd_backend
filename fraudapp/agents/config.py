"""Configuration for the agent layer.

Everything is read from the environment (with Django settings as a
fallback) so the demo can run with or without credentials. Nothing here
raises if a value is missing -- an absent ANTHROPIC_API_KEY simply routes
the agents through the deterministic mock provider.
"""

import os

try:
    from django.conf import settings as _dj_settings
except Exception:  # pragma: no cover - Django always present in this app
    _dj_settings = None


def _get(name, default=None):
    """Look up a value from the environment, then Django settings."""
    if name in os.environ:
        return os.environ[name]
    if _dj_settings is not None and hasattr(_dj_settings, name):
        return getattr(_dj_settings, name)
    return default


class AgentSettings:
    """Lazily-evaluated view over the agent configuration."""

    #: Default Claude model. Override with AGENT_MODEL in the environment.
    DEFAULT_MODEL = "claude-opus-5"

    @property
    def anthropic_api_key(self):
        return _get("ANTHROPIC_API_KEY")

    @property
    def model(self):
        return _get("AGENT_MODEL", self.DEFAULT_MODEL)

    @property
    def effort(self):
        # low | medium | high | xhigh | max
        return _get("AGENT_EFFORT", "high")

    @property
    def has_llm(self):
        """True when a real Claude backend is reachable."""
        return bool(self.anthropic_api_key)

    @property
    def provider_name(self):
        return "claude" if self.has_llm else "mock"

    # --- AWS / S3 (reused from the existing ML views) --------------------
    @property
    def aws_access_key_id(self):
        return _get("AWS_ACCESS_KEY_ID")

    @property
    def aws_secret_access_key(self):
        return _get("AWS_SECRET_ACCESS_KEY")

    @property
    def aws_region(self):
        return _get("AWS_REGION", "us-east-1")

    @property
    def s3_bucket(self):
        return _get("FRAUD_S3_BUCKET", "fraud-detection-esse")

    def describe(self):
        """A small dict describing the live configuration (no secrets)."""
        return {
            "provider": self.provider_name,
            "model": self.model if self.has_llm else None,
            "effort": self.effort if self.has_llm else None,
            "llm_enabled": self.has_llm,
        }


agent_settings = AgentSettings()
