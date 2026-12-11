from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = [("api", "0001_initial"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(name="EventReview", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("event_key", models.CharField(max_length=180)),
            ("event_code", models.CharField(max_length=120)),
            ("event_minute", models.FloatField()),
            ("status", models.CharField(default="acknowledged", max_length=20)),
            ("revision", models.PositiveIntegerField(default=1)),
            ("updated_at", models.DateTimeField(auto_now=True)),
            ("experiment", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="api.experiment")),
        ], options={"constraints": [models.UniqueConstraint(fields=("experiment", "event_key"), name="unique_experiment_event_review")]}),
        migrations.CreateModel(name="ReviewEntry", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("actor_name", models.CharField(max_length=150)),
            ("action", models.CharField(max_length=20)),
            ("note", models.TextField(blank=True)),
            ("created_at", models.DateTimeField(auto_now_add=True)),
            ("actor", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
            ("review", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="entries", to="reviews.eventreview")),
        ], options={"ordering": ["id"]}),
    ]
