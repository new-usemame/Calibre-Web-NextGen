import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import ingest_processor  # noqa: E402


class TestUnsupportedIngestPreserve(unittest.TestCase):
    def test_verified_backup_returns_rejection_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "A. Author - Titlepdf"
            failed = root / "failed"
            failed.mkdir()
            payload = b"%PDF-1.4 sample payload"
            src.write_bytes(payload)

            processor = mock.Mock()
            processor.filename = src.name

            def fake_backup(input_file, backup_type):
                self.assertEqual(backup_type, "failed")
                (failed / Path(input_file).name).write_bytes(Path(input_file).read_bytes())
                return True

            processor.backup.side_effect = fake_backup
            with mock.patch.object(ingest_processor, "failed_backup_dir", return_value=str(failed)):
                rc = ingest_processor._reject_unsupported_input(processor, str(src))

            self.assertEqual(rc, 3)
            self.assertEqual(
                hashlib.sha256((failed / src.name).read_bytes()).hexdigest(),
                hashlib.sha256(payload).hexdigest(),
            )

    def test_failed_backup_raises_preserve_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "A. Author - Titlepdf"
            failed = root / "failed"
            failed.mkdir()
            src.write_bytes(b"payload")

            processor = mock.Mock()
            processor.filename = src.name
            processor.backup.return_value = False

            with mock.patch.object(ingest_processor, "failed_backup_dir", return_value=str(failed)):
                with self.assertRaises(ingest_processor.PreserveIngestSourceError):
                    ingest_processor._reject_unsupported_input(processor, str(src))

    def test_mismatched_backup_raises_preserve_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "A. Author - Titlepdf"
            failed = root / "failed"
            failed.mkdir()
            src.write_bytes(b"original-bytes")

            processor = mock.Mock()
            processor.filename = src.name

            def corrupt_backup(input_file, backup_type):
                (failed / Path(input_file).name).write_bytes(b"corrupted")
                return True

            processor.backup.side_effect = corrupt_backup
            with mock.patch.object(ingest_processor, "failed_backup_dir", return_value=str(failed)):
                with self.assertRaises(ingest_processor.PreserveIngestSourceError):
                    ingest_processor._reject_unsupported_input(processor, str(src))


if __name__ == "__main__":
    unittest.main()
