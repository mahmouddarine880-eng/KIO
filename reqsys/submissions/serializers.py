from rest_framework import serializers
from .models import Submission


class SubmissionSerializer(serializers.ModelSerializer):
    candidate_email = serializers.EmailField(source='candidate.email', read_only=True)
    project_title = serializers.CharField(source='project.title', read_only=True)

    class Meta:
        model = Submission
        fields = [
            'id',
            'candidate',
            'candidate_email',
            'project',
            'project_title',
            'status',
            'evaluation_score',
            'feedback',
            'submitted_at',
        ]
        read_only_fields = ['candidate', 'status', 'evaluation_score', 'feedback', 'submitted_at']

    def create(self, validated_data):
        validated_data['candidate'] = self.context['request'].user
        return super().create(validated_data)
