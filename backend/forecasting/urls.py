from django.urls import path
from . import readings, views


urlpatterns = [
    path("summary/", views.summary, name="forecasting-summary"),
    path("tasks/", views.tasks, name="forecasting-tasks"),
    path("tasks/<int:task_id>/", views.task_detail, name="forecasting-task-detail"),
    path("tasks/<int:task_id>/train/", views.request_training, name="forecasting-train"),
    path("runs/", views.runs, name="forecasting-runs"),
    path("episodes/", views.episodes, name="forecasting-episodes"),
    path("episodes/<int:episode_id>/", views.episode_detail, name="forecasting-episode-detail"),
    path("screen/", views.screen, name="forecasting-screen"),
    path("readings/", readings.readings, name="forecasting-readings"),
]
