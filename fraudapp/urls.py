from django.urls import path
from . import views
from django.conf.urls.static import static
from django.conf import settings
from .views import ChartsData , FileReaderAPIView , gpt , FraudPredictionAPIView
from .agent_views import (
    AgentStatusAPIView,
    AgentInvestigateAPIView,
    AgentPanelAPIView,
    AgentChatAPIView,
)

urlpatterns = [
    path("", views.home, name=""),
    path("api/piechart", ChartsData.as_view()),
    path("api/fileread/", FileReaderAPIView.as_view()),
    path("api/" , gpt.as_view()),
    path("api/predict/", FraudPredictionAPIView.as_view(), name='fraud-prediction'),
    # --- AI agents ---
    path("api/agent/status/", AgentStatusAPIView.as_view(), name='agent-status'),
    path("api/agent/investigate/", AgentInvestigateAPIView.as_view(), name='agent-investigate'),
    path("api/agent/panel/", AgentPanelAPIView.as_view(), name='agent-panel'),
    path("api/agent/chat/", AgentChatAPIView.as_view(), name='agent-chat'),
] + static(settings.MEDIA_URL, document_root = settings.MEDIA_ROOT)