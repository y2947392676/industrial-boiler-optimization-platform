from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("operations", "0002_registrationattempt")]

    operations = [
        migrations.CreateModel(
            name="PlatformSettings",
            fields=[
                ("id", models.PositiveSmallIntegerField(default=1, editable=False, primary_key=True, serialize=False)),
                ("site_name", models.CharField(blank=True, default="", max_length=64)),
                ("site_description", models.CharField(blank=True, default="", max_length=160)),
                ("refresh_interval_seconds", models.PositiveSmallIntegerField(default=5)),
                ("revision", models.PositiveIntegerField(default=0)),
            ],
            options={"constraints": [
                models.CheckConstraint(condition=models.Q(id=1), name="platform_settings_singleton"),
                models.CheckConstraint(condition=models.Q(refresh_interval_seconds__in=[5, 10, 15, 30, 60]), name="platform_settings_refresh_choice"),
            ]},
        ),
    ]
