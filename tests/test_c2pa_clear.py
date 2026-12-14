"""Запуск: python test_c2pa_clear.py  (нужен ffmpeg в PATH). Генерирует видео, проверяет очистку."""
import os, struct, subprocess, sys, tempfile, unittest
from imagegen import c2pa_clear as c

FF = c.find_ffmpeg()

def make(path, faststart=False, c2pa=True):
    cmd = [FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=6",
           "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-c:v", "libx264", "-c:a", "aac",
           "-metadata", "title=SECRET_TITLE", "-metadata", "comment=made-by-ai"]
    if faststart: cmd += ["-movflags", "+faststart"]
    subprocess.run(cmd + [path], check=True)
    if c2pa:   # имитация C2PA: верхнеуровневый uuid-бокс с jumb/c2pa внутри в конце файла
        payload = b"\xd8\xfe\xc3\xd6\x1b\x0e\x48\x3c\x92\x97\x58\x28\x87\x7e\xc4\x81" + b"jumb c2pa manifest " * 50
        with open(path, "ab") as f:
            f.write(struct.pack(">I", 8 + len(payload)) + b"uuid" + payload)

class T(unittest.TestCase):
    def run_case(self, faststart):
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, "a.mp4"), os.path.join(d, "a_clear.mp4")
            make(src, faststart)
            before = c.scan(src)
            self.assertTrue(before["c2pa"] and before["Lavf"], before)
            r = c.clean_file(src, dst)
            self.assertFalse(r.skipped); self.assertTrue(r.verify_ok, r.notes)
            after = c.scan(dst)
            for k in ("c2pa", "C2PA", "Lavc", "Lavf", "x264", "udta", "ilst"):
                self.assertEqual(after[k], 0, (k, after))
            data = open(dst, "rb").read()
            self.assertNotIn(b"SECRET_TITLE", data)
            # ffprobe: нет тегов, длительность и потоки сохранены
            out = subprocess.run([c.find_ffmpeg("ffprobe"), "-v", "error", "-show_entries",
                "format_tags:stream_tags:format=duration", "-show_streams", "-of", "default=nw=1", dst],
                capture_output=True, text=True).stdout
            self.assertNotIn("TAG:title", out); self.assertNotIn("encoder", out.lower())
            self.assertAlmostEqual(c.probe(dst)["duration"], 6.0, delta=0.3)
            # полный декод без ошибок
            e = subprocess.run([FF, "-v", "error", "-i", dst, "-f", "null", "-"], capture_output=True, text=True).stderr
            self.assertEqual(e.strip(), "")
    def test_moov_at_end(self): self.run_case(False)
    def test_moov_at_start(self): self.run_case(True)     # проверка пересчёта stco
    def test_skip_clean_file(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, "a.mp4"), os.path.join(d, "b.mp4")
            make(src); c.clean_file(src, dst)
            r = c.clean_file(dst, os.path.join(d, "c.mp4"))
            self.assertTrue(r.skipped)
    def test_neutral_handlers(self):
        for fs in (False, True):
            with tempfile.TemporaryDirectory() as d:
                src, dst = os.path.join(d, "a.mp4"), os.path.join(d, "o.mp4"); make(src, fs)
                r = c.clean_file(src, dst, neutral_handlers=True)
                self.assertTrue(r.verify_ok, r.notes)
                data = open(dst, "rb").read()
                for k in (b"VideoHandler", b"SoundHandler", b"iso2", b"mp41", b"Lavf", b"x264"):
                    self.assertEqual(data.count(k), 0, k)
                self.assertEqual(data[4:12], b"ftypmp42")
                e = subprocess.run([FF, "-v", "error", "-i", dst, "-f", "null", "-"], capture_output=True, text=True).stderr
                self.assertEqual(e.strip(), "")
                self.assertAlmostEqual(c.probe(dst)["duration"], 6.0, delta=0.3)
    def test_same_path(self):
        with self.assertRaises(c.CleanError): c.clean_file("x.mp4", "x.mp4")
    def test_cancel_removes_output(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst = os.path.join(d, "a.mp4"), os.path.join(d, "o.mp4"); make(src)
            with self.assertRaises(c.CancelledError): c.clean_file(src, dst, should_cancel=lambda: True)
            self.assertFalse(os.path.exists(dst))

if __name__ == "__main__": unittest.main(verbosity=2)
