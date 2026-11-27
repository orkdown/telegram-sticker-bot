import os
import zipfile
from pathlib import Path
from typing import List, Tuple

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".avif", ".avifs", ".heic", ".bmp", ".tiff", ".tif"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".gif", ".avi", ".mkv"}
SUPPORTED_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS


def extract_media_from_zip(
    zip_path: str,
    dest_dir: str,
    max_files: int = 50,
    max_uncompressed_bytes: int = 100 * 1024 * 1024
) -> List[Tuple[str, str, str]]:
    """
    Safely extracts supported image/video files from a ZIP archive into dest_dir.
    Protects against Zip Slip (path traversal) and Zip Bombs (size/count limits).

    Returns a list of tuples: (extracted_file_path, media_kind, original_filename)
    where media_kind is "image" or "video".
    """
    dest = Path(dest_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    results: List[Tuple[str, str, str]] = []
    total_size = 0

    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue

            # Ignore macOS metadata and hidden files
            normalized_name = info.filename.replace("\\", "/")
            if "__MACOSX/" in normalized_name or os.path.basename(normalized_name).startswith("."):
                continue

            # Zip Slip / path traversal check
            base_name = os.path.basename(normalized_name)
            if not base_name or ".." in Path(normalized_name).parts:
                continue

            ext = os.path.splitext(base_name)[1].lower()
            if ext not in SUPPORTED_EXTENSIONS:
                continue

            # Zip bomb guard
            if info.file_size <= 0 or info.file_size > 20 * 1024 * 1024:
                continue
            total_size += info.file_size
            if total_size > max_uncompressed_bytes:
                break

            # Flatten into dest_dir with unique index prefix to avoid name collisions
            safe_name = f"{len(results):03d}_{base_name}"
            target_path = (dest / safe_name).resolve()
            if not str(target_path).startswith(str(dest)):
                continue

            with zf.open(info, "r") as src, open(target_path, "wb") as dst:
                dst.write(src.read())

            media_kind = "video" if ext in VIDEO_EXTENSIONS else "image"
            results.append((str(target_path), media_kind, base_name))

            if len(results) >= max_files:
                break

    return results
