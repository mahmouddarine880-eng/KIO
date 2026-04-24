from django.urls import path
from .views import (
    SubmitView,
    SubmissionDetailView,
    CandidateSubmissionListView,
    EvaluateSubmissionView,
)

urlpatterns = [
    path('', SubmitView.as_view(), name='submission-create'),
    path('my/', CandidateSubmissionListView.as_view(), name='submission-list-mine'),
    path('<int:pk>/', SubmissionDetailView.as_view(), name='submission-detail'),
    path('<int:pk>/evaluate/', EvaluateSubmissionView.as_view(), name='submission-evaluate'),
]
