from django.contrib.auth.models import AbstractUser
from django.db import models

class CustomUser(AbstractUser):
    class Role(models.TextChoices):
        COMPANY = "COMPANY", "Company"
        CANDIDATE = "CANDIDATE", "Candidate"

    email = models.EmailField(unique=True)
    user_type = models.CharField(
        max_length=20, 
        choices=Role.choices, 
        default=Role.CANDIDATE
    )

    # بنخلي الإيميل هو اللي بنستخدمه في الـ Login بدل الـ Username
    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']

    def __str__(self):
        return f"{self.email} ({self.user_type})"


class CompanyProfile(models.Model):
    user = models.OneToOneField(CustomUser, on_delete=models.CASCADE, related_name='company_profile')
    company_name = models.CharField(max_length=255)
    logo = models.ImageField(upload_to='company_logos/', blank=True, null=True)
    website = models.URLField(blank=True, null=True)
    location = models.CharField(max_length=255, blank=True, null=True)
    industry = models.CharField(max_length=255, blank=True, null=True, help_text="مثال: Telecommunications / Tech")
    bio = models.TextField(blank=True, null=True)

    def __str__(self):
        return self.company_name


class CandidateProfile(models.Model):
    user = models.OneToOneField(
        CustomUser, 
        on_delete=models.CASCADE, 
        related_name='candidate_profile'
    )


    full_name = models.CharField(max_length=255)
    phone_number = models.CharField(max_length=20, blank=True, null=True)
    skills = models.TextField(help_text="Enter skills separated by commas", blank=True, null=True)
    resume_url = models.URLField(blank=True, null=True)
    age = models.IntegerField(blank=True, null=True)
    address = models.CharField(max_length=255, blank=True, null=True)
    education = models.CharField(max_length=255, blank=True, null=True)

    GENDER_CHOICES = [
        ('male', 'Male'),
        ('female', 'Female'),
        ('other', 'Other'),
    ]
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=20, choices=GENDER_CHOICES, null=True, blank=True)
    interests = models.TextField(null=True, blank=True) # هنستخدم المترجم عشان ترجع Array
    avatar_url = models.URLField(null=True, blank=True)

    # ضيفي الحقلين دول جوه CandidateProfile
    cv_file = models.FileField(upload_to='cvs/', null=True, blank=True)
    cv_file_name = models.CharField(max_length=255, null=True, blank=True)
    cv_uploaded_at = models.DateTimeField(null=True, blank=True)
    
    # --- Social Auth Data (مهمة عشان اللوجين اللي عملناه النهاردة) ---
    github_token = models.CharField(max_length=255, blank=True, null=True)
    github_username = models.CharField(max_length=100, null=True, blank=True)
    github_avatar_url = models.URLField(null=True, blank=True)
    linkedin_id = models.CharField(max_length=255, blank=True, null=True)
    
    
    # --- HR Categorization System Fields ---
    years_of_experience = models.IntegerField(default=0, help_text="Total years of work experience")
    performance_score = models.FloatField(default=0.0, help_text="Past performance score out of 100")

    CATEGORY_CHOICES = (
        ('JUNIOR', 'Junior / Needs Training'),
        ('MID_LEVEL', 'Solid Mid-Level'),
        ('SENIOR', 'Senior Professional'),
        ('READY_FOR_PROMOTION', 'Top Tier - Ready for Promotion'),
    )
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES, blank=True, null=True)

    def __str__(self):
        return f"{self.full_name} - {self.get_category_display() if self.category else 'Uncategorized'}"

    # الخوارزمية الخاصة بيكي
    def classify_candidate(self):
        # الحسبة بناءً على 40% خبرة و 60% أداء
        experience_weight = (self.years_of_experience / 10.0) * 100 * 0.4 
        performance_weight = self.performance_score * 0.6
        final_score = experience_weight + performance_weight

        if final_score >= 85:
            self.category = 'READY_FOR_PROMOTION'
        elif final_score >= 65:
            self.category = 'SENIOR'
        elif final_score >= 40:
            self.category = 'MID_LEVEL'
        else:
            self.category = 'JUNIOR'
            
    def save(self, *args, **kwargs):
        self.classify_candidate()
        super().save(*args, **kwargs)


class Notification(models.Model):
    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE, related_name='notifications')
    message = models.CharField(max_length=255)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Notification for {self.user.email} - Read: {self.is_read}"