from django.test import SimpleTestCase, override_settings

from environments.backup_storage import BackupStorageError, EncryptedBackupStorage, decrypt_backup, encrypt_backup


class _Mem:
    def __init__(self):
        self.blobs = {}

    def save(self, env, data):
        self.blobs["k"] = data
        return "k", len(data)

    save_platform = lambda self, data: self.save(None, data)  # noqa: E731

    def read(self, key):
        return self.blobs[key]

    def delete(self, key):
        self.blobs.pop(key, None)

    def download_url(self, key):
        return "https://signed.example/leak"


class BackupEncryptionTests(SimpleTestCase):
    def test_round_trip_and_ciphertext_hides_content(self):
        blob = encrypt_backup(b"customer database dump")
        self.assertNotIn(b"customer", blob)
        self.assertEqual(decrypt_backup(blob), b"customer database dump")

    def test_two_encryptions_differ(self):
        self.assertNotEqual(encrypt_backup(b"x"), encrypt_backup(b"x"))

    def test_tampering_is_refused(self):
        blob = bytearray(encrypt_backup(b"data"))
        blob[-1] ^= 1
        with self.assertRaises(BackupStorageError):
            decrypt_backup(bytes(blob))

    def test_wrong_key_is_refused_with_a_clear_message(self):
        blob = encrypt_backup(b"data")
        with override_settings(BACKUP_ENCRYPTION_KEY="a-different-key"):
            with self.assertRaisesMessage(BackupStorageError, "could not be decrypted"):
                decrypt_backup(blob)

    def test_legacy_unencrypted_backups_still_restore(self):
        self.assertEqual(decrypt_backup(b"PGDMP-old-plain"), b"PGDMP-old-plain")

    def test_wrapper_stores_ciphertext_and_never_offers_a_direct_link(self):
        inner = _Mem()
        storage = EncryptedBackupStorage(inner)
        key, _ = storage.save(None, b"secret rows")
        self.assertNotIn(b"secret", inner.blobs[key])
        self.assertEqual(storage.read(key), b"secret rows")
        self.assertIsNone(storage.download_url(key))
