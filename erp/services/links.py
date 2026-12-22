from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from core.models import Request
from erp.permissions import is_manager, is_team


TERMINAL_REQUEST_STATES = ('CLOSED', 'REJECTED', 'ARCHIVED')


def accepts_new_operations(request):
    return not request.archived and request.status not in TERMINAL_REQUEST_STATES


def require_new_operation(request):
    """Recheck the persisted request under lock, even if it changed after rendering."""
    if not accepts_new_operations(request):
        raise ValidationError(_('Cette demande est clôturée, rejetée ou archivée. Aucune nouvelle opération ne peut être créée.'))


def new_operation_scope(user):
    return request_scope(user, write=True).filter(archived=False).exclude(status__in=TERMINAL_REQUEST_STATES)


def request_scope(user, *, write=False):
    qs = Request.objects.all()
    if not is_team(user):
        return qs.none()
    if is_manager(user):
        return qs
    condition = Q(assigned_to__user=user)
    if not write:
        condition |= Q(informed_members__user=user)
    return qs.filter(condition).distinct()


def require_request(user, request, *, write=True):
    if request is None:
        return
    if not request_scope(user, write=write).filter(pk=request.pk).exists():
        raise PermissionDenied
    if write and (request.status in ('REJECTED', 'ARCHIVED') or request.archived):
        raise ValidationError(_('Cette demande est rejetée ou archivée.'))



def lock_request(user, request, *, allow_closed=False):
    if request is None:
        return None
    request = Request.objects.select_for_update().get(pk=request.pk)
    if not request_scope(user, write=True).filter(pk=request.pk).exists():
        raise PermissionDenied
    if not allow_closed and (request.status in ('REJECTED', 'ARCHIVED') or request.archived):
        raise ValidationError(_('Cette demande est rejetée ou archivée.'))
    return request
