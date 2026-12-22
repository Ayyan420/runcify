from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        from celery.signals import task_postrun

        from core.heartbeat import on_task_postrun

        task_postrun.connect(on_task_postrun, weak=False, dispatch_uid="runcify-heartbeat")
