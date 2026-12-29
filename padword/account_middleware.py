from django.http import HttpResponseForbidden

from padword.project_access import is_guest_only_account
from web.models import ProjectUser


class GuestAccountMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and user.username.casefold().startswith('guest_'):
            if not is_guest_only_account(user) or ProjectUser.objects.filter(username=user.username).exists():
                return HttpResponseForbidden('Guest account unavailable.')
        return self.get_response(request)
