"""Lock workspace reserved for the ``project_integrations`` profile.

This intentionally does not expose the existing ``lock_views`` URLs.  New
integrations lock actions belong here so their permission policy can evolve
without changing the manager/admin lock portal.
"""

from padword.decorators import group_required

from . import lock_views


def _clone(view):
    """Expose an independently routed lock action for integrations users."""
    return group_required('project_integrations')(view.__wrapped__)


locks_by_project = _clone(lock_views.locks_by_project)
lock_row = _clone(lock_views.lock_row)
lock_search = _clone(lock_views.lock_search)
lock_form = _clone(lock_views.lock_form)
lock_remove = _clone(lock_views.lock_remove)
lock_get_all_passcodes = _clone(lock_views.lock_get_all_passcodes)
lock_remove_code = _clone(lock_views.lock_remove_code)
lock_remove_all_passcodes = _clone(lock_views.lock_remove_all_passcodes)
lock_get_all_cards = _clone(lock_views.lock_get_all_cards)
lock_remove_card = _clone(lock_views.lock_remove_card)
lock_remove_all_cards = _clone(lock_views.lock_remove_all_cards)
lock_get_all_records = _clone(lock_views.lock_get_all_records)
lock_set_action = _clone(lock_views.lock_set_action)
lock_update_params = _clone(lock_views.lock_update_params)
lock_set_group = _clone(lock_views.lock_set_group)
lock_export_csv = _clone(lock_views.lock_export_csv)
lock_export_pdf = _clone(lock_views.lock_export_pdf)
locks_open = _clone(lock_views.locks_open)
