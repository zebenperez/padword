from django.core.management.base import BaseCommand, CommandError

from lock_operations.models import LockOperationsProjectSettings
from web.models import Menu, Project, ProjectUser, ProjectUserMenu


MENU_CODE = 'lock_operations'
MENU_NAME = '{"ES": "Operaciones de cerraduras", "EN": "Lock operations"}'
MENU_URL = '/lock-operations/'
MENU_ICON = 'fa-bell'


class Command(BaseCommand):
    help = 'Habilita Operaciones de cerraduras para un proyecto y registra su menú.'

    def add_arguments(self, parser):
        parser.add_argument('--project-uuid', required=True)
        parser.add_argument('--battery-threshold', type=int, default=20)
        parser.add_argument('--sync-interval', type=int, default=15)

    def handle(self, *args, **options):
        project_uuid = options['project_uuid']
        if not Project.objects.filter(uuid=project_uuid).exists():
            raise CommandError('No existe ningún proyecto con ese UUID.')
        if not 0 <= options['battery_threshold'] <= 100:
            raise CommandError('battery-threshold debe estar entre 0 y 100.')
        if options['sync_interval'] <= 0:
            raise CommandError('sync-interval debe ser mayor que cero.')

        configuration, _ = LockOperationsProjectSettings.objects.update_or_create(
            project_uuid=project_uuid,
            defaults={
                'enabled': True,
                'battery_low_threshold': options['battery_threshold'],
                'sync_interval_minutes': options['sync_interval'],
            },
        )
        menu = Menu.objects.filter(code=MENU_CODE).first()
        if menu is None:
            menu = Menu.objects.create(
                code=MENU_CODE, name=MENU_NAME, url=MENU_URL,
                ico=MENU_ICON, promo=False,
            )
        else:
            menu.name = MENU_NAME
            menu.url = MENU_URL
            menu.ico = MENU_ICON
            menu.promo = False
            menu.save(update_fields=['name', 'url', 'ico', 'promo'])

        project_users = ProjectUser.objects.filter(project_uuid=project_uuid)
        linked_users = 0
        for project_user in project_users:
            if project_user.menus_mod.exists():
                next_order = (project_user.menus_mod.order_by('-order').first().order or 0) + 1
                ProjectUserMenu.objects.get_or_create(
                    project_user=project_user,
                    menu=menu,
                    defaults={'order': next_order},
                )
            else:
                codes = [code for code in project_user.menus.split(';') if code]
                if MENU_CODE not in codes:
                    project_user.menus = ';'.join(codes + [MENU_CODE])
                    project_user.save(update_fields=['menus'])
            linked_users += 1

        self.stdout.write(self.style.SUCCESS(
            'Operaciones de cerraduras habilitadas para {} ({} usuario(s) con acceso).'.format(
                configuration.project_uuid, linked_users
            )
        ))
