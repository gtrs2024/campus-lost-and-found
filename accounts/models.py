from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.db import models
from django.utils import timezone


def clean_email(email):
    """Store every email the same way, so Ana@x.edu and ana@x.edu are one account."""
    return (email or "").strip().lower()


class Role(models.TextChoices):
    STUDENT = "student", "Student"
    STAFF = "staff", "Staff"
    ADMIN = "admin", "Admin"


class UserManager(BaseUserManager):
    def create_user(self, email, full_name, password=None, role=Role.STUDENT):
        if not clean_email(email):
            raise ValueError("An email address is required.")
        user = self.model(email=email, full_name=full_name, role=role)
        user.set_password(password)  # hashes it; the real password is never stored
        user.save(using=self._db)
        return user

    def create_superuser(self, email, full_name, password=None):
        """Used by "manage.py createsuperuser" to make the first admin."""
        return self.create_user(email, full_name, password, role=Role.ADMIN)

    def get_by_natural_key(self, email):
        """How Django finds the account when someone logs in."""
        return self.get(email=clean_email(email))


class User(AbstractBaseUser):
    """
    A person with an account. They log in with their email.

    "role" is the only thing that decides what someone may do. "Finder" and
    "claimant" are not roles, because one student can be both.
    """

    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=100)
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.STUDENT)
    is_active = models.BooleanField(
        "active",
        default=True,
        help_text="Untick this to block someone from logging in, instead of deleting them.",
    )
    date_joined = models.DateTimeField(default=timezone.now, editable=False)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        constraints = [
            # The database itself refuses any role that isn't in our list.
            models.CheckConstraint(
                condition=models.Q(role__in=[role.value for role in Role]),
                name="user_role_is_valid",
            ),
        ]

    def __str__(self):
        return self.email

    def clean(self):
        super().clean()
        self.email = clean_email(self.email)

    def save(self, *args, **kwargs):
        self.email = clean_email(self.email)
        super().save(*args, **kwargs)

    @property
    def is_desk_staff(self):
        """
        May use the lost and found desk.

        Admins are left out on purpose. They manage users, so they don't need
        the desk. This is "least privilege": give each role only what it needs.
        """
        return self.role == Role.STAFF

    # Django's admin pages ask the next three questions. The answer always
    # comes from the role, so the two can never disagree.
    #
    # Careful: Django's "is_staff" means "may open /admin/". It is NOT our
    # Staff role.
    @property
    def is_staff(self):
        return self.role == Role.ADMIN

    #
    # Admins only get permissions for the "accounts" app (managing users). If we
    # later add items or claims to /admin/, admins still can't open them.
    def has_perm(self, perm, obj=None):
        return self.has_module_perms(perm.split(".")[0])

    def has_module_perms(self, app_label):
        return self.is_active and self.role == Role.ADMIN and app_label == "accounts"
