"""将用户主动选择的图片裁成不含元数据的小尺寸头像。"""

from io import BytesIO

from PIL import Image, ImageOps

from app.core.errors import ServiceError
from app.integrations.receipt_image import jpeg_image_data_url, verified_image_bytes

MAX_AVATAR_BYTES = 640 * 1024
MAX_AVATAR_DATA_LENGTH = ((MAX_AVATAR_BYTES + 2) // 3) * 4 + len("data:image/jpeg;base64,")


def prepare_profile_avatar(data_url: str) -> str:
    try:
        raw = verified_image_bytes(data_url, max_bytes=MAX_AVATAR_BYTES, max_pixels=16_000_000)
        with Image.open(BytesIO(raw)) as source:
            image = ImageOps.fit(ImageOps.exif_transpose(source), (160, 160))
            return jpeg_image_data_url(image, quality=84)
    except (ValueError, OSError, Image.DecompressionBombError):
        raise ServiceError(422, "请选择不超过 640 KB 的 JPG、PNG 或 WebP 静态图片") from None
