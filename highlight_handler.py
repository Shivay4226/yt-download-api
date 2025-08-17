import os
import tempfile
import numpy as np
import logging
from moviepy.editor import VideoFileClip
from scipy.io import wavfile
import yt_dlp
import time
from scenedetect import VideoManager, SceneManager
from scenedetect.detectors import ContentDetector
from faster_whisper import WhisperModel

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

MIN_SEGMENT = 30
STEP = 5

# Use Faster-Whisper with GPU (change to "cpu" if needed)
model = WhisperModel("base", device="cpu", compute_type="int8")  # or "float32" if preferred

def download_video(url, output_path):
    logging.info("Starting video download...")
    ydl_opts = {
        'format': 'bestvideo+bestaudio/best',
        'outtmpl': output_path,
        'quiet': True,
        'merge_output_format': 'mp4',
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
        logging.info(f"Download completed: {output_path}")
    except Exception as e:
        logging.error(f"Failed to download video: {e}")
        raise
    return output_path

def get_audio_excited_segments(audio_path, rate):
    logging.info("Analyzing audio excitement...")
    try:
        rate, samples = wavfile.read(audio_path)
        samples = samples.astype(np.float32)
        if samples.ndim == 2:
            samples = samples.mean(axis=1)

        volume_array = np.sqrt(samples**2)
        samples_per_sec = rate
        duration = len(volume_array) / samples_per_sec

        windows = []
        for start in np.arange(0, duration - MIN_SEGMENT, STEP):
            end = start + MIN_SEGMENT
            start_idx = int(start * samples_per_sec)
            end_idx = int(end * samples_per_sec)
            vol = np.mean(volume_array[start_idx:end_idx])
            windows.append((vol, start, end))

        logging.info("Audio analysis complete.")
        return sorted(windows, reverse=True)[:10]
    except Exception as e:
        logging.error(f"Error analyzing audio: {e}")
        return []

def detect_visual_scenes(file_path):
    logging.info("Detecting visual scenes with PySceneDetect...")
    try:
        video_manager = VideoManager([file_path])
        scene_manager = SceneManager()
        scene_manager.add_detector(ContentDetector(threshold=30.0))  # tune threshold

        video_manager.start()
        scene_manager.detect_scenes(frame_source=video_manager)
        scene_list = scene_manager.get_scene_list()
        logging.info(f"Detected {len(scene_list)} scenes")

        highlights = [{"start": scene[0].get_seconds(), "end": scene[1].get_seconds()} for scene in scene_list]
        video_manager.release()
        return highlights
    except Exception as e:
        logging.error(f"Error detecting scenes: {e}")
        return []

def get_transcription_title(audio_path, start, end):
    try:
        segments, _ = model.transcribe(audio_path, word_timestamps=True, language="en")
        text_parts = [seg.text for seg in segments if seg.start >= start and seg.end <= end]
        combined_text = " ".join(text_parts).strip()
        return combined_text[:100] if combined_text else "Untitled Highlight"
    except Exception as e:
        logging.error(f"Faster-Whisper transcription failed: {e}")
        return "Untitled Highlight"

def get_highlight_segments(file_path):
    logging.info("Extracting highlight segments...")
    start_time = time.time()
    try:
        clip = VideoFileClip(file_path)
        duration = clip.duration

        if clip.audio is None:
            raise ValueError("No audio found.")

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_audio:
            audio_path = tmp_audio.name
            clip.audio.write_audiofile(audio_path, fps=22050, logger=None)

        audio_segments = get_audio_excited_segments(audio_path, 22050)
        visual_segments = detect_visual_scenes(file_path)

        combined_segments = audio_segments + [(1.0, seg['start'], seg['end']) for seg in visual_segments]
        combined_segments.sort(key=lambda x: x[0], reverse=True)

        highlights = []
        used_times = []

        for _, start, end in combined_segments:
            if all(abs(start - s) > STEP for s in used_times):
                title = get_transcription_title(audio_path, start, end)
                highlights.append({
                    "start": round(start, 2),
                    "end": round(end, 2),
                    "title": title
                })
                used_times.append(start)
            if len(highlights) >= 5:
                break

        os.remove(audio_path)
        logging.info(f"Highlight segment extraction done in {round(time.time() - start_time, 2)} seconds.")
        return highlights
    except Exception as e:
        logging.error(f"Highlight extraction failed: {e}")
        return []

def download_highlight_clip(file_path, start, end, output_path):
    try:
        logging.info(f"Exporting highlight: {start} to {end} → {output_path}")
        clip = VideoFileClip(file_path).subclip(start, end)
        target_width, target_height = 1080, 1920
        clip_ratio = clip.w / clip.h
        target_ratio = target_width / target_height

        if clip_ratio > target_ratio:
            new_width = int(clip.h * target_ratio)
            x1 = int((clip.w - new_width) / 2)
            clip = clip.crop(x1=x1, x2=x1 + new_width)
        else:
            new_height = int(clip.w / target_ratio)
            y1 = int((clip.h - new_height) / 2)
            clip = clip.crop(y1=y1, y2=y1 + new_height)

        clip = clip.resize((target_width, target_height))
        clip.write_videofile(output_path, codec="libx264", audio_codec="aac", threads=4)
        clip.close()
        logging.info("Highlight export completed.")
    except Exception as e:
        logging.error(f"Error exporting highlight clip: {e}")
