"""Uploading and viewing photos."""

from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from items.models import Item
from items.photos import MAX_MEGABYTES

from .base import ItemTestCase, make_photo


class PhotoTests(ItemTestCase):
    def upload(self, *photos):
        """Post an item with these photos. Return the photos that were saved."""
        before = Item.objects.count()
        response = self.post(self.other, "item_create", data=self.form_data(photos=photos))
        self.errors = response.context["form"].errors if response.context else {}
        return list(Item.objects.first().photos.all()) if Item.objects.count() > before else []

    def test_real_photos_are_saved_and_shown_with_the_right_type(self):
        for kind, ending, content_type in (
            ("JPEG", ".jpg", "image/jpeg"),
            ("MPO", ".jpg", "image/jpeg"),
            ("PNG", ".png", "image/png"),
            ("WEBP", ".webp", "image/webp"),
        ):
            with self.subTest(kind=kind):
                [photo] = self.upload(make_photo(kind))
                self.assertEqual(Path(photo.image.name).suffix, ending)
                response = self.get(self.finder, "photo", photo.pk)
                self.assertEqual(response["Content-Type"], content_type)
                self.assertEqual(response["X-Content-Type-Options"], "nosniff")
                picture = Image.open(BytesIO(b"".join(response.streaming_content)))
                self.assertEqual(picture.size, (40, 30))

    def test_fake_photos_are_refused(self):
        for name, content in (
            ("umbrella.jpg", b"#!/bin/sh\necho hacked"),
            ("umbrella.png", b"<script>alert(1)</script>"),
            ("umbrella.svg", b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>"),
            ("umbrella.png", b""),
        ):
            with self.subTest(name=name, content=content[:10]):
                self.assertEqual(self.upload(SimpleUploadedFile(name, content, "image/png")), [])
                self.assertIn("photos", self.errors)

    def test_other_image_types_are_refused(self):
        for kind in ("GIF", "BMP", "TIFF"):
            with self.subTest(kind=kind):
                self.assertEqual(self.upload(make_photo(kind, "photo.png")), [])
                self.assertIn("photos", self.errors)

    def test_photos_that_are_too_big_are_refused(self):
        real = make_photo().read()
        limit = MAX_MEGABYTES * 1024 * 1024
        exactly = SimpleUploadedFile("ok.png", real.ljust(limit, b"\0"))
        too_big = SimpleUploadedFile("big.png", real.ljust(limit + 1, b"\0"))
        self.assertEqual(len(self.upload(exactly)), 1)
        self.assertEqual(self.upload(too_big), [])
        self.assertIn("bigger than 5 MB", str(self.errors))

    def phone_photo(self, kind="JPEG", size=(80, 40), turned=1):
        """A photo with a hidden GPS location, like phones make."""
        exif = Image.Exif()
        exif[0x0110] = "RavisPhone 15"  # the phone's model
        exif[0x0112] = turned  # 6 means "turn me a quarter when showing"
        exif.get_ifd(0x8825).update({1: "N", 2: (18.0, 31.0, 12.0), 3: "E", 4: (73.0, 51.0, 24.0)})
        data = BytesIO()
        extra = {"comment": b"hidden note"} if kind == "JPEG" else {}
        Image.new("RGB", size, "teal").save(data, kind, exif=exif, **extra)
        return SimpleUploadedFile("me.jpg", data.getvalue() + b"<script>hidden</script>")

    def test_hidden_location_and_other_extras_are_removed(self):
        for kind in ("JPEG", "PNG", "WEBP"):
            with self.subTest(kind=kind):
                upload = self.phone_photo(kind)
                self.assertTrue(Image.open(upload).getexif().get_ifd(0x8825))  # it was there
                upload.seek(0)
                [photo] = self.upload(upload)
                saved = Path(photo.image.path).read_bytes()
                self.assertEqual(dict(Image.open(BytesIO(saved)).getexif()), {})
                for hidden in (b"RavisPhone", b"Exif", b"hidden note", b"<script>"):
                    self.assertNotIn(hidden, saved)

    def test_sideways_phone_photos_still_come_out_upright(self):
        [photo] = self.upload(self.phone_photo(size=(80, 40), turned=6))
        self.assertEqual(Image.open(photo.image.path).size, (40, 80))

    def test_pictures_with_too_many_pixels_are_refused(self):
        data = BytesIO()
        Image.new("1", (10_000, 5_001)).save(data, "PNG")  # a tiny file, but 50 megapixels
        self.assertLess(len(data.getvalue()), 50_000)
        self.assertEqual(self.upload(SimpleUploadedFile("bomb.png", data.getvalue())), [])
        self.assertIn("too many pixels", str(self.errors))

    def test_large_photos_are_made_smaller(self):
        [photo] = self.upload(make_photo("JPEG", size=(4000, 3000)))
        self.assertEqual(Image.open(photo.image.path).size, (1600, 1200))

    def test_see_through_pictures_stay_see_through(self):
        data = BytesIO()
        Image.new("RGBA", (40, 30), (0, 128, 128, 0)).save(data, "PNG")
        [photo] = self.upload(SimpleUploadedFile("logo.png", data.getvalue()))
        self.assertEqual(Image.open(photo.image.path).getpixel((5, 5))[3], 0)

    def test_a_post_can_have_three_photos_but_not_four(self):
        self.assertEqual(len(self.upload(*[make_photo() for _ in range(3)])), 3)
        self.assertEqual(self.upload(*[make_photo() for _ in range(4)]), [])

    def test_uploaded_file_name_is_never_used(self):
        for name in ("ravi_house.png", "../../settings.py", "virus.php"):
            with self.subTest(name=name):
                [photo] = self.upload(make_photo("PNG", name))
                self.assertRegex(photo.image.name, r"^photos/[0-9a-f]{32}\.png$")
                self.assertTrue(Path(photo.image.path).is_relative_to(settings.MEDIA_ROOT))

    def test_photo_files_have_no_public_address(self):
        photo = self.add_photo(self.item)
        self.client.force_login(self.finder)
        for address in (f"/media/{photo.image.name}", f"/{photo.image.name}"):
            with self.subTest(address=address):
                self.assertEqual(self.client.get(address).status_code, 404)

    def test_editing_can_swap_photos_but_not_go_over_three(self):
        old = [self.add_photo(self.item) for _ in range(3)]
        file = Path(old[0].image.path)

        response = self.post(
            self.finder, "item_edit", self.item.pk, data=self.form_data(photos=[make_photo()])
        )
        self.assertIn("photos", response.context["form"].errors)

        with self.captureOnCommitCallbacks(execute=True):
            self.post(
                self.finder, "item_edit", self.item.pk,
                data=self.form_data(photos=[make_photo()], remove_photos=[old[0].pk]),
            )
        self.assertEqual(self.item.photos.count(), 3)
        self.assertFalse(self.item.photos.filter(pk=old[0].pk).exists())
        self.assertFalse(file.exists())  # the file is gone too, not just the record

    def test_a_missing_file_does_not_crash_the_site(self):
        photo = self.add_photo(self.item)
        Path(photo.image.path).unlink()
        self.assertEqual(self.get(self.finder, "photo", photo.pk).status_code, 404)
