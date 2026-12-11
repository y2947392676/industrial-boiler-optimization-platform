from django.urls import path
from . import kpi, rootcause, shift, views, unified

urlpatterns = [
    path("unified/", unified.unified, name="alerts-unified"),
    path("kpi/", kpi.kpi, name="alerts-kpi"),
    path("summary/", views.summary, name="alerts-summary"),
    path("rules/", views.rules, name="alerts-rules"),
    path("rules/<int:rule_id>/", views.update_rule, name="alerts-rule-update"),
    path("episodes/", views.episodes, name="alerts-episodes"),
    path("episodes/<int:episode_id>/", views.episode_detail, name="alerts-episode-detail"),
    path("episodes/<int:episode_id>/actions/", views.episode_actions, name="alerts-episode-actions"),
    path("episodes/<int:episode_id>/root-cause/", rootcause.root_cause, name="alerts-episode-root-cause"),
    path("shift-summary/", shift.shift_summary, name="alerts-shift-summary"),
]
