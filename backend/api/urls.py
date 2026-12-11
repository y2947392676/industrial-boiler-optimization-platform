from django.urls import path
from . import views

urlpatterns = [
    path("bootstrap/", views.bootstrap),
    path("engineering/", views.engineering_validation),
    path("history/", views.history),
    path("simulate/", views.simulation),
    path("optimize/reference/", views.optimization_reference),
    path("optimize/", views.optimization),
    path("experiments/", views.experiments),
    path("experiments/<int:experiment_id>/", views.experiment_detail),
]
