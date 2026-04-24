import os
import tempfile
import subprocess
import shutil
from kio_github_analyzer import run_github_analysis
from kio_role_fit import grade_project
from kio_cheating_detector import detect_cheating
from kio_cv_parser import parse_cv
from kio_recommendations import generate_shortlist 
import hmac
import hashlib
from django.conf import settings
from rest_framework.views import APIView
from rest_framework import generics, permissions, status, viewsets, serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from django.db.models import Count, Avg
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from django.db.models import Count, Q


# هنا بننادي على موديلات المشاريع من نفس الفولدر
from .models import Project, TeamProject, TeamMember, ProjectApplication, TeamActivity

# وهنا بنروح فولدر الـ users عشان نجيب منه بروفايل المرشح
from users.models import CandidateProfile, Notification

# 2. السيرياليزر (تأكدي من تطابق الأسماء)
from .serializers import (
    ProjectSerializer, 
    TeamProjectSerializer, 
    TeamProjectCreateSerializer, 
    ProjectApplicationSerializer,
    CandidateProfileSerializer, 
    SubmissionSerializer,
    EvaluationResultSerializer,
    CompanyProjectListSerializer

)



class ProjectListCreateView(generics.ListCreateAPIView):
    # بنستخدم السيرياليزر المخصص للشركة اللي لسه عاملينه
    serializer_class = CompanyProjectListSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        
        # حماية: لو مش شركة نرجع لستة فاضية أو ندي إيرور
        if not getattr(user, 'company_profile', None):
            return Project.objects.none()

        # السحر بتاع الـ Annotate اللي روان كاتباه (متظبط على اسم הـ related_name بتاعك)
        return Project.objects.filter(company=user.company_profile).annotate(
            # بنعد التقديمات (اسم الـ relation عندك applications)
            applicants=Count('applications'),
            # بنعد اللي نجحوا بس
            passed=Count('applications', filter=Q(applications__status='PASSED'))
        ).order_by('-created_at')




# --------- الكود الجديد للتحكم في مشروع معين ---------
class ProjectDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Project.objects.all()
    serializer_class = ProjectSerializer
    permission_classes = [permissions.IsAuthenticated]

    # حماية: قبل التعديل، اتأكد إن الشركة دي هي صاحبة المشروع
    def perform_update(self, serializer):
        if self.get_object().company != self.request.user:
            raise PermissionDenied("You do not have permission to edit this project.")
        serializer.save()

    # حماية: قبل المسح، اتأكد إن الشركة دي هي صاحبة المشروع
    def perform_destroy(self, instance):
        if instance.company != self.request.user:
            raise PermissionDenied("You do not have permission to delete this project.")
        instance.delete()

# --- Team Projects Views ---

class TeamProjectCreateView(generics.CreateAPIView):
    serializer_class = TeamProjectCreateSerializer
    permission_classes = [permissions.IsAuthenticated]

    def create(self, request, *args, **kwargs):
        # 1. بنجيب رقم المشروع من اللينك
        project_id = self.kwargs.get('project_id')
        project = get_object_or_404(Project, id=project_id)

        # 2. حماية: الشركة صاحبة المشروع بس هي اللي تقدر تعمله تيم
        if project.company != request.user:
            raise PermissionDenied("You do not have permission to create a team for this project.")

        # 3. بنستلم البيانات من المفتش
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        team_name = serializer.validated_data['team_name']
        candidate_ids = serializer.validated_data['candidate_ids']
        github_repo_url = serializer.validated_data.get('github_repo_url', '')

        # 4. بنكريت التيم
        team_project = TeamProject.objects.create(
            original_project=project,
            team_name=team_name,
            github_repo_url=github_repo_url
        )

        # 5. بنضيف الطلبة للتيم ده (Bulk Create عشان نضيفهم كلهم في خطوة واحدة سريعة)
        members_to_create = [
            TeamMember(team=team_project, candidate_id=c_id) for c_id in candidate_ids
        ]
        TeamMember.objects.bulk_create(members_to_create)

        # 6. بنرجع النتيجة للـ Frontend
        return Response({
            "message": "Team created successfully!",
            "team_project": TeamProjectSerializer(team_project).data,
            "added_candidates": candidate_ids
        }, status=status.HTTP_201_CREATED)
    

from rest_framework.pagination import PageNumberPagination

# 1. كلاس عشان يظبط شكل الرد (count و results) لروان
class StandardResultsSetPagination(PageNumberPagination):
    page_size = 10 
    page_size_query_param = 'limit'
    max_page_size = 100

class CandidateProjectListView(generics.ListAPIView):
    # استخدمي الـ Serializer بتاع المشاريع المظبوط
    serializer_class = ProjectSerializer 
    permission_classes = [permissions.IsAuthenticated]
    # لو الـ Pagination ده عامل مشكلة في الـ import اتأكدي إنك عاملاله import فوق
    pagination_class = StandardResultsSetPagination

    def get_queryset(self):
        # 1. بنجيب المشاريع المتاحة للطلبة (الـ PUBLIC كابيتال هو الشائع في الـ choices)
        queryset = Project.objects.filter(visibility='PUBLIC').order_by('-created_at')

        # 2. الفلترة بالـ Role (الوظيفة)
        role = self.request.query_params.get('role')
        if role:
            # icontains بتخلي البحث مش حساس لحالة الأحرف (كابيتال أو سمول)
            queryset = queryset.filter(role__icontains=role)

        # 3. الفلترة بالـ Level مع التحويل (Mapping) الذكي
        level = self.request.query_params.get('level')
        if level:
            # بنحول الكلمة اللي جاية لـ سمول عشان نضمن إننا هنلاقيها في القاموس بتاعنا
            level_lower = level.lower()
            
            DIFFICULTY_MAP = {
                'junior': 'JUNIOR',
                'intermediate': 'MIDDLE',
                'middle': 'MIDDLE', # احتياطي لو الفرونت بعت middle
                'senior': 'SENIOR'
            }
            
            # لو الكلمة في القاموس هات الموازي ليها، لو مش في القاموس خليها كابيتال زي ما هي
            internal_level = DIFFICULTY_MAP.get(level_lower, level.upper())
            
            queryset = queryset.filter(difficulty_level=internal_level)

        return queryset
    
    
class ApplyToProjectView(generics.CreateAPIView):
    serializer_class = ProjectApplicationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        # 1. بنجيب المشروع من اللينك
        project_id = self.kwargs.get('project_id')
        project = get_object_or_404(Project, id=project_id)
        
        # 2. بنسجل الطلب وبنربطه أوتوماتيك باليوزر اللي عامل لوجين
        serializer.save(candidate=self.request.user, project=project)



class ProjectApplicantsListView(generics.ListAPIView):
    serializer_class = ProjectApplicationSerializer # استخدمناه هنا
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        project_id = self.kwargs.get('project_id') 
        
        # حماية الشركة
        if not getattr(user, 'company_profile', None):
            raise PermissionDenied("Only companies can view applicants.")
            
        # التأكد من ملكية المشروع
        try:
            project = Project.objects.get(id=project_id, company=user.company_profile)
        except Project.DoesNotExist:
            raise PermissionDenied("Project not found or you don't have permission to view its applicants.")
            
        return ProjectApplication.objects.filter(project=project).order_by('-submitted_at')


# 1. تحديث حالة الطلب وإرسال إشعار للطالب
class UpdateApplicationStatusView(generics.UpdateAPIView):
    queryset = ProjectApplication.objects.all()
    serializer_class = ProjectApplicationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_update(self, serializer):
        application = self.get_object()
        
        # حماية: التأكد إن الشركة صاحبة المشروع هي اللي بتغير الحالة
        if application.project.company.user != self.request.user:
            raise PermissionDenied("You cannot change the status of this application.")
        
        # حفظ التعديلات مرة واحدة فقط
        updated_application = serializer.save()

        # إرسال إشعار للطالب إذا اكتمل التقييم
        if updated_application.status in ['PASSED', 'HIRED', 'NOT_SELECTED']:
            Notification.objects.create(
                user=updated_application.candidate,
                message=f"Your evaluation for the project '{updated_application.project.title}' is complete! Status: {updated_application.status}"
            )


class CompanyDashboardStatsView(generics.RetrieveAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = serializers.Serializer

    def get(self, request, *args, **kwargs):
        user = request.user
        # 1. عدد المتقدمين الكلي لمشاريع الشركة
        total_applied = ProjectApplication.objects.filter(project__company=user).count()
        
        # 2. عدد اللي اتقبلوا (Hired)
        total_hired = ProjectApplication.objects.filter(project__company=user, status='HIRED').count()
        
        # 3. توزيع الـ Tracks (عشان الـ Pie Chart)
        # دي بتعد المرشحين حسب تخصصهم
        track_dist = CandidateProfile.objects.filter(
            user__applications__project__company=user
        ).values('category').annotate(count=Count('category'))

        return Response({
            "totalApplied": total_applied,
            "totalHired": total_hired,
            "tracksDistribution": track_dist,
            # ممكن تضيفي أي أرقام تانية صاحبتك محتاجاها هنا
        })
    


class CandidateApplicationListView(generics.ListAPIView):
    """
    المرشح بيشوف كل التقديمات بتاعته وحالتها (Accepted, Pending, etc)
    عشان يملأ جدول الـ Application History في الـ Dashboard
    """
    serializer_class = ProjectApplicationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        # بنعرض تقديمات اليوزر اللي عامل لوجين بس
        return ProjectApplication.objects.filter(candidate=self.request.user).order_by('-submitted_at')    

class CandidateDashboardStatsView(generics.RetrieveAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = serializers.Serializer

    def get(self, request, *args, **kwargs):
        user = request.user

        # 1. Total applications — FK field is 'candidate' (matches ProjectApplication model)
        applications_sent = ProjectApplication.objects.filter(candidate=user).count()

        # 2. Active simulations — PENDING or under TECHNICAL_REVIEW
        active_simulations = ProjectApplication.objects.filter(
            candidate=user,
            status__in=['PENDING', 'TECHNICAL_REVIEW'],
        ).count()

        # 3. Profile strength — guard for missing/incomplete profile (e.g. social-auth users)
        profile_strength = 0
        try:
            profile = user.candidate_profile
            fields_to_check = [
                profile.full_name, profile.phone_number, profile.skills,
                profile.resume_url, profile.date_of_birth, profile.gender,
                profile.avatar_url,
            ]
            filled = sum(1 for f in fields_to_check if f)
            profile_strength = int((filled / len(fields_to_check)) * 100)
        except Exception:
            profile_strength = 0

        return Response({
            "applicationsSent":  applications_sent,
            "activeSimulations": active_simulations,
            "profileStrength":   profile_strength,
            "certificatesEarned": 0,
        })
    

class SubmitProjectView(generics.CreateAPIView):
    serializer_class = SubmissionSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        # 1. بنسيف التقديم ونربطه بالطالب
        submission = serializer.save(candidate=self.request.user)
        
        # 2. بنبعت إشعار للشركة
        company_user = submission.project.company
        Notification.objects.create(
            user=company_user,
            message=f"New submission received from {self.request.user.username} for project: {submission.project.title}",
        )
        
        # 3. بننده على الـ AI ونستلم منه التقييم
        ai_result = call_ai_model(submission)
        
        # 4. لو الـ AI رجع نتيجة، بنحدث بيانات التقديم ونسيفها في الداتابيز
        if ai_result:
            submission.role_fit_score = ai_result.get('role_fit_score', 0)
            submission.cheating_risk = ai_result.get('cheating_risk', 0)
            submission.code_quality = ai_result.get('code_quality', 0)
            submission.efficiency = ai_result.get('efficiency', 0)
            submission.ai_summary = ai_result.get('ai_summary', '')
            submission.save() # السطر ده هو اللي كان ناقصنا!


class SubmissionDetailView(generics.RetrieveAPIView):
    queryset = ProjectApplication.objects.all()
    serializer_class = SubmissionSerializer
    permission_classes = [permissions.IsAuthenticated]



class EvaluationResultView(generics.RetrieveAPIView):
    serializer_class = EvaluationResultSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        # بنجيب التقديم بناءً على الـ ID اللي في اللينك
        submission_id = self.kwargs.get('submissionId')
        application = generics.get_object_or_404(ProjectApplication, id=submission_id)
        
        # حماية: التأكد إن اللي بيطلب النتيجة هو الطالب نفسه أو الشركة صاحبة المشروع
        user = self.request.user
        is_owner = application.candidate == user
        is_company = application.project.company == user
        if not (is_owner or is_company):
            raise PermissionDenied("You don't have permission to see this evaluation.")

        # بنرجع بيانات التقييم المربوطة بالتقديم ده
        return application.evaluation_details # تأكدي إن الـ related_name في الموديل كدة
    

class ProjectViewSet(viewsets.ModelViewSet):
    queryset = Project.objects.all()
    serializer_class = ProjectSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

    def perform_create(self, serializer):
        # بنربط البروجكت بالشركة اللي عاملة Login (لازم يكون ليها CompanyProfile)
        serializer.save(company=self.request.user.company_profile)

    def get_queryset(self):
        # لو شركة بتطلب مشاريعها، نرجعلها حاجتها بس في حالات معينة
        return Project.objects.all()
    
#-----
class TeamProjectViewSet(viewsets.ModelViewSet):
    queryset = TeamProject.objects.all()
    serializer_class = TeamProjectSerializer
    permission_classes = [permissions.IsAuthenticated]

    # 1. إضافة عضو جديد لفريق موجود
    @action(detail=True, methods=['post'], url_path='add-member')
    def add_member(self, request, pk=None):
        team = self.get_object()
        candidate_id = request.data.get('candidate_id')
        if not candidate_id:
            return Response({"error": "candidate_id is required"}, status=400)
        
        # السطرين دول مكانهم هنا عشان نقفل بيهم فانكشن الإضافة
        member, created = TeamMember.objects.get_or_create(team=team, candidate_id=candidate_id)
        return Response({"message": "Member added successfully"}, status=201)

    # 2. حذف عضو من فريق
    @action(detail=True, methods=['delete'], url_path='remove-member')
    def remove_member(self, request, pk=None):
        team = self.get_object()
        candidate_id = request.data.get('candidate_id')
        TeamMember.objects.filter(team=team, candidate_id=candidate_id).delete()
        return Response({"message": "Member removed successfully"}, status=204)

    # 3. عرض نشاطات الفريق (الجديدة)
    @action(detail=True, methods=['get'], url_path='activity')
    def get_activity(self, request, pk=None):
        team = self.get_object()
        # بنجيب كل نشاطات الفريق ده ومترتبة من الأحدث للأقدم
        activities = team.activities.all().order_by('-timestamp')
        serializer = TeamActivitySerializer(activities, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)
    
#------


class GitHubWebhookView(APIView):
    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        # --- [1] التحقق من أمن البيانات (Security Verify) ---
        secret = getattr(settings, 'GITHUB_WEBHOOK_SECRET', '').encode('utf-8')
        signature_header = request.headers.get('X-Hub-Signature-256')

        if not signature_header or not secret:
            return Response({"error": "Unauthorized Access"}, status=status.HTTP_403_FORBIDDEN)

        hash_algorithm, github_signature = signature_header.split('=')
        mac = hmac.new(secret, msg=request.body, digestmod=hashlib.sha256)
        expected_signature = mac.hexdigest()

        if not hmac.compare_digest(expected_signature, github_signature):
            return Response({"error": "Invalid Signature"}, status=status.HTTP_403_FORBIDDEN)

        # --- [2] معالجة البيانات الجاية من جيت هاب ---
        event_type = request.headers.get('X-GitHub-Event', 'unknown')
        payload = request.data
        repo_url = payload.get('repository', {}).get('html_url')
        
        if not repo_url:
             return Response({"message": "Skipped: No repo URL"}, status=200)

        # محاولة العثور على الفريق المرتبط بالمستودع
        try:
            team_project = TeamProject.objects.get(github_repo_url=repo_url)
        except TeamProject.DoesNotExist:
            return Response({"message": "Repo not registered in any team"}, status=200)

        # --- [3] تسجيل النشاط وإرسال الإشعارات ---
        if event_type in ['push', 'pull_request', 'issue_comment']:
            # تسجيل النشاط في جدول TeamActivity
            TeamActivity.objects.create(
                team_project=team_project,
                event_type=event_type,
                data=payload
            )
            
            # جلب كل أعضاء الفريق لإرسال إشعارات لهم
            members = team_project.members.all()
            
            # تجهيز لستة الإشعارات (Bulk Create عشان السرعة)
            notifications_to_send = [
                Notification(
                    user=member.candidate,
                    message=f"New team activity: {event_type} in your project '{team_project.team_name}'"
                ) for member in members
            ]
            
            Notification.objects.bulk_create(notifications_to_send)

        return Response({"message": "Webhook processed and Notifications sent!"}, status=200)
    
#--------------------

class ProjectAnalyticsView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk, *args, **kwargs):
        # 1. بنجيب المشروع، ولو مش موجود بنرجع 404
        project = get_object_or_404(Project, pk=pk)

        # 2. حماية (Security): محدش يشوف الإحصائيات دي غير الشركة صاحبة المشروع (أو الأدمن)
        if project.company != request.user and not request.user.is_staff:   
            return Response(
                {"error": "You do not have permission to view stats for this project."}, 
                status=status.HTTP_403_FORBIDDEN
            )

        # 3. بنجيب كل الطلبات (Submissions) اللي متقدمة على المشروع ده
        applications = ProjectApplication.objects.filter(project=project)

        # 4. الحسابات (Analytics):
        total_submissions = applications.count()
        
        # توزيع الحالات (كام واحد Pending، كام Hired، الخ)
        status_counts = applications.values('status').annotate(count=Count('status'))
        status_distribution = {item['status']: item['count'] for item in status_counts}

        # متوسط درجات الطلاب اللي قدموا (لو الموديل بتاعك فيه حقل performance_score)
        avg_score_data = applications.aggregate(
            avg_score=Avg('candidate__candidate_profile__performance_score') 
            # (عدلي المسار ده لو اسم الموديل أو الحقل عندك مختلف)
        )
        average_score = avg_score_data.get('avg_score') or 0

        # 5. تجميع الداتا وإرسالها للفرونت-إيند
        return Response({
            "project_id": project.id,
            "project_title": project.title,
            "overview": {
                "total_submissions": total_submissions,
                "average_candidate_score": round(average_score, 2),
                "status_distribution": status_distribution
            }
        }, status=status.HTTP_200_OK)
    

class TeamProjectAnalyticsView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk, *args, **kwargs):
        team = get_object_or_404(TeamProject, pk=pk)

        # بنجيب كل النشاطات بتاعت الفريق ده من الداتابيز
        activities = TeamActivity.objects.filter(team_project=team)

        # بنعد التوتال
        total_activities = activities.count()

        # بنقسم النشاطات (كام Push، كام Pull Request، الخ)
        activity_distribution = activities.values('event_type').annotate(count=Count('event_type'))
        distribution_dict = {item['event_type']: item['count'] for item in activity_distribution}

        return Response({
            "team_id": team.id,
            "team_name": team.team_name,
            "collaboration_metrics": {
                "total_members": team.members.count(),
                "total_github_activities": total_activities,
                "activity_breakdown": distribution_dict
            }
        }, status=status.HTTP_200_OK)
    

from django.contrib.auth import get_user_model
from django.db.models import Count

User = get_user_model()

# 1. إحصائيات الطالب (Candidate Analytics)
class CandidateAnalyticsView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk, *args, **kwargs):
        candidate = get_object_or_404(User, pk=pk)
        applications = ProjectApplication.objects.filter(candidate=candidate)

        total_applied = applications.count()
        hired_count = applications.filter(status='HIRED').count()
        rejected_count = applications.filter(status='REJECTED').count()

        try:
            score = candidate.candidate_profile.performance_score
        except:
            score = 0

        return Response({
            "candidate_id": candidate.id,
            "candidate_name": candidate.username,
            "performance_overview": {
                "performance_score": score,
                "total_projects_applied": total_applied,
                "hired_projects": hired_count,
                "rejected_projects": rejected_count
            }
        }, status=status.HTTP_200_OK)

class ParseCVView(APIView):
    """
    FR-019: Parses a candidate's uploaded CV file.
    POST /api/projects/parse-cv/
    Body: multipart/form-data with field 'cv_file'
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        cv_file = request.FILES.get('cv_file')
        if not cv_file:
            return Response(
                {"error": "No CV file provided. Send a PDF or DOCX file in the 'cv_file' field."},
                status=status.HTTP_400_BAD_REQUEST
            )

        suffix = os.path.splitext(cv_file.name)[1]
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            for chunk in cv_file.chunks():
                tmp.write(chunk)
            tmp_path = tmp.name

        try:
            result = parse_cv(file_path=tmp_path)
            return Response(result, status=status.HTTP_200_OK)
        except Exception as e:
            return Response(
                {"error": f"CV parsing failed: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)


class ShortlistCandidatesView(APIView):
    """
    FR-020: Generates a ranked shortlist of candidates for a project.
    POST /api/projects/<project_id>/shortlist/
    Body: { "passing_score": 70 }  (optional)
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, project_id, *args, **kwargs):
        project = get_object_or_404(Project, id=project_id)
        if project.company != request.user:
            raise PermissionDenied("Only the project owner can generate a shortlist.")

        applications = ProjectApplication.objects.filter(project=project)
        if not applications.exists():
            return Response(
                {"error": "No candidates have applied to this project yet."},
                status=status.HTTP_400_BAD_REQUEST
            )

        candidates = []
        for app in applications:
            candidates.append({
                "candidate_id":   app.candidate.id,
                "candidate_name": app.candidate.username,
                "final_score":    app.role_fit_score or 0,
                "status":         app.status,
            })

        passing_score = request.data.get("passing_score", 70.0)

        try:
            result = generate_shortlist(
                job_id=str(project_id),
                candidates=candidates,
                passing_score=float(passing_score)
            )
            return Response(result, status=status.HTTP_200_OK)
        except Exception as e:
            return Response(
                {"error": f"Shortlist generation failed: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


    # ... your corrected call_ai_model here

def call_ai_model(submission):
    candidate = submission.candidate
    project   = submission.project
    repo_url  = submission.repo_url

    result = {
        'role_fit_score': 0,
        'cheating_risk':  0,
        'code_quality':   0,
        'efficiency':     0,
        'ai_summary':     ''
    }

    repo_path = None
    try:
        # --- Step 1: GitHub Analysis (FR-021) ---
        try:
            profile         = candidate.candidate_profile
            github_username = getattr(profile, 'github_username', None)
            github_token    = getattr(profile, 'github_token', None)
        except Exception:
            github_username = None
            github_token    = None

        github_result = run_github_analysis(
            username        = github_username,
            candidate_token = github_token,
            project_type    = "individual"
        )

        # --- Step 2: Clone the repo ---
        repo_path = tempfile.mkdtemp()
        subprocess.run(
            ['git', 'clone', repo_url, repo_path],
            check          = True,
            capture_output = True,
            timeout        = 120
        )

        # --- Step 3: Build job requirements from the Project model ---
        job_requirements = {
            'title':           getattr(project, 'title', 'Developer'),
            'required_skills': getattr(project, 'required_skills', []) or [],
            'grading_weights': getattr(project, 'weights', {}) or {}
        }

        # --- Step 4: Grade the project (FR-022) ---
        grade_result = grade_project(
            repo_path        = repo_path,
            job_requirements = job_requirements,
            candidate_name   = candidate.username,
            project_type     = "individual"
        )

        # --- Step 5: Extract scores from breakdown ---
        breakdown    = grade_result.get('breakdown', [])
        code_quality = next(
            (row.get('Score', 0) for row in breakdown if row.get('Metric') == 'Code Quality'),
            0
        )
        efficiency   = next(
            (row.get('Score', 0) for row in breakdown if row.get('Metric') == 'Performance'),
            0
        )
        final_score  = grade_result.get('final_score', 0)

        # --- Step 6: Cheating detection (FR-023) ---
        anti_cheat   = getattr(project, 'anti_cheat_enabled', False)
        cheat_result = detect_cheating(
            repo_path          = repo_path,
            original_score     = final_score,
            anti_cheat_enabled = anti_cheat,
            project_type       = "individual"
        )

        # --- Step 7: Pack results ---
        result['role_fit_score'] = final_score
        result['code_quality']   = code_quality
        result['efficiency']     = efficiency
        result['cheating_risk']  = cheat_result.get('risk_score', 0)
        result['ai_summary']     = grade_result.get('detailed_feedback', '')

    except Exception as e:
        print(f"[KIO AI] Evaluation error: {e}")

    finally:
        if repo_path:
            shutil.rmtree(repo_path, ignore_errors=True)

    return result