"""Offline tests. Video, silent AAC audio, and the account label are synthetic."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

SKILL = Path(__file__).resolve().parents[1] / "skills" / "weibo-watermark-removal"
sys.path.insert(0, str(SKILL / "scripts"))
import clean
import complex_scene


def clip(path, marked):
    w, h = 720, 480
    _, x = np.indices((h, w))
    pattern = np.zeros((43, 139), np.float32)
    pattern[:28] = cv2.resize(clean.HEADER, (139, 28), interpolation=cv2.INTER_AREA)
    label = np.zeros_like(pattern, dtype=np.uint8)
    cv2.putText(label, "@demo", (47, 41), cv2.FONT_HERSHEY_SIMPLEX, .42, 255, 1)
    pattern += label / 255.
    frames = []
    for n in range(18):
        bg = 56 + x / 16 + 2 * np.sin((x + n) / 9) + (n >= 9) * 35
        frame = bg.astype(np.uint8)
        if marked:
            roi = frame[37:80, 550:689]
            roi[:] = roi + (235 - roi) * .8 * pattern
        frames.append(frame)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray",
                    "-s", f"{w}x{h}", "-framerate", "30", "-i", "pipe:0",
                    "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "0.6",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "12",
                    "-c:a", "aac", str(path)], input=np.stack(frames).tobytes(), check=True)


class TestWeibo(unittest.TestCase):
    def test_batch_and_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plain, marked = root / "plain.mp4", root / "marked.mp4"
            clip(plain, False)
            clip(marked, True)
            original = marked.read_bytes()
            command = [sys.executable, "-B", str(SKILL / "scripts/clean.py"),
                       "-o", tmp, "--review-dir", str(root / "review")]
            result = subprocess.run(command + [str(plain), str(marked)], capture_output=True,
                                    text=True, check=False)
            rows = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual(len(rows), 2, result.stderr)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(rows[0]["status"], "review", rows)
            self.assertNotIn("output", rows[0])
            self.assertEqual(rows[1]["status"], "ok", rows)
            output = Path(rows[1]["output"])
            self.assertTrue(Path(rows[1]["preview"]).is_file())
            self.assertEqual(marked.read_bytes(), original)
            clean.verify(marked, output, clean.probe(marked))
            rect = (550, 36, 140, 44)
            def luma(file):
                data = clean.read_yuv(file, rect)
                return clean.planes(data, 140, 44)[0].astype(np.float32)
            ref = luma(plain)
            before = np.mean(abs(luma(marked) - ref))
            after = np.mean(abs(luma(output) - ref))
            self.assertLess(after, before * .35)
            again = subprocess.check_output(command + [str(marked)], text=True)
            self.assertNotEqual(json.loads(again)["output"], str(output))

    def test_stripe_phase(self):
        y, x = np.indices((194, 400))
        frame = (90 + 11 * np.cos((x - .055*y) * np.pi/6)).astype(np.float32)
        observed = frame.copy()
        observed[26:83, 188:373] = 190
        result = complex_scene.stripes(observed, (188, 26, 185, 57))
        self.assertIsNotNone(result)
        pred, support = result
        active = support > .99
        self.assertTrue(active.any())
        self.assertLess(np.mean(abs(frame[active] - pred[active])), 3.0)


if __name__ == "__main__":
    unittest.main()
