import io
import math
import os
import subprocess
from pathlib import Path
from typing import Optional, Tuple
from PIL import Image, ImageDraw, ImageFilter, ImageOps
from config import SUBPROCESS_KWARGS

# Optional rembg support
_rembg_session = None

def get_rembg_session():
    global _rembg_session
    if _rembg_session is None:
        try:
            import rembg
            _rembg_session = rembg.new_session("u2netp")
        except Exception as e:
            print(f"Warning: rembg session init error: {e}")
            return None
    return _rembg_session


def safe_open_image(path: str) -> Image.Image:
    """
    Opens any image format safely.
    If Pillow fails (e.g. exotic AVIF, HEIC, animated frames), falls back to FFmpeg.
    """
    try:
        img = Image.open(path)
        img.load()
        return img
    except Exception as e:
        # Fallback to FFmpeg decoder
        temp_png = f"{path}_fallback.png"
        try:
            cmd = ["ffmpeg", "-y", "-i", path, "-vframes", "1", temp_png]
            subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                **SUBPROCESS_KWARGS
            )
            if os.path.exists(temp_png):
                img = Image.open(temp_png)
                img.load()
                try:
                    os.remove(temp_png)
                except Exception:
                    pass
                return img
        except Exception as ffmpeg_err:
            print(f"FFmpeg image decoding fallback failed: {ffmpeg_err}")
            if os.path.exists(temp_png):
                try:
                    os.remove(temp_png)
                except Exception:
                    pass
        raise e


def remove_background(image: Image.Image) -> Image.Image:
    """Removes image background using rembg if available, otherwise returns original."""
    try:
        import rembg
        session = get_rembg_session()
        img_rgba = image.convert("RGBA")
        if session is not None:
            result = rembg.remove(img_rgba, session=session)
        else:
            result = rembg.remove(img_rgba)
        bbox = result.getbbox()
        if bbox:
            result = result.crop(bbox)
        return result
    except Exception as e:
        print(f"rembg processing error: {e}")
    return image.convert("RGBA")


def resize_to_telegram_box(image: Image.Image, max_dim: int = 512) -> Image.Image:
    """
    Scales image so the longest side is exactly max_dim (512),
    preserving aspect ratio. Ensures both dimensions are even integers.
    """
    w, h = image.size
    if w >= h:
        new_w = max_dim
        new_h = max(2, int(round(h * (max_dim / w))))
        new_h = int(round(new_h / 2) * 2)
    else:
        new_h = max_dim
        new_w = max(2, int(round(w * (max_dim / h))))
        new_w = int(round(new_w / 2) * 2)
    
    return image.resize((new_w, new_h), Image.Resampling.LANCZOS)


def crop_center_square(image: Image.Image) -> Image.Image:
    """Crops the image to a center square."""
    w, h = image.size
    min_dim = min(w, h)
    left = (w - min_dim) // 2
    top = (h - min_dim) // 2
    right = left + min_dim
    bottom = top + min_dim
    return image.crop((left, top, right, bottom))


def pad_to_square_canvas(image: Image.Image, size: int = 100) -> Image.Image:
    """Centers image onto a transparent square RGBA canvas of exact size x size."""
    img = resize_to_telegram_box(image, size).convert("RGBA")
    if img.size == (size, size):
        return img
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    offset_x = (size - img.width) // 2
    offset_y = (size - img.height) // 2
    canvas.paste(img, (offset_x, offset_y), img)
    return canvas


def apply_circle_mask(image: Image.Image, target_size: int = 512) -> Image.Image:
    """Crops image to square, resizes to target_size, and applies a smooth circular mask."""
    sq = crop_center_square(image).resize((target_size, target_size), Image.Resampling.LANCZOS).convert("RGBA")
    
    mask_size = (target_size * 4, target_size * 4)
    mask = Image.new("L", mask_size, 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, mask_size[0], mask_size[1]), fill=255)
    mask = mask.resize((target_size, target_size), Image.Resampling.LANCZOS)
    
    alpha = sq.split()[-1]
    combined_alpha = ImageMath_multiply(alpha, mask)
    sq.putalpha(combined_alpha)
    return sq


def apply_rounded_mask(image: Image.Image, radius: int = 64, target_size: int = 512) -> Image.Image:
    """Applies rounded corners with antialiasing."""
    image = resize_to_telegram_box(image, target_size).convert("RGBA")
    w, h = image.size
    
    scale = 4
    mask_size = (w * scale, h * scale)
    scaled_radius = max(4, int(round(radius * target_size / 512)))
    r = min(scaled_radius * scale, min(mask_size) // 2)
    
    mask = Image.new("L", mask_size, 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, mask_size[0], mask_size[1]), radius=r, fill=255)
    mask = mask.resize((w, h), Image.Resampling.LANCZOS)
    
    alpha = image.split()[-1]
    combined_alpha = ImageMath_multiply(alpha, mask)
    image.putalpha(combined_alpha)
    return image


def apply_heart_mask(image: Image.Image, target_size: int = 512) -> Image.Image:
    """Crops image to square, resizes to target_size, and applies a heart mask."""
    sq = crop_center_square(image).resize((target_size, target_size), Image.Resampling.LANCZOS).convert("RGBA")
    scale = 4
    w, h = target_size * scale, target_size * scale
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    
    top_y = int(h * 0.35)
    left_x = int(w * 0.27)
    right_x = int(w * 0.73)
    radius = int(w * 0.23)
    
    draw.ellipse((left_x - radius, top_y - radius, left_x + radius, top_y + radius), fill=255)
    draw.ellipse((right_x - radius, top_y - radius, right_x + radius, top_y + radius), fill=255)
    draw.polygon([(int(w * 0.04), int(h * 0.40)), (int(w * 0.96), int(h * 0.40)), (int(w * 0.5), int(h * 0.92))], fill=255)
    draw.polygon([(int(w * 0.27), int(h * 0.35)), (int(w * 0.73), int(h * 0.35)), (int(w * 0.5), int(h * 0.55))], fill=255)
    
    mask = mask.resize((target_size, target_size), Image.Resampling.LANCZOS)
    alpha = sq.split()[-1]
    combined_alpha = ImageMath_multiply(alpha, mask)
    sq.putalpha(combined_alpha)
    return sq


def ImageMath_multiply(img1: Image.Image, img2: Image.Image) -> Image.Image:
    """Helper to multiply two alpha channels correctly."""
    a = img1.convert("L")
    b = img2.convert("L")
    return ImageOps.colorize(Image.fromarray(
        ((__import__("numpy").array(a).astype("float32") * __import__("numpy").array(b).astype("float32")) / 255.0).astype("uint8")
    ), "black", "white").convert("L")


def add_sticker_border_and_shadow(
    image: Image.Image,
    target_size: int = 512,
    stroke_width: Optional[int] = None,
    shadow_blur: Optional[int] = None
) -> Image.Image:
    """
    Adds a classic bold white sticker border and crisp drop shadow around non-transparent pixels.
    If the image is fully opaque (rectangular photo), applies a clean rounded card outline.
    """
    img = image.convert("RGBA")
    scale_factor = target_size / 512.0
    if stroke_width is None:
        stroke_width = max(3, int(round(20 * scale_factor)))
    if shadow_blur is None:
        shadow_blur = max(2, int(round(8 * scale_factor)))
    
    # Check if image has transparency or is a solid opaque rectangle
    alpha_extrema = img.split()[-1].getextrema()
    if alpha_extrema[0] == 255:  # Fully opaque everywhere
        w, h = img.size
        card_r = max(6, int(round(28 * scale_factor)))
        mask = Image.new("L", (w * 4, h * 4), 0)
        draw = ImageDraw.Draw(mask)
        draw.rounded_rectangle((0, 0, w * 4, h * 4), radius=card_r * 4, fill=255)
        mask = mask.resize((w, h), Image.Resampling.LANCZOS)
        img.putalpha(mask)
    
    pad = stroke_width + shadow_blur * 2 + max(4, int(round(10 * scale_factor)))
    padded_w = img.width + pad * 2
    padded_h = img.height + pad * 2
    
    base = Image.new("RGBA", (padded_w, padded_h), (0, 0, 0, 0))
    base.paste(img, (pad, pad), img)
    
    alpha = base.split()[-1]
    # Dilation for white stroke
    dilated_alpha = alpha.filter(ImageFilter.MaxFilter(stroke_width * 2 + 1))
    # Gaussian blur for soft but visible drop shadow
    shadow_mask = dilated_alpha.filter(ImageFilter.GaussianBlur(shadow_blur))
    
    canvas = Image.new("RGBA", (padded_w, padded_h), (0, 0, 0, 0))
    
    # 1. Dark drop shadow offset slightly down (opacity 130 ~ 51%)
    shadow_offset_y = max(1, int(round(4 * scale_factor)))
    shadow_layer = Image.new("RGBA", (padded_w, padded_h), (0, 0, 0, 130))
    canvas.paste(shadow_layer, (0, shadow_offset_y), shadow_mask)
    
    # 2. Pure crisp solid white border (#FFFFFF)
    stroke_layer = Image.new("RGBA", (padded_w, padded_h), (255, 255, 255, 255))
    canvas.paste(stroke_layer, (0, 0), dilated_alpha)
    
    # 3. Original image on top
    canvas.paste(base, (0, 0), base)
    
    bbox = canvas.getbbox()
    if bbox:
        canvas = canvas.crop(bbox)
    
    return resize_to_telegram_box(canvas, target_size)


def process_image(
    input_path: str,
    output_path: str,
    shape: str = "fit",           # "fit", "square", "circle", "rounded", "heart"
    do_rembg: bool = False,
    add_stroke: bool = False,
    output_format: str = "WEBP",  # "WEBP" or "PNG"
    target_size: int = 512,       # 512 for regular stickers, 100 for custom_emoji
    exact_square: bool = False    # True for custom_emoji (strictly 100x100)
) -> str:
    """
    Full pipeline to turn any image (JPG, PNG, WEBP, AVIF, HEIC, etc.) into a Telegram sticker or custom emoji.
    """
    if target_size == 100:
        exact_square = True

    with safe_open_image(input_path) as raw_img:
        img = ImageOps.exif_transpose(raw_img)
        img = img.convert("RGBA")
        
        # 1. Background removal if requested
        if do_rembg:
            img = remove_background(img)
        
        # 2. Apply shape
        if shape == "circle":
            img = apply_circle_mask(img, target_size=target_size)
        elif shape == "rounded":
            img = apply_rounded_mask(img, target_size=target_size)
        elif shape == "square":
            img = crop_center_square(img).resize((target_size, target_size), Image.Resampling.LANCZOS)
        elif shape == "heart":
            img = apply_heart_mask(img, target_size=target_size)
        else: # "fit" (default)
            img = resize_to_telegram_box(img, target_size)
        
        # 3. Add stroke & shadow if requested
        if add_stroke:
            img = add_sticker_border_and_shadow(img, target_size=target_size)
        else:
            img = resize_to_telegram_box(img, target_size)

        # 3b. Enforce strict square canvas for custom_emoji (100x100)
        if exact_square:
            img = pad_to_square_canvas(img, target_size)
        else:
            # Ensure dimensions are even (needed for WebM conversion if used)
            w, h = img.size
            even_w = int(round(w / 2) * 2)
            even_h = int(round(h / 2) * 2)
            if (even_w, even_h) != (w, h):
                img = img.resize((even_w, even_h), Image.Resampling.LANCZOS)
            
        # 4. Save
        max_bytes = 256 * 1024 if target_size <= 100 else 512 * 1024
        if output_format.upper() == "PNG":
            img.save(output_path, format="PNG", optimize=True)
        else:
            # WebP optimization
            quality = 95
            while quality >= 30:
                buffer = io.BytesIO()
                img.save(buffer, format="WEBP", quality=quality, method=6)
                if buffer.tell() <= max_bytes:
                    with open(output_path, "wb") as f:
                        f.write(buffer.getvalue())
                    break
                quality -= 10
            else:
                img.save(output_path, format="WEBP", quality=25)
            
    return output_path
