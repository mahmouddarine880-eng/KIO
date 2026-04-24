from rest_framework import generics, status, permissions, viewsets, serializers
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import RefreshToken, AccessToken
from rest_framework_simplejwt.views import (
    TokenObtainPairView as BaseTokenObtainPairView,
    TokenRefreshView as BaseTokenRefreshView,
)
from rest_framework.exceptions import PermissionDenied
from django.contrib.auth import get_user_model
import requests
from django.shortcuts import redirect
from django.http import HttpResponseRedirect
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.decorators import action
from django.db.models import Count, Q
from rest_framework.parsers import MultiPartParser, FormParser
from django.utils import timezone
import os
import json
import base64
import secrets
import random
import uuid
from django.core.cache import cache
from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist




from .models import CompanyProfile, CandidateProfile, Notification
from projects.models import Project, ProjectApplication
from .serializers import (
    UserSerializer,
    LoginUserSerializer,
    CompanyRegisterSerializer,
    UserProfileSerializer,
    CandidateRegisterSerializer,
    NotificationSerializer,
    CandidateProfileSerializer,
    AdminUserSerializer,
    CompanyProfileSerializer,
    ChangePasswordSerializer,
    ResetPasswordSerializer,
    VerifyOTPSerializer,
    ForgotPasswordSerializer,
)

User = get_user_model()

# ─── Custom Login / Refresh (unified token key) ───────────────────────────────

class CustomLoginView(BaseTokenObtainPairView):
    """
    Replaces the standard TokenObtainPairView.
    Returns { token, refresh_token, user } instead of { access, refresh }
    so that NextAuth's authorize() callback receives both the tokens and
    enough user data (user_type, profiles) to populate the JWT session.
    """
    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        if response.status_code == 200:
            raw = response.data
            user_id = AccessToken(raw['access'])['user_id']
            user = User.objects.select_related(
                'company_profile', 'candidate_profile'
            ).get(id=user_id)
            return Response({
                "token": raw['access'],
                "refresh_token": raw['refresh'],
                "user": LoginUserSerializer(user).data,
            }, status=status.HTTP_200_OK)
        return response


class CustomTokenRefreshView(BaseTokenRefreshView):
    """
    Replaces the standard TokenRefreshView.
    Returns { token } instead of { access } for consistency.
    """
    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        if response.status_code == 200:
            return Response({"token": response.data['access']}, status=status.HTTP_200_OK)
        return response

# ─── Registration Views ────────────────────────────────────────────────────────

class CandidateRegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    serializer_class = CandidateRegisterSerializer
    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        refresh = RefreshToken.for_user(user)
        user.refresh_from_db()
        return Response({
            "user": LoginUserSerializer(user).data,
            "token": str(refresh.access_token),
            "refresh_token": str(refresh),
        }, status=status.HTTP_201_CREATED)


class CompanyRegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    serializer_class = CompanyRegisterSerializer
    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        refresh = RefreshToken.for_user(user)
        user.refresh_from_db()
        return Response({
            "user": LoginUserSerializer(user).data,
            "token": str(refresh.access_token),
            "refresh_token": str(refresh),
        }, status=status.HTTP_201_CREATED)

# --- Profile & Management Views ---

class UserProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = UserProfileSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        return self.request.user

from rest_framework.exceptions import PermissionDenied

class CandidateListView(generics.ListAPIView):
    # 1. لازم يكون عامل Login الأول
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = CandidateProfileSerializer

    def get_queryset(self):
        # 2. نتأكد إن اليوزر ده معاه بروفايل شركة، لو لأ نطرده بره!
        if not getattr(self.request.user, 'company_profile', None):
            raise PermissionDenied("Only companies can view the candidate list.")
            
        # 3. لو شركة، نرجعله كل الطلبة مترتبين بالأعلى تقييماً زي ما إنتي كنتي عاملة
        return CandidateProfile.objects.all().order_by('-performance_score')

class AdminUserListView(generics.ListAPIView):
    serializer_class = UserProfileSerializer
    permission_classes = [permissions.IsAdminUser]

    def get_queryset(self):
        return User.objects.all().order_by('-date_joined')

# --- Auth & Social Views ---

class LogoutView(generics.GenericAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = serializers.Serializer

    def post(self, request):
        try:
            refresh_token = request.data["refresh"]
            token = RefreshToken(refresh_token)
            token.blacklist()
            return Response(status=status.HTTP_205_RESET_CONTENT)
        except Exception:
            return Response(status=status.HTTP_400_BAD_REQUEST)
# ─── Social Auth Helpers ──────────────────────────────────────────────────────

def _encode_state(role: str) -> str:
    """Encode role + CSRF nonce into a URL-safe base64 state string."""
    payload = json.dumps({'role': role, 'nonce': secrets.token_hex(16)})
    return base64.urlsafe_b64encode(payload.encode()).decode()


def _decode_state(state: str) -> dict:
    """Decode the state string; return defaults on any error."""
    try:
        # Add padding in case it was stripped
        padded = state + '==' * (4 - len(state) % 4)
        return json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
    except Exception:
        return {}


def _role_to_user_type(role: str):
    """Map frontend role strings to Django User.Role enum values."""
    role = (role or '').lower()
    if role in ('company', 'recruiter'):
        return User.Role.COMPANY
    return User.Role.CANDIDATE


def _unique_username(preferred: str) -> str:
    """
    Return `preferred` if it is not already taken, otherwise append a short
    UUID suffix until we find a free slot.  Prevents UNIQUE constraint errors
    when two social providers share the same handle (e.g. "john" on both
    GitHub and Google).
    """
    base = (preferred or 'user')[:20]
    candidate = base
    while User.objects.filter(username=candidate).exists():
        candidate = f"{base[:14]}_{uuid.uuid4().hex[:6]}"
    return candidate


def _social_get_or_create(email: str, preferred_username: str, user_type, display_name: str):
    """
    Safe replacement for get_or_create in social auth callbacks.

    - Looks up the user by **email only** (the only truly unique identifier
      from an OAuth provider).
    - If the user already exists we return them as-is; we never overwrite
      their stored user_type (they may have changed it deliberately).
    - If the user is brand-new we generate a guaranteed-unique username and
      create both the User row and the correct profile in one go.
    """
    try:
        user = User.objects.get(email=email)
        return user, False
    except User.DoesNotExist:
        pass

    username = _unique_username(preferred_username)
    user = User.objects.create_user(
        email=email,
        username=username,
        user_type=user_type,
        password=None,  # unusable password — social-only account
    )
    _create_profile_for_user(user, display_name)
    return user, True


def _create_profile_for_user(user, social_name: str):
    """Create the correct profile type based on the user's user_type."""
    if user.user_type == User.Role.COMPANY:
        if not CompanyProfile.objects.filter(user=user).exists():
            CompanyProfile.objects.create(
                user=user,
                company_name=social_name or user.username or "My Company",
            )
    else:
        if not CandidateProfile.objects.filter(user=user).exists():
            CandidateProfile.objects.create(
                user=user,
                full_name=social_name or user.username or "",
            )


def _build_frontend_redirect(user) -> str:
    """Build the Next.js social-callback URL with JWT tokens embedded."""
    refresh = RefreshToken.for_user(user)
    access = str(refresh.access_token)
    refresh_str = str(refresh)
    frontend = getattr(settings, 'FRONTEND_URL', 'http://localhost:3000').rstrip('/')
    return (
        f"{frontend}/auth/social-callback"
        f"?access={access}&refresh={refresh_str}&user_type={user.user_type}"
    )


#--------
class GitHubLoginRedirectView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        # Read role from ?role= query param; default to 'candidate'
        role = request.GET.get('role', 'candidate')
        state = _encode_state(role)
        github_auth_url = (
            f"https://github.com/login/oauth/authorize"
            f"?client_id={settings.GITHUB_CLIENT_ID}"
            f"&scope=user:email"
            f"&state={state}"
        )
        return redirect(github_auth_url)


#-------
class GitHubCallbackView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        code = request.GET.get('code')
        if not code:
            return Response({"error": "No code provided"}, status=400)

        # Decode role from state
        state_data = _decode_state(request.GET.get('state', ''))
        user_type = _role_to_user_type(state_data.get('role', 'candidate'))

        # Exchange code for GitHub access token
        token_res = requests.post(
            "https://github.com/login/oauth/access_token",
            data={
                'client_id': settings.GITHUB_CLIENT_ID,
                'client_secret': settings.GITHUB_CLIENT_SECRET,
                'code': code,
            },
            headers={'Accept': 'application/json'},
        )
        gh_access_token = token_res.json().get('access_token')
        if not gh_access_token:
            return Response({"error": "GitHub token exchange failed"}, status=400)

        user_data = requests.get(
            "https://api.github.com/user",
            headers={'Authorization': f'Bearer {gh_access_token}'},
        ).json()

        email = user_data.get('email') or f"{user_data.get('login')}@github-noreply.com"
        display_name = user_data.get('name') or user_data.get('login') or ''
        preferred_username = user_data.get('login') or email.split('@')[0]

        user, _ = _social_get_or_create(email, preferred_username, user_type, display_name)
        return HttpResponseRedirect(_build_frontend_redirect(user))


#--------
class LinkedInLoginRedirectView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        role = request.GET.get('role', 'candidate')
        state = _encode_state(role)
        linkedin_auth_url = (
            f"https://www.linkedin.com/oauth/v2/authorization"
            f"?response_type=code"
            f"&client_id={settings.LINKEDIN_CLIENT_ID}"
            f"&redirect_uri={settings.LINKEDIN_REDIRECT_URI}"
            f"&scope=openid%20profile%20email"
            f"&state={state}"
        )
        return redirect(linkedin_auth_url)


#-------
class LinkedInCallbackView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        code = request.GET.get('code')
        if not code:
            return Response({"error": "No code provided"}, status=400)

        state_data = _decode_state(request.GET.get('state', ''))
        user_type = _role_to_user_type(state_data.get('role', 'candidate'))

        token_res = requests.post(
            "https://www.linkedin.com/oauth/v2/accessToken",
            data={
                'grant_type': 'authorization_code',
                'code': code,
                'redirect_uri': settings.LINKEDIN_REDIRECT_URI,
                'client_id': settings.LINKEDIN_CLIENT_ID,
                'client_secret': settings.LINKEDIN_CLIENT_SECRET,
            },
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
        )
        li_access_token = token_res.json().get('access_token')
        if not li_access_token:
            return Response({"error": "LinkedIn token exchange failed"}, status=400)

        user_data = requests.get(
            "https://api.linkedin.com/v2/userinfo",
            headers={'Authorization': f'Bearer {li_access_token}'},
        ).json()

        email = user_data.get('email')
        if not email:
            return Response({"error": "LinkedIn did not return an email"}, status=400)

        display_name = f"{user_data.get('given_name', '')} {user_data.get('family_name', '')}".strip()
        preferred_username = f"li_{user_data.get('sub', email)[:10]}"

        user, _ = _social_get_or_create(email, preferred_username, user_type, display_name)
        return HttpResponseRedirect(_build_frontend_redirect(user))


#--------
class GoogleLoginRedirectView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        role = request.GET.get('role', 'candidate')
        state = _encode_state(role)
        google_auth_url = (
            "https://accounts.google.com/o/oauth2/auth"
            f"?client_id={settings.GOOGLE_CLIENT_ID}"
            f"&redirect_uri={settings.GOOGLE_REDIRECT_URI}"
            "&response_type=code"
            "&scope=openid%20email%20profile"
            "&access_type=offline"
            "&prompt=select_account"
            f"&state={state}"
        )
        return redirect(google_auth_url)


#-------
class GoogleCallbackView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        code = request.GET.get('code')
        if not code:
            return Response({"error": "No code provided"}, status=400)

        state_data = _decode_state(request.GET.get('state', ''))
        user_type = _role_to_user_type(state_data.get('role', 'candidate'))

        # Exchange auth code for tokens
        token_res = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                'code': code,
                'client_id': settings.GOOGLE_CLIENT_ID,
                'client_secret': settings.GOOGLE_CLIENT_SECRET,
                'redirect_uri': settings.GOOGLE_REDIRECT_URI,
                'grant_type': 'authorization_code',
            },
        )
        google_access_token = token_res.json().get('access_token')
        if not google_access_token:
            return Response({"error": "Google token exchange failed"}, status=400)

        # Fetch user profile
        user_data = requests.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={'Authorization': f'Bearer {google_access_token}'},
        ).json()

        email = user_data.get('email')
        if not email:
            return Response({"error": "Google did not return an email"}, status=400)

        display_name = user_data.get('name') or ''
        preferred_username = f"g_{user_data.get('sub', email)[:12]}"

        user, _ = _social_get_or_create(email, preferred_username, user_type, display_name)
        return HttpResponseRedirect(_build_frontend_redirect(user))


#---------
# --- Notifications ---

class NotificationListView(generics.ListAPIView):
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]
    def get_queryset(self):
        return Notification.objects.filter(user=self.request.user).order_by('-created_at')

class MarkNotificationReadView(generics.UpdateAPIView):
    queryset = Notification.objects.all()
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]
    def perform_update(self, serializer):
        if self.get_object().user != self.request.user:
            raise PermissionDenied("Not your notification.")
        serializer.save(is_read=True)



# 1. قائمة المستخدمين مع البحث والفلترة
class AdminUserListView(generics.ListAPIView):
    serializer_class = AdminUserSerializer
    permission_classes = [permissions.IsAdminUser]

    def get_queryset(self):
        queryset = User.objects.all().order_by('-date_joined')
        role = self.request.query_params.get('role')
        search = self.request.query_params.get('search')
        
        if role == 'recruiter':
            queryset = queryset.filter(company_profile__isnull=False)
        elif role == 'candidate':
            queryset = queryset.filter(candidate_profile__isnull=False)
            
        if search:
            queryset = queryset.filter(username__icontains=search) | queryset.filter(email__icontains=search)
            
        return queryset

# 2. إحصائيات الأدمن (الـ Stats اللي هي عايزاها)
class AdminDashboardStatsView(generics.RetrieveAPIView):
    permission_classes = [permissions.IsAdminUser]
    serializer_class = serializers.Serializer
    
    def get(self, request):
        # الكود ده هيخلي الـ Count تنور!
        track_distribution = CandidateProfile.objects.values('category').annotate(count=Count('category'))

        return Response({
            "platform_stats": {
                "total_users": User.objects.count(),
                "active_companies": CompanyProfile.objects.count(), 
                "total_candidates": CandidateProfile.objects.count(),
            },
            "candidates_by_track": track_distribution # ضفنا الإحصائية الجديدة هنا
        })
    





class AdminUserManagementViewSet(viewsets.ModelViewSet):
    queryset = User.objects.all().order_by('-date_joined')
    serializer_class = AdminUserSerializer
    permission_classes = [permissions.IsAdminUser]

    # الكود ده هو اللي بيعمل "البحث والفلترة" اللي صاحبتك عايزاهم
    def get_queryset(self):
        queryset = super().get_queryset()
        role = self.request.query_params.get('role')
        search = self.request.query_params.get('search')
        status = self.request.query_params.get('status')

        # فلترة بالدور (طالب ولا شركة)
        if role == 'recruiter':
            queryset = queryset.filter(company_profile__isnull=False)
        elif role == 'candidate':
            queryset = queryset.filter(candidate_profile__isnull=False)
            
        # فلترة بالحالة (محظور ولا شغال)
        if status == 'active':
            queryset = queryset.filter(is_active=True)
        elif status == 'banned':
            queryset = queryset.filter(is_active=False)

        # البحث (بالاسم أو الإيميل)
        if search:
            queryset = queryset.filter(
                Q(username__icontains=search) | Q(email__icontains=search)
            )
            
        return queryset

    # ... كود الـ toggle_status زي ما هو هنا ...
    @action(detail=True, methods=['patch'], url_path='toggle-status')
    def toggle_status(self, request, pk=None):
        user = self.get_object()
        user.is_active = not user.is_active
        user.save()
        status_msg = "Activated" if user.is_active else "Banned"
        return Response({"message": f"User {user.username} has been {status_msg}"})
    


class AdminCompanyListView(generics.ListAPIView):
    queryset = CompanyProfile.objects.all()
    serializer_class = CompanyProfileSerializer # لازم يكون عندك سيرياليزر للشركة
    permission_classes = [permissions.IsAdminUser]

# 3. تفعيل أو حظر يوزر
class UserStatusToggleView(generics.UpdateAPIView):
    permission_classes = [permissions.IsAdminUser]
    queryset = User.objects.all()
    serializer_class = serializers.Serializer

    def patch(self, request, *args, **kwargs):
        user = self.get_object()
        user.is_active = not user.is_active # لو شغال يحظره ولو محظور يفعله
        user.save()
        status_msg = "Activated" if user.is_active else "Banned"
        return Response({"message": f"User has been {status_msg}"})
    

class ChangePasswordView(APIView):
    # لازم اليوزر يكون عامل Login ومعه Token عشان يقدر يغير الباسورد
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={'request': request})
        
        if serializer.is_valid():
            user = request.user
            # تشفير وحفظ الباسورد الجديد
            user.set_password(serializer.validated_data['new_password'])
            user.save()
            # إرجاع الرسالة اللي الفرونت-إيند مستنيها
            return Response({"detail": "Password changed successfully."}, status=status.HTTP_200_OK)
            
        # لو في أي مشكلة في الداتا (باسورد غلط أو مش متطابقين) هيرجع إيرور 400
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    


class CVUploadView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = (MultiPartParser, FormParser)

    def post(self, request):
        cv_file = request.FILES.get('cv_file')
        if not cv_file:
            return Response({"detail": "Please provide a cv_file."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            profile = request.user.candidate_profile

            # Save the file
            profile.cv_file = cv_file
            profile.cv_file_name = cv_file.name
            profile.cv_uploaded_at = timezone.now()
            profile.save()

            # Run CV Parser (FR-019)
            import tempfile, os
            suffix = '.pdf' if cv_file.name.endswith('.pdf') else '.docx'
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                for chunk in cv_file.chunks():
                    tmp.write(chunk)
                tmp_path = tmp.name

            try:
                from kio_cv_parser import parse_cv
                parsed = parse_cv(tmp_path)
            finally:
                os.unlink(tmp_path)

           # Auto-fill profile fields from parsed CV
            all_skills = parsed.get('technical_skills', []) + parsed.get('soft_skills', [])
            if all_skills:
                profile.skills = ', '.join(all_skills)

            education_list = parsed.get('education', [])
            if education_list:
                education_str = ' | '.join([
    f"{e.get('degree', '')} - {e.get('institution', '')} ({e.get('year', '')})"
    for e in education_list if isinstance(e, dict)
])
                profile.education = education_str
            elif parsed.get('education_level'):
                profile.education = parsed['education_level']

            if parsed.get('years_of_experience'):
                profile.years_of_experience = parsed['years_of_experience']

            profile.save()

            return Response({
                "cv_file_name": profile.cv_file_name,
                "cv_uploaded_at": profile.cv_uploaded_at,
                "parsed": {
                    "skills": profile.skills,
                    "education": profile.education,
                    "years_of_experience": profile.years_of_experience,
                }
            }, status=status.HTTP_200_OK)

        except ObjectDoesNotExist:
            return Response({"detail": "User does not have a candidate profile."}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({"detail": f"CV parsing failed: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class ForgotPasswordView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ForgotPasswordSerializer(data=request.data)
        if serializer.is_valid():
            email = serializer.validated_data['email']
            user = User.objects.filter(email=email).first()
            
            if user:
                # توليد كود OTP من 6 أرقام
                otp = str(random.randint(100000, 999999))
                # حفظ الـ OTP في الكاش لمدة 10 دقايق (600 ثانية)
                cache.set(f"otp_{email}", otp, timeout=600)
                
                # المفروض هنا نبعت إيميل حقيقي، بس مؤقتاً هنطبعه في الـ Terminal عشان تعرفي تجربيه
                print(f"🔥 OTP for {email} is: {otp} 🔥")
                
            # بنرجع نفس الرد سواء الإيميل موجود أو لأ عشان الـ Security (عشان محدش يخمن الإيميلات)
            return Response({"detail": "OTP sent."}, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class VerifyOTPView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = VerifyOTPSerializer(data=request.data)
        if serializer.is_valid():
            email = serializer.validated_data['email']
            otp = serializer.validated_data['otp']
            
            # بنجيب الـ OTP من الكاش
            cached_otp = cache.get(f"otp_{email}")
            
            if cached_otp and cached_otp == otp:
                # لو الكود صح، بنعمل Token عشوائي عشان يغير بيه الباسورد
                reset_token = str(uuid.uuid4())
                # بنحفظ الـ Token في الكاش ونربطه بالإيميل لمدة 15 دقيقة
                cache.set(f"reset_{reset_token}", email, timeout=900)
                # بنمسح الـ OTP القديم عشان محدش يستخدمه تاني
                cache.delete(f"otp_{email}")
                
                return Response({"detail": "OTP verified.", "reset_token": reset_token}, status=status.HTTP_200_OK)
            
            return Response({"detail": "Invalid or expired OTP."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class ResetPasswordView(APIView):
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = ResetPasswordSerializer(data=request.data)
        if serializer.is_valid():
            reset_token = serializer.validated_data['reset_token']
            new_password = serializer.validated_data['new_password']
            
            # بنجيب الإيميل المرتبط بالـ Token من الكاش
            email = cache.get(f"reset_{reset_token}")
            
            if email:
                user = User.objects.filter(email=email).first()
                if user:
                    user.set_password(new_password)
                    user.save()
                    # بنمسح الـ Token عشان مايتسخدمش تاني
                    cache.delete(f"reset_{reset_token}")
                    return Response({"detail": "Password reset successful."}, status=status.HTTP_200_OK)
            
            return Response({"detail": "Invalid or expired reset token."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    


class GitHubStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # المسار ده بيرد على الفرونت إيند ويقوله هل اليوزر ده رابط حسابه ولا لأ
        profile = request.user.candidate_profile
        connected = bool(profile.github_token) # لو معاه توكن يبقى مربوط
        
        return Response({
            "connected": connected,
            "username": profile.github_username,
            "avatar_url": profile.github_avatar_url
        }, status=status.HTTP_200_OK)

class GitHubDisconnectView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        # المسار ده بيمسح بيانات جيت هاب ويفك الربط
        profile = request.user.candidate_profile
        profile.github_token = None
        profile.github_username = None
        profile.github_avatar_url = None
        profile.save()
        
        return Response({"connected": False}, status=status.HTTP_200_OK)

class GitHubConnectView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        # المسار ده هو اللي بياخد الكود من روان ويكلم جيت هاب
        code = request.data.get('code')
        if not code:
            return Response({"error": "No code provided"}, status=status.HTTP_400_BAD_REQUEST)

        # 1. نبدل الكود بـ Access Token من جيت هاب
        token_response = requests.post(
            'https://github.com/login/oauth/access_token',
            data={
                'client_id': settings.GITHUB_CLIENT_ID,
                'client_secret': settings.GITHUB_CLIENT_SECRET,
                'code': code,
            },
            headers={'Accept': 'application/json'}
        )
        
        token_data = token_response.json()
        access_token = token_data.get('access_token')

        if not access_token:
            return Response({"error": "Failed to obtain access token from GitHub"}, status=status.HTTP_400_BAD_REQUEST)

        # 2. نستخدم الـ Token عشان نجيب بيانات اليوزر (الاسم والصورة)
        user_response = requests.get(
            'https://api.github.com/user',
            headers={'Authorization': f'token {access_token}'}
        )
        
        if user_response.status_code != 200:
            return Response({"error": "Failed to fetch user data from GitHub"}, status=status.HTTP_400_BAD_REQUEST)

        user_data = user_response.json()

        # 3. نحفظ الداتا دي كلها في بروفايل الطالب عندنا
        profile = request.user.candidate_profile
        profile.github_token = access_token
        profile.github_username = user_data.get('login')
        profile.github_avatar_url = user_data.get('avatar_url')
        profile.save()

        return Response({
            "connected": True,
            "username": profile.github_username,
            "avatar_url": profile.github_avatar_url
        }, status=status.HTTP_200_OK)
    


class CandidateStatsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # 1. نتأكد إن اليوزر ده طالب
        user = request.user
        profile = getattr(user, 'candidate_profile', None)
        
        if not profile:
            return Response({"detail": "User does not have a candidate profile."}, status=status.HTTP_400_BAD_REQUEST)

        # 2. نجيب التقديمات بناءً على الموديل بتاعك (مربوطة بالـ user مباشرة)
        applications = ProjectApplication.objects.filter(candidate=user)
        
        # إجمالي التقديمات
        applications_sent = applications.count()
        
        # التقديمات النشطة (PENDING أو TECHNICAL_REVIEW زي ما مكتوبة في الموديل بتاعك)
        active_simulations = applications.filter(status__in=['PENDING', 'TECHNICAL_REVIEW']).count()
        
        # هل رابط جيت هاب؟ (من البروفايل)
        github_connected = bool(getattr(profile, 'github_token', None))

        # 3. نحسب قوة البروفايل (من 0 لـ 100)
        strength = 0
        if profile.full_name: strength += 25
        if getattr(profile, 'skills', None): strength += 25
        if getattr(profile, 'cv_file', None): strength += 25
        if github_connected: strength += 25

        # 4. نرجع الـ JSON بالظبط زي ما الفرونت إيند مستنيه
        return Response({
            "activeSimulations": active_simulations,
            "applicationsSent": applications_sent,
            "profileStrength": strength,
            "github_connected": github_connected
        }, status=status.HTTP_200_OK)
    


class CompanyStatsView(APIView):
    # لازم يكون مسجل دخول
    permission_classes = [IsAuthenticated]

    def get(self, request):
        # 1. نتأكد إن اللي بيطلب ده حساب شركة مش طالب
        profile = getattr(request.user, 'company_profile', None)
        if not profile:
            return Response({"detail": "User does not have a company profile."}, status=status.HTTP_400_BAD_REQUEST)

        # 2. نجيب كل المشاريع اللي تخص الشركة دي بس [cite: 43]
        projects = Project.objects.filter(company=profile)
        
        # إجمالي عدد المشاريع
        project_count = projects.count()
        
        # إجمالي عدد المتقدمين على كل مشاريع الشركة دي
        total_applicants = ProjectApplication.objects.filter(project__in=projects).count()
        
        # عدد المشاريع النشطة (هنا أنا افترضت إن المشروع النشط هو اللي لسه ليه Deadline أو ملوش حقل إغلاق)
        # لو عندك حقل في موديل Project اسمه مثلاً is_active، تقدري تعدليه لـ projects.filter(is_active=True).count()
        # مؤقتاً هنرجعها هي هي لحد ما نشوف هتتفلتر إزاي عندك
        active_projects = project_count 

        # 3. نرجع الداتا زي ما التقرير طالب [cite: 41, 42]
        return Response({
            "projectCount": project_count,
            "totalApplicants": total_applicants,
            "activeProjects": active_projects
        }, status=status.HTTP_200_OK)


# ─── LinkedIn Sync Mock ────────────────────────────────────────────────────────

class CompanyLinkedInSyncView(APIView):
    """
    POST /api/users/company/sync-linkedin/
    Accepts { "linkedin_url": "<url>" } and returns mock company profile data.
    Uses a simple URL-based heuristic to return different dummy datasets.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        linkedin_url = (request.data.get("linkedin_url") or "").strip().lower()

        if not linkedin_url:
            return Response(
                {"detail": "linkedin_url is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ── Mock scraper: branch on URL content ──────────────────────────────
        if "google" in linkedin_url:
            payload = {
                "name": "Google LLC",
                "website": "https://www.google.com",
                "location": "Mountain View, California",
                "industry": "Technology / Internet",
                "founded_year": 1998,
                "size": "10000+",
                "about": (
                    "Google LLC is an American multinational technology company "
                    "focusing on search engine technology, online advertising, "
                    "cloud computing, computer software, quantum computing, "
                    "e-commerce, and consumer electronics."
                ),
                "tags": ["Technology", "Cloud", "AI", "Search", "Advertising"],
                "logo_url": "https://upload.wikimedia.org/wikipedia/commons/thumb/2/2f/Google_2015_logo.svg/1200px-Google_2015_logo.svg.png",
            }
        elif "microsoft" in linkedin_url:
            payload = {
                "name": "Microsoft Corporation",
                "website": "https://www.microsoft.com",
                "location": "Redmond, Washington",
                "industry": "Software / Cloud",
                "founded_year": 1975,
                "size": "10000+",
                "about": (
                    "Microsoft Corporation is an American multinational technology "
                    "company which produces computer software, consumer electronics, "
                    "personal computers, and related services."
                ),
                "tags": ["Software", "Cloud", "AI", "Enterprise", "Azure"],
                "logo_url": "https://upload.wikimedia.org/wikipedia/commons/thumb/4/44/Microsoft_logo.svg/512px-Microsoft_logo.svg.png",
            }
        else:
            # Generic fallback for any other LinkedIn URL
            payload = {
                "name": "Vodafone Intelligent Solutions",
                "website": "https://www.vodafone.com/business/vois",
                "location": "Smart Village, Cairo",
                "industry": "Telecommunications",
                "founded_year": 2006,
                "size": "500+",
                "about": (
                    "Vodafone Intelligent Solutions (_VOIS) is the strategic arm of "
                    "Vodafone Group Plc, providing global business services across "
                    "technology, digital, and commercial functions."
                ),
                "tags": ["Telecommunications", "Digital Transformation", "Cloud"],
                "logo_url": (
                    "https://upload.wikimedia.org/wikipedia/commons/thumb/"
                    "9/9d/Vodafone_logo_2017.svg/600px-Vodafone_logo_2017.svg.png"
                ),
            }

        return Response(payload, status=status.HTTP_200_OK)