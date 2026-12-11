from django.urls import include, path
from api.views import frontend_legacy, frontend_asset, frontend_favicon, frontend_v2

urlpatterns = [
    path("api/assistant/", include("assistant.urls")),
    path("api/forecasting/", include("forecasting.urls")),
    path("api/optimization/", include("optimization.urls")),
    path("api/alerts/", include("alerts.urls")),
    path("api/industrial/", include("industrial.urls")),
    path("api/ops/", include("operations.urls")),
    path("api/jobs/", include("jobs.urls")),
    path("api/reviews/", include("reviews.urls")),
    path("api/replay/", include("replay.urls")),
    path("api/kgraph/", include("kgraph.urls")),
    path("api/", include("api.urls")),
    # The new interface is the default entry since 2026-11-08; /v2/ stays for existing shortcuts and
    # the original interface stays at /legacy/ until its remaining functions are moved or retired.
    path("", frontend_v2),
    path("v2/", frontend_v2),
    path("legacy/", frontend_legacy),
    path("assets/<path:path>", frontend_asset),
    path("favicon.svg", frontend_favicon),
]
