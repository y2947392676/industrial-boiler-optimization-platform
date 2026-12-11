from django.urls import path
from . import demo_web

urlpatterns = [
    path("demo/", demo_web.state, name="replay-demo-state"),
    path("demo/start/", demo_web.start, name="replay-demo-start"),
    path("demo/inject/", demo_web.inject, name="replay-demo-inject"),
    path("demo/stop/", demo_web.stop, name="replay-demo-stop"),
]
