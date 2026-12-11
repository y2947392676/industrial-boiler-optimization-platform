import json

from django.core.management.base import BaseCommand, CommandError

from alerts.engine import evaluate_pending, evaluate_stale, seed_missing_rules
from industrial.models import DataSource


class Command(BaseCommand):
    help = "Incrementally evaluate source-scoped measured-data warnings."

    def add_arguments(self, parser):
        parser.add_argument("--source", help="Source key; omitted means all enabled sources")
        parser.add_argument("--seed-missing", action="store_true", help="Create only explicit missing-value rules")
        parser.add_argument("--batch-size", type=int, default=2000)
        parser.add_argument("--max-passes", type=int, default=100, help="Bound work; cursor is resumable")

    def handle(self, *args, **options):
        source_id = None
        if options["source"]:
            source_id = DataSource.objects.filter(key=options["source"]).values_list("id", flat=True).first()
            if source_id is None:
                raise CommandError("Unknown source key")
        if not 1 <= options["batch_size"] <= 10000 or not 1 <= options["max_passes"] <= 10000:
            raise CommandError("batch-size and max-passes must be between 1 and 10000")
        created_rules = seed_missing_rules(source_id) if options["seed_missing"] else 0
        total = {"processed": 0, "late_skipped": 0, "created": 0, "recovered": 0}
        exhausted = False
        for pass_number in range(1, options["max_passes"] + 1):
            report = evaluate_pending(source_id, batch_size=options["batch_size"])
            for key in total:
                total[key] += report[key]
            self.stdout.write(json.dumps({"pass": pass_number, **report}))
            if report["processed"] == 0:
                exhausted = True
                break
        stale = evaluate_stale(source_id=source_id)
        self.stdout.write(json.dumps({"total": total, "created_rules": created_rules, "stale": stale,
                                      "caught_up": exhausted}))
