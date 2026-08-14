"""HTTP surface for the AI fraud agents.

Endpoints:
    GET  /api/agent/status/       -- which provider/model is active
    POST /api/agent/investigate/  -- single investigator agent on one loan
    POST /api/agent/panel/        -- multi-agent review panel on one loan
    POST /api/agent/chat/         -- conversational data-analyst agent

All loan-scoring endpoints accept a loan either as the whole request body or
under a "loan" key. A "provider" of "mock" can be passed to force the
deterministic provider regardless of configuration.
"""

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from .agents.config import agent_settings
from .agents import investigator, panel, analyst


def _extract_loan(request):
    data = request.data or {}
    if isinstance(data.get("loan"), dict):
        return data["loan"]
    # Otherwise treat the body itself as the loan (minus control keys).
    return {k: v for k, v in data.items() if k not in ("provider",)}


def _forced_provider(request):
    value = (request.data or {}).get("provider") or request.query_params.get("provider")
    return value if value in ("mock", "claude") else None


class AgentStatusAPIView(APIView):
    def get(self, request):
        return Response(
            {
                "status": 200,
                "message": "Agent configuration",
                "payload": agent_settings.describe(),
            },
            status=status.HTTP_200_OK,
        )


class AgentInvestigateAPIView(APIView):
    def post(self, request):
        loan = _extract_loan(request)
        if not loan:
            return Response(
                {"error": "Provide a loan record in the request body."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        result = investigator.investigate(loan, force_provider=_forced_provider(request))
        return Response(
            {"status": 200, "message": "Investigation complete", "payload": result},
            status=status.HTTP_200_OK,
        )


class AgentPanelAPIView(APIView):
    def post(self, request):
        loan = _extract_loan(request)
        if not loan:
            return Response(
                {"error": "Provide a loan record in the request body."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        result = panel.review(loan, force_provider=_forced_provider(request))
        return Response(
            {"status": 200, "message": "Panel review complete", "payload": result},
            status=status.HTTP_200_OK,
        )


class AgentChatAPIView(APIView):
    def post(self, request):
        data = request.data or {}
        message = data.get("message")
        if not message:
            return Response(
                {"error": "Provide a 'message' to ask the analyst."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        history = data.get("history") or []
        loan = data.get("loan") if isinstance(data.get("loan"), dict) else None
        result = analyst.chat(
            message,
            history=history,
            loan=loan,
            force_provider=_forced_provider(request),
        )
        return Response(
            {"status": 200, "message": "Analyst reply", "payload": result},
            status=status.HTTP_200_OK,
        )
