"""One rule for planning, decisions, the matrix and reminders.

Use the canonical inventory name, never the viewer's UI language. Recognise
office/storage furniture conservatively: a safety cabinet, a workstation
or a device merely described as "desktop" is still in scope.
"""
from django.db.models import Q
from erp.models import EquipmentAuthorization, PlanningResource

_OFFICE = (
    r'^\s*('
    r'(desk|office desk|bureaux?( de travail| administratif| en bois)?|مكتب|مكاتب)(\s*[-–—#]?\s*[0-9]+)?'
    r'|(wall cabinet|tall cabinet|cabinet|filing cabinet|laboratory mobile base cabinets?|laboratory chemical storage cabinet|storage cabinet|'
    r'armoires?( de rangement| de bureau| murale| de stockage| métallique| en bois| vitrée)?|خزانة( تخزين| مكتبية)?|خزائن)'
    r'(\s*[-–—#]\s*.+|\s+[0-9]+|\s+with glass doors)?'
    r'|((mfp |multifunction )?printer|imprimantes?|طابعة|طابعات)(\s+[^3\s-].*|\s*[-–—].*)?'
    r')\s*$'
)

SCIENTIFIC = Q(kind=PlanningResource.Kind.EQUIPMENT) & ~Q(name__iregex=_OFFICE)


def scientific_equipment():
    """All selectable devices, including retired devices with an audit history."""
    return PlanningResource.objects.filter(SCIENTIFIC).filter(
        Q(active=True) | Q(pk__in=EquipmentAuthorization.objects.values('resource_id'))
    )
