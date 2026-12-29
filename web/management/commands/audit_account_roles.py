from collections import Counter
from datetime import date, datetime, time
import json

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from bookings.models import GuestUser
from web.models import ProjectUser


class Command(BaseCommand):
    help = 'Report guest/management role conflicts and recent project accounts without modifying records.'

    def add_arguments(self, parser):
        parser.add_argument('--since', required=True, type=date.fromisoformat, help='Date in YYYY-MM-DD format.')

    def handle(self, *args, **options):
        since = datetime.combine(options['since'], time.min)
        if settings.USE_TZ:
            since = timezone.make_aware(since)

        guest_links = Counter(GuestUser.objects.order_by().values_list('username', flat=True).iterator())
        memberships = Counter(
            username for username, _ in ProjectUser.objects.order_by().values_list('username', 'project_uuid')
            .distinct().iterator()
        )
        users = User.objects.filter(
            Q(username__istartswith='guest_') | Q(groups__name__in=['guests', 'projects']) |
            Q(date_joined__gte=since) | Q(username__in=GuestUser.objects.values('username')),
        ).distinct().prefetch_related('groups', 'user_permissions').order_by('pk')
        counts = Counter()
        for user in users:
            groups = {group.name for group in user.groups.all()}
            projects = memberships[user.username]
            is_reserved = user.username.casefold().startswith('guest_')
            has_guest_role = is_reserved or guest_links[user.username] > 0 or 'guests' in groups
            reasons = []
            if has_guest_role and (
                groups != {'guests'} or user.is_staff or user.is_superuser or user.user_permissions.all() or projects
            ):
                reasons.append('guest_management_conflict')
            if has_guest_role and guest_links[user.username] > 1:
                reasons.append('multiple_guest_links')
            if 'projects' in groups and user.date_joined >= since:
                reasons.append('recent_project_account')
            if projects and 'projects' in groups and not user.has_usable_password() and not has_guest_role:
                reasons.append('project_account_without_password')
            if not reasons:
                continue
            counts.update(reasons)
            self.stdout.write(json.dumps({
                'user_id': user.pk,
                'guest_username': user.username if is_reserved and user.username[6:].isdecimal() else None,
                'created_at': user.date_joined.isoformat(),
                'active': user.is_active,
                'groups': sorted(groups),
                'project_count': projects,
                'guest_link_count': guest_links[user.username],
                'reasons': reasons,
            }))
        self.stdout.write(json.dumps({'counts': dict(counts)}))
