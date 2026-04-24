from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    ProjectListCreateView, 
    ProjectDetailView, 
    TeamProjectCreateView, 
    CandidateProjectListView, 
    ProjectApplicantsListView, 
    ApplyToProjectView, 
    UpdateApplicationStatusView, 
    CompanyDashboardStatsView,
    CandidateApplicationListView,
    CandidateDashboardStatsView, 
    SubmitProjectView,
    SubmissionDetailView,
    EvaluationResultView,
    ProjectViewSet,
    TeamProjectViewSet,
    GitHubWebhookView,
    ProjectAnalyticsView,
    CandidateAnalyticsView,
    TeamProjectAnalyticsView,
    ParseCVView,
    ShortlistCandidatesView,
)

router = DefaultRouter()
router.register(r'management', ProjectViewSet, basename='project-management')
router.register(r'teams', TeamProjectViewSet, basename='team-projects')

urlpatterns = [
    path('', ProjectListCreateView.as_view(), name='project-list'),
    path('<int:pk>/', ProjectDetailView.as_view(), name='project-detail'),
    path('available/', CandidateProjectListView.as_view(), name='available-projects'),
    path('<int:project_id>/apply/', ApplyToProjectView.as_view(), name='apply-to-project'),
    path('<int:project_id>/applicants/', ProjectApplicantsListView.as_view(), name='project-applicants'),
    path('applications/<int:pk>/update-status/', UpdateApplicationStatusView.as_view(), name='update-status'),
    path('company-stats/', CompanyDashboardStatsView.as_view(), name='company-stats'),
    path('my-applications/', CandidateApplicationListView.as_view(), name='my-applications'),
    path('candidate-stats/', CandidateDashboardStatsView.as_view(), name='candidate-stats'),
    path('submit/', SubmitProjectView.as_view(), name='submit-project'),
    path('submissions/<int:pk>/', SubmissionDetailView.as_view(), name='submission-detail'),
    path('evaluation/<int:submissionId>/', EvaluationResultView.as_view(), name='evaluation-detail'),
    path('', include(router.urls)),
    path('webhooks/github/', GitHubWebhookView.as_view(), name='github-webhook'),
    path('analytics/project/<int:pk>/', ProjectAnalyticsView.as_view(), name='project-analytics'),
    path('analytics/candidate/<int:pk>/', CandidateAnalyticsView.as_view(), name='candidate-analytics'),
    path('analytics/team-project/<int:pk>/', TeamProjectAnalyticsView.as_view(), name='team-analytics'),

    # FR-019: CV Parser
    path('parse-cv/', ParseCVView.as_view(), name='parse-cv'),

    # FR-020: Candidate Shortlist
    path('<int:project_id>/shortlist/', ShortlistCandidatesView.as_view(), name='shortlist-candidates'),
]