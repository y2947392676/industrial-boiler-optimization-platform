import getpass
from django.core.management.base import BaseCommand, CommandError
from assistant import config


class Command(BaseCommand):
    help = 'User-only interactive local API key configuration; never accepts a key argument.'

    def handle(self, *args, **options):
        self.stdout.write('密钥只保存在本机 .local，不写入数据库或日志。 / Saved locally only.')
        key = getpass.getpass('DeepSeek API key（输入不回显）: ').strip()
        if not 8 <= len(key) <= 1024 or any(c.isspace() for c in key):
            raise CommandError('invalid_key_format')
        value = config.load()
        value.update(api_key=key, enabled=False)
        try:
            config.save(value)
        except OSError:
            raise CommandError('configuration_write_failed') from None
        self.stdout.write('密钥已保存，AI保持关闭 / Key saved; AI remains disabled: '+key[:2]+'…'+key[-2:])
        self.stdout.write('保存密钥不会发起API调用。需要真实联调时再由你启用。 / No API call was made. Enable only when ready.')
