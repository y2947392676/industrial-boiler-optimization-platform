from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("operations", "0001_initial")]

    operations = [
        migrations.CreateModel(
            name="RegistrationAttempt",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("address", models.CharField(max_length=64)),
                ("success", models.BooleanField(default=False)),
            ],
            options={"indexes": [models.Index(fields=["address", "created_at"], name="registration_address_time")]},
        ),
    ]
