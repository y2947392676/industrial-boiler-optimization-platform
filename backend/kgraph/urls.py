from django.urls import path

from . import views

urlpatterns = [
    path('', views.graph_view, name='kgraph-graph'),
    path('simulate/', views.simulate_view, name='kgraph-simulate'),
]
