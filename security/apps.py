from django.apps import AppConfig


class SecurityConfig(AppConfig):
    name = "security"

    def ready(self):
        from . import signals  # noqa: F401  (starts listening for logins)
