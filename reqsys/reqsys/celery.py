import os
from celery import Celery

# بنعرف سيتنج ديجانجو للـ celery
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'reqsys.settings')

app = Celery('reqsys')

# بنقول له يقرا أي إعدادات بتبدأ بكلمة CELERY_ من الـ settings.py
app.config_from_object('django.conf:settings', namespace='CELERY')

# بيدور على المهام (tasks) في كل الـ apps اللي عندك
app.autodiscover_tasks()