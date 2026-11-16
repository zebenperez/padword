from django.http import Http404
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .models import GuestAccessLink


@require_GET
@never_cache
def guest_access_short(request, code, project_slug=None):
    """Resolve a short guest link without exposing arbitrary redirects."""
    link = GuestAccessLink.objects.select_related('guest').filter(code=code).first()
    if link is None or not link.is_active:
        # Do not reveal whether a credential existed, expired, or was revoked.
        raise Http404('Access link not available')

    guest = link.guest
    # The destination views retain the authoritative booking validation.  This
    # check prevents forwarding a revoked/deleted guest even for a still-live
    # token.
    if guest.deleted != 0:
        raise Http404('Access link not available')

    GuestAccessLink.objects.filter(pk=link.pk).update(last_used_at=timezone.now())
    if link.target == GuestAccessLink.Target.LEGACY:
        return redirect('guest-access-auto', guest_uuid=guest.UUID)
    if link.target == GuestAccessLink.Target.PROJECT_PWA:
        return redirect(
            'project-pwa-project-access-auto',
            project_uuid=guest.project_id,
            guest_uuid=guest.UUID,
        )
    raise Http404('Access link not available')
