from django.contrib import admin
from .models import CustomUser, CompanyProfile, CandidateProfile

admin.site.register(CustomUser)
admin.site.register(CompanyProfile)
admin.site.register(CandidateProfile)