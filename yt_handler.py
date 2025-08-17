import os
import re
import tempfile
import shutil
import asyncio
import zipfile
from io import BytesIO
from urllib.parse import quote
from yt_dlp import YoutubeDL
import math
import time

# --- Utility Functions ---

def seconds_to_timestamp(seconds: int) -> str:
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    return f"{minutes}:{secs:02}"

def estimate_file_size(bitrate_kbps: float, duration_sec: int) -> str:
    try:
        size_mb = (bitrate_kbps * 1000 * duration_sec) / (8 * 1024 * 1024)
        return f"~{round(size_mb)}MB"
    except Exception as e:
        shutil.rmtree(temp_dir)
        raise e



def sanitize_filename(name: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "", name)

def content_disposition_header(filename: str) -> str:
    ascii_filename = filename.encode('ascii', 'ignore').decode()
    encoded_filename = quote(filename)
    return f"attachment; filename={ascii_filename}; filename*=UTF-8''{encoded_filename}"

# --- Main Features ---

def get_basic_video_info(url: str) -> dict:
    """Extracts basic, fast-loading video metadata with retry logic."""
    ydl_opts = {
        'quiet': True,
        'simulate': True,
        'forcejson': True,
        'skip_download': True,
        'noplaylist': True,
        'extractor_retries': 3,
        'fragment_retries': 10,
        'retries': 10,
        'socket_timeout': 30,
        'extract_flat': False,
        'http_headers': {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-us,en;q=0.5',
            'Sec-Fetch-Mode': 'navigate',
        },
    }
    # Use cookies only if present to reduce 403s on age-restricted/region-limited videos
    if os.path.exists('cookies.txt'):
        ydl_opts['cookiefile'] = 'cookies.txt'

    max_retries = 3
    info = None
    for attempt in range(max_retries):
        try:
            with YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if info:
                    break
        except Exception as e:
            if attempt == max_retries - 1:
                raise Exception(f"Failed to fetch video info after {max_retries} attempts: {str(e)}")
            # Exponential backoff (synchronous)
            time.sleep(2 ** attempt)
    
    return {
        "id": info.get("id"),
        "title": info.get("title"),
        "thumbnail": info.get("thumbnail"),
        "duration": seconds_to_timestamp(info.get("duration", 0)),
        "views": info.get("view_count", 0),
        "channel": info.get("uploader"),
    }

def get_video_streams(url: str) -> dict:
    ydl_opts = {"quiet": True, "simulate": True, "forcejson": True, "noplaylist": True}
    with YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    formats = info.get("formats", [])
    duration = info.get("duration", 0)
    audio_langs = {}
    audio_qualities = []
    video_qualities = []

    resolution_map = {
        "2160p": ("4K Ultra HD", 2500),
        "1440p": ("2K Quad HD", 1200),
        "1080p": ("Full HD", 800),
        "720p": ("HD", 400),
        "480p": ("Standard", 200),
        "360p": ("Low", 100),
    }

    for fmt in formats:
        vcodec = fmt.get("vcodec")
        acodec = fmt.get("acodec")
        fmt_id = fmt.get("format_id")
        lang = fmt.get("language") or "unknown"
        bitrate = fmt.get("tbr") or 0
        ext = fmt.get("ext")
        height = fmt.get("height")
        width = fmt.get("width")

        # Audio only
        if acodec != "none" and vcodec == "none":
            if lang not in audio_langs or bitrate > audio_langs[lang].get("bitrate", 0):
                audio_langs[lang] = {
                    "format_id": fmt_id,
                    "bitrate": bitrate,
                    "ext": ext,
                    "language": lang
                }

                # Add to audio qualities
                if bitrate > 0:
                    audio_qualities.append({
                        "value": f"{int(bitrate)}kbps",
                        "label": f"{int(bitrate)}kbps",
                        "fileSize": estimate_file_size(bitrate, duration),
                        "recommended": bitrate > 192
                    })

        # Video only
        if vcodec != "none" and height and width:
            res = f"{height}p"
            if res in resolution_map:
                label, est_size = resolution_map[res]
                video_qualities.append({
                    "value": res,
                    "label": label,
                    "resolution": f"{width}x{height}",
                    "fileSize": f"~{est_size}MB",
                    "recommended": res == "1080p"
                })

    # De-duplicate video qualities
    seen = set()
    unique_video_qualities = []
    for vq in video_qualities:
        key = (vq["value"], vq["resolution"])
        if key not in seen:
            seen.add(key)
            unique_video_qualities.append(vq)

    # Build audio language list
    audio_languages = []
    for lang_code, data in audio_langs.items():
        bitrate = int(data.get("bitrate", 128))
        quality = "High Quality" if bitrate >= 192 else "Medium Quality"
        audio_languages.append({
            "code": lang_code,
            "name": f"{lang_code.upper()} (Dubbed)" if lang_code != "en" else "English (Original)",
            "quality": quality
        })

    # De-duplicate audio qualities
    seen_audio = set()
    unique_audio_qualities = []
    for aq in sorted(audio_qualities, key=lambda x: int(x['value'].replace('kbps','')), reverse=True):
        if aq['value'] not in seen_audio:
            seen_audio.add(aq['value'])
            unique_audio_qualities.append(aq)

    return {
        "audioLanguages": audio_languages,
        "videoQualities": sorted(unique_video_qualities, key=lambda x: int(x["value"].replace("p", "")), reverse=True),
        "audioQualities": unique_audio_qualities
    }

def download_video_temp(url: str, language_code: str, media_type: str = "video", quality: int = None):
    temp_dir = tempfile.mkdtemp(prefix="yt_dl_")
    output_template = os.path.join(temp_dir, "%(title)s.%(ext)s")

    if media_type == "audio":
        format_str = f"bestaudio[language={language_code}]/bestaudio/best"
        postprocessors = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192"
        }]
        ext = "mp3"
    else:
        # Prefer exact height when available, otherwise best under selected quality, with safe fallbacks
        if quality:
            format_str = (
                f"bestvideo[height={quality}]+bestaudio[language={language_code}]/"
                f"bestvideo[height={quality}]+bestaudio/"
                f"bestvideo[height<={quality}]+bestaudio[language={language_code}]/"
                f"bestvideo[height<={quality}]+bestaudio/"
                f"bestvideo+bestaudio"
            )
        else:
            format_str = (
                f"bestvideo+bestaudio[language={language_code}]/"
                f"bestvideo+bestaudio/"
                f"best"
            )
        postprocessors = [{
            "key": "FFmpegVideoConvertor",
            "preferedformat": "mp4"
        }]
        ext = "mp4"

    ydl_opts = {
        "format": format_str,
        "outtmpl": output_template,
        "merge_output_format": ext if media_type == "video" else None,
        "quiet": True,
        "noplaylist": True,
        # Prefer iOS/web clients to avoid SABR and PO-token requirements
        "extractor_args": {
            "youtube": {
                "player_client": ["ios", "web"],
            }
        },
        # Add standard headers
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36",
            "Referer": "https://www.youtube.com/",
        },
        # Improve resilience
        "retries": 10,
        "fragment_retries": 10,
        "concurrent_fragment_downloads": 1,
        "force_ipv4": True,
        # Avoid cache/resume issues when the user changes quality repeatedly
        "no_cache_dir": True,
        "continuedl": False,
        "overwrites": True,
        # Some videos don't carry language tags on audio; allow fallback gracefully via format string
        "postprocessors": postprocessors
    }

    # Use cookies if available
    if os.path.exists('cookies.txt'):
        ydl_opts['cookiefile'] = 'cookies.txt'

    # Cycle through different client configurations to improve resilience against 403 errors
    client_variants = [["web", "ios"], ["android"], ["web"]]
    last_err = None

    for clients in client_variants:
        ydl_opts["extractor_args"]["youtube"]["player_client"] = clients
        try:
            with YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
            # If successful, clear the error and break the loop
            last_err = None
            break
        except Exception as e:
            last_err = e
            # Log the attempt and continue to the next client variant
            print(f"Download attempt failed with client '{clients}'. Retrying with next variant. Error: {e}")
            continue

    # Final fallback: generic extractor
    if last_err is not None:
        ydl_opts_generic = {**ydl_opts, "force_generic_extractor": True, "format": "best"}
        try:
            with YoutubeDL(ydl_opts_generic) as ydl:
                info = ydl.extract_info(url, download=True)
        except Exception:
            raise last_err

    expected_file = os.path.join(temp_dir, f"{info.get('title', 'media')}.{ext}")
    if not os.path.isfile(expected_file):
        files = [f for f in os.listdir(temp_dir) if f.endswith(f".{ext}")]
        if not files:
            raise FileNotFoundError(f"Downloaded {media_type} file not found.")
        expected_file = os.path.join(temp_dir, files[0])

    return expected_file, temp_dir

def get_direct_stream_url(youtube_url: str, language_code: str = 'en', quality: int = None, media_type: str = 'video'):
    ydl_opts = {
        'quiet': True,
        'skip_download': True,
        'format': 'bestvideo+bestaudio/best' if media_type == 'video' else 'bestaudio',
    }

    with YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(youtube_url, download=False)
        formats = info.get('formats', [])

    # Filter by codec
    filtered_formats = [
        f for f in formats
        if (media_type == 'audio' and f.get('acodec') != 'none') or
           (media_type == 'video' and f.get('vcodec') != 'none')
    ]

    if not filtered_formats:
        raise Exception("No suitable format found")

    best_format = filtered_formats[-1]
    return best_format['url'], info.get('title'), best_format.get('ext', 'mp4')
