import os
import re
import logging
from faster_whisper import WhisperModel
from moviepy.editor import VideoFileClip
from moviepy.video.fx.resize import resize

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

def sanitize_filename(name):
    return re.sub(r'[\\/:"*?<>|]+', '', name)

def resize_to_portrait(clip):
    target_height = 1080
    target_width = 608
    clip = resize(clip, height=target_height)
    w, h = clip.size
    x_center = w // 2
    half_width = target_width // 2
    return clip.crop(x1=x_center - half_width, x2=x_center + half_width)

def transcribe(video_path):
    logger.info(f"🧠 Starting transcription: {video_path}")
    try:
        model = WhisperModel("base", device="cpu")  # use "cuda" if GPU is fixed
        segments_gen, _ = model.transcribe(video_path, beam_size=5)
        segments = list(segments_gen)
        logger.info(f"✅ Transcription completed. Segments: {len(segments)}")

        for i, seg in enumerate(segments[:3]):
            logger.info(f"📝 Segment {i+1}: [{seg.start:.2f} - {seg.end:.2f}] {seg.text.strip()}")

        return segments
    except Exception as e:
        logger.exception("❌ Failed during transcription")
        raise

def compute_segment_score(segment):
    """Score a segment based on its length and word density"""
    duration = segment.end - segment.start
    words = len(segment.text.split())
    wps = words / duration if duration > 0 else 0
    return wps  # More speech = higher energy

def group_segments(segments, min_duration=40, max_duration=60):
    highlights = []
    current = []
    current_duration = 0.0

    for seg in segments:
        duration = seg.end - seg.start
        if current_duration + duration < max_duration:
            current.append(seg)
            current_duration += duration
        else:
            if current_duration >= min_duration:
                start = current[0].start
                end = current[-1].end
                text = " ".join(s.text.strip() for s in current)
                avg_score = sum(compute_segment_score(s) for s in current) / len(current)
                highlights.append({
                    "start": start,
                    "end": end,
                    "score": avg_score,
                    "text": text
                })
            current = [seg]
            current_duration = duration

    if current and current_duration >= min_duration:
        start = current[0].start
        end = current[-1].end
        text = " ".join(s.text.strip() for s in current)
        avg_score = sum(compute_segment_score(s) for s in current) / len(current)
        highlights.append({
            "start": start,
            "end": end,
            "score": avg_score,
            "text": text
        })

    logger.info(f"📌 Grouped into {len(highlights)} highlight(s) (each ≥{min_duration}s)")
    return highlights

def create_short(video_path, start, end, index):
    logger.info(f"🎬 Creating short #{index}: {start:.2f}s to {end:.2f}s")
    try:
        clip = VideoFileClip(video_path).subclip(start, end)
        portrait = resize_to_portrait(clip)
        filename = sanitize_filename(os.path.splitext(os.path.basename(video_path))[0])
        output_path = os.path.join("shorts", f"{filename}_short_{index}.mp4")
        portrait.write_videofile(output_path, codec="libx264", audio_codec="aac", fps=30)
        logger.info(f"✅ Short saved: {output_path}")
        return output_path
    except Exception:
        logger.exception(f"❌ Failed while creating short #{index}")
        raise

def process_video_into_shorts(video_path, count=3):
    os.makedirs("shorts", exist_ok=True)

    segments = transcribe(video_path)
    highlights = group_segments(segments, min_duration=40, max_duration=60)

    # Sort by excitement score (WPS)
    highlights.sort(key=lambda x: x["score"], reverse=True)
    selected = highlights[:count]

    logger.info(f"🎯 Selecting top {len(selected)} highlight(s) with highest scores")

    shorts = []
    for i, h in enumerate(selected):
        try:
            logger.info(f"📈 Highlight #{i+1} | Score: {h['score']:.2f} | Text: {h['text'][:60]}...")
            shorts.append(create_short(video_path, h["start"], h["end"], i + 1))
        except Exception:
            logger.exception(f"❌ Failed to generate short #{i + 1}")
    return shorts
