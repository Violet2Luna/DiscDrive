"""Server-side preview helpers: JPEG XL conversion."""

from __future__ import annotations

import io
import logging

from discdrive.errors import BadRequest, DiscDriveError

logger = logging.getLogger("discdrive.previews")


def convert_jxl_to_jpeg(data: bytes, *, quality: int = 88) -> bytes:
    """Decode a JPEG XL image and encode it as JPEG for browsers without JXL."""
    try:
        import pillow_jxl  # noqa: F401 - registers the Pillow JXL plugin
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise DiscDriveError(
            "JPEG XL preview conversion is not available on this server",
            status_code=501,
        ) from exc

    try:
        with Image.open(io.BytesIO(data)) as image:
            if (image.format or "").upper() != "JXL":
                raise BadRequest("The file is not a JPEG XL image")
            image.load()
            image = ImageOps.exif_transpose(image)
            if image.mode in {"RGBA", "LA"} or (
                image.mode == "P" and "transparency" in image.info
            ):
                rgba = image.convert("RGBA")
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.getchannel("A"))
                image = background
            elif image.mode != "RGB":
                image = image.convert("RGB")
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=quality, optimize=True)
            return output.getvalue()
    except BadRequest:
        raise
    except Exception as exc:
        logger.warning("Could not convert JPEG XL preview: %s", exc)
        raise BadRequest("Could not convert this JPEG XL image") from exc
