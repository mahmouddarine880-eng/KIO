from rest_framework import generics, permissions, status
from rest_framework.response import Response
from django.shortcuts import get_object_or_404

from .models import Submission
from .serializers import SubmissionSerializer


class SubmitView(generics.CreateAPIView):
    """POST /api/submissions/ — candidate submits a project."""
    serializer_class = SubmissionSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        serializer.save(candidate=self.request.user)


class SubmissionDetailView(generics.RetrieveAPIView):
    """GET /api/submissions/<pk>/ — retrieve a single submission."""
    serializer_class = SubmissionSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if getattr(user, 'company_profile', None):
            return Submission.objects.filter(project__company=user.company_profile)
        return Submission.objects.filter(candidate=user)


class CandidateSubmissionListView(generics.ListAPIView):
    """GET /api/submissions/my/ — list all submissions for the current candidate."""
    serializer_class = SubmissionSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Submission.objects.filter(candidate=self.request.user).order_by('-submitted_at')


class EvaluateSubmissionView(generics.UpdateAPIView):
    """
    PATCH /api/submissions/<pk>/evaluate/ — company scores and gives feedback.
    Only accessible by a company user who owns the related project.
    """
    serializer_class = SubmissionSerializer
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ['patch']

    def get_queryset(self):
        profile = getattr(self.request.user, 'company_profile', None)
        if not profile:
            return Submission.objects.none()
        return Submission.objects.filter(project__company=profile)

    def patch(self, request, *args, **kwargs):
        submission = get_object_or_404(self.get_queryset(), pk=kwargs['pk'])
        score = request.data.get('evaluation_score')
        feedback = request.data.get('feedback')
        new_status = request.data.get('status')

        if score is not None:
            submission.evaluation_score = score
        if feedback is not None:
            submission.feedback = feedback
        if new_status in dict(Submission.STATUS_CHOICES):
            submission.status = new_status

        submission.save()
        return Response(SubmissionSerializer(submission).data, status=status.HTTP_200_OK)
