from rest_framework import serializers
# بنجيب موديلات المشاريع من نفس الفولدر
from .models import Project, TeamProject, ProjectApplication, EvaluationDetail, TeamActivity
from django.utils import timezone

# بنروح فولدر اليوزرز نجيب البروفايل
from users.models import CandidateProfile
from django.contrib.auth import get_user_model
User = get_user_model()



class StringArrayField(serializers.Field):
    """
    Custom field to handle array of strings.
    Frontend sends/receives: Array ["skill1", "skill2"]
    Database stores: String "skill1,skill2"
    SEPARATOR: We use a comma ',' to join and split the array.
    """
    SEPARATOR = ',' # توثيق الفاصل زي ما روان طلبت

    def to_representation(self, value):
        if not value:
            return []
        # بنقسم الداتا بناءً على الفاصل الموثق
        return [item.strip() for item in value.split(self.SEPARATOR) if item.strip()]

    def to_internal_value(self, data):
        if isinstance(data, list):
            # بنلزق الداتا بناءً على الفاصل الموثق
            return self.SEPARATOR.join([str(item).strip() for item in data])
        return data



class CandidateProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = CandidateProfile
        fields = '__all__'


class ProjectApplicationSerializer(serializers.ModelSerializer):
    # السطر ده بس اللي ضفناه عشان روان تقرأ اسم الطالب
    candidate_name = serializers.CharField(source='candidate.candidate_profile.full_name', read_only=True)

    class Meta:
        model = ProjectApplication
        fields = ['status','id', 'candidate_name', 'candidate', 'project', 'status', 'role_fit_score', 'cheating_risk', 'code_quality', 'efficiency', 'ai_summary', 'repo_url', 'submitted_at']
        read_only_fields = ['role_fit_score', 'cheating_risk', 'code_quality', 'efficiency', 'ai_summary', 'submitted_at']# --- Team Projects Serializers ---



# 1. المفتش اللي هيعرض بيانات التيم بعد ما يتكريت
class TeamProjectSerializer(serializers.ModelSerializer):
    class Meta:
        model = TeamProject
        fields = ('id', 'original_project', 'team_name', 'github_repo_url', 'created_at')

# 2. المفتش اللي هيستقبل البيانات من الـ Frontend (اسم التيم وأرقام الطلبة)
class TeamProjectCreateSerializer(serializers.Serializer):
    team_name = serializers.CharField(max_length=255)
    github_repo_url = serializers.URLField(required=False, allow_blank=True)
    # ده حقل بياخد لستة أرقام (IDs)
    candidate_ids = serializers.ListField(
        child=serializers.IntegerField(), write_only=True
    )

    # دالة حماية: بنتأكد إن الأرقام اللي مبعوتة دي لطلبة بجد مش مجرد أرقام عشوائية
    def validate_candidate_ids(self, value):
        users = User.objects.filter(id__in=value, user_type=User.Role.CANDIDATE)
        if len(users) != len(value):
            raise serializers.ValidationError("Some candidate IDs are invalid or not candidates.")
        return value
    


class ProjectSerializer(serializers.ModelSerializer):
    # 1. الحقول الأساسية المربوطة (بنحولها من snake_case لـ camelCase باستخدام source)
    companyName = serializers.CharField(source='company.company_profile.company_name', read_only=True)
    createdAt = serializers.DateTimeField(source='created_at', read_only=True)
    
    # استخدام المترجم السحري
    requiredSkills = StringArrayField(source='required_skills', required=False) 
    additionalSkills = StringArrayField(source='additional_skills', required=False) 
    tags = StringArrayField(required=False)
    
    # 2. باقي الحقول اللي محتاجة تتحول لـ camelCase
    estimatedHours = serializers.IntegerField(source='estimated_hours', required=False)
    tasksRequirements = serializers.CharField(source='tasks_requirements', required=False, allow_blank=True)
    nextSteps = serializers.CharField(source='next_steps', required=False, allow_blank=True)
    
    # افترضت إن دول متسميين في الموديل بالـ snake_case (لو هما camelCase في الموديل شيلي الـ source)
    teamRoles = serializers.JSONField(source='team_roles', required=False)
    starterTemplate = serializers.URLField(source='starter_template', required=False, allow_blank=True)
    passingScore = serializers.IntegerField(source='passing_score', required=False)

    baseRepo = serializers.URLField(source='starter_repo_url', required=False, allow_blank=True, allow_null=True)

    # حقول عادية
    instructions = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    deadline = serializers.DateTimeField(required=False, allow_null=True)
    
    # 3. الحقول المحسوبة (اسمها لازم يكون camelCase)
    difficultyLevel = serializers.SerializerMethodField()
    daysLeft = serializers.SerializerMethodField()

    class Meta:
        model = Project
        # 4. لستة الـ fields هنا كلها بقت camelCase بالمللي!
        fields = (
            'id', 'company', 'companyName', 'title', 'description', 
            'requiredSkills', 'instructions', 'visibility', 'createdAt',
            'difficultyLevel', 'deadline', 'daysLeft',
            'estimatedHours', 'role', 'overview', 'additionalSkills',
            'goals', 'tasksRequirements', 'deliverables', 'nextSteps',
            'teamRoles', 'tags', 'starterTemplate', 'baseRepo', 'passingScore'
        )
        read_only_fields = ('company', 'createdAt')

    # 5. دوال الحساب لازم يكون اسمها get_ + اسم الحقل (بالـ camelCase برضه)
    def get_difficultyLevel(self, obj):
        DIFFICULTY_DISPLAY_MAP = {
            'JUNIOR': 'Junior',
            'MIDDLE': 'Intermediate',
            'SENIOR': 'Senior',
        }
        return DIFFICULTY_DISPLAY_MAP.get(obj.difficulty_level, obj.difficulty_level)

    def get_daysLeft(self, obj):
        if not getattr(obj, 'deadline', None):
            return 0
        from django.utils import timezone
        delta = (obj.deadline.date() - timezone.now().date()).days
        return max(delta, 0)



class SubmissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectApplication
        fields = ['id', 'project', 'repo_url', 'status', 'submitted_at']
        read_only_fields = ['status', 'submitted_at']

    def create(self, validated_data):
        # بنربط التقديم بالطالب اللي عامل Login حالياً
        user = self.context['request'].user
        # 2. بنشيل candidate من الـ validated_data لو كانت موجودة بالغلط عشان ميعملش Conflict
        validated_data.pop('candidate', None)
        return ProjectApplication.objects.create(candidate=user, **validated_data)


class EvaluationResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = EvaluationDetail
        # دي الحقول الحقيقية اللي موجودة في الموديل بتاعك
        fields = ['id', 'technical_metrics', 'hr_feedback']





class CandidateApplicationSerializer(serializers.ModelSerializer):
    # بنجيب اسم المشروع واسم الشركة من العلاقات
    project_title = serializers.CharField(source='project.title', read_only=True)
    
    # التعديل الأخير في المشروع كله: شيلنا كلمة .user الزيادة
    company_name = serializers.CharField(source='project.company.company_profile.company_name', read_only=True)
    
    # روان عايزة الحقل ده يرجع باسم applied_at
    applied_at = serializers.DateTimeField(source='submitted_at', read_only=True)

    class Meta:
        model = ProjectApplication
        # الحقول المطلوبة في تقرير روان
        fields = ['id', 'project_title', 'company_name', 'applied_at', 'status']




class CompanyProjectListSerializer(serializers.ModelSerializer):
    created_at = serializers.DateTimeField(read_only=True)
    applicants = serializers.IntegerField(read_only=True)
    passed = serializers.IntegerField(read_only=True)
    progress = serializers.SerializerMethodField()
    days_left = serializers.SerializerMethodField()
    
    # استخدام المترجم هنا كمان
    required_skills = StringArrayField()
    difficulty_level = serializers.SerializerMethodField()

    class Meta:
        model = Project
        fields = [
            'id', 'title', 'description', 'difficulty_level', 'visibility',
            'applicants', 'passed', 'progress', 'days_left', 'created_at',
            'required_skills'
        ]

    def get_progress(self, obj):
        applicants_count = getattr(obj, 'applicants', 0)
        if applicants_count == 0:
            return 0
        evaluated = obj.applications.exclude(status='PENDING').count()
        return int((evaluated / applicants_count) * 100)

    def get_applicants(self, obj):
        # بنفترض إن related_name في الموديل اسمه applications
        return obj.applications.count()
    
    # حساب عدد اللي نجحوا (A2)
    def get_passed(self, obj):
        return obj.applications.filter(status='PASSED').count()

    def get_days_left(self, obj):
        if not getattr(obj, 'deadline', None):
            return 0
        delta = (obj.deadline.date() - timezone.now().date()).days
        return max(delta, 0)
    

    # حساب نسبة التقدم (A3) - (عدد الناجحين / عدد المتقدمين * 100)
    def get_progress(self, obj):
        total = self.get_applicants(obj)
        if total == 0:
            return 0
        passed_count = self.get_passed(obj)
        return int((passed_count / total) * 100)

    def get_difficulty_level(self, obj):
        DIFFICULTY_DISPLAY_MAP = {
            'JUNIOR': 'Junior',
            'MIDDLE': 'Intermediate',
            'SENIOR': 'Senior',
        }
        return DIFFICULTY_DISPLAY_MAP.get(obj.difficulty_level, obj.difficulty_level)