"""c2pa_clear - очистка MP4 от C2PA / служебных меток кодировщика.

Конвейер (clean_file):
  1. scan      - ищет сигнатуры (c2pa, Lavc, x264 ...) в исходнике; нет меток -> пропуск
  2. remux     - ffmpeg: видео copy без SEI, аудио -> AAC, метаданные сброшены
  3. rebuild   - собственная пересборка MP4-контейнера без udta/meta/uuid/free...,
                 обнуление времён, язык 'und', пересчёт stco/co64
  4. patch     - затирание строк Lavc/Lavf/'x264 - core' в готовом файле
  5. verify    - ftyp, длительность, декодирование начала и конца, остаточные метки

Зависимости: только стандартная библиотека + ffmpeg (в PATH, рядом с модулем,
в $C2PA_CLEAR_FFMPEG_DIR или sys._MEIPASS).

Пример:
    from c2pa_clear import clean_file
    res = clean_file("in.mp4", "in_clear.mp4", progress=lambda f, eta: print(f))
"""
from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterator, List, Optional, Tuple

__all__ = [
    "clean_file", "scan", "probe", "verify", "unique_output",
    "CleanResult", "CancelledError", "CleanError", "find_ffmpeg",
]

# --------------------------------------------------------------------------- #
# Константы
# --------------------------------------------------------------------------- #

SIGNATURES: Tuple[bytes, ...] = (b"c2pa", b"C2PA", b"jumb", b"Lavc", b"Lavf",
                                 b"x264", b"udta", b"ilst")
# строки, которые затираются нулями в готовом файле
PATCH_STRINGS: Tuple[bytes, ...] = (b"Lavc", b"Lavf", b"x264 - core")
# боксы-контейнеры, внутрь которых заходим при пересборке moov
CONTAINERS = frozenset({b"moov", b"trak", b"mdia", b"minf", b"stbl", b"dinf",
                        b"edts", b"mvex"})
# боксы, которые выбрасываются на любом уровне
DROP = frozenset({b"udta", b"meta", b"ilst", b"free", b"skip", b"wide", b"uuid"})
# верхнеуровневые боксы, которые не копируются
DROP_TOP = frozenset({b"free", b"skip", b"wide", b"uuid", b"meta", b"udta"})
UND = 0x55C4                       # язык 'und' в mdhd (packed ISO-639-2/T)
CHUNK = 16 * 1024 * 1024
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class CleanError(RuntimeError):
    pass


class CancelledError(CleanError):
    pass


@dataclass
class CleanResult:
    skipped: bool = False            # меток не найдено, файл не трогали
    output: Optional[str] = None
    size: int = 0
    info: Dict = field(default_factory=dict)
    scan_before: Dict[str, int] = field(default_factory=dict)
    scan_after: Dict[str, int] = field(default_factory=dict)
    verify_ok: bool = True
    notes: List[str] = field(default_factory=list)


Progress = Callable[[float, Optional[float]], None]   # (доля 0..1, eta_сек|None)
Status = Callable[[str], None]


# --------------------------------------------------------------------------- #
# ffmpeg
# --------------------------------------------------------------------------- #

def find_ffmpeg(name: str = "ffmpeg") -> str:
    exe = name + (".exe" if os.name == "nt" else "")
    bases = []
    if os.environ.get("C2PA_CLEAR_FFMPEG_DIR"):
        bases.append(os.environ["C2PA_CLEAR_FFMPEG_DIR"])
    if getattr(sys, "_MEIPASS", None):
        bases.append(sys._MEIPASS)
    bases.append(os.path.dirname(os.path.abspath(__file__)))
    bases.append(os.path.dirname(os.path.abspath(sys.argv[0] or ".")))
    for b in bases:
        p = os.path.join(b, exe)
        if os.path.isfile(p):
            return p
    found = shutil.which(name)
    if found:
        return found
    raise CleanError(f"{name} не найден (положите рядом с модулем или в PATH)")


def _popen_kwargs() -> dict:
    """Без мигающего окна консоли на Windows."""
    if os.name != "nt":
        return {}
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = subprocess.SW_HIDE
    return {"startupinfo": si, "creationflags": CREATE_NO_WINDOW}


# --------------------------------------------------------------------------- #
# MP4-боксы
# --------------------------------------------------------------------------- #

def _iter_boxes(buf: bytes, start: int, end: int) -> Iterator[Tuple[bytes, int, int, int]]:
    """(type, offset, size, header_len); останавливается на битом боксе."""
    off = start
    while off + 8 <= end:
        size = struct.unpack_from(">I", buf, off)[0]
        typ = bytes(buf[off + 4:off + 8])
        hdr = 8
        if size == 1:
            if off + 16 > end:
                return
            size = struct.unpack_from(">Q", buf, off + 8)[0]
            hdr = 16
        elif size == 0:
            size = end - off
        if size < hdr or off + size > end:
            return
        yield typ, off, size, hdr
        off += size


def _file_boxes(f, total: int) -> List[Tuple[bytes, int, int, int]]:
    out, off = [], 0
    while off + 8 <= total:
        f.seek(off)
        h = f.read(16)
        if len(h) < 8:
            break
        size = struct.unpack(">I", h[:4])[0]
        typ, hdr = h[4:8], 8
        if size == 1:
            if len(h) < 16:
                break
            size = struct.unpack(">Q", h[8:16])[0]
            hdr = 16
        elif size == 0:
            size = total - off
        if size < hdr or off + size > total:
            break
        out.append((typ, off, size, hdr))
        off += size
    return out


def _zero_times(body: bytearray) -> None:
    """mvhd/tkhd/mdhd: creation + modification time -> 0."""
    if len(body) < 20:
        return
    if body[0] == 0:
        body[4:12] = b"\x00" * 8
    else:
        body[4:20] = b"\x00" * 16


def _set_und(body: bytearray) -> None:
    """mdhd: язык -> 'und'. v0: поле на 20, v1: на 32."""
    pos = 20 if body[0] == 0 else 32
    if pos + 2 <= len(body):
        struct.pack_into(">H", body, pos, UND)


def _neutral_hdlr(body: bytearray) -> bytearray:
    """hdlr: оставляет тип обработчика, имя ('VideoHandler', 'SoundHandler'...) -> пустое."""
    if len(body) < 24:
        return body
    return bytearray(body[:24]) + b"\x00"


def _neutral_ftyp(body: bytes) -> bytes:
    """ftyp: major mp42, minor 0, совместимые mp42+isom (вместо isom/iso2/avc1/mp41...)."""
    return b"mp42" + b"\x00\x00\x00\x00" + b"mp42" + b"isom"


def _shift_offsets(body: bytearray, shift: int, wide: bool) -> None:
    """stco/co64: вычесть shift из каждого смещения чанка."""
    if shift == 0 or len(body) < 8:
        return
    count = struct.unpack_from(">I", body, 4)[0]
    step = 8 if wide else 4
    fmt = ">Q" if wide else ">I"
    for i in range(min(count, (len(body) - 8) // step)):
        p = 8 + i * step
        v = struct.unpack_from(fmt, body, p)[0] - shift
        if v < 0:
            raise CleanError("отрицательное смещение чанка после пересборки")
        struct.pack_into(fmt, body, p, v)


def _rebuild_boxes(buf: bytes, shift: int, neutral: bool = False) -> bytes:
    """Пересобирает список боксов: выбрасывает DROP, чистит времена/язык, правит stco."""
    out = bytearray()
    for typ, off, size, hdr in _iter_boxes(buf, 0, len(buf)):
        if typ in DROP:
            continue
        body = bytearray(buf[off + hdr:off + size])
        if typ in (b"stco", b"co64"):
            _shift_offsets(body, shift, typ == b"co64")
        elif typ in CONTAINERS:
            body = bytearray(_rebuild_boxes(bytes(body), shift, neutral))
        elif typ == b"hdlr" and neutral:
            body = _neutral_hdlr(body)
        elif typ in (b"mvhd", b"tkhd", b"mdhd"):
            _zero_times(body)
            if typ == b"mdhd":
                _set_und(body)
        out += struct.pack(">I", 8 + len(body)) + typ + body
    return bytes(out)


def rebuild_container(src: str, dst: str, progress: Optional[Callable[[float], None]] = None,
                      neutral: bool = False) -> int:
    """Копирует MP4 без служебных боксов, сохраняя порядок остальных.

    Смещение чанков считается честно: новый moov может быть меньше старого, и если он
    стоит ДО mdat, смещаются все чанки (в оригинальном приложении это не учитывалось,
    там moov всегда в конце после ffmpeg).
    """
    total = os.path.getsize(src)
    with open(src, "rb") as fi:
        boxes = _file_boxes(fi, total)
        if not any(t == b"mdat" for t, *_ in boxes):
            raise CleanError("в контейнере нет mdat")
        # 1) пересобираем moov со shift=0 - размер от смещений не зависит
        moov_new: Dict[int, bytes] = {}
        for typ, off, size, hdr in boxes:
            if typ == b"moov":
                fi.seek(off + hdr)
                body = _rebuild_boxes(fi.read(size - hdr), 0, neutral)
                moov_new[off] = struct.pack(">I", 8 + len(body)) + b"moov" + body
            elif typ == b"ftyp" and neutral:
                fi.seek(off + hdr)
                nb = _neutral_ftyp(fi.read(size - hdr))
                moov_new[off] = struct.pack(">I", 8 + len(nb)) + b"ftyp" + nb
        # 2) новая раскладка -> shift для mdat
        pos, new_mdat, old_mdat = 0, None, None
        for typ, off, size, hdr in boxes:
            if typ in DROP_TOP:
                continue
            if typ == b"mdat" and new_mdat is None:
                new_mdat, old_mdat = pos + hdr, off + hdr
            pos += len(moov_new[off]) if off in moov_new else size
        shift = old_mdat - new_mdat
        # 3) если нужен сдвиг - пересобираем moov уже с ним (размер тот же)
        if shift:
            for typ, off, size, hdr in boxes:
                if typ == b"moov":
                    fi.seek(off + hdr)
                    body = _rebuild_boxes(fi.read(size - hdr), shift, neutral)
                    moov_new[off] = struct.pack(">I", 8 + len(body)) + b"moov" + body
        # 4) запись
        written = 0
        with open(dst, "wb") as fo:
            for typ, off, size, hdr in boxes:
                if typ in DROP_TOP:
                    continue
                if off in moov_new:
                    fo.write(moov_new[off])
                    written += len(moov_new[off])
                    continue
                fi.seek(off)
                left = size
                while left > 0:
                    part = fi.read(min(4 * 1024 * 1024, left))
                    if not part:
                        break
                    fo.write(part)
                    left -= len(part)
                    written += len(part)
                    if progress:
                        progress(min(0.995, written / float(total)))
    return written


# --------------------------------------------------------------------------- #
# Сканирование, probe, verify
# --------------------------------------------------------------------------- #

def scan(path: str, signatures: Tuple[bytes, ...] = SIGNATURES) -> Dict[str, int]:
    """Сколько раз каждая сигнатура встречается в файле (с учётом границ чанков)."""
    counts = {s.decode(): 0 for s in signatures}
    overlap = max(len(s) for s in signatures) - 1
    tail = b""
    with open(path, "rb") as f:
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            buf = tail + chunk
            for s in signatures:
                # tail не должен считаться дважды: считаем только вхождения, заканчивающиеся в chunk
                counts[s.decode()] += buf.count(s) - tail.count(s)
            tail = buf[-overlap:]
    return counts


def probe(path: str) -> Dict:
    """duration/width/height/vcodec/acodec/abitrate(kbps)/size через ffprobe (fallback: ffmpeg -i)."""
    info = {"duration": 0.0, "width": 0, "height": 0, "vcodec": "", "acodec": "",
            "abitrate": 0, "size": os.path.getsize(path)}
    try:
        ffprobe = find_ffmpeg("ffprobe")
        r = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,codec_name,width,height,bit_rate",
             "-of", "json", path],
            capture_output=True, text=True, errors="ignore", timeout=60, **_popen_kwargs())
        import json
        d = json.loads(r.stdout or "{}")
        info["duration"] = float(d.get("format", {}).get("duration") or 0.0)
        for s in d.get("streams", []):
            if s.get("codec_type") == "video" and not info["vcodec"]:
                info["vcodec"] = s.get("codec_name", "")
                info["width"], info["height"] = int(s.get("width") or 0), int(s.get("height") or 0)
            elif s.get("codec_type") == "audio" and not info["acodec"]:
                info["acodec"] = s.get("codec_name", "")
                info["abitrate"] = int(int(s.get("bit_rate") or 0) / 1000)
        if info["duration"]:
            return info
    except Exception:
        pass
    try:
        r = subprocess.run([find_ffmpeg(), "-hide_banner", "-i", path], capture_output=True,
                           text=True, errors="ignore", timeout=60, **_popen_kwargs())
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+)\.(\d+)", r.stderr)
        if m:
            h, mi, s, cs = (int(x) for x in m.groups())
            info["duration"] = h * 3600 + mi * 60 + s + cs / 100.0
    except Exception:
        pass
    return info


def verify(path: str, duration: float = 0.0, tolerance: float = 1.0) -> Tuple[bool, List[str]]:
    """Возвращает (ok, notes). notes: ftyp / duration / decode / residual:<sig>."""
    notes: List[str] = []
    try:
        with open(path, "rb") as f:
            if f.read(64)[4:8] != b"ftyp":
                notes.append("ftyp")
        dur = probe(path)["duration"]
        if duration and abs(dur - duration) > tolerance:
            notes.append("duration")
        starts = ["0", "%.3f" % max(0.0, (duration or dur) - 3)]
        for ss in starts:
            r = subprocess.run(
                [find_ffmpeg(), "-hide_banner", "-v", "error", "-ss", ss, "-t", "2",
                 "-i", path, "-f", "null", "-"],
                capture_output=True, text=True, errors="ignore", **_popen_kwargs())
            if r.stderr.strip():
                notes.append("decode")
                break
        left = {k: v for k, v in scan(path, (b"c2pa", b"C2PA", b"Lavc", b"Lavf", b"x264")).items() if v}
        notes += ["residual:" + k for k in left]
    except Exception as e:  # noqa: BLE001
        notes.append(f"error:{e}")
    return not notes, notes


# --------------------------------------------------------------------------- #
# ffmpeg-ремукс и затирание строк
# --------------------------------------------------------------------------- #

def _remux(src: str, dst: str, duration: float, bitrate: int,
           progress: Optional[Progress], cancel: Optional[Callable[[], bool]]) -> None:
    def run(encoder: str) -> int:
        cmd = [find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", src,
               "-map", "0:v?", "-map", "0:a?", "-map_metadata", "-1",
               "-c:v", "copy", "-bsf:v", "filter_units=remove_types=6",   # h264 SEI (x264 строка)
               "-c:a", encoder, "-b:a", f"{bitrate}k",
               "-metadata:s:v", "language=und", "-metadata:s:a", "language=und",
               "-movflags", "+disable_chpl", "-progress", "pipe:1", dst]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             text=True, bufsize=1, **_popen_kwargs())
        t0 = time.time()
        try:
            for line in p.stdout:
                if cancel and cancel():
                    p.kill()
                    raise CancelledError("cancelled")
                if line.startswith("out_time_us=") and progress:
                    try:
                        us = int(line.split("=", 1)[1])
                    except ValueError:
                        continue
                    frac = min(0.99, us / 1e6 / duration) if duration > 0 else 0.0
                    eta = None
                    if frac > 0.02:
                        el = time.time() - t0
                        eta = max(0.0, el / frac - el)
                    progress(frac, eta)
        finally:
            p.wait()
            p.stdout.close()
        return p.returncode

    if run("aac") != 0 and run("aac_mf") != 0:   # aac_mf - запасной энкодер Windows Media Foundation
        raise CleanError("ffmpeg failed")


def _blank_strings(path: str, patterns: Tuple[bytes, ...] = PATCH_STRINGS) -> None:
    """Затирает нулями вхождения patterns прямо в файле (с учётом границ чанков)."""
    keep = max(len(p) for p in patterns) - 1
    with open(path, "r+b") as f:
        prev = b""
        while True:
            start = f.tell()
            chunk = f.read(CHUNK)
            if not chunk:
                break
            buf = prev + chunk
            base = start - len(prev)
            for pat in patterns:
                i = buf.find(pat)
                while i >= 0:
                    f.seek(base + i)
                    f.write(b"\x00" * len(pat))
                    buf = buf[:i] + b"\x00" * len(pat) + buf[i + len(pat):]
                    i = buf.find(pat, i + len(pat))
            prev = buf[-keep:]
            f.seek(start + len(chunk))


# --------------------------------------------------------------------------- #
# Публичный API
# --------------------------------------------------------------------------- #

def unique_output(src: str, suffix: str = "_clear") -> str:
    """<имя>_clear.mp4, при занятости <имя>_clear_2.mp4 и т.д."""
    base, _ = os.path.splitext(src)
    cand = f"{base}{suffix}.mp4"
    n = 2
    while os.path.exists(cand):
        cand = f"{base}{suffix}_{n}.mp4"
        n += 1
    return cand


def clean_file(src: str, dst: Optional[str] = None, *,
               progress: Optional[Progress] = None,
               status: Optional[Status] = None,
               should_cancel: Optional[Callable[[], bool]] = None,
               force: bool = False,
               neutral_handlers: bool = False) -> CleanResult:
    """Очищает один MP4. Бросает CleanError / CancelledError; при ошибке dst удаляется.

    force=True обрабатывает файл, даже если сигнатур не найдено.
    neutral_handlers=True (сверх оригинала) стирает имена обработчиков VideoHandler/SoundHandler
    и приводит ftyp к mp42/isom.
    """
    src = os.path.abspath(src)
    dst = os.path.abspath(dst or unique_output(src))
    if src == dst:
        raise CleanError("выходной файл совпадает с исходным")
    say = status or (lambda s: None)
    prog = progress or (lambda f, e: None)

    say("scan")
    before = scan(src)
    info = probe(src)
    if not force and not any(before.values()):
        return CleanResult(skipped=True, info=info, scan_before=before)

    dur = info["duration"]
    free = shutil.disk_usage(os.path.dirname(dst) or ".").free
    need = int(os.path.getsize(src) * 1.05) + 64 * 1024 * 1024
    if free < need:
        raise CleanError(f"мало места: нужно {need >> 20} МБ, свободно {free >> 20} МБ")

    tmp = tempfile.mkdtemp(prefix="c2pa_clear_")
    try:
        stage = os.path.join(tmp, "stage.mp4")
        say("remux")
        prog(0.05, None)
        bitrate = max(96, min(256, int(info["abitrate"] or 224)))
        _remux(src, stage, dur, bitrate, lambda f, e: prog(0.05 + 0.62 * f, e), should_cancel)
        if should_cancel and should_cancel():
            raise CancelledError("cancelled")

        say("rebuild")
        prog(0.67, None)
        rebuild_container(stage, dst, lambda f: prog(0.67 + 0.21 * f, None), neutral_handlers)
        _blank_strings(dst)

        say("verify")
        prog(0.89, None)
        ok, notes = verify(dst, dur)
        prog(1.0, 0.0)
        return CleanResult(output=dst, size=os.path.getsize(dst), info=info,
                           scan_before=before, scan_after=scan(dst), verify_ok=ok, notes=notes)
    except BaseException:
        try:
            if os.path.exists(dst):
                os.remove(dst)
        except OSError:
            pass
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Очистка MP4 от C2PA и меток кодировщика")
    ap.add_argument("files", nargs="+")
    ap.add_argument("-o", "--output", help="выходной файл (только для одного входного)")
    ap.add_argument("--force", action="store_true", help="обрабатывать даже без найденных меток")
    ap.add_argument("--neutral", action="store_true",
                    help="доп.: убрать VideoHandler/SoundHandler и бренды isom/avc1 (сверх оригинала)")
    a = ap.parse_args(argv)
    if a.output and len(a.files) != 1:
        ap.error("--output работает только с одним файлом")
    rc = 0
    for f in a.files:
        try:
            r = clean_file(f, a.output, force=a.force, neutral_handlers=a.neutral,
                           status=lambda s, f=f: print(f"[{os.path.basename(f)}] {s}"))
            if r.skipped:
                print(f"  метки не найдены, пропущен")
            else:
                print(f"  -> {r.output} ({r.size >> 20} МБ) verify={'OK' if r.verify_ok else r.notes}")
                rc |= 0 if r.verify_ok else 2
        except CleanError as e:
            print(f"  ОШИБКА: {e}")
            rc |= 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
