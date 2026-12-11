from django.urls import path, include
from . import views

urlpatterns = [
    path('agent/', include('assistant.agent.urls')),
    path('analyses/', views.analyses, name='assistant-analyses'),
    path('analyses/<int:ident>/feedback/', views.feedback, name='assistant-feedback'),
    path('status/', views.status, name='assistant-status'),
    path('settings/', views.settings_view, name='assistant-settings'),
    path('test-connection/', views.test_connection, name='assistant-test'),
]
