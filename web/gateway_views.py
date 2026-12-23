import logging

from django.shortcuts import render

from padword.commons import get_or_none, show_exc
from padword.decorators import group_required

from .models import Project
from .ttlock import TTlockAPIError

logger = logging.getLogger(__name__)


def _render_gateways(request, project_id, template_name, **context):
    try:
        project = get_or_none(Project, project_id)
        context.update(project=project, gateway_list=project.gateway_list())
        return render(request, template_name, context)
    except Exception as exc:
        if isinstance(exc, TTlockAPIError) and str(exc.error_code) == '10004':
            logger.warning("TTLock rejected access for project %s (10004)", project_id)
            return render(request, 'web/gateways/token-error.html', {'project': project}, status=502)
        return render(request, 'error_exception.html', {'exc': show_exc(exc)})


@group_required("admins", "project_manager", "project_integrations")
def gateways_by_project(request, project_id):
    return _render_gateways(request, project_id, 'web/gateways/gateways.html')


@group_required("projects")
def gateways_by_project2(request):
    return _render_gateways(
        request, getattr(request, 'project_id', None), 'web/gateways-by-project/gateways.html', active='gateways',
    )
