# Fraud Detection Backend — with AI Agents

A Django REST backend for PPP (Paycheck Protection Program) loan fraud
detection. On top of the original ML endpoints, it now ships an **AI agent
layer** that turns the fraud models into *tools* Claude agents can call and
reason over.

## What's here

### Original ML endpoints
- `GET  /api/piechart` — chart/analytics data from the S3-hosted dataset
- `GET  /api/fileread/` — sample rows from the dataset
- `POST /api/predict/` — score a loan with four ML models (XGBoost, LightGBM,
  RandomForest, LogisticRegression)

### AI agent endpoints
- `GET  /api/agent/status/` — which LLM provider/model is active
- `POST /api/agent/investigate/` — a single **investigator agent** works one
  loan end to end: calls the ML ensemble and a rule-based screen, weighs them,
  and returns a reasoned verdict with the factors behind it.
- `POST /api/agent/panel/` — a **multi-agent review panel** (investigator,
  skeptic, compliance) examines the same loan from different angles, then a
  lead agent synthesizes a final decision.
- `POST /api/agent/chat/` — a conversational **data-analyst agent** over the
  dataset; keeps history and can score individual loans on request.

## How the agents work

```
loan record ──▶ Agent (Claude) ──▶ calls tools:
                                     • run_fraud_models   (the 4 ML models)
                                     • assess_risk_factors (rule-based screen)
                                     • dataset_overview    (aggregate stats)
                                   ◀── reasons over results ──▶ verdict
```

The LLM layer is **pluggable**:
- With `ANTHROPIC_API_KEY` set, the agents run on **Claude** (`claude-opus-5`
  by default) with real tool-calling.
- Without a key, they fall back to a **deterministic mock** that runs the same
  tools and composes a labelled narrative — so the demo always runs.

Likewise the fraud-scoring tool degrades gracefully: if the S3-hosted ML
models are unreachable (e.g. no AWS credentials), it uses a transparent
heuristic screen so the agents always have real signal.

## Configuration

All via environment variables (with safe defaults):

| Variable | Purpose | Default |
|---|---|---|
| `ANTHROPIC_API_KEY` | enables the live Claude agents | *(unset → mock)* |
| `AGENT_MODEL` | Claude model id | `claude-opus-5` |
| `AGENT_EFFORT` | reasoning effort (`low`…`max`) | `high` |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` / `AWS_REGION` | ML models + dataset in S3 | placeholders |
| `FRAUD_S3_BUCKET` | dataset/model bucket | `fraud-detection-esse` |

## Run it

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

### Try the investigator

```bash
curl -s -X POST http://localhost:8000/api/agent/investigate/ \
  -H 'Content-Type: application/json' \
  -d '{"loan": {
        "BorrowerName": "Ghost Consulting LLC",
        "InitialApprovalAmount": "980000", "CurrentApprovalAmount": "980000",
        "JobsReported": "1", "PROCEED_Per_Job": "980000",
        "PAYROLL_PROCEED_pct": "20", "ForgivenPercentage": "100",
        "ForgivenessAmount": "980000",
        "BusinessAgeDescription": "New Business or 2 years or less"
      }}'
```

Add `"provider": "mock"` to any agent request to force the deterministic
provider regardless of configuration.

### Try the panel

```bash
curl -s -X POST http://localhost:8000/api/agent/panel/ \
  -H 'Content-Type: application/json' -d '{"loan": { ... }}'
```

### Chat with the analyst

```bash
curl -s -X POST http://localhost:8000/api/agent/chat/ \
  -H 'Content-Type: application/json' \
  -d '{"message": "Which states have the most loans, and what is the average approval amount?"}'
```

## Code layout

```
fraudapp/
  agents/
    config.py        # env-driven settings, provider selection
    tools.py         # ML ensemble + heuristic screen + dataset stats, as tools
    llm.py           # ClaudeProvider (real tool loop) + MockProvider + factory
    investigator.py  # single investigator agent
    panel.py         # multi-agent review panel + lead synthesis
    analyst.py       # conversational data-analyst agent
  agent_views.py     # DRF views for the agent endpoints
  views.py           # original ML/chart endpoints
```
