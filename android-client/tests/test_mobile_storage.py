from pathlib import Path
import tempfile
import unittest
import zipfile

import bleach_mobile
from mobile_storage import read_component, trusted_code, write_backup


class StorageTests(unittest.TestCase):
    def test_backup_round_trip_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = root/"original"
            original.mkdir()
            (original/"file.txt").write_bytes(b"Exact archive content")
            target = root/"save.zip"
            write_backup(target, {"format":"npr-mobile-original/2"}, {"state":original})
            read_component(target, "state", root/"restored")
            self.assertEqual((root/"restored/file.txt").read_bytes(), b"Exact archive content")
            with zipfile.ZipFile(target) as src, zipfile.ZipFile(root/"bad.zip", "w") as dst:
                for name in src.namelist():
                    dst.writestr(name, b"Changed" if name == "state/file.txt" else src.read(name))
            with self.assertRaisesRegex(ValueError, "backup_checksum"):
                read_component(root/"bad.zip", "state", root/"invalid")

    def test_code_origin_is_independent_of_the_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            revision = "a"*40
            with self.assertRaisesRegex(ValueError, "trusted_code_required"):
                trusted_code(root, {}, revision, "")
            official = root/"verified.zip"
            with zipfile.ZipFile(official,"w") as z:
                z.writestr("github-repo/rpg_engine/__init__.py", "# fetched independently\n")
            name, code, new = trusted_code(root, {}, revision, official)
            self.assertTrue(new)
            self.assertEqual(trusted_code(root, {"code_revision":revision,"code_dir":name}, revision, ""),
                             (name, code, False))

    def test_local_rng_authority_is_bound_to_the_actual_store(self):
        class Rng:
            def require_technical_mode(self, test_only, archive):
                raise ValueError("original guard")
        rng, store = Rng(), object()
        guard = rng.require_technical_mode
        with bleach_mobile.local_rng(rng, store):
            rng.require_technical_mode(False, store)
            with self.assertRaisesRegex(ValueError, "original guard"):
                rng.require_technical_mode(False, object())
        self.assertEqual(rng.require_technical_mode, guard)


if __name__ == "__main__":
    unittest.main()
