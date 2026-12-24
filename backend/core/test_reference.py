from unittest import skipUnless

from django.test import SimpleTestCase

from core.management.commands.write_reference import DOCS, pages


class ReferenceTests(SimpleTestCase):
    @skipUnless(DOCS.is_dir(), "the documentation is not part of the server image")
    def test_the_documentation_lists_match_the_code(self):
        for path, text in pages().items():
            self.assertEqual(path.read_text(), text, f"{path.name} is out of date. Run: python manage.py write_reference")
