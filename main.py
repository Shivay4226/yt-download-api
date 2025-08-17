import os
import logging
import asyncio
import time
import httpx
import re
from urllib.parse import quote
from io import BytesIO
import zipfile
from fastapi import FastAPI, Query, HTTPException, File, UploadFile, BackgroundTasks, Form, Body
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from yt_handler import get_basic_video_info, get_video_streams, download_video_temp, get_direct_stream_url, sanitize_filename, content_disposition_header
from shorts_handler import process_video_into_shorts
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass
from highlight_handler import get_highlight_segments, download_highlight_clip
from video_cutter import get_video_info, download_video_for_cutting, cut_video_segment, format_duration, get_video_stream_url, download_video_segment, download_video_segment_direct
from cache_manager import video_cache

# --- Logging Config ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler("app.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# --- App Initialization ---
app = FastAPI()

# --- CORS Config ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Ensure directories ---
for folder in ["uploads", "downloads", "highlights", "shorts"]:
    os.makedirs(folder, exist_ok=True)

# --- 1. Inspect YouTube video (basic info) ---
@app.get("/inspect/basic")
def inspect_basic(url: str):
    try:
        cache_key = f"basic::{url}"
        cached_info = video_cache.get(cache_key)
        if cached_info:
            logger.info(f"⚡ Using cached basic info for URL: {url}")
            return JSONResponse(cached_info)

        logger.info(f"🔍 Inspecting basic info for URL: {url}")
        info = get_basic_video_info(url)
        video_cache.set(cache_key, info)
        return info
    except Exception as e:
        logger.exception("❌ Failed to inspect basic video info")
        return JSONResponse(status_code=500, content={"error": str(e)})

# --- 2. Get video streams (qualities and languages) ---
@app.get("/inspect/streams")
def inspect_streams(url: str):
    try:
        cache_key = f"streams::{url}"
        cached_streams = video_cache.get(cache_key)
        if cached_streams:
            logger.info(f"⚡ Using cached streams for URL: {url}")
            return JSONResponse(cached_streams)

        logger.info(f"🌊 Fetching streams for URL: {url}")
        streams = get_video_streams(url)
        video_cache.set(cache_key, streams)
        return streams
    except Exception as e:
        logger.exception("❌ Failed to fetch video streams")
        return JSONResponse(status_code=500, content={"error": str(e)})


# --- 2. Download video in selected language ---
@app.post("/download")
def download(
    url: str = Query(...),
    language: str = Query(...),
    type: str = Query(...),  # "audio" or "video"
    quality: str = Query(None)
):
    try:
        quality_num = None
        if quality:
            match = re.match(r"(\d+)", quality)
            if match:
                quality_num = int(match.group(1))
            else:
                raise HTTPException(status_code=400, detail="Invalid quality format")
        
        # FIX: Pass `type` to the download function
        file_path, temp_dir = download_video_temp(url, language, type, quality_num)
        filename = os.path.basename(file_path)
        file_size = os.path.getsize(file_path)

        # Set correct media type
        media_type = "audio/mpeg" if type == "audio" else "video/mp4"

        return FileResponse(
            path=file_path,
            filename=filename,
            media_type=media_type,
            headers={"Content-Length": str(file_size)}
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
   
@app.get("/stream")
async def stream(url: str, title: str = "video", ext: str = "mp4"):
    try:
        async with httpx.AsyncClient(timeout=None) as client:
            source_resp = await client.get(url, follow_redirects=True)
            if source_resp.status_code != 200:
                raise HTTPException(status_code=source_resp.status_code, detail="Failed to fetch video stream")

            filename = f"{title}.{ext}"
            content_disposition = f'attachment; filename="{filename}"; filename*=UTF-8\'\'{quote(filename)}'

            return StreamingResponse(
                source_resp.aiter_bytes(),
                media_type=source_resp.headers.get("content-type", "application/octet-stream"),
                headers={
                    "Content-Disposition": content_disposition
                    # ⚠️ Do NOT set Content-Length manually here!
                }
            )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error streaming: {str(e)}")
    
# --- 3. Generate n shorts from a video ---
# @app.post("/generate-shorts")
# async def generate_shorts(video: UploadFile = File(...), count: int = Form(3)):
#     try:
#         upload_path = os.path.join("uploads", video.filename)
#         logger.info(f"📤 Uploading: {video.filename}")

#         # Save uploaded video temporarily
#         with open(upload_path, "wb") as f:
#             f.write(await video.read())

#         logger.info(f"✅ Saved to: {upload_path}")

#         # Generate shorts and return them in-memory
#         shorts_buffers = process_video_into_shorts_in_memory(upload_path, count)

#         # Zip them in-memory
#         zip_buffer = BytesIO()
#         with zipfile.ZipFile(zip_buffer, "w") as zip_file:
#             for filename, buf in shorts_buffers:
#                 zip_file.writestr(filename, buf.getvalue())
#         zip_buffer.seek(0)

#         logger.info(f"🎉 Zipped {len(shorts_buffers)} short(s) into memory")

#         return StreamingResponse(zip_buffer, media_type="application/x-zip-compressed", headers={
#             "Content-Disposition": "attachment; filename=shorts.zip"
#         })

    except Exception as e:
        logger.exception("❌ Error generating shorts")
        return JSONResponse(status_code=500, content={"error": str(e)})

# --- 4. Get highlight segments from uploaded video ---
@app.post("/highlights")
async def get_highlights(video: UploadFile = File(...)):
    try:
        upload_path = os.path.join("uploads", video.filename)
        with open(upload_path, "wb") as f:
            f.write(await video.read())

        logger.info(f"🎯 Extracting highlights from: {upload_path}")
        highlights = get_highlight_segments(upload_path)

        return JSONResponse({"highlights": highlights})
    except Exception as e:
        logger.exception("❌ Failed to extract highlights")
        return JSONResponse(status_code=500, content={"error": str(e)})

# --- 5. Download selected highlight as clip ---
@app.post("/download-highlight")
def download_highlight(file_path: str = Form(...), start: float = Form(...), end: float = Form(...)):
    try:
        output_filename = f"highlight_{int(start)}_{int(end)}.mp4"
        output_path = os.path.join("highlights", output_filename)

        logger.info(f"🎬 Downloading clip: {file_path} [{start} - {end}]")
        highlight_path = download_highlight_clip(file_path, start, end, output_path)

        return FileResponse(
            path=highlight_path,
            filename=os.path.basename(highlight_path),
            media_type="video/mp4"
        )
    except Exception as e:
        logger.exception("❌ Failed to download highlight")
        return JSONResponse(status_code=500, content={"error": str(e)})

# --- 6. Video Cutter Endpoints ---
@app.get("/video-info")
def get_video_info_endpoint(url: str):
    """Get video information for cutting interface - optimized for speed with caching"""
    try:
        logger.info(f"🎬 Getting video info for cutting: {url}")
        
        # Try to get from cache first
        cached_info = video_cache.get(url)
        if cached_info:
            logger.info(f"⚡ Using cached video info")
            return JSONResponse(cached_info)
        
        # Get fresh info
        info = get_video_info(url)
        info['formatted_duration'] = format_duration(info['duration'])
        
        # Add estimated segment download time
        duration = info.get('duration', 0)
        if duration > 0:
            info['estimated_full_download_time'] = f"{max(1, duration // 60)} minutes"
            info['supports_partial_download'] = True
        
        # Cache the result
        video_cache.set(url, info)
        
        return JSONResponse(info)
    except Exception as e:
        logger.exception("❌ Failed to get video info")
        return JSONResponse(status_code=500, content={"error": str(e)})

@app.post("/cache/clear-expired")
def cache_clear_expired():
    """Manually clear expired cache files."""
    try:
        cleared = video_cache.clear_expired()
        return {"cleared": cleared}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/cache/clear-all")
def cache_clear_all():
    """Clear all cache files."""
    try:
        removed = video_cache.clear_all()
        return {"removed": removed}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.delete("/cache/by-url")
def cache_delete_by_url(url: str = Query(...)):
    """Delete cache for a specific URL."""
    try:
        deleted = video_cache.delete(url)
        return {"deleted": deleted}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.on_event("startup")
async def _start_cache_cleaner():
    # Ensure cache TTL reflects current environment configuration
    try:
        video_cache.cache_duration = int(os.getenv("VIDEO_CACHE_TTL_SECONDS", str(getattr(video_cache, "cache_duration", 3600))))
        logger.info(f"🗂️ Cache TTL set to {video_cache.cache_duration} seconds")
    except Exception:
        pass

    def _get_downloads_ttl() -> int:
        try:
            return int(os.getenv("DOWNLOADS_TTL_SECONDS", "600"))  # default 10 minutes
        except Exception:
            return 600

    def _clear_expired_downloads() -> int:
        folder = "downloads"
        ttl = _get_downloads_ttl()
        now = time.time()
        removed = 0
        try:
            os.makedirs(folder, exist_ok=True)
            for name in os.listdir(folder):
                path = os.path.join(folder, name)
                try:
                    if os.path.isfile(path):
                        mtime = os.path.getmtime(path)
                        if now - mtime > ttl:
                            os.remove(path)
                            removed += 1
                except Exception:
                    # best-effort; skip file on error
                    pass
        except Exception:
            pass
        return removed

    async def _worker():
        while True:
            try:
                cleared = video_cache.clear_expired()
                if cleared:
                    logger.info(f"🧹 Cleared {cleared} expired cache file(s)")
            except Exception:
                pass
            try:
                removed = _clear_expired_downloads()
                if removed:
                    logger.info(f"🗑️ Removed {removed} expired file(s) from downloads/")
            except Exception:
                pass
            await asyncio.sleep(300)  # run every 5 minutes

    asyncio.create_task(_worker())

@app.post("/downloads/clear-expired")
def downloads_clear_expired():
    """Manually clear expired files from downloads/ based on DOWNLOADS_TTL_SECONDS."""
    try:
        # Reuse the same logic as background cleaner
        ttl = int(os.getenv("DOWNLOADS_TTL_SECONDS", "600"))
        folder = "downloads"
        now = time.time()
        removed = 0
        os.makedirs(folder, exist_ok=True)
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                mtime = os.path.getmtime(path)
                if now - mtime > ttl:
                    try:
                        os.remove(path)
                        removed += 1
                    except Exception:
                        pass
        return {"removed": removed, "ttl_seconds": ttl}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/downloads/clear-all")
def downloads_clear_all():
    """Clear all files from downloads/."""
    try:
        folder = "downloads"
        removed = 0
        os.makedirs(folder, exist_ok=True)
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                try:
                    os.remove(path)
                    removed += 1
                except Exception:
                    pass
        return {"removed": removed}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/cut-video")
def cut_video_endpoint(
    url: str = Form(...),
    start_time: float = Form(...),
    end_time: float = Form(...),
    quality: str = Form("720p"),
    download_format: str = Form("video"), # 'video' or 'audio'
    language: str = Form("en")
):
    """Cut a segment from YouTube video using optimized partial download"""
    try:
        logger.info(f"✂️ Cutting {download_format}: {url} [{start_time}s - {end_time}s] in {quality}")
        
        # Ensure downloads directory exists
        os.makedirs("downloads", exist_ok=True)
        
        try:
            # Method 1: Try direct segment download using yt-dlp + ffmpeg (fastest)
            # Determine file extension and media type based on format
            extension = "mp3" if download_format == "audio" else "mp4"
            media_type = "audio/mpeg" if download_format == "audio" else "video/mp4"

            # Generate output filename (include quality and language to avoid collisions)
            temp_info = get_video_info(url)
            safe_title = re.sub(r'[\\/*?:"<>|]', '', temp_info['title'])
            quality_tag = quality.replace(" ", "") if quality else ""
            language_tag = language.replace(" ", "") if language else ""
            filename = f"{safe_title}_cut_{int(start_time)}s-{int(end_time)}s_{quality_tag}_{language_tag}.{extension}"
            output_path = os.path.join("downloads", filename)

            # Download only the required segment directly
            download_video_segment_direct(url, start_time, end_time, output_path, quality, download_format)
            
            logger.info(f"✅ Successfully cut video segment using direct yt-dlp method")
            
        except Exception as direct_error:
            logger.warning(f"Direct download failed: {direct_error}. Falling back to full download method.")
            
            # Method 2: Fallback to traditional method (download full video then cut)
            video_path, temp_dir = download_video_for_cutting(url, quality)
            
            # Cut the segment
            output_path, filename = cut_video_segment(video_path, start_time, end_time, "downloads")
            
            # Clean up temp directory
            import shutil
            shutil.rmtree(temp_dir, ignore_errors=True)
            
            logger.info(f"✅ Successfully cut video segment using fallback method")
        
        return FileResponse(
            path=output_path,
            filename=filename,
            media_type=media_type
        )
        
    except Exception as e:
        logger.exception("❌ Failed to cut video")
        return JSONResponse(status_code=500, content={"error": str(e)})
