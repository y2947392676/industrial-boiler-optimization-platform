from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(
            name="Experiment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("configuration", models.JSONField()),
                ("kpis", models.JSONField()),
                ("metadata", models.JSONField()),
                ("result", models.JSONField()),
            ],
            options={"ordering": ["-created_at"]},
        )
    ]
