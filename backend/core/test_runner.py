"""Every test starts with an empty cache. Rate limits live there, so without this a test could fail because of the sign-ins of the tests before it."""
from django.core.cache import cache
from django.test import SimpleTestCase
from django.test.runner import DiscoverRunner


class Runner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        plain = SimpleTestCase.run

        def run(test, result=None):
            cache.clear()
            return plain(test, result)

        SimpleTestCase.run = run
