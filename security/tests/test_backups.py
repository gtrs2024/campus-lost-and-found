"""Backups: locked, complete, and able to come back."""

import tempfile
from io import StringIO
from pathlib import Path
from secrets import token_hex
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import TransactionTestCase, override_settings

from accounts.models import User
from claims import actions
from claims.models import Claim
from items.models import Item, Photo, PrivateDetails
from items.tests.base import SECRET, ItemTestCase, make_photo
from lost.models import LostPhoto
from lost.tests.base import LostTestCase
from security.backups import make_backup, opened, run, saved_backups


class AndTemporary(frozenset):
    """Django's tests only allow known databases. Allow our temporary ones too."""

    def __contains__(self, name):
        return super().__contains__(name) or name.startswith(("restore_check_", "restored_"))


class BackupTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.databases = AndTemporary(cls.databases)

    def setUp(self):
        for name in ("BACKUP_DIR", "MEDIA_ROOT"):
            folder = tempfile.TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            self.enterContext(override_settings(**{name: Path(folder.name)}))
        self.enterContext(override_settings(BACKUP_KEY=Fernet.generate_key().decode()))
        finder = User.objects.create_user("finder@college.edu", "Finder", None)
        owner = User.objects.create_user("owner@college.edu", "Owner", None)
        self.item = ItemTestCase.make_item(finder, "Black umbrella")
        self.photo = Photo.objects.create(item=self.item, image=make_photo())
        actions.make_claim(owner, self.item, "My answer", "Library")

    def check(self, *args):
        out = StringIO()
        call_command("check_backup", *args, stdout=out)
        return out.getvalue()

    def database_names(self):
        with connection.cursor() as database:
            database.execute("SELECT datname FROM pg_database")
            return {name for (name,) in database.fetchall()}

    def test_a_backup_works_and_checking_it_leaves_nothing_behind(self):
        make_backup()
        mine = token_hex(6)  # so other tests running right now don't confuse this one
        with patch("security.backups.token_hex", return_value=mine):
            result = self.check()
        self.assertIn("2 users, 1 items, 1 photos, 1 claims, 0 messages", result)
        self.assertIn("This backup works", result)
        self.assertNotIn(f"restore_check_{mine}", self.database_names())

    def test_nothing_in_the_file_can_be_read(self):
        content = make_backup().read_bytes()
        # Short words like "PNG" could appear in scrambled text by chance, so look for longer ones.
        for readable in (SECRET.encode(), b"finder@college.edu", b"My answer", b"\x89PNG", b"database.dump"):
            self.assertNotIn(readable, content)

    def test_only_this_computer_user_can_open_the_file(self):
        self.assertEqual(make_backup().stat().st_mode & 0o777, 0o600)

    def test_a_damaged_file_or_the_wrong_key_is_noticed(self):
        file = make_backup()
        with override_settings(BACKUP_KEY=Fernet.generate_key().decode()):
            with self.assertRaisesMessage(CommandError, "Can't unlock"):
                self.check()
        content = bytearray(file.read_bytes())
        content[500] = ord("A") if content[500] != ord("A") else ord("B")
        file.write_bytes(content)
        with self.assertRaisesMessage(CommandError, "Can't unlock"):
            self.check()

    def test_no_backup_without_a_key(self):
        for key in ("", "change-me"):
            with override_settings(BACKUP_KEY=key), self.assertRaisesMessage(CommandError, "BACKUP_KEY"):
                make_backup()
        self.assertEqual(saved_backups(), [])

    def test_a_missing_photo_or_tampering_is_noticed(self):
        with connection.cursor() as database:
            database.execute("UPDATE claims_claim SET answer = 'Changed'")
        Path(self.photo.image.path).unlink()
        make_backup()
        with self.assertRaises(CommandError) as problem:
            self.check()
        self.assertIn("photo", str(problem.exception))
        self.assertIn("was changed without the website", str(problem.exception))

    def test_only_the_newest_seven_are_kept(self):
        folder = Path(settings.BACKUP_DIR)
        for day in range(1, 10):
            (folder / f"lostfound-2020-01-{day:02d}-120000.backup").write_bytes(b"old")
        (folder / "my-notes.txt").write_text("Not a backup")
        newest = make_backup()
        kept = saved_backups()
        self.assertEqual((len(kept), kept[0]), (7, newest))
        self.assertEqual(kept[-1].name, "lostfound-2020-01-04-120000.backup")
        self.assertTrue((folder / "my-notes.txt").exists())

    def test_everything_comes_back_after_a_disaster(self):
        file, photo = make_backup(), Path(self.photo.image.path)
        picture = photo.read_bytes()
        photo.unlink()
        name = f"restored_{token_hex(6)}"
        self.addCleanup(run, "dropdb", "--if-exists", database=name)
        call_command("restore_backup", str(file), name, stdout=StringIO())

        self.assertEqual(photo.read_bytes(), picture)
        with opened(name) as database:
            self.assertEqual(Item.objects.using(database).get().title, "Black umbrella")
            self.assertEqual(PrivateDetails.objects.using(database).get().text, SECRET)
            self.assertEqual(Claim.objects.using(database).get().answer, "My answer")

    def test_a_backup_from_before_the_lost_posts_still_works(self):
        """Older backups miss the newest tables and columns. They get added."""
        def migrate(app, *to):
            call_command("migrate", app, *to, verbosity=0, interactive=False)

        for app in ("security", "claims", "items"):
            self.addCleanup(migrate, app)
        migrate("security", "0001")
        migrate("lost", "zero")
        migrate("claims", "0001")
        migrate("items", "0002")
        self.assertNotIn("lost_lostitem", connection.introspection.table_names())
        make_backup()
        for app in ("items", "claims", "lost", "security"):
            migrate(app)
        self.assertIn("This backup works", self.check())

    def test_lost_posts_are_in_the_backup(self):
        lost = LostTestCase.make_lost(User.objects.get(email="owner@college.edu"))
        photo = LostPhoto.objects.create(lost_item=lost, image=make_photo())
        first = make_backup()
        self.assertIn("1 lost items, 1 lost photos", self.check())
        first.unlink()  # two backups made in the same second would have the same name
        Path(photo.image.path).unlink()
        make_backup()
        with self.assertRaisesMessage(CommandError, "is missing"):
            self.check()

    def test_restoring_never_overwrites_the_current_database(self):
        file = make_backup()
        with self.assertRaisesMessage(CommandError, "already exists"):
            call_command("restore_backup", str(file), connection.settings_dict["NAME"], stdout=StringIO())
        self.assertEqual(Item.objects.count(), 1)
