from django.test import TestCase
from django.contrib.auth import get_user_model

# بننادي على موديل اليوزر بتاعنا
User = get_user_model()

class UserCreationTest(TestCase):
    
    # 1. التجهيز: دي فانكشن بتشتغل قبل الاختبار ما يبدأ عشان نجهز الداتا
    def setUp(self):
        self.user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpassword123'
        )

    # 2. الاختبار الفعلي: أي فانكشن بتبدأ بكلمة test_ ديجانجو بيشغلها كاختبار
    def test_user_is_created_successfully(self):
        # هنا بنسأل السيستم: هل عدد اليوزرز في الداتابيز بيساوي 1؟
        self.assertEqual(User.objects.count(), 1)
        
        # هنا بنسأله: هل اليوزر اللي اتعمل ده اسمه testuser زي ما طلبنا؟
        self.assertEqual(self.user.username, 'testuser')