import asyncio
import os
import subprocess
from pathlib import Path
from config import SUBPROCESS_KWARGS

async def convert_to_telegram_animation(input_path: str, output_mp4: str) -> str:
    """
    Converts video/GIF to Telegram-compliant looping silent MP4 animation.
    Telegram renders this as an inline playing GIF.
    """
    cmd = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-an",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        output_mp4
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **SUBPROCESS_KWARGS
    )
    await proc.communicate()
    if not os.path.exists(output_mp4) or os.path.getsize(output_mp4) == 0:
        raise RuntimeError("Failed to convert to Telegram animation.")
    return output_mp4


async def convert_to_real_gif_file(
    input_path: str,
    output_gif: str,
    fps: int = 15,
    max_width: int = 480
) -> str:
    """
    Converts any video, MP4, or Telegram animation into a real .gif file
    using palettegen for high visual quality.
    Sent as a file (document) so users can download real .gif instead of .mp4!
    """
    vf = (
        f"fps={fps},scale='min({max_width},iw)':-1:flags=lanczos,split[s0][s1];"
        f"[s0]palettegen=stats_mode=diff[p];[s1][p]paletteuse=dither=bayer:bayer_scale=3"
    )
    cmd = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-vf", vf,
        "-loop", "0",
        output_gif
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **SUBPROCESS_KWARGS
    )
    await proc.communicate()
    if not os.path.exists(output_gif) or os.path.getsize(output_gif) == 0:
        raise RuntimeError("Failed to convert to .GIF file.")
    return output_gif
