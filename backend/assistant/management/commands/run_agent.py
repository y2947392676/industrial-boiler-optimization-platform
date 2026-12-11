from django.core.management.base import BaseCommand
from assistant.agent.service import run_pending


class Command(BaseCommand):
    help='Advance isolated/offline Agent tasks, or explicitly enabled live tasks, within bounded rounds.'

    def add_arguments(self,parser):
        parser.add_argument('--rounds',type=int,default=8)
        parser.add_argument('--serve-seconds',type=int,default=0)

    def handle(self,*args,**options):
        from assistant.runtime import identity
        from django.conf import settings
        from operations.runtime_lock import exclusive_lock
        with exclusive_lock(settings.OPERATIONS_RUNTIME_DIR/('assistant-'+identity()[:20]+'.lock')):
            return self.advance_tasks(options)

    def advance_tasks(self,options):
        if options['serve_seconds']:
            from assistant.agent.options import mode
            from unittest.mock import patch
            import time
            if not 1<=options['serve_seconds']<=14460 or mode()=='live':raise ValueError('bounded serve requires isolated offline mode')
            end=time.monotonic()+options['serve_seconds']
            with patch('urllib.request.OpenerDirector.open',side_effect=AssertionError('Offline worker forbids network')):
                while time.monotonic()<end:
                    run_pending();time.sleep(.1)
            return
        if not 1<=options['rounds']<=100:raise ValueError('rounds must be 1..100')
        count=0
        for _ in range(options['rounds']):
            if not run_pending():break
            count+=1
        self.stdout.write('Agent rounds advanced: '+str(count))
