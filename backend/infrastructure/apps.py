from django.apps import AppConfig


class InfrastructureConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'infrastructure'

    def ready(self):
        from django.db.models.signals import post_delete

        from environments.models import Environment

        def _release(sender, instance, **kw):
            from infrastructure import dns
            dns.release_environment(instance.pk)

        post_delete.connect(_release, sender=Environment, dispatch_uid="runcify-dns-release")
