from rest_framework import serializers
from django.contrib.auth import get_user_model
from .models import CompanyProfile, CandidateProfile, Notification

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



# --- Profile Specific Serializers ---
class CompanyProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = CompanyProfile
        # Model fields: company_name, logo, website, location, industry, bio
        # 'description' does NOT exist on the model — the correct field is 'bio'
        fields = ('company_name', 'website', 'location', 'industry', 'bio')


class CandidateProfileSerializer(serializers.ModelSerializer):
    # 1. الحقول بتاعتك الأصلية (camelCase)
    yearsOfExperience = serializers.IntegerField(source='years_of_experience', required=False)
    performanceScore = serializers.FloatField(source='performance_score', required=False)
    
    # 2. المهارات والاهتمامات (بالمترجم الجديد اللي بيغنينا عن get_skills)
    skills = StringArrayField(required=False)
    interests = StringArrayField(required=False) # طلب روان في 4.3
    
    # 3. الحقول المحسوبة بتاعت 4.3
    profile_completion_percentage = serializers.SerializerMethodField()
    github_connected = serializers.SerializerMethodField()

    class Meta:
        model = CandidateProfile
        fields = (
        'full_name', 'phone_number', 'skills', 'resume_url', 
        'yearsOfExperience', 'performanceScore', 'category',
        'date_of_birth', 'gender', 'interests', 'avatar_url', 
        'cv_file_name', 'cv_uploaded_at', 
        'profile_completion_percentage', 'github_connected',
        'github_username', 'github_avatar_url',
        'education', 'address'
)

    # حسبة نسبة اكتمال البروفايل
    def get_profile_completion_percentage(self, obj):
        key_fields = ['full_name', 'skills', 'date_of_birth', 'gender', 'avatar_url', 'cv_file_name']
        filled_fields = sum(1 for field in key_fields if getattr(obj, field, None))
        
        if len(key_fields) == 0: return 0
        return int((filled_fields / len(key_fields)) * 100)

    # حسبة الجيت-هاب مربوط ولا لأ
    def get_github_connected(self, obj):
        return bool(getattr(obj, 'github_token', False))    

# --- Unified User Profile Serializer ---
class UserProfileSerializer(serializers.ModelSerializer):
    profile_data = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ('id', 'email', 'user_type', 'profile_data')
        read_only_fields = ('email', 'user_type') 

    def get_profile_data(self, obj):
        """
        Strict role-first dispatch:
        - Check user_type FIRST, then fetch the matching profile.
        - Wrap each access in a try/except so a missing profile never raises
          RelatedObjectDoesNotExist and crashes the entire endpoint.
        """
        if obj.user_type == User.Role.COMPANY:
            try:
                return CompanyProfileSerializer(obj.company_profile).data
            except Exception:
                return None
        elif obj.user_type == User.Role.CANDIDATE:
            try:
                return CandidateProfileSerializer(obj.candidate_profile).data
            except Exception:
                return None
        return None

    def update(self, instance, validated_data):
        request = self.context.get('request')
        profile_data = request.data.get('profile_data')
        
        if instance.user_type == User.Role.COMPANY and profile_data:
            profile = instance.company_profile
            for attr, value in profile_data.items():
                setattr(profile, attr, value)
            profile.save()
            
        elif instance.user_type == User.Role.CANDIDATE and profile_data:
            profile = instance.candidate_profile
            for attr, value in profile_data.items():
                # هنا بنتأكد إننا بنحول الأسماء لو جاية camelCase من الفرونت
                if attr == 'yearsOfExperience': attr = 'years_of_experience'
                if attr == 'performanceScore': attr = 'performance_score'
                
                # 💡 التريكة الجديدة: عشان لو المهارات جاية Array الفرونت ميبوظش الداتابيز
                if attr in ['skills', 'interests'] and isinstance(value, list):
                    value = ",".join([str(item).strip() for item in value])

                setattr(profile, attr, value)
            profile.save()
            
        return super().update(instance, validated_data)
    

class AdminUserSerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'role', 'is_active', 'date_joined']

    def get_role(self, obj):
        if obj.is_staff: return "Admin"
        if hasattr(obj, 'company_profile'): return "Recruiter"
        return "Candidate"

# --- Auth Serializers ---
class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'email', 'username', 'user_type')


class LoginUserSerializer(serializers.ModelSerializer):
    """
    Minimal user payload embedded inside every login/register response so that
    NextAuth's authorize() callback has enough data to populate the JWT
    (user_type, company_profile, candidate_profile).
    """
    company_profile = serializers.SerializerMethodField()
    candidate_profile = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ('id', 'email', 'username', 'user_type', 'company_profile', 'candidate_profile')

    def get_company_profile(self, obj):
        profile = getattr(obj, 'company_profile', None)
        if profile is None:
            return None
        return {
            'company_name': profile.company_name,
            'website': profile.website,
            'location': profile.location,
        }

    def get_candidate_profile(self, obj):
        profile = getattr(obj, 'candidate_profile', None)
        if profile is None:
            return None
        return {
            'full_name': profile.full_name,
            'avatar_url': profile.avatar_url,
            'category': profile.category,
        }


class CompanyRegisterSerializer(serializers.ModelSerializer):
    firstName = serializers.CharField(write_only=True)
    lastName = serializers.CharField(write_only=True)
    companyName = serializers.CharField(write_only=True)
    phone = serializers.CharField(write_only=True, required=False)
    password = serializers.CharField(write_only=True, style={'input_type': 'password'})

    class Meta:
        model = User
        fields = ('email', 'firstName', 'lastName', 'companyName', 'phone', 'password')
        extra_kwargs = {'email': {'required': True}}

    def create(self, validated_data):
        first_name = validated_data.pop('firstName')
        last_name = validated_data.pop('lastName')
        company_name = validated_data.pop('companyName')
        phone = validated_data.pop('phone', '')
        password = validated_data.pop('password')
        email = validated_data['email']
        
        generated_username = f"{first_name}{last_name}".lower()
        
        user = User.objects.create_user(
            email=email,
            username=generated_username,
            password=password,
            user_type=User.Role.COMPANY # الالتزام بـ user_type
        )
        
        CompanyProfile.objects.create(
            user=user, 
            company_name=company_name
        )
        return user


class CandidateRegisterSerializer(serializers.ModelSerializer):
    firstName = serializers.CharField(write_only=True)
    lastName = serializers.CharField(write_only=True)
    phone = serializers.CharField(write_only=True, required=False)
    cvUrl = serializers.CharField(write_only=True, required=False)
    password = serializers.CharField(write_only=True, style={'input_type': 'password'})

    class Meta:
        model = User
        fields = ('email', 'firstName', 'lastName', 'phone', 'cvUrl', 'password')
        extra_kwargs = {'email': {'required': True}}

    def create(self, validated_data):
        first_name = validated_data.pop('firstName')
        last_name = validated_data.pop('lastName')
        phone = validated_data.pop('phone', '')
        cv_url = validated_data.pop('cvUrl', '')
        password = validated_data.pop('password')
        email = validated_data['email']
        
        full_name = f"{first_name} {last_name}"
        import uuid
        base_username = f"{first_name}{last_name}".lower()
        generated_username = base_username
        while User.objects.filter(username=generated_username).exists():
            generated_username = f"{base_username}{uuid.uuid4().hex[:4]}"
        
        user = User.objects.create_user(
            email=email,
            username=generated_username,
            password=password,
            user_type=User.Role.CANDIDATE # الالتزام بـ user_type
        )
        
        CandidateProfile.objects.create(
            user=user, 
            full_name=full_name,
            phone_number=phone,
            resume_url=cv_url
        )
        
        return user
    

class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ['id', 'message', 'is_read', 'created_at']



class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(required=True)
    new_password = serializers.CharField(required=True)
    confirm_password = serializers.CharField(required=True)

    def validate_current_password(self, value):
        # هنا بنتأكد إن الباسورد القديم اللي اليوزر كاتبه مطابق للي في الداتابيز
        user = self.context['request'].user
        if not user.check_password(value):
            raise serializers.ValidationError("كلمة المرور الحالية غير صحيحة.")
        return value

    def validate(self, data):
        # هنا بنتأكد إن الباسورد الجديد وتأكيده متطابقين
        if data['new_password'] != data['confirm_password']:
            raise serializers.ValidationError({"confirm_password": "كلمة المرور الجديدة غير متطابقة."})
        return data
    


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField(required=True)

class VerifyOTPSerializer(serializers.Serializer):
    email = serializers.EmailField(required=True)
    otp = serializers.CharField(required=True, max_length=6)

class ResetPasswordSerializer(serializers.Serializer):
    reset_token = serializers.CharField(required=True)
    new_password = serializers.CharField(required=True)
    confirm_password = serializers.CharField(required=True)

    def validate(self, data):
        if data['new_password'] != data['confirm_password']:
            raise serializers.ValidationError({"confirm_password": "كلمة المرور الجديدة غير متطابقة."})
        return data