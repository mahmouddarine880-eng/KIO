from django.db import models
from django.contrib.auth import get_user_model
from django.core.validators import MinValueValidator, MaxValueValidator

User = get_user_model()

# --- Project Models ---
class Project(models.Model):
    VISIBILITY_CHOICES = [
        ('public', 'Public'),
        ('private', 'Private'),
    ]
    
    DIFFICULTY_CHOICES = [
        ('JUNIOR', 'Junior'),
        ('MIDDLE', 'Middle'),
        ('SENIOR', 'Senior'),
    ]

    company = models.ForeignKey(User, on_delete=models.CASCADE, related_name='projects')
    title = models.CharField(max_length=255)
    description = models.TextField()
    required_skills = models.TextField(help_text="مثال: Python, Django, React")
# التعديل: ضفنا null=True, blank=True عشان ميبقاش إجباري
    instructions = models.TextField(null=True, blank=True)
    visibility = models.CharField(max_length=10, choices=VISIBILITY_CHOICES, default='public')
    deadline = models.DateTimeField(null=True, blank=True)
    
    difficulty_level = models.CharField(max_length=20, choices=DIFFICULTY_CHOICES, default='JUNIOR')
    anti_cheat_enabled = models.BooleanField(default=True)

    starter_repo_url = models.URLField(blank=True, null=True)
    
    weight_code_quality = models.IntegerField(default=25)
    weight_efficiency = models.IntegerField(default=25)
    weight_role_fit = models.IntegerField(default=25)
    weight_problem_solving = models.IntegerField(default=25)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


    # الحقول الجديدة اللي التقرير طالبها
    estimated_hours = models.PositiveIntegerField(null=True, blank=True)
    role = models.CharField(max_length=100, null=True, blank=True)
    overview = models.TextField(null=True, blank=True)
    additional_skills = models.TextField(null=True, blank=True)
    goals = models.TextField(null=True, blank=True)
    tasks_requirements = models.TextField(null=True, blank=True)
    deliverables = models.TextField(null=True, blank=True)
    next_steps = models.TextField(null=True, blank=True)

    # 1. حقل الأدوار في التيم (بياخد داتا على شكل JSON)
    teamRoles = models.JSONField(null=True, blank=True, default=dict)
    # 2. حقل التاجز (هنخليه نص عشان الداتابيز، وهنحوله لـ Array في السيرياليزر)
    tags = models.TextField(null=True, blank=True)
    # 3. لينك القالب المبدئي
    starterTemplate = models.URLField(null=True, blank=True)
    # 4. درجة النجاح (وعملنا حماية عشان متبقاش أقل من 0 ولا أكتر من 100)
    passingScore = models.IntegerField(
        null=True, 
        blank=True, 
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )

    def __str__(self):
        return f"{self.title} - {self.company.username}"


# --- Team Projects Models ---

class TeamProject(models.Model):
    original_project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='team_projects')
    team_name = models.CharField(max_length=255)
    github_repo_url = models.URLField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.team_name} - {self.original_project.title}"


class TeamMember(models.Model):
    team = models.ForeignKey(TeamProject, on_delete=models.CASCADE, related_name='members')
    candidate = models.ForeignKey(User, on_delete=models.CASCADE, related_name='team_memberships')
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('team', 'candidate')

    def __str__(self):
        return f"{self.candidate.username} in {self.team.team_name}"


# --- Application & Evaluation Models ---

class ProjectApplication(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'Pending'),
        ('TECHNICAL_REVIEW', 'Technical Review'),
        ('PASSED', 'Passed'),
        ('HIRED', 'Hired'),
        ('NOT_SELECTED', 'Not Selected'),
    ]
    
    candidate = models.ForeignKey(User, on_delete=models.CASCADE, related_name='applications')
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='applications')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')

    role_fit_score = models.IntegerField(default=0)
    cheating_risk = models.IntegerField(default=0)
    code_quality = models.IntegerField(default=0)
    efficiency = models.IntegerField(default=0)
    ai_summary = models.TextField(blank=True, null=True)
    repo_url = models.URLField(max_length=500, blank=True, null=True)
    
    submitted_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.candidate.username} -> {self.project.title}"


class EvaluationDetail(models.Model):
    application = models.OneToOneField(ProjectApplication, on_delete=models.CASCADE, related_name='evaluation_detail')
    technical_metrics = models.JSONField(default=dict) 
    hr_feedback = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Evaluation Detail for Application {self.application.id}"


class ApplicationHistory(models.Model):
    application = models.ForeignKey(ProjectApplication, on_delete=models.CASCADE, related_name='history')
    old_status = models.CharField(max_length=20)
    new_status = models.CharField(max_length=20)
    changed_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"History: {self.old_status} to {self.new_status}"


class TeamActivity(models.Model):
    team_project = models.ForeignKey(
        TeamProject, 
        on_delete=models.CASCADE, 
        related_name='activities'
    )
    # نوع النشاط (مثلاً: commit, pull_request, issue_comment)
    event_type = models.CharField(max_length=50)
    # بنخزن بيانات النشاط الجاية من جيت هاب (زي اسم الكوميت أو اللينك)
    data = models.JSONField(default=dict)
    # خليناه null=True عشان لو حبينا نعدل براحتنا في المستقبل
    timestamp = models.DateTimeField(auto_now_add=True, null=True, blank=True)

    def __str__(self):
        return f"{self.event_type} - {self.team_project.team_name}"