import gzip
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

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
