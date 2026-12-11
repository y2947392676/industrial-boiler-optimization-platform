import json
from django.core.management.base import BaseCommand, CommandError


class ReplayCommand(BaseCommand):
    def result(self, value):
        self.stdout.write(json.dumps(value, ensure_ascii=False))

    def checked(self, function, *args, **kwargs):
        try:
            return function(*args, **kwargs)
        except ValueError as error:
            raise CommandError(str(error)) from None
        except Exception as error:
            raise CommandError('replay_command_failed_' + type(error).__name__) from None
