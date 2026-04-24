from rest_framework.test import APITestCase
from rest_framework import status
from django.contrib.auth import get_user_model
from .models import Project, ProjectApplication
from unittest.mock import patch

User = get_user_model()

class ProjectPermissionsTest(APITestCase):
    
    def setUp(self):
        # 1. بنجهز يوزر عشان نختبر بيه
        self.user = User.objects.create_user(username='teststudent', password='password123')
        
        # 2. ده اللينك اللي عايزين نختبره (تأكدي إن ده مسار المشاريع بتاعك)
        self.projects_url = '/api/projects/' 

    def test_unauthenticated_user_cannot_access_projects(self):
        # يوزر (مش عامل لوجن) بيحاول يطلب لستة المشاريع
        response = self.client.get(self.projects_url)
        
        # لازم السيرفر يطرده ويديله كود 401 (Unauthorized)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_authenticated_user_can_access_projects(self):
        # بنعمل "تسجيل دخول وهمي" لليوزر بتاعنا
        self.client.force_authenticate(user=self.user)
        
        # اليوزر (المسجل) بيحاول يطلب لستة المشاريع
        response = self.client.get(self.projects_url)
        
        # لازم السيرفر يرحب بيه ويديله كود 200 (OK)
        self.assertEqual(response.status_code, status.HTTP_200_OK)




User = get_user_model()

class ProjectSubmissionTest(APITestCase):

    def setUp(self):
        # 1. إنشاء يوزر للطالب ببيانات فريدة تماماً
        self.candidate_user = User.objects.create_user(
            username='candidate_test_user', 
            email='candidate_unique@test.com', 
            password='password123'
        )
        
        # 2. إنشاء يوزر للشركة ببيانات فريدة
        self.company_user = User.objects.create_user(
            username='company_test_user', 
            email='company_unique@test.com', 
            password='password123'
        )

        # 3. إنشاء مشروع وهمي عشان الطالب يقدم عليه
        # ملاحظة: اتأكدي إن حقل الشركة في موديل Project بياخد User 
        # لو بياخد CompanyProfile يبقى هنحتاج نكريت البروفايل الأول
        self.project = Project.objects.create(
            title="AI Recruitment System Project",
            description="Build a system using Django",
            company=self.company_user 
        )

        # اللينك بتاع التقديم (تأكدي إنه مطابق للي في urls.py)
        self.submit_url = '/api/projects/submit/'

    def test_authenticated_candidate_can_submit(self):
        # تسجيل دخول الطالب
        self.client.force_authenticate(user=self.candidate_user)

        data = {
            "project": self.project.id,
            "repo_url": "https://github.com/moshira/my-project", # غيرنا الاسم هنا لـ repo_url
            "notes": "I implemented all requirements." # لو مش عندك حقل نوتس في الموديل امسحي السطر ده
        }

        response = self.client.post(self.submit_url, data)
        
        # لازم يرجع 201 Created
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        # نتأكد إن التقديم اتسيف في الداتابيز
        self.assertEqual(ProjectApplication.objects.count(), 1)
        self.assertEqual(ProjectApplication.objects.first().candidate, self.candidate_user)

    def test_unauthenticated_user_cannot_submit(self):
        # يوزر مش عامل لوجن بيحاول يرفع حل
        data = {
            "project": self.project.id,
            "github_link": "https://github.com/hacker/malicious",
        }
        response = self.client.post(self.submit_url, data)
        
        # لازم يرجع 401 Unauthorized
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

# السطر ده هو السحر: بنقوله استبدل الفانكشن الحقيقية (اللي لسه هتتعمل) بالدوبلير
    # (هتفترضي مسار الفانكشن حسب ما هتتفقوا، هنا افترضنا إنها في views)
    @patch('projects.views.call_ai_model') 
    def test_submission_triggers_ai_evaluation(self, mock_ai):
        # 1. بنلقن الدوبلير الكلام اللي هيقوله (النتيجة الوهمية)
        mock_ai.return_value = {
            "role_fit_score": 95,
            "cheating_risk": 5,
            "code_quality": 90,
            "efficiency": 85,
            "ai_summary": "Great structure and clean code."
        }

        # 2. بنعمل تسجيل دخول للطالب
        self.client.force_authenticate(user=self.candidate_user)

        # 3. الطالب بيقدم عادي جداً
        data = {
            "project": self.project.id,
            "repo_url": "https://github.com/moshira/awesome-project",
        }
        response = self.client.post(self.submit_url, data)
        
        # 4. نتأكد إن التقديم نجح (201)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

        # 5. هنا بقى الإثبات! نتأكد إن السيستم بتاعنا "حاول" يكلم الـ AI فعلاً
        # لو الفانكشن دي متندَهتش، الـ Test ده هيفشل
        mock_ai.assert_called_once()
        
        # (اختياري) ممكن نتأكد كمان إن التقييم اتسجل في الداتابيز
        application = ProjectApplication.objects.get(id=response.data['id'])
        self.assertEqual(application.role_fit_score, 95)