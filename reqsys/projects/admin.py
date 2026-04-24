from django.contrib import admin
from .models import (
    Project, TeamProject, TeamMember, 
    ProjectApplication, EvaluationDetail, 
    ApplicationHistory, TeamActivity
)

@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    # دي الحقول اللي هتظهر في لوحة التحكم (Admin Panel)
    list_display = ('title', 'company', 'visibility', 'created_at')
    # دي الفلاتر اللي هتظهر على الجنب
    list_filter = ('visibility', 'created_at')
    # دي الحقول اللي تقدري تبحثي بيها
    search_fields = ('title', 'description', 'company__username', 'company__email')


@admin.register(ProjectApplication)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ('candidate', 'project', 'status', 'submitted_at')

@admin.register(TeamProject)
class TeamProjectAdmin(admin.ModelAdmin):
    list_display = ('team_name', 'original_project', 'created_at')

# تسجيل بقية الجداول عشان تظهر
admin.site.register(TeamMember)
admin.site.register(EvaluationDetail)
admin.site.register(ApplicationHistory)
admin.site.register(TeamActivity)