from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        from celery.signals import task_postrun

        from core.heartbeat import on_task_postrun

        task_postrun.connect(on_task_postrun, weak=False, dispatch_uid="runcify-heartbeat")

        from celery.signals import after_setup_logger, after_setup_task_logger

        from core import platform_logs

        after_setup_logger.connect(platform_logs.attach, weak=False, dispatch_uid="runcify-logs")
        after_setup_task_logger.connect(platform_logs.attach, weak=False, dispatch_uid="runcify-task-logs")
