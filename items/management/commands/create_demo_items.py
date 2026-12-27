from datetime import timedelta
from io import BytesIO

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from PIL import Image, ImageDraw

from accounts.models import User
from items.models import Category, Item, PrivateDetails
from lost.models import LostItem

INK, PALE = "#1d2b4f", "#e3ddd0"


def draw_umbrella(draw):
    draw.pieslice((120, 90, 520, 490), 180, 360, fill="#22252b")
    draw.line((320, 80, 320, 420), fill="#22252b", width=10)
    draw.arc((270, 385, 325, 440), 0, 180, fill="#8a5a33", width=12)


def draw_bottle(draw):
    draw.rounded_rectangle((250, 150, 390, 430), 24, fill="#2c7a7b")
    draw.rounded_rectangle((280, 90, 360, 155), 10, fill=INK)


def draw_keys(draw):
    draw.ellipse((170, 170, 290, 290), outline="#b08a2e", width=22)
    draw.rectangle((285, 220, 480, 242), fill="#b08a2e")
    draw.rectangle((420, 240, 440, 285), fill="#b08a2e")
    draw.rectangle((460, 240, 480, 275), fill="#b08a2e")


def draw_calculator(draw):
    draw.rounded_rectangle((220, 70, 420, 420), 16, fill="#22252b")
    draw.rectangle((240, 95, 400, 155), fill="#a9c2a0")
    for row in range(4):
        for column in range(4):
            x, y = 243 + column * 41, 180 + row * 56
            draw.rounded_rectangle((x, y, x + 32, y + 38), 5, fill="#8a97ad")


def draw_scarf(draw):
    draw.rectangle((180, 120, 460, 190), fill="#a3201a")
    draw.rectangle((200, 180, 270, 410), fill="#a3201a")
    for x in (190, 300, 410):
        draw.rectangle((x, 120, x + 18, 190), fill="#ffffff")


# finder, title, category, place, days ago, caption, private details, drawing
SAMPLES = [
    ("staff", "Black umbrella", Category.CLOTHING, "Main library", 2,
     "Black umbrella with a long stick. Looks old, with a curved wooden handle.",
     "Initials R.K. scratched under the handle. One bent rib.", draw_umbrella),
    ("staff", "Bunch of keys", Category.KEYS, "Sports hall", 5,
     "Three keys on a plain metal ring.",
     "The smallest key has a dab of red nail polish.", draw_keys),
    ("student", "Teal water bottle", Category.OTHER, "Canteen", 1,
     "Metal bottle with a dark lid. A few scratches near the bottom.",
     "Sticker of a cat on the base.", draw_bottle),
    ("student", "Maths notebook", Category.BOOKS, "Room 204", 9,
     "Blue spiral notebook, about half full.",
     "The last page has a drawing of a rocket.", None),
]


# owner, title, category, place, days ago, caption, drawing
LOST_SAMPLES = [
    ("student2", "Casio calculator", Category.ELECTRONICS, "Canteen", 0,
     "Black Casio with a scratched cover and a blue sticker on the back.", draw_calculator),
    ("student", "Red scarf", Category.CLOTHING, "Bus stop", 3,
     "Soft red scarf with white stripes, a bit worn at one end.", draw_scarf),
    ("student2", "Grey pencil case", Category.BOOKS, "Lecture hall 2", 40,  # old, so in the archive
     "Grey cloth pencil case with a broken zip.", None),
]


def save_drawing(drawing, make):
    if drawing:
        picture = Image.new("RGB", (640, 480), PALE)
        drawing(ImageDraw.Draw(picture))
        data = BytesIO()
        picture.save(data, "PNG")
        make(image=ContentFile(data.getvalue(), "photo.png"))


def demo_user(name):
    user = User.objects.filter(email__startswith=f"demo.{name}@").first()
    if user is None:
        raise CommandError("Run create_demo_users first.")
    return user


class Command(BaseCommand):
    help = "Create a few made-up posts to practise with. Run create_demo_users first."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Sample items are only allowed when DEBUG=True.")

        for role, title, category, place, days, caption, private, drawing in SAMPLES:
            finder = demo_user(role)
            if Item.objects.visible().filter(finder=finder, title=title).exists():
                continue
            item = Item.objects.create(
                finder=finder, title=title, category=category, location=place, caption=caption,
                found_on=timezone.localdate() - timedelta(days=days),
            )
            PrivateDetails.objects.create(item=item, text=private)
            save_drawing(drawing, item.photos.create)
            self.stdout.write(f"Posted: {title}")

        for name, title, category, place, days, caption, drawing in LOST_SAMPLES:
            owner = demo_user(name)
            if LostItem.objects.active().filter(owner=owner, title=title).exists():
                continue
            ago = timedelta(days=days)
            post = LostItem.objects.create(
                owner=owner, title=title, category=category, location=place, caption=caption,
                lost_on=timezone.localdate() - ago, posted_at=timezone.now() - ago,
            )
            save_drawing(drawing, post.photos.create)
            self.stdout.write(f"Posted as lost: {title}")
        self.stdout.write(self.style.SUCCESS("Sample items are ready."))
