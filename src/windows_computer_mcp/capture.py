import io
from PIL import Image
from .models import ImageResult


def bounded_image(image: Image.Image, metadata: dict | None = None) -> ImageResult:
    original = image.size
    image = image.convert('RGB')
    image.thumbnail((1920, 1920))
    while True:
        buffer = io.BytesIO()
        image.save(buffer, format='PNG')
        if buffer.tell() <= 2 * 1024 * 1024:
            break
        image = image.resize((max(1, image.width * 3 // 4), max(1, image.height * 3 // 4)))
    details = dict(metadata or {}, original_width=original[0], original_height=original[1],
                   width=image.width, height=image.height,
                   scale_x=image.width / original[0], scale_y=image.height / original[1])
    return ImageResult(buffer.getvalue(), 'image/png', details)
