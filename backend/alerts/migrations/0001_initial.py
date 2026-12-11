import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("industrial", "0002_alter_datasource_metadata"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AlertEpisode",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("location_snapshot", models.JSONField(default=dict)),
                ("rule_snapshot", models.JSONField(default=dict)),
                (
                    "scope",
                    models.CharField(
                        choices=[
                            ("historical", "Historical measured-data review"),
                            ("live", "Live monitoring"),
                            ("simulated", "Simulation"),
                        ],
                        max_length=16,
                    ),
                ),
                ("trigger_key", models.CharField(max_length=100)),
                ("condition_active", models.BooleanField(default=True)),
                ("acknowledged", models.BooleanField(default=False)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("trigger_position", models.JSONField(default=dict)),
                ("last_position", models.JSONField(default=dict)),
                ("recovered_position", models.JSONField(blank=True, default=dict)),
                ("detected_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("recovered_at", models.DateTimeField(blank=True, null=True)),
                ("trigger_value", models.FloatField(blank=True, null=True)),
                ("peak_value", models.FloatField(blank=True, null=True)),
                ("evidence", models.JSONField(default=dict)),
                (
                    "asset",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_episodes",
                        to="industrial.asset",
                    ),
                ),
                (
                    "point",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_episodes",
                        to="industrial.measurementpoint",
                    ),
                ),
                (
                    "source",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="alert_episodes",
                        to="industrial.datasource",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="AlertAction",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("ack", "Acknowledged by operator"),
                            ("note", "Operator note"),
                            ("recovered", "Recovery supported by new data"),
                        ],
                        max_length=16,
                    ),
                ),
                ("note", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "actor",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "episode",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="actions",
                        to="alerts.alertepisode",
                    ),
                ),
            ],
            options={
                "ordering": ["id"],
            },
        ),
        migrations.CreateModel(
            name="WarningRule",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("name", models.CharField(max_length=200)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("missing", "Missing measurement"),
                            ("above", "Above configured threshold"),
                            ("below", "Below configured threshold"),
                            ("stale", "No fresh live observations"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "severity",
                    models.CharField(
                        choices=[("warning", "Warning"), ("critical", "Critical")],
                        default="warning",
                        max_length=12,
                    ),
                ),
                ("threshold", models.FloatField(blank=True, null=True)),
                ("clear_threshold", models.FloatField(blank=True, null=True)),
                ("min_consecutive", models.PositiveIntegerField(default=1)),
                ("enabled", models.BooleanField(default=True)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("description", models.TextField(blank=True)),
                (
                    "last_processed_id",
                    models.PositiveBigIntegerField(default=0, editable=False),
                ),
                (
                    "candidate_count",
                    models.PositiveIntegerField(default=0, editable=False),
                ),
                (
                    "candidate_start",
                    models.JSONField(blank=True, default=dict, editable=False),
                ),
                (
                    "candidate_peak",
                    models.FloatField(blank=True, editable=False, null=True),
                ),
                (
                    "last_observed_at",
                    models.DateTimeField(blank=True, editable=False, null=True),
                ),
                (
                    "last_sample_index",
                    models.PositiveBigIntegerField(
                        blank=True, editable=False, null=True
                    ),
                ),
                (
                    "late_skipped_count",
                    models.PositiveBigIntegerField(default=0, editable=False),
                ),
                (
                    "last_evaluated_at",
                    models.DateTimeField(blank=True, editable=False, null=True),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "point",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="warning_rules",
                        to="industrial.measurementpoint",
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="alertepisode",
            name="rule",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="episodes",
                to="alerts.warningrule",
            ),
        ),
        migrations.AddConstraint(
            model_name="warningrule",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("min_consecutive__gte", 1), ("min_consecutive__lte", 10000)
                ),
                name="alerts_rule_consecutive_range",
            ),
        ),
        migrations.AddIndex(
            model_name="alertepisode",
            index=models.Index(
                fields=["source", "condition_active", "detected_at"],
                name="alerts_source_active_time",
            ),
        ),
        migrations.AddIndex(
            model_name="alertepisode",
            index=models.Index(
                fields=["rule", "condition_active"], name="alerts_rule_active"
            ),
        ),
        migrations.AddConstraint(
            model_name="alertepisode",
            constraint=models.UniqueConstraint(
                fields=("rule", "trigger_key"), name="alerts_rule_trigger_unique"
            ),
        ),
    ]
