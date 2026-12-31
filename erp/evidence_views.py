"""Manager-only evidence for a specific authorization decision."""
from hashlib import sha256
from io import BytesIO
from pathlib import PurePath

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from core.audit import log_action
from core.upload_validation import validate_document
from .models import AuthorizationEvidence, EquipmentAuthorization
from .models.evidence import MAX_EVIDENCE_BYTES
from .permissions import require_manager
from .services.common import audit, check_version
from .views import add_validation
from .work_forms import OperationForm


class EvidenceForm(OperationForm):
    expected = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    title = forms.CharField(label=_('Intitulé ou référence du justificatif'), max_length=160)
    file = forms.FileField(
        label=_('Justificatif ou attestation'),
        widget=forms.FileInput(attrs={'accept': '.pdf,application/pdf'}),
        help_text=_('PDF non protégé, 5 Mo maximum par fichier.'),
    )

    def clean_file(self):
        upload = self.cleaned_data['file']
        if PurePath(upload.name).suffix.lower() != '.pdf' or upload.size > MAX_EVIDENCE_BYTES:
            raise ValidationError(self.fields['file'].help_text)
        data = upload.read(MAX_EVIDENCE_BYTES + 1)
        if len(data) != upload.size:
            raise ValidationError(_('Fichier incomplet. Sélectionnez à nouveau le document.'))
        validate_document(data, '.pdf')
        return data


@transaction.atomic
def _attach(actor, authorization_id, *, expected, title, file):
    # Validate the document before taking a lock. Never silently carry a file
    # over to a newer decision if another administrator changes the record.
    require_manager(actor)
    record = EquipmentAuthorization.objects.select_for_update().get(pk=authorization_id)
    check_version(record, expected)
    digest = sha256(file).hexdigest()
    if record.evidence.filter(decision_version=expected, sha256=digest).exists():
        raise ValidationError(_('Ce fichier est déjà joint à cette décision.'))
    evidence = AuthorizationEvidence.objects.create(
        authorization=record, decision_version=expected, title=title, uploaded_by=actor,
        size=len(file), sha256=digest, content=file,
    )
    # Do not copy personal document labels or contents into the general audit log.
    audit(actor, evidence, 'authorization_evidence_added', after={
        'authorization': str(record.pk), 'decision_version': expected,
        'sha256': digest, 'size': evidence.size,
    })


@login_required
@require_http_methods(['GET', 'POST'])
@never_cache
def evidence_list(request, authorization_id):
    require_manager(request.user)
    record = get_object_or_404(
        EquipmentAuthorization.objects.select_related('resource', 'operator'), pk=authorization_id)
    form = EvidenceForm(request.POST if request.method == 'POST' else None, request.FILES or None,
                        initial={'expected': record.version})
    if form.is_valid():
        try:
            _attach(request.user, record.pk, **form.cleaned_data)
        except ValidationError as exc:
            add_validation(form, exc)
        else:
            messages.success(request, _('Justificatif joint à la décision.'))
            return redirect('erp:equipment-evidence', authorization_id=record.pk)
    return render(request, 'erp/equipment_evidence.html', {
        'record': record, 'form': form,
        'documents': record.evidence.select_related('uploaded_by').defer('content'),
    }, status=400 if form.errors else 200)


@login_required
@require_GET
@never_cache
def evidence_download(request, pk):
    require_manager(request.user)
    evidence = get_object_or_404(AuthorizationEvidence, pk=pk)
    data = bytes(evidence.content)
    if len(data) != evidence.size or sha256(data).hexdigest() != evidence.sha256:
        log_action('ERP:evidence_integrity_failed', evidence._meta.label_lower, str(pk), actor=request.user)
        raise Http404
    log_action('ERP:evidence_downloaded', evidence._meta.label_lower, str(pk), actor=request.user)
    response = FileResponse(BytesIO(data), as_attachment=True, content_type='application/pdf',
                            filename=f'PLAGENOR-v{evidence.decision_version}-{pk}.pdf')
    response['X-Content-Type-Options'] = 'nosniff'
    return response
