from django.urls import path
from . import views

urlpatterns = [
    path("configs/", views.configs, name="optimization-configs"),
    path("configs/<slug:key>/", views.config_detail, name="optimization-config-detail"),
    path("curves/fit/", views.fit_curve, name="optimization-fit-curve"),
    path("commitment/example/", views.example, name="optimization-commitment-example"),
    path("commitment/", views.run_commitment, name="optimization-commitment"),
    path("chain/", views.run_chain, name="optimization-chain"),
    path("accounting/example/", views.accounting_example, name="optimization-accounting-example"),
    path("accounting/", views.run_accounting, name="optimization-accounting"),
    path("heatloss/", views.heatloss_point, name="optimization-heatloss"),
    path("heatloss/batch/", views.heatloss_batch, name="optimization-heatloss-batch"),
    path("recommendations/", views.recommendations, name="optimization-recommendations"),
    path("recommendations/<int:rec_id>/", views.recommendation_detail, name="optimization-recommendation"),
    path("recommendations/<int:rec_id>/decide/", views.decide, name="optimization-decide"),
    path("recommendations/<int:rec_id>/implement/", views.implement, name="optimization-implement"),
    path("recommendations/<int:rec_id>/withdraw/", views.withdraw, name="optimization-withdraw"),
    path("recommendations/<int:rec_id>/assess/", views.assess, name="optimization-assess"),
    path("steamgen/", views.steamgen_report, name="optimization-steamgen"),
    path("demand/", views.demand_series, name="optimization-demand-series"),
    path("demand/<slug:key>/", views.demand_forecast, name="optimization-demand-forecast"),
]
