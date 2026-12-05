import os
import re
import time
import html
import shutil
import hashlib
import logging
import math
import urllib.parse
import tempfile
import threading
from typing import List, Dict, Optional, Tuple
import requests

try:
    from mutagen.mp4 import MP4, MP4Cover
except ImportError:
    MP4 = None
    MP4Cover = None

logger = logging.getLogger(__name__)

MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52
]


class BilibiliClient:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/128.0.0.0 Safari/537.36"
            ),
            "Referer": "https://www.bilibili.com",
            "Origin": "https://www.bilibili.com",
        })
        self._mixin_key = None
        self._key_fetch_time = 0

    def _ensure_session(self):
        # Refresh session cookies if needed
        if "buvid3" not in self.session.cookies:
            try:
                spi_resp = self.session.get("https://api.bilibili.com/x/frontend/finger/spi", timeout=6).json()
                b_3 = spi_resp.get("data", {}).get("b_3")
                b_4 = spi_resp.get("data", {}).get("b_4")
                if b_3:
                    self.session.cookies.set("buvid3", b_3, domain=".bilibili.com")
                if b_4:
                    self.session.cookies.set("buvid4", b_4, domain=".bilibili.com")
            except Exception as e:
                logger.warning("Bilibili init SPI cookies error: %s", e)
            try:
                self.session.get("https://www.bilibili.com", timeout=6)
            except Exception as e:
                logger.warning("Bilibili init cookies error: %s", e)

    def _get_mixin_key(self) -> str:
        now = time.time()
        if self._mixin_key and (now - self._key_fetch_time < 3600):
            return self._mixin_key

        self._ensure_session()
        try:
            resp = self.session.get("https://api.bilibili.com/x/web-interface/nav", timeout=8).json()
            wbi_img = resp.get("data", {}).get("wbi_img", {})
            img_url = wbi_img.get("img_url", "")
            sub_url = wbi_img.get("sub_url", "")
            img_key = img_url.rsplit("/", 1)[1].split(".")[0]
            sub_key = sub_url.rsplit("/", 1)[1].split(".")[0]
            raw_key = img_key + sub_key
            self._mixin_key = "".join([raw_key[i] for i in MIXIN_KEY_ENC_TAB])[:32]
            self._key_fetch_time = now
            return self._mixin_key
        except Exception as e:
            logger.warning("Failed to fetch Bilibili WBI key: %s", e)
            return "ea1db124c3d70e7da341e300a86f16dd"

    def _sign_wbi(self, params: dict) -> dict:
        mixin_key = self._get_mixin_key()
        curr_time = round(time.time())
        new_params = dict(params)
        new_params["wts"] = curr_time
        filtered = {k: "".join(filter(lambda c: c not in "!'()*", str(v))) for k, v in new_params.items()}
        sorted_items = sorted(filtered.items())
        query = urllib.parse.urlencode(sorted_items)
        w_rid = hashlib.md5((query + mixin_key).encode()).hexdigest()
        new_params["w_rid"] = w_rid
        return new_params


_client = BilibiliClient()
_download_file_locks: Dict[str, threading.Lock] = {}
_lock_guard = threading.Lock()


def _get_file_lock(filepath: str) -> threading.Lock:
    with _lock_guard:
        if filepath not in _download_file_locks:
            _download_file_locks[filepath] = threading.Lock()
        return _download_file_locks[filepath]


def get_apple_music_auto_add_dir() -> Optional[str]:
    """Detect Windows Apple Music or iTunes 'Automatically Add to Music' directory."""
    userprofile = os.environ.get("USERPROFILE", "")
    candidates = [
        os.path.join(userprofile, "Music", "Apple Music", "Media", "Automatically Add to Apple Music"),
        os.path.join(userprofile, "Music", "Apple Music", "Music", "Media", "Automatically Add to Music"),
        os.path.join(userprofile, "Music", "iTunes", "iTunes Media", "Automatically Add to iTunes"),
    ]
    for c in candidates:
        if os.path.isdir(c):
            return c
    return None


def get_backup_download_dir() -> str:
    """Local storage directory for downloaded Bilibili audio files."""
    userprofile = os.environ.get("USERPROFILE", "")
    folder = os.path.join(userprofile, "Music", "AppleMusic_Bilibili_Downloads")
    os.makedirs(folder, exist_ok=True)
    return folder


def sanitize_filename(name: str) -> str:
    """Strip illegal characters for Windows filenames."""
    cleaned = re.sub(r'[\\/*?:"<>|]', "_", name)
    return cleaned.strip()[:80]


# ---------------------------------------------------------------------------
# Apple Music compatibility: probing, strict validation and normalization
# ---------------------------------------------------------------------------

# Apple Music (Windows / iCloud Music Library) reliably ingests AAC-LC stereo
# at 44.1/48 kHz inside an Apple 'M4A ' MP4 container. HE-AAC (SBR/PS) files
# are rejected into the "Not Added" folder, so they must be transcoded.
APPLE_SUPPORTED_SAMPLE_RATES = (44100, 48000)
APPLE_REQUIRED_CHANNELS = 2
AAC_LC_FRAME_SAMPLES = 1024
AAC_LC_BITRATE = 256000
APPLE_M4A_BRANDS = ("M4A ",)
# Allowed gap between the container-declared duration and the decoded duration.
DURATION_TOLERANCE_SEC = 1.0
DURATION_TOLERANCE_RATIO = 0.02
# How long to watch the auto-add folder for Apple Music's accept/reject verdict.
AUTO_IMPORT_VERIFY_TIMEOUT = 3.0
AUTO_IMPORT_POLL_INTERVAL = 0.5
NOT_ADDED_DIRNAME = "Not Added"
APPLE_IMPORTABLE_EXTENSIONS = (".m4a", ".mp3")


def _audio_stream_profile(stream) -> str:
    """Return the codec profile name reported by FFmpeg (e.g. 'LC', 'HE-AAC')."""
    prof = None
    try:
        prof = stream.codec_context.profile
    except Exception:
        prof = None
    if not prof:
        prof = getattr(stream, "profile", None)
    return str(prof or "").strip()


def _stream_channels(stream) -> int:
    for getter in (lambda: stream.codec_context.channels, lambda: stream.channels,
                   lambda: stream.codec_context.layout.nb_channels):
        try:
            value = getter()
            if value:
                return int(value)
        except Exception:
            continue
    return 0


def _stream_rate(stream) -> int:
    for getter in (lambda: stream.codec_context.sample_rate, lambda: stream.rate, lambda: stream.sample_rate):
        try:
            value = getter()
            if value:
                return int(value)
        except Exception:
            continue
    return 0


def inspect_audio(path: str, full_decode: bool = True) -> Dict:
    """
    Probe an audio file with PyAV.

    With ``full_decode`` every frame is decoded so that truncated or corrupt
    files (declared duration longer than the decodable audio) are detected.
    Returns a dict with ``ok`` (integrity), ``reason`` and stream facts.
    """
    info: Dict = {
        "ok": False,
        "reason": "",
        "codec": "",
        "profile": "",
        "sample_rate": 0,
        "channels": 0,
        "declared_duration": 0.0,
        "decoded_duration": 0.0,
        "max_frame_samples": 0,
        "sbr": False,
    }
    try:
        if not path or not os.path.isfile(path) or os.path.getsize(path) == 0:
            info["reason"] = "文件不存在或为空"
            return info
        import av
        with av.open(path) as container:
            stream = next((s for s in container.streams if s.type == "audio"), None)
            if stream is None:
                info["reason"] = "未检测到音频流"
                return info
            info["codec"] = stream.codec_context.name or ""
            info["profile"] = _audio_stream_profile(stream)
            info["sample_rate"] = _stream_rate(stream)
            info["channels"] = _stream_channels(stream)

            declared = 0.0
            try:
                if stream.duration and stream.time_base:
                    declared = float(stream.duration * stream.time_base)
            except Exception:
                declared = 0.0
            if not declared and container.duration:
                declared = float(container.duration) / 1_000_000
            info["declared_duration"] = declared

            total_seconds = 0.0
            frames = 0
            max_samples = 0
            try:
                for frame in container.decode(stream):
                    frames += 1
                    samples = int(frame.samples or 0)
                    max_samples = max(max_samples, samples)
                    rate = int(frame.sample_rate or info["sample_rate"] or 0)
                    if rate:
                        total_seconds += samples / rate
                    if not full_decode:
                        break
            except Exception as dec_err:
                info["reason"] = f"音频解码失败（文件可能已损坏或截断）: {dec_err}"
                return info

            info["decoded_duration"] = total_seconds
            info["max_frame_samples"] = max_samples
            # SBR (HE-AAC) decodes to 2048-sample frames even when the
            # bitstream signals plain LC implicitly.
            info["sbr"] = info["codec"] == "aac" and max_samples > AAC_LC_FRAME_SAMPLES
            if info["sample_rate"] == 0 and frames:
                info["sample_rate"] = _stream_rate(stream)

            if frames == 0:
                info["reason"] = "无可解码的音频帧"
                return info

            if full_decode and declared > 0:
                tolerance = max(DURATION_TOLERANCE_SEC, declared * DURATION_TOLERANCE_RATIO)
                if abs(declared - total_seconds) > tolerance:
                    info["reason"] = (
                        f"音频时长不一致（声明 {declared:.2f}s，实际可解码 {total_seconds:.2f}s），文件已截断或损坏"
                    )
                    return info

            info["ok"] = True
            return info
    except Exception as e:
        info["reason"] = f"无法读取音频: {e}"
        return info


def _is_readable_audio(path: str) -> bool:
    """Reject partial/corrupt/truncated files: fully decode and compare durations."""
    return bool(inspect_audio(path, full_decode=True).get("ok"))


def _read_top_level_boxes(path: str, max_boxes: int = 64) -> List[Tuple[str, int, int]]:
    """Return [(box_type, offset, size)] for the top-level ISO-BMFF boxes."""
    boxes: List[Tuple[str, int, int]] = []
    try:
        file_size = os.path.getsize(path)
        with open(path, "rb") as f:
            offset = 0
            while offset + 8 <= file_size and len(boxes) < max_boxes:
                f.seek(offset)
                header = f.read(8)
                if len(header) < 8:
                    break
                size = int.from_bytes(header[:4], "big")
                box_type = header[4:8].decode("latin-1")
                header_len = 8
                if size == 1:
                    ext = f.read(8)
                    if len(ext) < 8:
                        break
                    size = int.from_bytes(ext, "big")
                    header_len = 16
                elif size == 0:
                    size = file_size - offset
                if size < header_len:
                    break
                boxes.append((box_type, offset, size))
                offset += size
    except Exception:
        return boxes
    return boxes


def inspect_m4a_container(path: str) -> Dict:
    """Read ftyp major brand and top-level box order (moov must precede mdat)."""
    result = {"major_brand": "", "compatible_brands": [], "boxes": [], "moov_before_mdat": False}
    boxes = _read_top_level_boxes(path)
    result["boxes"] = [b[0] for b in boxes]
    if boxes and boxes[0][0] == "ftyp":
        try:
            with open(path, "rb") as f:
                _, offset, size = boxes[0]
                f.seek(offset + 8)
                payload = f.read(max(0, min(size - 8, 256)))
            result["major_brand"] = payload[:4].decode("latin-1")
            result["compatible_brands"] = [
                payload[i:i + 4].decode("latin-1") for i in range(8, len(payload) - 3, 4)
            ]
        except Exception:
            pass
    types = result["boxes"]
    if "moov" in types and "mdat" in types:
        result["moov_before_mdat"] = types.index("moov") < types.index("mdat")
    return result


def validate_apple_music_m4a(path: str) -> Tuple[bool, str]:
    """
    Strict Apple Music compliance check for an M4A file:
      * Apple 'M4A ' ftyp brand, moov placed before mdat (fast start)
      * single AAC-LC stream (no HE-AAC / SBR), stereo, 44.1/48 kHz
      * fully decodable, decoded duration consistent with the declared one
    Returns (ok, reason).
    """
    if not path or not os.path.isfile(path):
        return False, "文件不存在"
    container = inspect_m4a_container(path)
    if container["major_brand"] not in APPLE_M4A_BRANDS:
        return False, f"容器品牌不是 Apple M4A（当前: {container['major_brand'] or '未知'}）"
    if not container["moov_before_mdat"]:
        return False, "moov 未位于 mdat 之前（非 faststart 封装）"
    info = inspect_audio(path, full_decode=True)
    if not info["ok"]:
        return False, info["reason"] or "音频不可读"
    if info["codec"] != "aac":
        return False, f"音频编码不是 AAC（当前: {info['codec']}）"
    if info["profile"].upper() != "LC" or info["sbr"]:
        return False, f"AAC 配置不是 AAC-LC（当前: {info['profile'] or '未知'}{'，含 SBR' if info['sbr'] else ''}）"
    if info["sample_rate"] not in APPLE_SUPPORTED_SAMPLE_RATES:
        return False, f"采样率不受支持（当前: {info['sample_rate']}Hz）"
    if info["channels"] != APPLE_REQUIRED_CHANNELS:
        return False, f"声道数不符合要求（当前: {info['channels']}）"
    return True, ""


def is_apple_music_importable(path: str) -> Tuple[bool, str]:
    """M4A must be strictly compliant; MP3 only needs to be intact."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".m4a":
        return validate_apple_music_m4a(path)
    if ext == ".mp3":
        info = inspect_audio(path, full_decode=True)
        if not info["ok"]:
            return False, info["reason"] or "音频不可读"
        if not info["codec"].startswith("mp3"):
            return False, f"扩展名为 .mp3 但编码为 {info['codec']}"
        return True, ""
    return False, f"Apple Music 不支持直接导入 {ext or '无扩展名'} 文件"


def _can_remux_losslessly(path: str) -> bool:
    """Only plain AAC-LC stereo 44.1/48 kHz may be stream-copied."""
    info = inspect_audio(path, full_decode=False)
    return bool(
        info["ok"]
        and info["codec"] == "aac"
        and info["profile"].upper() == "LC"
        and not info["sbr"]
        and info["sample_rate"] in APPLE_SUPPORTED_SAMPLE_RATES
        and info["channels"] == APPLE_REQUIRED_CHANNELS
    )


def _copy_mp4_tags(src: str, dst: str) -> None:
    """Carry iTunes metadata (title/artist/cover...) over to a re-encoded file."""
    if MP4 is None:
        return
    try:
        src_tags = MP4(src).tags
    except Exception:
        return
    if not src_tags:
        return
    try:
        dst_file = MP4(dst)
        if dst_file.tags is None:
            dst_file.add_tags()
        for key, value in src_tags.items():
            try:
                dst_file.tags[key] = value
            except Exception:
                continue
        dst_file.save()
    except Exception as e:
        logger.warning("复制 MP4 元数据失败 (%s): %s", src, e)


def normalize_to_apple_m4a(src_path: str, dest_path: str, preserve_tags: bool = True) -> str:
    """
    Convert/remux any audio file into a strictly Apple-compliant AAC-LC M4A.
    Writes to a temp file next to ``dest_path``, validates it and atomically
    replaces ``dest_path`` (which may equal ``src_path`` for in-place repair).
    """
    dest_dir = os.path.dirname(os.path.abspath(dest_path)) or "."
    os.makedirs(dest_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".normalize-", suffix=".m4a", dir=dest_dir)
    os.close(fd)
    try:
        extract_audio_from_video(src_path, tmp_path)
        if preserve_tags and src_path.lower().endswith((".m4a", ".mp4", ".aac", ".m4b")):
            _copy_mp4_tags(src_path, tmp_path)
        ok, reason = validate_apple_music_m4a(tmp_path)
        if not ok:
            raise RuntimeError(f"转码后的音频仍不符合 Apple Music 标准: {reason}")
        _atomic_replace(tmp_path, dest_path)
        return dest_path
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def _atomic_replace(src: str, dst: str) -> None:
    """os.replace with retries against transient Windows file locks."""
    last_err: Optional[Exception] = None
    for _ in range(5):
        try:
            os.replace(src, dst)
            return
        except PermissionError as e:
            last_err = e
            time.sleep(0.2)
        except OSError as e:
            last_err = e
            break
    try:
        shutil.copy2(src, dst)
        return
    except Exception as e:
        raise RuntimeError(f"替换文件失败: {last_err or e}") from e


def ensure_apple_compliant_cache(path: str) -> bool:
    """
    Self-heal a cached download: compliant -> True; intact but non-compliant
    (HE-AAC, 'isom' brand, moov at end...) -> re-encode in place -> True;
    corrupt/truncated -> False (caller must re-download).
    """
    if not os.path.isfile(path):
        return False
    ok, reason = validate_apple_music_m4a(path)
    if ok:
        return True
    if not _is_readable_audio(path):
        logger.warning("本地缓存音频已损坏或截断，需要重新下载 (%s): %s", path, reason)
        return False
    logger.info("本地缓存音频不符合 Apple Music 标准，原地修复 (%s): %s", path, reason)
    try:
        normalize_to_apple_m4a(path, path)
        return True
    except Exception as e:
        logger.warning("修复本地缓存音频失败 (%s): %s", path, e)
        return False


# ---------------------------------------------------------------------------
# Apple Music "Automatically Add" publishing with accept/reject verification
# ---------------------------------------------------------------------------

def _snapshot_not_added(auto_dir: str) -> set:
    not_added = os.path.join(auto_dir, NOT_ADDED_DIRNAME)
    found = set()
    if not os.path.isdir(not_added):
        return found
    for root, _, files in os.walk(not_added):
        for fname in files:
            found.add(os.path.normcase(os.path.abspath(os.path.join(root, fname))))
    return found


def _rejection_for(dest_path: str, new_entries: set) -> Optional[str]:
    stem = os.path.splitext(os.path.basename(dest_path))[0].lower()
    for entry in sorted(new_entries):
        entry_stem = os.path.splitext(os.path.basename(entry))[0].lower()
        if entry_stem == stem or entry_stem.startswith(stem):
            return entry
    return None


def await_auto_import_results(
    auto_dir: str,
    dest_paths: List[str],
    before_snapshot: set,
    timeout: Optional[float] = None,
) -> Dict[str, Dict]:
    """
    Watch the auto-add folder until Apple Music has consumed (imported) or
    rejected (moved into 'Not Added') every published file, or timeout.
    Returns {dest_path: {"status": imported|rejected|pending, "not_added_path"}}.
    """
    timeout = AUTO_IMPORT_VERIFY_TIMEOUT if timeout is None else timeout
    deadline = time.monotonic() + max(0.0, timeout)
    results: Dict[str, Dict] = {p: {"status": "pending", "not_added_path": None} for p in dest_paths}
    while True:
        new_entries = _snapshot_not_added(auto_dir) - before_snapshot
        for p, res in results.items():
            if res["status"] != "pending":
                continue
            rejected = _rejection_for(p, new_entries)
            if rejected:
                res.update(status="rejected", not_added_path=rejected)
            elif not os.path.exists(p):
                res["status"] = "imported"
        if all(r["status"] != "pending" for r in results.values()) or time.monotonic() >= deadline:
            return results
        time.sleep(AUTO_IMPORT_POLL_INTERVAL)


def _copy_into_auto_dir(src_path: str, dest_path: str) -> None:
    """
    Copy so Apple Music never sees a half-written file: stage next to the
    auto-add folder (same volume, outside the watched dir) then os.replace.
    """
    auto_dir = os.path.dirname(dest_path)
    stage_dir = os.path.dirname(auto_dir) or auto_dir
    try:
        fd, tmp = tempfile.mkstemp(prefix=".am-import-", suffix=".part", dir=stage_dir)
    except Exception:
        shutil.copy2(src_path, dest_path)
        return
    os.close(fd)
    try:
        shutil.copy2(src_path, tmp)
        _atomic_replace(tmp, dest_path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass


def publish_to_apple_music(
    src_path: str,
    dest_filename: str,
    auto_dir: Optional[str] = None,
    overwrite: bool = True,
    verify_timeout: Optional[float] = None,
) -> Dict:
    """
    Validate, copy into Apple Music's auto-add folder and verify the outcome.
    Returns {"status": imported|pending|rejected|invalid|unavailable|exists|error,
             "auto_imported": bool, "dest_path", "error"}.
    """
    auto_dir = auto_dir or get_apple_music_auto_add_dir()
    result = {"status": "unavailable", "auto_imported": False, "dest_path": None, "error": None, "auto_dir": auto_dir}
    if not auto_dir or not os.path.isdir(auto_dir):
        result["error"] = "未找到 Apple Music 自动导入目录"
        return result
    ok, reason = is_apple_music_importable(src_path)
    if not ok:
        result.update(status="invalid", error=f"音频不符合 Apple Music 导入标准: {reason}")
        return result
    dest_path = os.path.join(auto_dir, dest_filename)
    result["dest_path"] = dest_path
    try:
        if os.path.normcase(os.path.abspath(src_path)) == os.path.normcase(os.path.abspath(dest_path)):
            before = _snapshot_not_added(auto_dir)
        else:
            if os.path.exists(dest_path) and not overwrite:
                result.update(status="exists", auto_imported=True)
                return result
            before = _snapshot_not_added(auto_dir)
            _copy_into_auto_dir(src_path, dest_path)
        verdict = await_auto_import_results(auto_dir, [dest_path], before, verify_timeout)[dest_path]
        result["status"] = verdict["status"]
        if verdict["status"] == "rejected":
            result["error"] = f"Apple Music 拒绝导入该文件，已被移入 Not Added: {verdict['not_added_path']}"
            result["not_added_path"] = verdict["not_added_path"]
        else:
            result["auto_imported"] = True
        return result
    except Exception as e:
        result.update(status="error", error=f"复制到 Apple Music 导入目录失败: {e}")
        return result


# ---------------------------------------------------------------------------
# Filename based track matching
# ---------------------------------------------------------------------------

_BVID_SUFFIX_RE = re.compile(r"\s*\[BV[0-9A-Za-z]{4,}\]\s*$")
_TRACK_NO_RE = re.compile(r"^\d{1,3}(?:-\d{1,3})?(?:\s+|\s*[._]\s*)")
_KEY_STRIP_RE = re.compile(r"[\W_]+", re.UNICODE)
_ARTIST_SPLIT_RE = re.compile(r"\s*(?:[/\\,，、&＆;；]|\s+feat\.?\s+|\s+ft\.?\s+|\s+x\s+)\s*", re.IGNORECASE)


def _match_key(text: str) -> str:
    from applemusic.matcher.cleaner import TextCleaner
    return _KEY_STRIP_RE.sub("", TextCleaner.normalize(text or ""))


def _title_keys(title: str) -> set:
    from applemusic.matcher.cleaner import TextCleaner
    keys = set()
    variants = [title, sanitize_filename(title or "")]
    try:
        variants.append(TextCleaner.clean_title(title or ""))
    except Exception:
        pass
    for v in variants:
        k = _match_key(v)
        if k:
            keys.add(k)
    return keys


def _artist_keys(artist: str) -> set:
    from applemusic.matcher.cleaner import TextCleaner
    keys = set()
    variants = [artist, sanitize_filename(artist or "")]
    try:
        variants.append(TextCleaner.clean_artist(artist or ""))
    except Exception:
        pass
    for v in variants:
        if not v:
            continue
        k = _match_key(v)
        if k:
            keys.add(k)
        for part in _ARTIST_SPLIT_RE.split(v):
            pk = _match_key(part)
            if pk:
                keys.add(pk)
    return keys


def parse_audio_filename(filename: str) -> Tuple[str, str]:
    """'Artist - Title [BVxxx].m4a' -> (artist, title); '01 Title.m4a' -> ('', title)."""
    stem = os.path.splitext(os.path.basename(filename))[0]
    stem = _BVID_SUFFIX_RE.sub("", stem).strip()
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        return artist.strip(), title.strip()
    return "", _TRACK_NO_RE.sub("", stem).strip()


def _title_matches(file_title: str, target_title: str) -> bool:
    """Exact normalized title equality (no bare substring hits for short titles)."""
    file_keys = _title_keys(file_title)
    target_keys = _title_keys(target_title)
    return bool(file_keys and target_keys and file_keys & target_keys)


def _artist_matches(file_artist: str, target_artist: str) -> bool:
    if not target_artist:
        return True
    file_keys = _artist_keys(file_artist)
    target_keys = _artist_keys(target_artist)
    if not file_keys or not target_keys:
        return False
    if file_keys & target_keys:
        return True
    for fk in file_keys:
        for tk in target_keys:
            short, long_ = (fk, tk) if len(fk) <= len(tk) else (tk, fk)
            if len(short) >= 2 and short in long_:
                return True
    return False


def find_existing_bilibili_audio(title: str, artist: str = "") -> Optional[str]:
    """
    Search local directories (Apple Music official media library, backup download folder, Apple Music auto-add folder)
    for an already downloaded audio file corresponding to title & artist.

    Matching parses the filename structure ('Artist - Title [BVxxx]' or
    'NN Title' inside an Artist/Album tree) and requires a normalized exact
    title match, so short titles such as 《絆》 never hit unrelated songs.
    """
    if not _title_keys(title):
        return None

    # Priority 1: Search Apple Music official media library (where imported files live)
    try:
        from applemusic.extractors.local_manager import get_apple_music_library_media_dir
        am_media_dir = get_apple_music_library_media_dir()
        if am_media_dir and os.path.isdir(am_media_dir):
            for root, _, filenames in os.walk(am_media_dir):
                for fname in filenames:
                    if not fname.lower().endswith((".m4a", ".mp3", ".flac", ".wav", ".aac")):
                        continue
                    file_artist, file_title = parse_audio_filename(fname)
                    raw_stem = _BVID_SUFFIX_RE.sub("", os.path.splitext(fname)[0]).strip()
                    if not (_title_matches(file_title, title) or _title_matches(raw_stem, title)):
                        continue
                    if artist:
                        file_path = os.path.join(root, fname)
                        rel_dirs = os.path.relpath(root, am_media_dir).split(os.sep)
                        artist_hit = bool(file_artist) and _artist_matches(file_artist, artist)
                        if not artist_hit:
                            artist_hit = any(
                                d and d != "." and _artist_matches(d, artist) for d in rel_dirs
                            )
                        if not artist_hit:
                            continue
                    file_path = os.path.join(root, fname)
                    if _is_readable_audio(file_path):
                        return file_path
    except Exception as e:
        logger.warning("扫描 Apple Music 媒体库异常: %s", e)

    # Priority 2: Backup download directory & auto-add directory
    backup_dir = get_backup_download_dir()
    dirs_to_check = [backup_dir]
    auto_dir = get_apple_music_auto_add_dir()
    if auto_dir and os.path.isdir(auto_dir):
        dirs_to_check.append(auto_dir)

    for d in dirs_to_check:
        if not os.path.isdir(d):
            continue
        is_backup = os.path.normcase(os.path.abspath(d)) == os.path.normcase(os.path.abspath(backup_dir))
        try:
            for entry in os.scandir(d):
                if not entry.is_file() or not entry.name.lower().endswith((".m4a", ".mp3")):
                    continue
                file_artist, file_title = parse_audio_filename(entry.name)
                if not _title_matches(file_title, title):
                    continue
                if artist and file_artist and not _artist_matches(file_artist, artist):
                    continue
                if is_backup and entry.name.lower().endswith(".m4a"):
                    # Our own download cache: heal legacy HE-AAC / 'isom' files in place.
                    if ensure_apple_compliant_cache(entry.path):
                        return entry.path
                    continue
                if _is_readable_audio(entry.path):
                    return entry.path
        except Exception as e:
            logger.warning("扫描本地音源目录异常 (%s): %s", d, e)

    return None


def ensure_auto_imported(file_path: str, target_title: str, target_artist: str) -> bool:
    """
    Ensure a local audio file is published to Apple Music's auto-add folder.
    Non-compliant audio (HE-AAC, isom brand, FLAC...) is converted to a
    compliant AAC-LC M4A copy first. Returns False when the file is corrupt,
    the folder is missing, or Apple Music rejected it into 'Not Added'.
    """
    return ensure_auto_imported_detailed(file_path, target_title, target_artist).get("auto_imported", False)


def ensure_auto_imported_detailed(file_path: str, target_title: str, target_artist: str) -> Dict:
    result = {"status": "invalid", "auto_imported": False, "dest_path": None, "error": None}
    if not _is_readable_audio(file_path):
        result["error"] = "本地音频文件已损坏、截断或无法读取"
        return result
    auto_dir = get_apple_music_auto_add_dir()
    if not auto_dir or not os.path.isdir(auto_dir):
        result.update(status="unavailable", error="未找到 Apple Music 自动导入目录")
        return result
    try:
        from applemusic.extractors.local_manager import get_apple_music_library_media_dir
        am_media_dir = get_apple_music_library_media_dir()
        if am_media_dir and os.path.isdir(am_media_dir):
            try:
                # If file_path is already inside Apple Music's media library, no need to copy
                if os.path.commonpath([os.path.abspath(file_path), os.path.abspath(am_media_dir)]) == os.path.abspath(am_media_dir):
                    result.update(status="in_library", auto_imported=True)
                    return result
            except Exception:
                pass

        safe_title = sanitize_filename(target_title or "未知曲目")
        safe_artist = sanitize_filename(target_artist or "未知歌手")
        with tempfile.TemporaryDirectory(prefix=".bilibili-import-", dir=get_backup_download_dir()) as staging_dir:
            source = file_path
            ok, reason = is_apple_music_importable(file_path)
            if not ok:
                logger.info("音频不符合 Apple Music 标准，导入前转码为 AAC-LC (%s): %s", file_path, reason)
                source = os.path.join(staging_dir, "normalized.m4a")
                normalize_to_apple_m4a(file_path, source)
            ext = os.path.splitext(source)[1].lower()
            dest_filename = f"{safe_artist} - {safe_title}{ext}"
            published = publish_to_apple_music(source, dest_filename, auto_dir, overwrite=False)
        result.update(published)
        if published.get("auto_imported"):
            logger.info("已将现有本地音频放入 Apple Music 导入目录: %s (%s)", published.get("dest_path"), published.get("status"))
        else:
            logger.warning("放入 Apple Music 导入目录失败: %s", published.get("error"))
        return result
    except Exception as e:
        logger.warning("复制到 Apple Music 导入目录异常: %s", e)
        result.update(status="error", error=str(e))
        return result


def parse_duration_to_sec(duration_str: str) -> int:
    """Convert mm:ss or hh:mm:ss to total seconds."""
    try:
        parts = [int(p) for p in duration_str.strip().split(":")]
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
        elif len(parts) == 3:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
    except Exception:
        pass
    return 0


def extract_audio_from_video(video_path: str, output_audio_path: str):
    """
    Extract or transcode audio track from any video/audio file into an
    Apple Music-compliant M4A container (AAC-LC, stereo, 44.1/48kHz,
    'M4A ' brand, moov before mdat via faststart) using PyAV.
    """
    import av

    can_remux = _can_remux_losslessly(video_path)
    with av.open(video_path) as input_container:
        audio_stream = next((s for s in input_container.streams if s.type == "audio"), None)
        if not audio_stream:
            raise RuntimeError("下载的视频中未检测到可用音频轨")

        with av.open(
            output_audio_path,
            mode="w",
            format="ipod",
            options={"movflags": "+faststart"},
        ) as output_container:
            if can_remux:
                out_stream = output_container.add_stream_from_template(audio_stream)
                for packet in input_container.demux(audio_stream):
                    if packet.dts is None:
                        continue
                    packet.stream = out_stream
                    if audio_stream.time_base and out_stream.time_base and audio_stream.time_base != out_stream.time_base:
                        packet.rescale_ts(audio_stream.time_base, out_stream.time_base)
                    output_container.mux(packet)
            else:
                in_rate = _stream_rate(audio_stream)
                target_rate = in_rate if in_rate in APPLE_SUPPORTED_SAMPLE_RATES else 44100
                out_stream = output_container.add_stream("aac", rate=target_rate, layout="stereo")
                out_stream.bit_rate = AAC_LC_BITRATE
                resampler = av.AudioResampler(
                    format="fltp",
                    layout="stereo",
                    rate=target_rate,
                    frame_size=AAC_LC_FRAME_SAMPLES,
                )
                for frame in input_container.decode(audio_stream):
                    for resampled_frame in resampler.resample(frame):
                        for packet in out_stream.encode(resampled_frame):
                            output_container.mux(packet)
                for resampled_frame in resampler.resample(None):
                    for packet in out_stream.encode(resampled_frame):
                        output_container.mux(packet)
                for packet in out_stream.encode():
                    output_container.mux(packet)


def prepare_mp4_cover(cover_data: Optional[bytes]):
    """
    Sniff image magic bytes and return a valid MP4Cover (JPEG or PNG).
    Non-JPEG/PNG payloads (e.g. WebP, AVIF) are converted to JPEG when Pillow
    is available, or skipped rather than mislabeled as JPEG.
    """
    if not cover_data or MP4Cover is None:
        return None
    if cover_data.startswith(b"\x89PNG\r\n\x1a\n"):
        return MP4Cover(cover_data, imageformat=MP4Cover.FORMAT_PNG)
    if cover_data.startswith(b"\xff\xd8\xff"):
        return MP4Cover(cover_data, imageformat=MP4Cover.FORMAT_JPEG)
    try:
        from io import BytesIO
        from PIL import Image

        with Image.open(BytesIO(cover_data)) as img:
            rgb = img.convert("RGB") if img.mode not in ("RGB", "L") else img
            buf = BytesIO()
            rgb.save(buf, format="JPEG", quality=92)
            return MP4Cover(buf.getvalue(), imageformat=MP4Cover.FORMAT_JPEG)
    except Exception as e:
        logger.warning("封面格式不支持且转换 JPEG 失败，已跳过嵌入封面: %s", e)
        return None


def _download_stream_to_file(url: str, dest_path: str, timeout: int = 20, max_attempts: int = 2) -> None:
    """
    Stream a remote media resource to disk, verifying Content-Length when
    present and retrying transient/truncated transfers.
    """
    last_err: Optional[Exception] = None
    for attempt in range(max_attempts):
        if os.path.exists(dest_path):
            try:
                os.remove(dest_path)
            except Exception:
                pass
        try:
            resp = _client.session.get(url, stream=True, timeout=timeout)
            resp.raise_for_status()
            headers = getattr(resp, "headers", None) or {}
            raw_len = headers.get("Content-Length") or headers.get("content-length")
            expected_len = int(raw_len) if raw_len and str(raw_len).isdigit() else 0

            downloaded_bytes = 0
            with open(dest_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=262144):
                    if chunk:
                        f.write(chunk)
                        downloaded_bytes += len(chunk)

            if expected_len > 0 and downloaded_bytes != expected_len:
                raise RuntimeError(
                    f"下载字节数不完整（预期 {expected_len} 字节，实际 {downloaded_bytes} 字节）"
                )
            if downloaded_bytes == 0:
                raise RuntimeError("下载响应体为空")
            return
        except Exception as e:
            last_err = e
            if os.path.exists(dest_path):
                try:
                    os.remove(dest_path)
                except Exception:
                    pass
            if attempt + 1 < max_attempts:
                logger.warning("流下载第 %d 次失败，准备重试: %s", attempt + 1, e)
                time.sleep(0.3)
    raise RuntimeError(f"流下载失败: {last_err}")


def parse_play_count(val) -> int:
    """Safely convert play count (e.g. 17489489, '12.5万', '1.2亿') into integer."""
    if isinstance(val, (int, float)):
        return int(val)
    if not val or not isinstance(val, str):
        return 0
    val = val.strip()
    try:
        if val.endswith("万"):
            return int(float(val[:-1]) * 10000)
        elif val.endswith("亿"):
            return int(float(val[:-1]) * 100000000)
        return int(float(val))
    except Exception:
        return 0


def format_play_count(num: int) -> str:
    """Format play count into human-friendly string (e.g. 1748.9万, 5.2万)."""
    if num >= 100000000:
        return f"{num / 100000000:.1f}亿"
    elif num >= 10000:
        return f"{num / 10000:.1f}万"
    return str(num)


OFFICIAL_LABELS = {
    "杰威尔", "索尼音乐", "环球音乐", "华纳音乐", "滚石唱片", "相信音乐", "福茂唱片", "太合音乐",
    "时代峰峻", "哇唧唧哇", "乐华娱乐", "摩登天空", "英皇娱乐", "寰亚音乐", "金牌大风",
    "qq音乐", "网易云音乐", "咪咕音乐", "酷狗音乐", "官方", "official", "universal music", "sony music", "warner music"
}

NOISE_KEYWORDS = [
    "教学", "吉他教学", "钢琴谱", "伴奏", "吉他谱", "简谱", "纯伴奏", "消音",
    "反应", "reaction", "解说", "恶搞", "鬼畜", "全员恶人", "吐槽", "盘点",
    "1小时", "单曲循环", "连播", "合集", "串烧", "直播录屏", "录播", "切片",
    "游戏解说", "不法者", "钢琴教学", "卡林巴", "尤克里里教学", "指弹教学",
    "居然是", "背后故事", "幕后故事", "创作故事", "的故事", "破防了", "背后原因", "原来是",
    "深度解析", "深度解说", "有多恐怖", "有多感人", "有多难听", "有多震撼", "听完想投币"
]

COVER_KEYWORDS = [
    "cover", "翻唱", "女声版", "男声版", "翻唱版", "女版", "男版", "变声", "降调", "升调", "夹子音", "ai翻唱"
]

QUALITY_KEYWORDS = [
    "mv", "官方", "原版", "原唱", "完整版", "无损", "hi-res", "杜比", "4k", "1080p", "超清", "首播", "正式版"
]


def score_candidate(cand: dict, target_title: str, target_artist: str) -> float:
    """
    Score Bilibili candidate.
    Prioritizes matching: Video title matches song name AND (UP host is artist/official OR title has artist).
    Categorizes into 4 strictly separated Tiers:
       - Tier 1 (1,000,000): Title + Artist/UP Match (Clean)
       - Tier 2 (  200,000): Title Match, Clean (Artist absent/unknown)
       - Tier 3 (   30,000): Title Match, but is Cover / Remix / Non-original version
       - Tier 4 (    1,000): Noise / Parody / Commentary / Missing Title
    Within the same Tier, ranks by logarithmic play count + quality bonuses.
    """
    c_title = cand.get("title", "").lower()
    c_author = cand.get("author", "").lower().strip()
    play = cand.get("play", 0)
    dur_sec = cand.get("duration_sec", 0)

    t_title = target_title.lower().strip()
    t_artist = target_artist.lower().strip() if target_artist else ""

    clean_t = re.sub(r"[^\w\u4e00-\u9fa5]", "", t_title)
    clean_c = re.sub(r"[^\w\u4e00-\u9fa5]", "", c_title)
    clean_a = re.sub(r"[^\w\u4e00-\u9fa5]", "", t_artist) if t_artist else ""
    clean_author = re.sub(r"[^\w\u4e00-\u9fa5]", "", c_author)

    title_matched = bool(clean_t and clean_t in clean_c)

    artist_matched = False
    up_is_artist = False
    up_is_official = False

    if clean_a:
        if clean_a in clean_author or clean_author in clean_a:
            artist_matched = True
            up_is_artist = True
        elif any(label in c_author for label in OFFICIAL_LABELS) or c_author.endswith("官方") or c_author.endswith("工作室"):
            up_is_official = True
            artist_matched = True

        if not artist_matched:
            first_a = re.sub(r"[^\w\u4e00-\u9fa5]", "", t_artist.split()[0])
            if first_a and first_a in clean_c:
                artist_matched = True

    is_noise = any(kw in c_title for kw in NOISE_KEYWORDS)
    is_cover = any(kw in c_title for kw in COVER_KEYWORDS)

    if is_noise or not title_matched:
        tier = 4
        tier_name = "Tier 4 (杂音/未命中)"
        base_score = 1000
    elif is_cover:
        tier = 3
        tier_name = "Tier 3 (翻唱/改编版)"
        base_score = 30000
    elif title_matched and artist_matched:
        tier = 1
        tier_name = "Tier 1 (歌名+歌手/UP主精准匹配)"
        base_score = 1000000
    elif title_matched:
        tier = 2
        tier_name = "Tier 2 (歌名精准匹配)"
        base_score = 200000
    else:
        tier = 4
        tier_name = "Tier 4 (未知)"
        base_score = 1000

    play_bonus = math.log10(max(play, 1) + 10) * 10000

    match_bonus = 0
    if up_is_artist:
        match_bonus += 50000
    elif up_is_official:
        match_bonus += 30000

    if clean_a and clean_a in clean_c:
        match_bonus += 20000

    for kw in QUALITY_KEYWORDS:
        if kw in c_title:
            match_bonus += 5000

    dur_bonus = 0
    if 120 <= dur_sec <= 360:
        dur_bonus += 10000
    elif dur_sec > 0 and dur_sec < 60:
        dur_bonus -= 30000
    elif dur_sec > 600:
        dur_bonus -= 30000

    final_score = float(base_score + play_bonus + match_bonus + dur_bonus)
    cand["tier"] = tier
    cand["up_is_artist"] = up_is_artist
    cand["up_is_official"] = up_is_official
    cand["match_reason"] = f"{tier_name} | UP主是作者: {up_is_artist} | 官方认证: {up_is_official} | 播放: {format_play_count(play)}"
    return final_score


def search_bilibili(title: str, artist: str = "", limit: int = 8) -> List[Dict]:
    """
    Search Bilibili for video candidates.
    Prioritizes matching: title and artist / UP host must match first before considering views.
    Uses multi-order search (totalrank for semantic relevance, click for popular items),
    filters noise/tutorials/commentary, and scores with tiered priority.
    """
    # 1. Clean title and artist
    clean_t = re.sub(r"[《》「」『』\"“”'‘’]", " ", title)
    prev = None
    while prev != clean_t:
        prev = clean_t
        clean_t = re.sub(r"[\(（【\[][^()（）【\]]*[\)）】\]]", " ", clean_t)
    clean_t = re.sub(r"\s+", " ", clean_t).strip()
    clean_t = re.sub(r"\s*[-–—/]\s*$", "", clean_t).strip()
    if not clean_t:
        clean_t = title.strip()

    clean_a = re.sub(r"[/\\,，、&]", " ", artist).strip() if artist else ""
    first_artist = clean_a.split()[0] if clean_a else ""

    queries = []
    if first_artist:
        queries.append((f"{first_artist} {clean_t}".strip(), "totalrank"))
        queries.append((f"{clean_t} {first_artist}".strip(), "click"))
    queries.append((clean_t, "totalrank"))
    queries.append((clean_t, "click"))

    seen_bvids = set()
    all_raw = []

    for query_str, order_mode in queries:
        raw_params = {
            "keyword": query_str,
            "search_type": "video",
            "page": 1,
            "order": order_mode,
            "duration": 1,
        }
        try:
            signed = _client._sign_wbi(raw_params)
            url = "https://api.bilibili.com/x/web-interface/wbi/search/type"
            resp = _client.session.get(url, params=signed, timeout=10)
            data = resp.json()
            if data.get("code") != 0:
                continue

            results = data.get("data", {}).get("result", [])
            if not results:
                continue

            for item in results:
                bvid = item.get("bvid", "")
                if not bvid or bvid in seen_bvids:
                    continue

                raw_title = item.get("title", "")
                clean_item_title = re.sub(r"<[^>]+>", "", raw_title)
                clean_item_title = html.unescape(clean_item_title).strip()

                duration_str = item.get("duration", "0:0")
                dur_sec = parse_duration_to_sec(duration_str)

                # Filter out abnormal durations (< 20s or > 15 min)
                if dur_sec > 0 and (dur_sec < 20 or dur_sec > 900):
                    continue

                pic = item.get("pic", "")
                if pic.startswith("//"):
                    pic = "https:" + pic

                play_cnt = parse_play_count(item.get("play", 0))

                seen_bvids.add(bvid)
                cand = {
                    "bvid": bvid,
                    "title": clean_item_title,
                    "author": item.get("author", ""),
                    "pic": pic,
                    "duration": duration_str,
                    "duration_sec": dur_sec,
                    "play": play_cnt,
                    "play_str": format_play_count(play_cnt),
                    "arcurl": item.get("arcurl", f"https://www.bilibili.com/video/{bvid}"),
                }
                cand["score"] = score_candidate(cand, clean_t, first_artist)
                all_raw.append(cand)

            # Early exit if we already have sufficient Tier 1 candidates
            tier1_count = sum(1 for c in all_raw if c.get("tier") == 1)
            if tier1_count >= 4:
                break
        except Exception as e:
            logger.error("Error searching Bilibili for '%s': %s", query_str, e)

    if not all_raw:
        return []

    # Score and rank candidates: Title & Artist/UP matching first, then views
    for cand in all_raw:
        if "score" not in cand:
            cand["score"] = score_candidate(cand, clean_t, first_artist)

    all_raw.sort(key=lambda x: x["score"], reverse=True)
    if all_raw:
        all_raw[0]["is_best_match"] = True

    return all_raw[:limit]


def download_bilibili_audio(
    bvid: str,
    target_title: str,
    target_artist: str,
    target_album: str = "",
    cover_url: str = "",
    auto_import_to_apple_music: bool = True
) -> Dict:
    """
    Download video or audio from Bilibili, transcode/remux to Apple-compliant
    AAC-LC M4A, tag with Mutagen, and publish to Apple Music's auto-add folder.
    """
    staging = None
    try:
        backup_dir = get_backup_download_dir()

        # Clean historical stale temporary directories (> 30 min old)
        try:
            now = time.time()
            for entry in os.scandir(backup_dir):
                if entry.is_dir() and entry.name.startswith(".bilibili-"):
                    if now - entry.stat().st_mtime > 1800:
                        shutil.rmtree(entry.path, ignore_errors=True)
        except Exception:
            pass

        safe_title = sanitize_filename(target_title or "未知曲目")
        safe_artist = sanitize_filename(target_artist or "未知歌手")
        safe_bvid = sanitize_filename(bvid or "unknown")
        filename = f"{safe_artist} - {safe_title} [{safe_bvid}].m4a"
        local_path = os.path.join(backup_dir, filename)

        file_lock = _get_file_lock(local_path)
        with file_lock:
            # 0. Local cache fast reuse: validate Apple Music compliance (self-healing legacy files)
            if ensure_apple_compliant_cache(local_path):
                logger.info("本地已存在合规 B 站视频音频 (%s)，直接复用: %s", bvid, local_path)
                auto_dir = get_apple_music_auto_add_dir()
                auto_imported = False
                auto_dest_path = None
                auto_import_status = "skipped"
                auto_import_error = None
                if auto_import_to_apple_music:
                    dest_filename = f"{safe_artist} - {safe_title}.m4a"
                    pub = publish_to_apple_music(local_path, dest_filename, auto_dir, overwrite=True)
                    auto_imported = pub.get("auto_imported", False)
                    auto_dest_path = pub.get("dest_path")
                    auto_import_status = pub.get("status", "error")
                    auto_import_error = pub.get("error")
                return {
                    "success": True,
                    "bvid": bvid,
                    "filename": filename,
                    "local_path": local_path,
                    "auto_imported": auto_imported,
                    "auto_import_status": auto_import_status,
                    "auto_import_error": auto_import_error,
                    "auto_dir": auto_dir,
                    "auto_dest_path": auto_dest_path,
                    "title": target_title,
                    "artist": target_artist,
                    "reused": True,
                }

            staging = tempfile.TemporaryDirectory(prefix=".bilibili-", dir=backup_dir)
            staged_path = os.path.join(staging.name, "audio.m4a")

            # 1. Fetch video cid
            view_url = "https://api.bilibili.com/x/web-interface/view"
            view_resp = _client.session.get(view_url, params={"bvid": bvid}, timeout=10)
            view_data = view_resp.json()
            if view_data.get("code") != 0:
                raise RuntimeError(f"获取视频信息失败: {view_data.get('message')}")

            cid = view_data["data"]["cid"]
            video_pic = view_data["data"].get("pic", "")
            if video_pic.startswith("//"):
                video_pic = "https:" + video_pic

            # 2. Priority 1: High-speed DASH audio stream extraction
            # fnval=4048 enables DASH + Dolby + FLAC audio streams
            play_url = "https://api.bilibili.com/x/player/playurl"
            downloaded_audio = False

            try:
                play_params_dash = {"bvid": bvid, "cid": cid, "fnval": 4048, "qn": 64}
                dash_resp = _client.session.get(play_url, params=play_params_dash, timeout=10)
                dash_json = dash_resp.json()
                dash_data = dash_json.get("data", {}).get("dash", {})

                candidate_streams = []
                flac_obj = dash_data.get("flac", {})
                if flac_obj and flac_obj.get("audio"):
                    candidate_streams.append(flac_obj["audio"])
                dolby_obj = dash_data.get("dolby", {})
                if dolby_obj and dolby_obj.get("audio"):
                    candidate_streams.extend(dolby_obj["audio"])
                normal_audios = dash_data.get("audio", [])
                candidate_streams.extend(normal_audios)

                if candidate_streams:
                    candidate_streams.sort(key=lambda x: x.get("bandwidth", 0), reverse=True)
                    best_audio = candidate_streams[0]
                    audio_url = (
                        best_audio.get("baseUrl")
                        or best_audio.get("base_url")
                        or (best_audio.get("backupUrl") and best_audio["backupUrl"][0])
                    )
                    if audio_url:
                        logger.info("🚀 极速下载 B 站 DASH 高品质纯音频轨: %s", bvid)
                        temp_raw_audio = os.path.join(staging.name, "raw.m4a")
                        try:
                            _download_stream_to_file(audio_url, temp_raw_audio, timeout=20)
                            extract_audio_from_video(temp_raw_audio, staged_path)
                            ok, reason = validate_apple_music_m4a(staged_path)
                            if not ok:
                                logger.warning("DASH 转码音频未通过 Apple 合规校验: %s", reason)
                            downloaded_audio = ok
                        except Exception as dash_dl_err:
                            logger.warning("DASH 音频下载或封装异常，将尝试备用流: %s", dash_dl_err)
                        finally:
                            if os.path.exists(temp_raw_audio):
                                try:
                                    os.remove(temp_raw_audio)
                                except Exception:
                                    pass
            except Exception as dash_err:
                logger.warning("请求 DASH 流信息异常，尝试传统视频流: %s", dash_err)

            # 3. Fallback: Progressive video download (fnval=0) if DASH audio was not available
            if not downloaded_audio:
                logger.info("回退到标准视频流并提取音频: %s", bvid)
                play_params_video = {"bvid": bvid, "cid": cid, "fnval": 0, "qn": 64}
                play_resp = _client.session.get(play_url, params=play_params_video, timeout=10)
                play_data = play_resp.json()
                durl = play_data.get("data", {}).get("durl") or []
                if durl and len(durl) > 0 and durl[0].get("url"):
                    video_url = durl[0]["url"]
                    temp_video_path = os.path.join(staging.name, "video.mp4")
                    try:
                        _download_stream_to_file(video_url, temp_video_path, timeout=60)
                        extract_audio_from_video(temp_video_path, staged_path)
                        ok, reason = validate_apple_music_m4a(staged_path)
                        if not ok:
                            logger.warning("视频提取音频未通过 Apple 合规校验: %s", reason)
                        downloaded_audio = ok
                    except Exception as v_err:
                        logger.warning("下载或提取视频音轨失败: %s", v_err)
                    finally:
                        if os.path.exists(temp_video_path):
                            try:
                                os.remove(temp_video_path)
                            except Exception:
                                pass

            if not downloaded_audio:
                raise RuntimeError("未在 B 站视频中成功提取到符合 Apple Music 标准的音频内容")

            # 4. Fetch cover image
            cover_data = None
            img_url = cover_url or video_pic
            if img_url:
                try:
                    img_resp = _client.session.get(img_url, timeout=8)
                    if img_resp.status_code == 200:
                        cover_data = img_resp.content
                except Exception as e:
                    logger.warning("下载封面失败: %s", e)

            # 5. Inject MP4 metadata
            if MP4 is not None:
                try:
                    tags = MP4(staged_path)
                    tags["\xa9nam"] = target_title
                    tags["\xa9ART"] = target_artist
                    if target_artist:
                        tags["aART"] = target_artist
                    tags["\xa9alb"] = target_album or "Bilibili 音源补全"
                    tags["\xa9cmt"] = f"Bilibili: {bvid}"

                    covr = prepare_mp4_cover(cover_data)
                    if covr is not None:
                        tags["covr"] = [covr]

                    tags.save()
                except Exception as tag_err:
                    logger.warning("注入 MP4 元数据异常: %s", tag_err)

            ok, reason = validate_apple_music_m4a(staged_path)
            if not ok:
                raise RuntimeError(f"封装后的音频不符合 Apple Music 标准: {reason}")

            _atomic_replace(staged_path, local_path)

            # 6. Auto-import to Apple Music and verify outcome
            auto_imported = False
            auto_dest_path = None
            auto_import_status = "skipped"
            auto_import_error = None
            auto_dir = get_apple_music_auto_add_dir()
            if auto_import_to_apple_music:
                dest_filename = f"{safe_artist} - {safe_title}.m4a"
                pub = publish_to_apple_music(local_path, dest_filename, auto_dir, overwrite=True)
                auto_imported = pub.get("auto_imported", False)
                auto_dest_path = pub.get("dest_path")
                auto_import_status = pub.get("status", "error")
                auto_import_error = pub.get("error")

            return {
                "success": True,
                "bvid": bvid,
                "filename": filename,
                "local_path": local_path,
                "auto_imported": auto_imported,
                "auto_import_status": auto_import_status,
                "auto_import_error": auto_import_error,
                "auto_dir": auto_dir,
                "auto_dest_path": auto_dest_path,
                "title": target_title,
                "artist": target_artist,
            }

    except Exception as e:
        logger.error("下载 B 站音频失败 (%s): %s", bvid, e)
        return {
            "success": False,
            "error": str(e),
            "title": target_title,
            "artist": target_artist,
        }
    finally:
        if staging is not None:
            staging.cleanup()
