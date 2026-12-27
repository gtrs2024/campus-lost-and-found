"""
Backups: one locked file with the whole database and all photos.

The file is encrypted with BACKUP_KEY from .env, because it holds every private
detail. Nothing unlocked is ever written to the disk.
"""

import os
import subprocess
import tarfile
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from secrets import token_hex

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import connection, connections
from django.utils import timezone

from accounts.models import User
from claims.models import Claim, Message
from items.models import Item, Photo
from lost.models import DirectMessage, LostItem, LostPhoto

from .audit import find_tampering

PROOF = [Claim, Message, DirectMessage]  # nobody may change these outside the website


def lock():
    try:
        return Fernet(settings.BACKUP_KEY)
    except ValueError:
        raise CommandError("BACKUP_KEY is missing or wrong in .env. .env.example says how to make one.") from None


def run(tool, *options, database, **kwargs):
    """Run one of PostgreSQL's own tools."""
    login = connection.settings_dict
    command = [
        settings.PG_BIN / tool, "--host", login["HOST"], "--port", str(login["PORT"]),
        "--username", login["USER"], *options, database,
    ]
    # The password goes in the environment. In the command itself, other
    # programs on this computer could see it.
    environment = {**os.environ, "PGPASSWORD": login["PASSWORD"]}
    try:
        return subprocess.run(command, env=environment, capture_output=True, check=True, **kwargs).stdout
    except FileNotFoundError:
        raise CommandError(f"Can't find {tool}. Set PG_BIN in .env to PostgreSQL's bin folder.") from None
    except subprocess.CalledProcessError as error:
        raise CommandError(f"{tool} failed: {error.stderr.decode().strip()}") from None


def saved_backups():
    """Newest first. The date is in the name, so sorting by name works."""
    return sorted(Path(settings.BACKUP_DIR).glob("lostfound-*.backup"), reverse=True)


def make_backup():
    fernet = lock()  # stop now if there is no key
    dump = run("pg_dump", "--format=custom", "--no-owner", "--no-privileges",
               database=connection.settings_dict["NAME"])
    everything = BytesIO()
    with tarfile.open(fileobj=everything, mode="w") as archive:
        entry = tarfile.TarInfo("database.dump")
        entry.size = len(dump)
        archive.addfile(entry, BytesIO(dump))
        photos = Path(settings.MEDIA_ROOT) / "photos"
        if photos.is_dir():
            archive.add(photos, "photos")

    folder = Path(settings.BACKUP_DIR)
    folder.mkdir(mode=0o700, exist_ok=True)
    file = folder / f"lostfound-{timezone.localtime():%Y-%m-%d-%H%M%S}.backup"
    # 0o600 means only your own user account on this computer can open it.
    with os.fdopen(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as output:
        output.write(fernet.encrypt(everything.getvalue()))
    for old in saved_backups()[settings.BACKUPS_TO_KEEP:]:
        old.unlink()
    return file


def unlock(file):
    """Returns the database dump, and the photos as {name: content}."""
    try:
        everything = lock().decrypt(Path(file).read_bytes())
    except FileNotFoundError:
        raise CommandError(f"There is no file {file}.") from None
    except InvalidToken:
        # Encryption also notices if even one letter of the file was changed.
        raise CommandError("Can't unlock this backup. It's damaged, or BACKUP_KEY is a different key.") from None
    with tarfile.open(fileobj=BytesIO(everything)) as archive:
        files = {entry.name: archive.extractfile(entry).read() for entry in archive if entry.isfile()}
    return files.pop("database.dump"), files


def restore_into(name, dump):
    """Put the backup in a NEW database. It never touches an existing one."""
    run("createdb", database=name)
    run("pg_restore", "--no-owner", "--exit-on-error", "--dbname", database=name, input=dump)
    # An older backup doesn't have the newest tables and columns yet. Add them.
    with opened(name) as database:
        call_command("migrate", database=database, interactive=False, verbosity=0)


@contextmanager
def opened(name):
    """Let Django read another database for a moment."""
    connections.settings[name] = {**connection.settings_dict, "NAME": name}
    try:
        yield name
    finally:
        connections[name].close()
        del connections[name]
        del connections.settings[name]


def check_backup(file):
    """
    Really restore a backup into a temporary database, look inside, throw that
    database away. Returns how much was in it, and a list of problems.
    """
    dump, photos = unlock(file)
    temporary = f"restore_check_{token_hex(6)}"
    try:
        restore_into(temporary, dump)
        with opened(temporary) as database:
            wanted = {
                name
                for model in (Photo, LostPhoto)
                for name in model.objects.using(database).values_list("image", flat=True)
            }
            problems = [f"The photo {name} is missing." for name in sorted(wanted - set(photos))]
            problems += find_tampering(PROOF, database)
            counts = {
                model._meta.verbose_name_plural: model.objects.using(database).count()
                for model in (User, Item, Photo, Claim, Message, LostItem, LostPhoto, DirectMessage)
            }
    finally:
        run("dropdb", "--if-exists", database=temporary)
    return counts, problems
