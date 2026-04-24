from django.urls import path
from .views import (
    CustomLoginView,
    CustomTokenRefreshView,
    CandidateRegisterView,
    CompanyRegisterView,
    UserProfileView,
    LogoutView,
    CandidateListView,
    NotificationListView,
    MarkNotificationReadView,
    GitHubLoginRedirectView,
    GitHubCallbackView,
    LinkedInLoginRedirectView,
    LinkedInCallbackView,
    GoogleLoginRedirectView,
    GoogleCallbackView,
    AdminUserListView,
    UserStatusToggleView,
    AdminDashboardStatsView,
    ChangePasswordView,
    CVUploadView,
    ForgotPasswordView,
    VerifyOTPView,
    ResetPasswordView,
    GitHubStatusView,
    GitHubConnectView,
    GitHubDisconnectView,
    CandidateStatsView,
    CompanyStatsView,
    CompanyLinkedInSyncView,
)

urlpatterns = [
    # Auth & Tokens
    path('login/', CustomLoginView.as_view(), name='token_obtain_pair'),
    path('login/refresh/', CustomTokenRefreshView.as_view(), name='token_refresh'),
    path('logout/', LogoutView.as_view(), name='auth_logout'),

    # Registration
    path('register/candidate/', CandidateRegisterView.as_view(), name='candidate_register'),
    path('register/company/', CompanyRegisterView.as_view(), name='company_register'),
    path('change-password/', ChangePasswordView.as_view(), name='change_password'),
    path('forgot-password/', ForgotPasswordView.as_view(), name='forgot_password'),
    path('verify-otp/', VerifyOTPView.as_view(), name='verify_otp'),
    path('reset-password/', ResetPasswordView.as_view(), name='reset_password'),

    # Profiles & Data
    path('profile/', UserProfileView.as_view(), name='user_profile'),
    path('candidates/', CandidateListView.as_view(), name='candidate-list'),
    path('upload-cv/', CVUploadView.as_view(), name='upload_cv'),

    # Notifications
    path('notifications/', NotificationListView.as_view(), name='notifications-list'),
    path('notifications/<int:pk>/read/', MarkNotificationReadView.as_view(), name='mark-notification-read'),

    # Social Auth
    path('github/login/', GitHubLoginRedirectView.as_view(), name='github_login'),
    path('github/callback/', GitHubCallbackView.as_view(), name='github_callback'),
    path('linkedin/login/', LinkedInLoginRedirectView.as_view(), name='linkedin_login'),
    path('linkedin/callback/', LinkedInCallbackView.as_view(), name='linkedin_callback'),
    path('google/login/', GoogleLoginRedirectView.as_view(), name='google_login'),
    path('google/callback/', GoogleCallbackView.as_view(), name='google_callback'),
    path('user_profile/github/status/', GitHubStatusView.as_view(), name='github_status'),
    path('auth/github/connect/', GitHubConnectView.as_view(), name='github_connect'),
    path('user_profile/github/disconnect/', GitHubDisconnectView.as_view(), name='github_disconnect'),

    # Admin
    path('admin/users/', AdminUserListView.as_view(), name='admin-users-list'),
    path('admin/users/<int:pk>/toggle-status/', UserStatusToggleView.as_view(), name='user-toggle-status'),
    path('admin/stats/', AdminDashboardStatsView.as_view(), name='admin-dashboard-stats'),

    path('candidate-stats/', CandidateStatsView.as_view(), name='candidate_stats'),
    path('company-stats/', CompanyStatsView.as_view(), name='company_stats'),

    # LinkedIn Sync (mock scraper)
    path('company/sync-linkedin/', CompanyLinkedInSyncView.as_view(), name='company_sync_linkedin'),
]
