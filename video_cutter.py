import os
import logging
import tempfile
import subprocess
import json
from moviepy.editor import VideoFileClip
import yt_dlp
from urllib.parse import urlparse, parse_qs
import asyncio
from concurrent.futures import ThreadPoolExecutor

logger = logging.getLogger(__name__)

def get_video_info(url: str):
    """Get video information including duration and thumbnail - optimized for speed"""
    try:
        # Optimized options for faster metadata extraction
        ydl_opts = {
            'quiet': True,
            'no_warnings': True,
            'skip_download': True,
            'extract_flat': False,
            'writeinfojson': False,
            'writethumbnail': False,
            'writesubtitles': False,
            'writeautomaticsub': False,
            'ignoreerrors': False,
            'no_color': True,
            'format': 'worst',  # Don't fetch format info for speed
            # Harden against 403s
            'extractor_retries': 3,
            'fragment_retries': 10,
            'retries': 10,
            'socket_timeout': 30,
            'http_headers': {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.5',
                'Referer': 'https://www.youtube.com/'
            },
            'extractor_args': {
                'youtube': {
                    'player_client': ['ios', 'web']
                }
            },
        }
        if os.path.exists('cookies.txt'):
            ydl_opts['cookiefile'] = 'cookies.txt'
        
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            
            return {
                'title': info.get('title', 'Unknown'),
                'duration': info.get('duration', 0),
                'thumbnail': info.get('thumbnail', ''),
                'id': info.get('id', ''),
                'uploader': info.get('uploader', 'Unknown'),
                'view_count': info.get('view_count', 0)
            }
    except Exception as e:
        logger.error(f"Error getting video info: {str(e)}")
        raise e

def get_video_stream_url(url: str, quality: str = "720p"):
    """Get direct stream URL for partial downloading"""
    try:
        # Quality mapping
        quality_map = {
            "1080p": "best[height<=1080]",
            "720p": "best[height<=720]", 
            "480p": "best[height<=480]",
            "360p": "best[height<=360]"
        }
        
        format_selector = quality_map.get(quality, "best[height<=720]")
        
        ydl_opts = {
            'format': format_selector,
            'quiet': True,
            'no_warnings': True,
            'skip_download': True,
            # Harden against 403s
            'extractor_retries': 3,
            'fragment_retries': 10,
            'retries': 10,
            'socket_timeout': 30,
            'http_headers': {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.5',
                'Referer': 'https://www.youtube.com/'
            },
            'extractor_args': {
                'youtube': {
                    'player_client': ['ios', 'web']
                }
            },
        }
        if os.path.exists('cookies.txt'):
            ydl_opts['cookiefile'] = 'cookies.txt'
        
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            
            # Get the best format that matches our criteria
            formats = info.get('formats', [])
            selected_format = None
            
            for fmt in formats:
                height = fmt.get('height', 0)
                if quality == "1080p" and height <= 1080:
                    selected_format = fmt
                elif quality == "720p" and height <= 720:
                    selected_format = fmt
                elif quality == "480p" and height <= 480:
                    selected_format = fmt
                elif quality == "360p" and height <= 360:
                    selected_format = fmt
                    
            if not selected_format:
                # Fallback to best available
                selected_format = formats[-1] if formats else None
                
            if not selected_format:
                raise Exception("No suitable format found")
                
            return {
                'url': selected_format.get('url'),
                'title': info.get('title', 'video'),
                'ext': selected_format.get('ext', 'mp4'),
                'duration': info.get('duration', 0),
                'filesize': selected_format.get('filesize')
            }
            
    except Exception as e:
        logger.error(f"Error getting stream URL: {str(e)}")
        raise e

def download_video_segment_direct(url: str, start_time: float, end_time: float, output_path: str, quality: str = "720p", download_format: str = "video"):
    """Download only the required segment directly using yt-dlp with external downloader"""
    try:
        duration = end_time - start_time
        
        if download_format == 'audio':
            # Options for audio-only download and conversion to MP3
            ydl_opts = {
                'format': 'bestaudio/best',
                'outtmpl': os.path.splitext(output_path)[0],
                'quiet': False,
                'no_warnings': False,
                'force_overwrites': True,
                'external_downloader': 'ffmpeg',
                'external_downloader_args': {
                    'ffmpeg_i': ['-ss', str(start_time), '-t', str(duration)]
                },
                'postprocessors': [{
                    'key': 'FFmpegExtractAudio',
                    'preferredcodec': 'mp3',
                    'preferredquality': '192',
                }],
                # Harden
                'extractor_retries': 3,
                'fragment_retries': 10,
                'retries': 10,
                'socket_timeout': 30,
                'http_headers': {
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36',
                    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                    'Accept-Language': 'en-US,en;q=0.5',
                    'Referer': 'https://www.youtube.com/'
                },
                'extractor_args': {
                    'youtube': {
                        'player_client': ['ios', 'web']
                    }
                },
            }
        else:
            # Options for video download
            ydl_opts = {
                'format': f'bestvideo[height<={quality[:-1]}]+bestaudio/best[height<={quality[:-1]}]' if quality.endswith('p') else 'best',
                'outtmpl': output_path,
                'quiet': False,
                'no_warnings': False,
                'force_overwrites': True,
                'external_downloader': 'ffmpeg',
                'external_downloader_args': {
                    'ffmpeg_i': ['-ss', str(start_time), '-t', str(duration)]
                },
                'postprocessors': [{
                    'key': 'FFmpegVideoConvertor',
                    'preferedformat': 'mp4',
                }],
                # Harden against 403 after quality changes
                'extractor_args': {
                    'youtube': {
                        'player_client': ['ios', 'web'],
                    }
                },
                'http_headers': {
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36',
                    'Referer': 'https://www.youtube.com/',
                },
                'retries': 10,
                'fragment_retries': 10,
                'concurrent_fragment_downloads': 1,
                'no_cache_dir': True,
                'socket_timeout': 30,
            }
        if os.path.exists('cookies.txt'):
            ydl_opts['cookiefile'] = 'cookies.txt'
        
        logger.info(f"Downloading segment {start_time}s-{end_time}s using yt-dlp with ffmpeg")
        
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
            
        if not os.path.exists(output_path):
            raise Exception("Output file was not created")
            
        return output_path
        
    except Exception as e:
        logger.error(f"Error downloading segment directly: {str(e)}")
        raise e

def download_video_segment(stream_url: str, start_time: float, end_time: float, output_path: str):
    """Download only the required segment using ffmpeg with HTTP range requests"""
    try:
        # Use ffmpeg to download only the required segment
        cmd = [
            'ffmpeg',
            '-ss', str(start_time),  # Start time
            '-i', stream_url,        # Input URL
            '-t', str(end_time - start_time),  # Duration
            '-c', 'copy',            # Copy streams without re-encoding
            '-avoid_negative_ts', 'make_zero',
            '-y',                    # Overwrite output file
            output_path
        ]
        
        logger.info(f"Running ffmpeg command: {' '.join(cmd)}")
        
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300  # 5 minute timeout
        )
        
        if result.returncode != 0:
            logger.error(f"FFmpeg error: {result.stderr}")
            raise Exception(f"FFmpeg failed: {result.stderr}")
            
        if not os.path.exists(output_path):
            raise Exception("Output file was not created")
            
        return output_path
        
    except subprocess.TimeoutExpired:
        logger.error("FFmpeg timeout")
        raise Exception("Download timeout - segment too long or network issues")
    except Exception as e:
        logger.error(f"Error downloading segment: {str(e)}")
        raise e

def download_video_for_cutting(url: str, quality: str = "720p"):
    """Download video in specified quality for cutting (fallback method)"""
    try:
        temp_dir = tempfile.mkdtemp()
        output_path = os.path.join(temp_dir, "%(title)s.%(ext)s")
        
        # Quality mapping
        quality_map = {
            "1080p": "best[height<=1080]",
            "720p": "best[height<=720]", 
            "480p": "best[height<=480]",
            "360p": "best[height<=360]"
        }
        
        format_selector = quality_map.get(quality, "best[height<=720]")
        
        ydl_opts = {
            'format': format_selector,
            'outtmpl': output_path,
            'quiet': True,
            'no_warnings': True,
            # Harden against 403s
            'extractor_args': {
                'youtube': {
                    'player_client': ['ios', 'web'],
                }
            },
            'http_headers': {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36',
                'Referer': 'https://www.youtube.com/',
            },
            'retries': 10,
            'fragment_retries': 10,
            'concurrent_fragment_downloads': 1,
            'no_cache_dir': True,
            'extractor_retries': 3,
            'socket_timeout': 30,
        }
        if os.path.exists('cookies.txt'):
            ydl_opts['cookiefile'] = 'cookies.txt'
        
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
            
        # Find the downloaded file
        for file in os.listdir(temp_dir):
            if file.endswith(('.mp4', '.webm', '.mkv')):
                return os.path.join(temp_dir, file), temp_dir
                
        raise Exception("No video file found after download")
        
    except Exception as e:
        logger.error(f"Error downloading video: {str(e)}")
        raise e

def cut_video_segment(video_path: str, start_time: float, end_time: float, output_dir: str):
    """Cut a segment from video file"""
    try:
        # Load video
        video = VideoFileClip(video_path)
        
        # Validate times
        if start_time < 0:
            start_time = 0
        if end_time > video.duration:
            end_time = video.duration
        if start_time >= end_time:
            raise ValueError("Start time must be less than end time")
            
        # Cut the segment
        segment = video.subclip(start_time, end_time)
        
        # Generate output filename
        base_name = os.path.splitext(os.path.basename(video_path))[0]
        output_filename = f"{base_name}_cut_{int(start_time)}s-{int(end_time)}s.mp4"
        output_path = os.path.join(output_dir, output_filename)
        
        # Write the cut video
        segment.write_videofile(
            output_path,
            codec='libx264',
            audio_codec='aac',
            temp_audiofile='temp-audio.m4a',
            remove_temp=True,
            verbose=False,
            logger=None
        )
        
        # Clean up
        video.close()
        segment.close()
        
        return output_path, output_filename
        
    except Exception as e:
        logger.error(f"Error cutting video: {str(e)}")
        raise e

def format_duration(seconds: float):
    """Format duration in seconds to HH:MM:SS"""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    else:
        return f"{minutes:02d}:{secs:02d}"
