"""Issue a desktop-only launch URL without retaining the account password."""
import json
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from operations.desktop_login import desktop_user, issue_ticket


class Command(BaseCommand):
    help = "Issue a one-use desktop sign-in URL. Do not log or share its output."

    def add_arguments(self, parser):
        parser.add_argument("--username", help="Bind an existing active desktop account explicitly.")

    def handle(self, *args, **options):
        try:
            user = desktop_user(options.get("username"))
        except (OSError, ValueError, KeyError) as exc:
            raise CommandError(str(exc)) from exc
        base = f"http://127.0.0.1:{settings.LOCAL_HTTP_PORT}/v2/"
        url = base + "#/desktop-login?ticket=" + issue_ticket(user) if user else base + "#/setup"
        self.stdout.write(json.dumps({"url": url}))
