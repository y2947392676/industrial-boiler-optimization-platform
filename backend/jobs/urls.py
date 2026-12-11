from django.urls import path
from . import views

urlpatterns = [
    path("", views.index),
    path("<uuid:job_id>/", views.detail),
    path("<uuid:job_id>/cancel/", views.cancel),
    path("<uuid:job_id>/retry/", views.retry),
]
