import gzip
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from environments import editions

EE_SQL = b"COPY public.ir_module_module (id, name, state) FROM stdin;\n1\tbase\tinstalled\n2\tweb_enterprise\tinstalled\n\\.\n"
CE_SQL = b"COPY public.ir_module_module (id, name, state) FROM stdin;\n1\tbase\tinstalled\n2\tweb_enterprise\tuninstalled\n\\.\n"


def tmp(name, data):
    p = Path(tempfile.mkdtemp()) / name
    if name.endswith(".gz"):
        p.write_bytes(gzip.compress(data))
    elif name.endswith(".zip"):
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("dump.sql", data)
    else:
        p.write_bytes(data)
    return p


class EditionTests(SimpleTestCase):
    def test_detects_edition_in_each_format(self):
        for name in ("a.sql", "a.sql.gz", "a.zip"):
            self.assertEqual(editions.sniff(tmp(name, EE_SQL)), "enterprise", name)
            self.assertEqual(editions.sniff(tmp(name, CE_SQL)), "community", name)

    def test_unknown_is_never_a_guess(self):
        self.assertEqual(editions.sniff(tmp("x.sql", b"select 1;")), "")
        self.assertEqual(editions.sniff(Path("/no/such/file.sql")), "")

    def test_mismatch_messages(self):
        ee, ce, node = (SimpleNamespace(stack="odoo", edition="enterprise"), SimpleNamespace(stack="odoo", edition="community"), SimpleNamespace(stack="node", edition="community"))
        self.assertIn("Enterprise database", editions.mismatch_message("enterprise", ce))
        self.assertIn("Community database", editions.mismatch_message("community", ee))
        self.assertIsNone(editions.mismatch_message("enterprise", ee))
        self.assertIsNone(editions.mismatch_message("", ce))
        self.assertIsNone(editions.mismatch_message("enterprise", node))


class VersionTests(SimpleTestCase):
    def test_version_from_manifest_and_from_the_base_module(self):
        rows = b"SET x;\nCOPY public.ir_module_module (id, name, latest_version, state) FROM stdin;\n1\tweb\t18.0.1.0\tinstalled\n2\tbase\t18.0.1.3\tinstalled\n\\.\n"
        self.assertEqual(editions.sniff_version(tmp("a.sql", rows)), "18")
        self.assertEqual(editions.sniff_version(tmp("a.sql.gz", rows)), "18")
        with mock.patch.object(editions, "CHUNK", 7):  # the table header split over many reads
            self.assertEqual(editions.sniff_version(tmp("a.sql", rows)), "18")
        self.assertEqual(editions.sniff_version(tmp("a.zip", rows)), "18")
        backup = tmp("b.zip", b"select 1;")
        with zipfile.ZipFile(backup, "a") as zf:
            zf.writestr("manifest.json", '{"version": "17.0", "db_name": "x"}')
        self.assertEqual(editions.sniff_version(backup), "17")
        broken = tmp("c.sql", b"broken").rename(Path(tempfile.mkdtemp()) / "c.zip")
        self.assertEqual(editions.sniff_version(broken), "")
        for name, data in (("a.sql", b"select 1;"), ("a.dump", b"PGDMP\0\1")):
            self.assertEqual(editions.sniff_version(tmp(name, data)), "", name)

    def test_only_another_major_version_is_refused(self):
        odoo = SimpleNamespace(stack="odoo", stack_version="17")
        self.assertIn("Odoo 18", editions.version_message("18", odoo))
        self.assertIsNone(editions.version_message("17", odoo))
        self.assertIsNone(editions.version_message("", odoo))
        self.assertIsNone(editions.version_message("18", SimpleNamespace(stack="node", stack_version="22")))
