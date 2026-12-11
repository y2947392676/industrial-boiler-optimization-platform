from django.urls import path
from . import views,choices

urlpatterns=[
    path('event-choices/',choices.event_choices),
    path('conversations/',views.conversations),path('runs/',views.runs),
    path('runs/<int:ident>/',views.detail),path('runs/<int:ident>/cancel/',views.cancel),
    path('evidence/<int:ident>/',views.evidence),path('status/',views.status),
    path('actions/<int:ident>/<str:decision>/',views.decide),
]
