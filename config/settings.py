"""
Settings for the campus lost and found site.

Anything secret, or different on each computer, is read from the ".env" file.
Django's settings reference: https://docs.djangoproject.com/en/5.2/ref/settings/
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def required(name):
    """Read a setting that must exist. Stop with a clear message if it doesn't."""
    value = os.environ.get(name)
    if not value:
        raise ImproperlyConfigured(
            f"{name} is missing. Copy .env.example to .env and fill it in."
        )
    return value


def comma_list(name, default=""):
    """Turn "a, b,c" into ["a", "b", "c"]."""
    return [part.strip() for part in os.environ.get(name, default).split(",") if part.strip()]


# --- Basics -----------------------------------------------------------------

SECRET_KEY = required("SECRET_KEY")

# DEBUG shows detailed error pages. It is off unless .env turns it on, so
# forgetting to set it is the safe mistake.
DEBUG = os.environ.get("DEBUG", "False").lower() == "true"

ALLOWED_HOSTS = comma_list("ALLOWED_HOSTS")

INSTALLED_APPS = [
    "accounts",
    "items",
    "claims",
    "lost",
    "security",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.forms",  # needed by FORM_RENDERER below
]

# Lets templates/django/forms/field.html decide how a form field looks.
FORM_RENDERER = "django.forms.renderers.TemplatesSetting"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "security.middleware.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    # Before the CSRF check, because that one already reads what was sent.
    "security.middleware.UploadSizeMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Every page needs a login unless its view says @login_not_required.
    # If we forget to protect a new page, it stays private instead of public.
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "claims.context.claims",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# --- Database ---------------------------------------------------------------

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": required("DB_NAME"),
        "USER": required("DB_USER"),
        "PASSWORD": required("DB_PASSWORD"),
        "HOST": os.environ.get("DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("DB_PORT", "5432"),
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# --- Accounts and passwords -------------------------------------------------

AUTH_USER_MODEL = "accounts.User"

# Only these email domains can sign up. This checks how the address is spelled,
# not that the person owns it (Phase 1 has no email confirmation).
ALLOWED_EMAIL_DOMAINS = [domain.lower() for domain in comma_list("ALLOWED_EMAIL_DOMAINS")]

# The first hasher is used for new passwords. The second is only a fallback.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ("email", "full_name")},
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "feed"
LOGOUT_REDIRECT_URL = "home"

PASSWORD_RESET_TIMEOUT = 60 * 60  # reset links stop working after 1 hour

# Emails are printed in the terminal instead of being sent.
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = "Campus Lost and Found <no-reply@localhost>"


# --- Claims -----------------------------------------------------------------

# These limits stop people from guessing an item's private details.
CLAIMS_IN_A_ROW = 3  # tries on one item before a wait
CLAIM_WAIT_HOURS = 3  # how long that wait is
CLAIMS_PER_DAY = 10  # for one account, across all items

HANDOVER_CODE_MINUTES = 15
HANDOVER_CODE_WRONG_TRIES = 5


# --- Lost posts -------------------------------------------------------------

LOST_POST_DAYS = 30  # after this, a post moves from the feed to the archive
LOST_POST_AGAIN_DAYS = 7  # "Post again" puts a post at the top this often at most
LOST_POSTS_IN_FEED = 5  # for one account at the same time


# --- Limits and uploads -----------------------------------------------------

# Rate limiting: (how many, minutes). After that many within those minutes,
# the next one has to wait that many minutes.
LIMITS = {
    "login_account": (5, 15),  # wrong passwords for one account, from one address
    "login_address": (30, 15),  # wrong passwords from one address, any account
    "signup": (10, 60),  # new accounts from one address
    "taken_email": (10, 60),  # sign-ups from one address with an email that has an account
    "reset": (3, 60),  # password reset emails to one person
    "chat": (20, 1),  # chat messages from one person
    "found_post": (10, 24 * 60),  # found items posted by one person. Staff can post more
    "direct_chat": (5, 24 * 60),  # "I have this" from one person
    "name": (3, 24 * 60),  # name changes by one person
    "old_password": (5, 15),  # wrong old passwords when changing it
}

PHOTO_UPLOAD_MEGABYTES = 16  # for a whole form: 3 photos of 5 MB, and the text


# --- Backups ----------------------------------------------------------------

BACKUP_KEY = os.environ.get("BACKUP_KEY", "")  # locks and unlocks backup files
BACKUP_DIR = BASE_DIR / "backups"
BACKUPS_TO_KEEP = 7
# Where PostgreSQL's own tools (pg_dump and friends) are.
PG_BIN = Path(os.environ.get("PG_BIN", "/opt/homebrew/opt/postgresql@18/bin"))


# --- Cookies and HTTPS ------------------------------------------------------

SESSION_COOKIE_AGE = 60 * 60 * 8  # log people out after 8 hours

# On a real server (DEBUG off), only ever use encrypted HTTPS connections.
if not DEBUG:
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 60 * 60  # raise this once HTTPS is known to work


# --- Language, time and static files ----------------------------------------

# When something crashes on a real server, write it down where it can be found.
# Django alone only does that while DEBUG is on.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"real_server": {"()": "django.utils.log.RequireDebugFalse"}},
    "handlers": {
        "terminal": {"class": "logging.StreamHandler", "level": "ERROR", "filters": ["real_server"]}
    },
    "loggers": {"django.request": {"handlers": ["terminal"]}},
}

LANGUAGE_CODE = "en-us"
# The campus time zone, so that "today" means today for the people using it.
TIME_ZONE = os.environ.get("TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# Uploaded photos are saved here. There is no web address for this folder on
# purpose: photos are only sent by the "photo" view, which checks who is asking.
MEDIA_ROOT = BASE_DIR / "media"
