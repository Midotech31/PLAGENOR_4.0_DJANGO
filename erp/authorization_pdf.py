"""French audit register. A read-only snapshot, never a signed decision."""
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from django.contrib.auth.decorators import login_required
from django.db.models import Exists, OuterRef
from django.http import HttpResponse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from docx import Document
from docx.shared import Cm

from documents.document_design import (
    PLAGENOR_THEME, add_document_footer, add_identity_header, add_section_heading,
    apply_document_style, rgb, set_cell_fill, style_data_table,
)
from documents.pdf_converter import convert_docx_to_pdf
from .models import AuditEvent, AuthorizationEvidence, EquipmentAuthorization
from .permissions import require_manager
from .services.alerts import AUTHORIZATION_WARNING_DAYS
from .services.equipment_scope import scientific_equipment


_COLORS = {
    'En vigueur': ('E4F4EF', '125D45'),
    'Échéance proche': ('FFF1D3', '81430B'),
    'Expirée': ('FDE8E8', '95272C'),
    'Retirée': ('F0ECF8', '663677'),
    'Inutilisable': ('EFF1F6', '394764'),
    'Hors périmètre': ('EFF1F6', '394764'),
    'À venir': ('E3EFFD', '224E7F'),
}
_ACTIONS = {'equipment_granted': 'Octroi', 'equipment_revoked': 'Retrait'}


def _status(record, today):
    if not record.in_scope:
        return 'Hors périmètre'
    if not record.active:
        return 'Retirée'
    if record.valid_until and record.valid_until < today:
        return 'Expirée'
    if not record.resource.active or not record.operator.is_active or record.operator.role != 'MEMBER':
        return 'Inutilisable'
    if record.granted_on > today:
        return 'À venir'
    if record.valid_until and record.valid_until <= today + timedelta(days=AUTHORIZATION_WARNING_DAYS):
        return 'Échéance proche'
    return 'En vigueur'


def _text(value):
    # Free-text labels and reasons can contain whitespace and XML control characters.
    return ' '.join(re.sub(r'[\x00-\x1f\ufffe\uffff]', ' ', value).split())


def _person(user):
    return f'{_text(user.get_full_name() or user.username)}  ·  U{user.pk}'


def _period(start, end):
    until = f'au {end:%d/%m/%Y}' if end else 'sans échéance'
    return f'Du {start:%d/%m/%Y}\n{until}'


def _snapshot(today):
    """Include every recorded pair, even after retirement or a change of scope."""
    records = EquipmentAuthorization.objects.select_related(
        'resource__location', 'operator', 'operator__member_profile',
    ).annotate(
        in_scope=Exists(scientific_equipment().filter(pk=OuterRef('resource_id'))),
    ).order_by('resource__code', 'operator__last_name', 'operator__first_name', 'operator_id')
    refs, rows, history, proofs = {}, [], [], []
    for index, record in enumerate(records, 1):
        device = record.resource
        ref = f'R{index:03d}'
        refs[record.pk] = (ref, record.version)
        location = _text(device.location.name) if device.location else 'Lieu non renseigné'
        serial = _text(device.serial_number) or 'non renseigné'
        profile = getattr(record.operator, 'member_profile', None)
        operator = _person(record.operator)
        if profile:
            operator += f'\nProfil #{profile.pk}'
        rows.append((
            f'{ref}\nv{record.version}',
            f'{device.code}\n{_text(device.name)}\n{location}  ·  N° de série {serial}',
            operator, _period(record.granted_on, record.valid_until), _status(record, today),
        ))

    # Bound the two annexes to the versions actually read above. A later decision
    # cannot be mistaken for the decision current at the time of the export.
    events = AuditEvent.objects.filter(
        entity_type=EquipmentAuthorization._meta.label_lower, action__in=_ACTIONS,
    ).select_related('actor').order_by('id')
    for event in events:
        version = event.after['version']
        ref, last_version = refs.get(event.entity_id, ('', 0))
        if version > last_version:
            continue
        end = event.after.get('valid_until')
        period = _period(date.fromisoformat(event.after['granted_on']), date.fromisoformat(end) if end else None)
        history.append((
            f'{ref}  ·  v{version}\nJournal #{event.pk}',
            f'{_ACTIONS[event.action]}\n{timezone.localtime(event.created_at):%d/%m/%Y %H:%M:%S}',
            _person(event.actor),
            f'{period}\n{_text(event.reason)}' if event.action == 'equipment_granted' else _text(event.reason),
        ))

    attachments = AuthorizationEvidence.objects.defer('content').select_related('uploaded_by').order_by(
        'created_at', 'pk')
    for item in attachments:
        ref, last_version = refs.get(item.authorization_id, ('', 0))
        if item.decision_version > last_version:
            continue
        proofs.append((
            f'{ref}  ·  v{item.decision_version}',
            f'{_text(item.title)}\n{item.size} octets',
            f'{_person(item.uploaded_by)}\n{timezone.localtime(item.created_at):%d/%m/%Y %H:%M:%S}',
            '\n'.join(item.sha256[i:i + 16] for i in range(0, 64, 16)),
        ))
    return rows, history, proofs, sum(version for ref, version in refs.values())


def _table(doc, headers, widths, lines, *, statuses=False):
    table = doc.add_table(rows=1, cols=len(headers))
    table.autofit = False
    for column, cell, label, width in zip(table.columns, table.rows[0].cells, headers, widths):
        column.width = cell.width = Cm(width)
        cell.text = label
        cell.paragraphs[0].paragraph_format.keep_with_next = True
    for line in lines:
        for cell, value in zip(table.add_row().cells, line):
            cell.text = value
    style_data_table(table, dense=True)
    for row, line in zip(table.rows[1:], lines):
        cells = row.cells
        cells[0].paragraphs[0].runs[0].bold = True
        if statuses:
            fill, ink = _COLORS[line[-1]]
            set_cell_fill(cells[-1], fill)
            run = cells[-1].paragraphs[0].runs[0]
            run.font.color.rgb, run.bold = rgb(ink), True


def _document(user, stamp):
    rows, history, proofs, expected_events = _snapshot(stamp.date())
    doc = Document()
    apply_document_style(doc, dense=True)
    section = doc.sections[0]
    section.top_margin = Cm(3.1)
    section.bottom_margin = Cm(1.8)
    section.left_margin = section.right_margin = Cm(1.8)
    add_identity_header(doc, PLAGENOR_THEME)
    add_document_footer(doc, reference=f'Habilitations · {stamp:%d/%m/%Y %H:%M}')
    title = 'Registre des habilitations par équipement'
    doc.core_properties.title = title
    doc.core_properties.keywords = 'PLAGENOR, habilitations, traçabilité'
    doc.add_heading(title, level=0)
    doc.add_paragraph(
        f'Extraction du {stamp:%d/%m/%Y à %H:%M:%S} ({stamp.tzinfo}) par {_person(user)}.'
    )
    doc.add_paragraph(
        'Ce registre interne recense les décisions enregistrées, y compris les retraits. '
        'Les identités et les libellés sont ceux de la date d’extraction. '
        'Cet extrait ne vaut ni visa qualité ni autorisation de reprise.'
    )
    if not rows:
        doc.add_paragraph('Aucune décision d’habilitation enregistrée.')
        return doc
    counts = Counter(row[-1] for row in rows)
    current = counts['En vigueur'] + counts['Échéance proche']
    add_section_heading(doc, '01   Situation à la date d’extraction')
    doc.add_paragraph(
        f'Couples enregistrés  {len(rows)}    ·    En vigueur  {current}    ·    '
        f'Dont échéance sous {AUTHORIZATION_WARNING_DAYS} jours  {counts["Échéance proche"]}'
    )
    doc.add_paragraph(
        'La date de fin est incluse. Les repères R relient chaque ligne à son historique dans cet extrait. '
        'La lettre U précède le numéro de compte et la lettre v indique la version de la décision.'
    )
    _table(doc, ('Repère', 'Équipement', 'Opérateur', 'Période accordée', 'État actuel'),
           (1.55, 6.15, 3.6, 3.25, 2.85), rows, statuses=True)
    add_section_heading(doc, '02   Historique des décisions')
    if len(history) != expected_events:
        doc.add_paragraph('Historique incomplet. Vérifier les versions dans le journal d’audit.')
    if history:
        _table(doc, ('Repère', 'Décision et date', 'Décideur', 'Validité et motif ou référence'),
               (2.7, 3.6, 3.9, 7.2), history)
    add_section_heading(doc, '03   Justificatifs et attestations')
    if proofs:
        _table(doc, ('Repère', 'Intitulé de la pièce', 'Auteur et date du dépôt', 'Empreinte SHA-256'),
               (2.45, 6, 4.5, 4.45), proofs)
    else:
        doc.add_paragraph('Aucune pièce jointe enregistrée.')
    return doc


@login_required
@require_GET
@never_cache
def authorization_register(request):
    require_manager(request.user)
    stamp = timezone.localtime()
    with TemporaryDirectory(prefix='plagenor-habilitations-') as folder:
        source = Path(folder) / 'registre.docx'
        _document(request.user, stamp).save(source)
        result = convert_docx_to_pdf(source)
        content = result.read_bytes() if result.suffix.lower() == '.pdf' and result.is_file() else b''
    if not content.startswith(b'%PDF-'):
        return HttpResponse(
            _('La conversion PDF du registre a échoué. Réessayez ultérieurement.'),
            status=503, content_type='text/plain; charset=utf-8',
        )
    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="PLAGENOR-habilitations-{stamp:%Y%m%d-%H%M%S}.pdf"'
    return response
