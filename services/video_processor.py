import asyncio
import os
import subprocess
from pathlib import Path
from typing import Optional
from PIL import Image, ImageDraw
from config import SUBPROCESS_KWARGS

def create_mask_image(shape: str, width: int, height: int, output_path: str):
    """Generates a grayscale PNG mask for ffmpeg alphamerge filter."""
    mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask)
    
    if shape == "circle":
        draw.ellipse((0, 0, width, height), fill=255)
    elif shape == "rounded":
        r = min(48, min(width, height) // 4)
        draw.rounded_rectangle((0, 0, width, height), radius=r, fill=255)
    elif shape == "square":
        draw.rectangle((0, 0, width, height), fill=255)
    else:
        draw.rectangle((0, 0, width, height), fill=255)
        
    mask.save(output_path, format="PNG")


async def get_video_dimensions(file_path: str) -> tuple[int, int]:
    """Inspects video width and height using ffprobe."""
    cmd = [
        "ffprobe", "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height",
        "-of", "csv=s=x:p=0",
        file_path
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **SUBPROCESS_KWARGS
    )
    stdout, _ = await proc.communicate()
    out = stdout.decode().strip()
    if "x" in out:
        parts = out.split("x")
        return int(parts[0]), int(parts[1])
    return 512, 512


async def convert_image_to_webm_sticker(
    image_path: str,
    output_webm_path: str
) -> str:
    """
    Converts a processed static image into a 1-second static WebM VP9 video sticker with alpha.
    """
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1",
        "-i", image_path,
        "-t", "1.0",
        "-c:v", "libvpx-vp9",
        "-pix_fmt", "yuva420p",
        "-auto-alt-ref", "0",
        "-r", "30",
        "-b:v", "200k",
        "-crf", "30",
        "-an",
        output_webm_path
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **SUBPROCESS_KWARGS
    )
    await proc.communicate()
    
    if not os.path.exists(output_webm_path) or os.path.getsize(output_webm_path) == 0:
        raise RuntimeError("Failed to convert static image to WebM video sticker.")
        
    return output_webm_path


async def process_video(
    input_path: str,
    output_path: str,
    shape: str = "fit",        # "fit", "square", "circle", "rounded"
    start_time: float = 0.0,   # Timecode offset in seconds (e.g. from caption "0:05" -> 5.0)
    target_size: int = 512,    # 512 for regular stickers, 100 for custom_emoji
    exact_square: bool = False # True for custom_emoji (strictly 100x100)
) -> str:
    """
    Converts any video or GIF into Telegram-compatible WebM (VP9) video sticker or custom emoji:
    - Duration <= 3.0 seconds (starts at start_time)
    - Regular: Longest side = 512px, other side <= 512px (even numbers)
    - Custom Emoji: Strictly 100x100px
    - Codec: libvpx-vp9, no audio
    - Max size: <= 256 KB
    - Frame rate: <= 30 fps
    """
    if target_size == 100:
        exact_square = True

    temp_dir = Path(output_path).parent
    mask_png = temp_dir / f"mask_{Path(output_path).stem}.png"
    
    orig_w, orig_h = await get_video_dimensions(input_path)
    
    vf_filters = []
    
    use_alpha = shape in ("circle", "rounded")
    if use_alpha or exact_square:
        vf_filters.insert(0, "format=rgba")

    if shape in ("square", "circle"):
        vf_filters.append("crop='min(iw,ih)':'min(iw,ih)'")
        vf_filters.append(f"scale={target_size}:{target_size}:flags=lanczos")
        target_w, target_h = target_size, target_size
    elif exact_square:
        vf_filters.append(
            f"scale={target_size}:{target_size}:force_original_aspect_ratio=decrease:flags=lanczos"
        )
        vf_filters.append(
            f"pad={target_size}:{target_size}:(ow-iw)/2:(oh-ih)/2:color=0x00000000"
        )
        target_w, target_h = target_size, target_size
    else: # "fit" or "rounded" for regular 512px sticker
        vf_filters.append(
            f"scale=w='if(gte(iw,ih),{target_size},-2)':h='if(gte(iw,ih),-2,{target_size})':flags=lanczos"
        )
        if orig_w >= orig_h:
            target_w = target_size
            target_h = max(2, int(round((orig_h * target_size / orig_w) / 2) * 2))
        else:
            target_h = target_size
            target_w = max(2, int(round((orig_w * target_size / orig_h) / 2) * 2))
            
    vf_filters.append("fps=30")
    if use_alpha or exact_square:
        vf_filters.append("format=yuva420p")
    
    # Timecode seek flags & VP9 alpha decoder flag for .webm inputs
    ss_args = ["-ss", str(start_time)] if start_time > 0 else []
    dec_args = ["-c:v", "libvpx-vp9"] if input_path.lower().endswith(".webm") else []
    
    async def run_ffmpeg(crf: int, bitrate_k: int) -> bool:
        if use_alpha:
            create_mask_image(shape, target_w, target_h, str(mask_png))
            filter_complex = (
                f"[0:v]{','.join(vf_filters)}[v0]; "
                f"[1:v]scale={target_w}:{target_h}[vmask]; "
                f"[v0][vmask]alphamerge,format=yuva420p[out]"
            )
            cmd = [
                "ffmpeg", "-y",
                *ss_args,
                *dec_args,
                "-i", input_path,
                "-loop", "1", "-i", str(mask_png),
                "-filter_complex", filter_complex,
                "-map", "[out]",
                "-t", "3.0",
                "-an",
                "-c:v", "libvpx-vp9",
                "-pix_fmt", "yuva420p",
                "-auto-alt-ref", "0",
                "-b:v", f"{bitrate_k}k",
                "-crf", str(crf),
                "-quality", "good",
                "-speed", "2",
                "-y", output_path
            ]
        else:
            pix_fmt = "yuva420p" if exact_square else "yuv420p"
            extra_vp9 = ["-auto-alt-ref", "0"] if exact_square else []
            cmd = [
                "ffmpeg", "-y",
                *ss_args,
                *dec_args,
                "-i", input_path,
                "-vf", ",".join(vf_filters),
                "-t", "3.0",
                "-an",
                "-c:v", "libvpx-vp9",
                "-pix_fmt", pix_fmt,
                *extra_vp9,
                "-b:v", f"{bitrate_k}k",
                "-crf", str(crf),
                "-quality", "good",
                "-speed", "2",
                "-y", output_path
            ]
        
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            **SUBPROCESS_KWARGS
        )
        await proc.communicate()
        return os.path.exists(output_path)
    
    try:
        await run_ffmpeg(crf=32, bitrate_k=280)
        
        if os.path.exists(output_path):
            file_size = os.path.getsize(output_path)
            if file_size > 256 * 1024:
                await run_ffmpeg(crf=40, bitrate_k=160)
            
            if os.path.getsize(output_path) > 256 * 1024:
                vf_filters = [f if not f.startswith("fps=") else "fps=20" for f in vf_filters]
                await run_ffmpeg(crf=48, bitrate_k=100)
    finally:
        if mask_png.exists():
            try:
                mask_png.unlink()
            except Exception:
                pass
                
    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("Failed to encode video sticker to WebM VP9.")
        
    return output_path
