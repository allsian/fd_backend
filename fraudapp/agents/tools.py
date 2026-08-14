"""Tools the fraud agents can call.

Each tool is described with an Anthropic tool schema and backed by a Python
executor. Everything degrades gracefully: if the S3-hosted ML models or the
dataset are unreachable (e.g. no AWS credentials in a demo), the tools fall
back to a transparent, deterministic heuristic so the agents always have
real signal to reason over.
"""

import json

from .config import agent_settings


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def _to_float(value, default=0.0):
    try:
        if value in (None, "", "NaN", "nan"):
            return default
        return float(str(value).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return default


def _to_int(value, default=0):
    return int(_to_float(value, default))


# --------------------------------------------------------------------------
# 1. ML model ensemble (with heuristic fallback)
# --------------------------------------------------------------------------
def _run_ml_models(loan):
    """Run the four production ML models. Returns per-model verdicts.

    Raises on any failure so the caller can fall back to the heuristic.
    """
    # Imported lazily: the heavy ML stack should not be required just to
    # import the agent package.
    from .. import views as ml_views

    runners = {
        "XGBoost": ml_views.XGBoost_model,
        "LightGBM": ml_views.LightGBM,
        "RandomForest": ml_views.RandomForest_model,
        "LogisticRegression": ml_views.LogisticRegression_model,
    }
    results = {}
    for name, fn in runners.items():
        prediction = fn(dict(loan))
        # The existing convention: a prediction of 0 means "Fraud".
        results[name] = "Fraud" if int(prediction) == 0 else "No Fraud"
    return results


def _heuristic_flags(loan):
    """A transparent, rule-based fraud screen used as a fallback and as an
    independent second opinion. Returns (flags, score) where score is 0-100.
    """
    flags = []
    score = 0

    initial = _to_float(loan.get("InitialApprovalAmount"))
    forgiven = _to_float(loan.get("ForgivenessAmount"))
    jobs = _to_int(loan.get("JobsReported"))
    per_job = _to_float(loan.get("PROCEED_Per_Job"))
    payroll_pct = _to_float(loan.get("PAYROLL_PROCEED_pct"))
    forgiven_pct = _to_float(loan.get("ForgivenPercentage"))
    current = _to_float(loan.get("CurrentApprovalAmount"), initial)

    # PPP was ~ $46,154 per employee at the cap. Wildly high per-job proceeds
    # are a classic overstatement signal.
    if per_job and per_job > 100_000:
        flags.append(
            f"Proceeds per job (${per_job:,.0f}) far exceed the PPP per-employee cap"
        )
        score += 30
    elif per_job and per_job > 60_000:
        flags.append(f"Elevated proceeds per job (${per_job:,.0f})")
        score += 15

    # Large loan, almost no jobs reported.
    if jobs <= 1 and initial > 150_000:
        flags.append(
            f"Only {jobs} job(s) reported against a ${initial:,.0f} loan"
        )
        score += 25

    # PPP funds were meant to be overwhelmingly payroll.
    if payroll_pct and payroll_pct < 60:
        flags.append(
            f"Payroll is only {payroll_pct:.0f}% of proceeds (PPP expects the bulk on payroll)"
        )
        score += 15

    # Full forgiveness on a large loan warrants a closer look.
    if forgiven_pct >= 100 and forgiven > 150_000:
        flags.append(
            f"100% forgiveness on a ${forgiven:,.0f} loan"
        )
        score += 10

    # Suspiciously round initial amount.
    if initial >= 20_000 and initial % 10_000 == 0:
        flags.append(f"Loan amount is a round number (${initial:,.0f})")
        score += 5

    # Approval amount was revised upward materially.
    if current and initial and current - initial > 0.15 * initial:
        flags.append(
            f"Approved amount grew from ${initial:,.0f} to ${current:,.0f} after the fact"
        )
        score += 10

    new_business = str(loan.get("BusinessAgeDescription", "")).lower()
    if "new" in new_business or "less than" in new_business:
        flags.append(f"Newly formed business ({loan.get('BusinessAgeDescription')})")
        score += 10

    score = min(score, 100)
    if not flags:
        flags.append("No rule-based red flags detected")
    return flags, score


def run_fraud_models(loan):
    """Tool executor: score a loan with the ML ensemble.

    Returns a dict with each model's verdict, the ensemble consensus, and a
    note on whether the live models or the heuristic fallback was used.
    """
    source = "ml_models"
    try:
        per_model = _run_ml_models(loan)
    except Exception as exc:  # noqa: BLE001 - demo resilience is the point
        source = "heuristic_fallback"
        _, score = _heuristic_flags(loan)
        verdict = "Fraud" if score >= 40 else "No Fraud"
        per_model = {name: verdict for name in
                     ("XGBoost", "LightGBM", "RandomForest", "LogisticRegression")}
        fallback_note = (
            f"Live ML models unavailable ({type(exc).__name__}); used the "
            f"deterministic heuristic (risk score {score}/100)."
        )
    else:
        fallback_note = None

    fraud_votes = sum(1 for v in per_model.values() if v == "Fraud")
    total = len(per_model)
    consensus = "Fraud" if fraud_votes * 2 > total else "No Fraud"
    if fraud_votes == 0 or fraud_votes == total:
        agreement = "unanimous"
    else:
        agreement = "split"

    out = {
        "per_model": per_model,
        "fraud_votes": fraud_votes,
        "model_count": total,
        "consensus": consensus,
        "agreement": agreement,
        "source": source,
    }
    if fallback_note:
        out["note"] = fallback_note
    return out


def assess_risk_factors(loan):
    """Tool executor: transparent rule-based risk screen for a loan."""
    flags, score = _heuristic_flags(loan)
    if score >= 50:
        band = "high"
    elif score >= 25:
        band = "medium"
    else:
        band = "low"
    return {
        "risk_score": score,
        "risk_band": band,
        "flags": flags,
        "borrower": loan.get("BorrowerName"),
    }


# --------------------------------------------------------------------------
# 2. Dataset overview (aggregate context)
# --------------------------------------------------------------------------
def dataset_overview(_input=None):
    """Tool executor: high-level statistics about the fraud dataset.

    Tries to read the S3-hosted dataset; returns a clear note if it is not
    reachable so the agent knows the aggregate context is unavailable.
    """
    try:
        import boto3
        import pandas as pd
        from io import StringIO

        session = boto3.Session(
            aws_access_key_id=agent_settings.aws_access_key_id,
            aws_secret_access_key=agent_settings.aws_secret_access_key,
            region_name=agent_settings.aws_region,
        )
        s3 = session.client("s3")
        response = s3.get_object(
            Bucket=agent_settings.s3_bucket, Key="dataset_with_labels.csv"
        )
        buffer = []
        for i, line in enumerate(response["Body"].iter_lines()):
            if i >= 500:
                break
            buffer.append(line.decode("utf-8"))
        df = pd.read_csv(StringIO("\n".join(buffer)))

        overview = {
            "rows_sampled": int(len(df)),
            "columns": int(df.shape[1]),
            "source": "s3",
        }
        for col in ("LoanStatus", "BusinessType", "BorrowerState"):
            if col in df.columns:
                overview[f"top_{col}"] = (
                    df[col].value_counts().head(5).to_dict()
                )
        if "InitialApprovalAmount" in df.columns:
            overview["initial_approval_mean"] = float(
                df["InitialApprovalAmount"].mean()
            )
        return overview
    except Exception as exc:  # noqa: BLE001
        return {
            "source": "unavailable",
            "note": (
                f"Dataset not reachable ({type(exc).__name__}). Aggregate "
                "statistics require the S3-hosted dataset and AWS credentials."
            ),
        }


# --------------------------------------------------------------------------
# Tool registry: Anthropic schemas + dispatch
# --------------------------------------------------------------------------
_LOAN_SCHEMA = {
    "type": "object",
    "description": "A PPP loan record (the fields accepted by /api/predict/).",
    "additionalProperties": True,
}

TOOL_SCHEMAS = {
    "run_fraud_models": {
        "name": "run_fraud_models",
        "description": (
            "Score a PPP loan with the ensemble of four production ML models "
            "(XGBoost, LightGBM, RandomForest, LogisticRegression). Returns "
            "each model's Fraud / No Fraud verdict, the consensus, and whether "
            "the models agreed. Call this to get the quantitative model view "
            "of a specific loan."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"loan": _LOAN_SCHEMA},
            "required": ["loan"],
        },
    },
    "assess_risk_factors": {
        "name": "assess_risk_factors",
        "description": (
            "Run a transparent, rule-based fraud screen on a PPP loan. Returns "
            "a 0-100 risk score, a risk band, and the specific human-readable "
            "red flags that fired (e.g. proceeds-per-job over the PPP cap, too "
            "few jobs for the loan size, low payroll share). Use this to "
            "explain *why* a loan looks risky, independent of the ML models."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"loan": _LOAN_SCHEMA},
            "required": ["loan"],
        },
    },
    "dataset_overview": {
        "name": "dataset_overview",
        "description": (
            "Fetch high-level statistics about the fraud dataset: how many "
            "records, the most common loan statuses, business types and "
            "borrower states, and the mean approval amount. Use this for "
            "questions about the population rather than a single loan."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
}

_EXECUTORS = {
    "run_fraud_models": lambda inp: run_fraud_models(inp.get("loan", {})),
    "assess_risk_factors": lambda inp: assess_risk_factors(inp.get("loan", {})),
    "dataset_overview": lambda inp: dataset_overview(inp),
}


def schemas_for(names):
    """Return the Anthropic tool schemas for the given tool names."""
    return [TOOL_SCHEMAS[n] for n in names if n in TOOL_SCHEMAS]


def execute_tool(name, tool_input):
    """Dispatch a tool call. Always returns a JSON-serializable dict."""
    executor = _EXECUTORS.get(name)
    if executor is None:
        return {"error": f"unknown tool: {name}"}
    try:
        return executor(tool_input or {})
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}


def execute_tool_json(name, tool_input):
    """Same as execute_tool but returns a JSON string (for the API layer)."""
    return json.dumps(execute_tool(name, tool_input))
