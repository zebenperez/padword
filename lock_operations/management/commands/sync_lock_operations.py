from django.core.management.base import BaseCommand, CommandError

from lock_operations.models import LockOperationsProjectSettings
from lock_operations.services.synchronizer import sync_project


class Command(BaseCommand):
    help = 'Sincroniza en modo lectura el estado TTLock de los proyectos habilitados.'

    def add_arguments(self, parser):
        parser.add_argument('--project-uuid', help='Sincroniza únicamente este proyecto.')

    def handle(self, *args, **options):
        configurations = LockOperationsProjectSettings.objects.filter(enabled=True)
        if options['project_uuid']:
            configurations = configurations.filter(project_uuid=options['project_uuid'])
        if not configurations.exists():
            raise CommandError('No hay proyectos habilitados para sincronizar.')
        for configuration in configurations:
            run = sync_project(configuration)
            self.stdout.write('{}: {}'.format(configuration.project_uuid, run.status))
