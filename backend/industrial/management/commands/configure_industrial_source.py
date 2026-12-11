import hashlib
import json
import secrets
from pathlib import Path
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from industrial.configuration import configure_source
from industrial.models import DataSource
from industrial.service import IngestionError


class Command(BaseCommand):
    help = "Configure a live source and save its scoped token to a new local private file."

    def add_arguments(self, parser):
        parser.add_argument("manifest")
        parser.add_argument("--token-output", required=True)
        parser.add_argument("--rotate-token", action="store_true")

    def handle(self, *args, **options):
        output = Path(options["token_output"]).resolve()
        if output.exists():
            raise CommandError("Token output already exists; choose a new private file.")
        created = False
        try:
            manifest = json.loads(Path(options["manifest"]).read_text(encoding="utf-8-sig"))
            with transaction.atomic():
                source, points = configure_source(manifest)
                source = DataSource.objects.select_for_update().get(pk=source.pk)
                if source.nature != DataSource.Nature.LIVE:
                    raise IngestionError("only_live_sources_receive_tokens")
                if source.token_hash and not options["rotate_token"]:
                    raise IngestionError("token_exists_use_rotate_token")
                token = secrets.token_urlsafe(48)
                source.token_hash = hashlib.sha256(token.encode()).hexdigest()
                source.save(update_fields=["token_hash"])
                output.parent.mkdir(parents=True, exist_ok=True)
                with output.open("x", encoding="utf-8") as stream:
                    created = True
                    stream.write(token+"\n")
                output.chmod(0o600)
        except (IngestionError, ValidationError, ValueError, OSError, KeyError, TypeError) as exc:
            if created:
                output.unlink(missing_ok=True)
            raise CommandError(str(exc)) from None
        self.stdout.write(f"Configured source {source.key} with {len(points)} points. Token saved to private file; not printed.")
