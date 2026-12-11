from django.urls import path
from . import indicators, views

urlpatterns = [
    path("indicators/", indicators.indicators, name="industrial-indicators"),
    path("sources/", views.sources, name="industrial-sources"),
    path("points/", views.points, name="industrial-points"),
    path("observations/", views.observations, name="industrial-observations"),
    path("ingest/<slug:source_key>/", views.ingest, name="industrial-ingest"),
]
