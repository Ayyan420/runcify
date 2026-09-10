import asyncio

from django.core.management.base import BaseCommand

from environments.termd import run_server


class Command(BaseCommand):
    help = "Run the embedded browser-terminal WebSocket gateway (dashboard Shell tab)."

    def add_arguments(self, parser):
        parser.add_argument("--host", default=None, help="Default: settings.TERM_GATEWAY_HOST")
        parser.add_argument("--port", type=int, default=None, help="Default: settings.TERM_GATEWAY_PORT")

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS("Starting embedded terminal WebSocket gateway..."))
        try:
            asyncio.run(run_server(options["host"], options["port"]))
        except KeyboardInterrupt:
            pass
