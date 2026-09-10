import asyncio

from django.core.management.base import BaseCommand

from environments.sshd import run_server


class Command(BaseCommand):
    help = "Run the restricted-shell SSH gateway (docs/dev/19-restricted-shell.md)."

    def add_arguments(self, parser):
        parser.add_argument("--host", default=None, help="Default: settings.SSH_GATEWAY_HOST")
        parser.add_argument("--port", type=int, default=None, help="Default: settings.SSH_GATEWAY_PORT")

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS("Starting restricted-shell SSH gateway..."))
        try:
            asyncio.run(run_server(options["host"], options["port"]))
        except KeyboardInterrupt:
            pass
