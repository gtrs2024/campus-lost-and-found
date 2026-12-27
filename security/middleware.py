from django.conf import settings
from django.shortcuts import render


def accepts_photos(view):
    """Put this on a view that may receive photos. Every other page allows 1 MB."""
    view.max_upload_megabytes = settings.PHOTO_UPLOAD_MEGABYTES
    return view


class UploadSizeMiddleware:
    """
    Refuse an upload that is too big before reading any of it.

    The browser says how much it is going to send. Django never reads more than
    that, so lying about it doesn't help an attacker.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        megabytes = getattr(view, "max_upload_megabytes", 1)
        try:
            size = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            size = 0  # nonsense such as "abc". Django then reads nothing at all
        if size > megabytes * 1024 * 1024:
            return render(request, "413.html", {"megabytes": megabytes}, status=413)
        return None


# "Only use scripts, styles and pictures from our own site." We already show what
# people type as text, never as code. If we ever forget that somewhere, the
# browser still refuses to run it. Two layers: defence in depth.
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'none'",  # nothing is allowed, except:
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self'",
        "connect-src 'self'",  # chat.js asks our site for new messages
        "form-action 'self'",  # forms can't send what you type to another site
        "base-uri 'none'",
        "frame-ancestors 'none'",
    ]
)


class ContentSecurityPolicyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # Django's own error pages, shown only while building the site, need inline styles.
        if not (settings.DEBUG and response.status_code in (404, 500)):
            response["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        return response
