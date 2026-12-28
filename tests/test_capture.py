import base64
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from ease.capture import ScreenshotService
from ease.device import ADBClient, ADBDevice, ADBError

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class CaptureTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.client = Mock(spec=ADBClient)
        self.client.run.return_value = PNG
        self.screenshots = ScreenshotService(ADBDevice(self.client, "A"), self.directory)

    def test_capture_stays_in_memory(self):
        self.assertEqual(self.screenshots.capture(), PNG)
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_save(self):
        path = self.screenshots.save()
        self.assertEqual(path.read_bytes(), PNG)
        self.client.run.assert_called_once_with("-s", "A", "exec-out", "screencap", "-p")

    def test_bad_frames_are_not_saved(self):
        for data in (b"", b"error", PNG[:-8], PNG[:45] + b"!" + PNG[46:]):
            self.client.run.return_value = data
            with self.assertRaises(ADBError):
                self.screenshots.save()
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_keep_five_across_restarts_and_ignore_other_files(self):
        other = self.directory / "notes.png"
        other.write_bytes(b"keep")
        old = self.directory / "20000101_120000_000000.png"
        old.write_bytes(PNG)
        paths = [self.screenshots.save() for _ in range(7)]
        camera = ScreenshotService(self.screenshots.device, self.directory)
        paths.append(camera.save())
        self.assertEqual(set(self.directory.iterdir()), {other, *paths[-5:]})
        self.assertEqual(other.read_bytes(), b"keep")

    def test_failure_preserves_history(self):
        paths = {self.screenshots.save() for _ in range(5)}
        self.client.run.return_value = PNG[:-10]
        with self.assertRaises(ADBError):
            self.screenshots.save()
        self.assertEqual(set(self.directory.iterdir()), paths)

    def test_custom_retention(self):
        self.screenshots.keep = 2
        paths = [self.screenshots.save() for _ in range(3)]
        self.assertEqual(set(self.directory.iterdir()), set(paths[-2:]))
