from django.db import models
from django.contrib.auth import get_user_model
from projects.models import Project # بنستدعي جدول المشاريع اللي لسه عاملينه

User = get_user_model()

class Submission(models.Model):
    # حالات التقديم (قيد المراجعة، مقبول، مرفوض)
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
    ]

    # 1. الطالب اللي قدم
    candidate = models.ForeignKey(User, on_delete=models.CASCADE, related_name='submissions')
    # 2. المشروع اللي قدم عليه
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='submissions')
    
    # 3. حالة التقديم
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    # 4. تقييم الشركة للطالب (درجة مثلاً من 100، وممكن تكون فاضية في الأول)
    evaluation_score = models.IntegerField(null=True, blank=True)
    # 5. تعليق أو ملاحظات من الشركة للطالب
    feedback = models.TextField(null=True, blank=True)
    
    # وقت التقديم
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # السطر ده سحر: بيمنع الطالب إنه يقدم على نفس المشروع مرتين!
        unique_together = ('candidate', 'project')

    def __str__(self):
        return f"{self.candidate.username} applied to {self.project.title}"