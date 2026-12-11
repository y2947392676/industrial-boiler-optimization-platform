from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Serve this project through Waitress on 127.0.0.1, or on the plant-network address set in .local/site.json (factory mode only)."

    def handle(self, *args, **options):
        from django.conf import settings
        from config.wsgi import application
        from waitress import serve
        # Preserve raw forwarding headers for the demo's rejection policy. No proxy is
        # trusted, and Django does not use forwarded Host/proto for authentication.
        serve(application, host=getattr(settings, "LOCAL_BIND", "127.0.0.1"), port=settings.LOCAL_HTTP_PORT, threads=4, channel_timeout=60,
              max_request_body_size=262144, expose_tracebacks=False, clear_untrusted_proxy_headers=False)
