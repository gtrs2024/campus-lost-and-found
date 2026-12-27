"""Safety checks for uploaded photos."""

from io import BytesIO

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageOps

MAX_PHOTOS = 3
MAX_MEGABYTES = 5
MAX_MEGAPIXELS = 50  # a small file can unpack into a picture that fills the memory
LONGEST_SIDE = 1600  # pixels we keep, which is plenty for a web page

# What Pillow calls each type -> (the file ending, the type we save it as).
# (MPO is the kind of JPEG that some phones make.)
TYPES = {
    "JPEG": (".jpg", "JPEG"),
    "MPO": (".jpg", "JPEG"),
    "PNG": (".png", "PNG"),
    "WEBP": (".webp", "WEBP"),
}

# The type we tell browsers when we send a photo back.
CONTENT_TYPES = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


def clean_photo(upload):
    """
    Check a photo and return a clean copy. The original file is never saved.

    The file's name and the type the browser claims can both lie, so we ignore
    them and let Pillow look inside. The file is only read, never run.
    """
    if upload.size > MAX_MEGABYTES * 1024 * 1024:
        raise ValidationError(f"“{upload.name}” is bigger than {MAX_MEGABYTES} MB.")

    try:
        # "formats" stops Pillow from trying its dozens of other file readers.
        # Less code touching a stranger's file means fewer bugs to attack.
        # This only reads the first part of the file, not the whole picture.
        image = Image.open(upload, formats=["JPEG", "PNG", "WEBP"])
        ending, kind = TYPES[image.format]
        too_many_pixels = image.width * image.height > MAX_MEGAPIXELS * 1_000_000
        if not too_many_pixels:
            data = copy_pixels(image, kind)
    except Exception:  # Pillow raises many kinds of error for broken files
        raise ValidationError(f"“{upload.name}” isn't a JPEG, PNG or WebP photo.") from None

    if too_many_pixels:
        raise ValidationError(
            f"“{upload.name}” has too many pixels. The most is {MAX_MEGAPIXELS} megapixels."
        )
    return ContentFile(data, name=f"photo{ending}")


def copy_pixels(image, kind):
    """
    Copy only what you can see onto a new, empty picture.

    Everything else stays behind: the GPS location, the phone's model, the time,
    comments, and most things someone could hide in the file.
    """
    image = ImageOps.exif_transpose(image)  # turn it the right way up first
    image.thumbnail((LONGEST_SIDE, LONGEST_SIDE))
    see_through = kind != "JPEG" and image.has_transparency_data
    image = image.convert("RGBA" if see_through else "RGB")
    clean = Image.new(image.mode, image.size)
    clean.paste(image)
    data = BytesIO()
    clean.save(data, kind, quality=85)
    return data.getvalue()
