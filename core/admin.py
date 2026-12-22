from django.contrib import admin
from modeltranslation.admin import TranslationAdmin
from .forms import ServiceAdminForm, ServiceFieldAdminForm
from .models import (
    Service, Request, RequestHistory, RequestComment, Invoice,
    PlatformContent, PaymentMethod, Message, RevenueArchive, ServiceFormField,
    ServicePricing, IssuedDocument,
)


@admin.register(Service)
class ServiceAdmin(TranslationAdmin):
    """name + description are editable per-language (fr/en/ar)."""
    form = ServiceAdminForm
    list_display = ('code', 'name', 'channel_availability', 'ibtikar_price', 'genoclab_price', 'active')
    list_filter = ('channel_availability', 'active')


class WorkflowRecordAdmin(admin.ModelAdmin):
    """Inspect business records here; edits must go through their workflow."""
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Request)
class RequestAdmin(WorkflowRecordAdmin):
    list_display = ('display_id', 'title', 'channel', 'status', 'urgency', 'requester', 'assigned_to', 'created_at')
    list_filter = ('channel', 'status', 'urgency', 'archived')
    search_fields = ('display_id', 'title', 'guest_name', 'guest_email')
    readonly_fields = ('id', 'display_id', 'created_at', 'updated_at', 'billing_channel', 'quote_number', 'quote_date', 'quote_detail', 'quote_amount')


@admin.register(Invoice)
class InvoiceAdmin(WorkflowRecordAdmin):
    list_display = ('invoice_number', 'client', 'total_ttc', 'locked', 'created_at')
    readonly_fields = tuple(f.name for f in Invoice._meta.fields)


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ('request', 'from_user', 'to_user', 'read', 'created_at')
    list_filter = ('read',)


@admin.register(RevenueArchive)
class RevenueArchiveAdmin(WorkflowRecordAdmin):
    list_display = ('month', 'year', 'channel', 'total_revenue', 'request_count')
    list_filter = ('channel', 'year')


@admin.register(ServiceFormField)
class ServiceFormFieldAdmin(TranslationAdmin):
    form = ServiceFieldAdminForm
    """label is editable per-language (fr/en/ar)."""
    list_display = ('service', 'name', 'label', 'field_type', 'required', 'sort_order')
    list_filter = ('field_type', 'required')


admin.site.register(RequestHistory, WorkflowRecordAdmin)
admin.site.register(RequestComment)
@admin.register(PlatformContent)
class PlatformContentAdmin(admin.ModelAdmin):
    list_display = ('key', 'lang', 'short_value', 'updated_at', 'updated_by')
    search_fields = ('key', 'value')
    list_filter = ('lang', 'updated_at')
    ordering = ('key', 'lang')

    fieldsets = (
        (None, {
            'fields': ('key', 'lang', 'value'),
            'description': 'Modifiez le texte visible sur le site. La clé identifie l\'élément, la langue cible la traduction, la valeur est le texte affiché.'
        }),
    )

    def short_value(self, obj):
        return obj.value[:80] + '...' if len(obj.value) > 80 else obj.value
    short_value.short_description = 'Contenu'
admin.site.register(PaymentMethod)


@admin.register(ServicePricing)
class ServicePricingAdmin(TranslationAdmin):
    """name + description are editable per-language (fr/en/ar)."""
    list_display = ('service', 'pricing_type', 'name', 'amount', 'unit', 'is_active', 'priority')
    list_filter = ('pricing_type', 'channel', 'is_active', 'service')
    search_fields = ('name', 'description', 'service__name', 'service__code')
    readonly_fields = ('created_at', 'updated_at')
    raw_id_fields = ('service', 'updated_by')
    ordering = ['service', 'priority', 'pk']
    
    fieldsets = (
        (None, {
            'fields': ('service', 'pricing_type', 'channel', 'name', 'description')
        }),
        ('Tarif', {
            'fields': ('amount', 'unit', 'min_quantity', 'max_quantity', 'min_amount', 'max_amount')
        }),
        ('Options', {
            'fields': ('is_active', 'priority')
        }),
        ('Métadonnées', {
            'fields': ('updated_by', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

from .models import FinancialVisibility


@admin.register(FinancialVisibility)
class FinancialVisibilityAdmin(admin.ModelAdmin):
    list_display = ('show_estimates', 'valid_until')

    def has_add_permission(self, request):
        return request.user.role == 'SUPER_ADMIN' and not FinancialVisibility.objects.exists()

    def has_change_permission(self, request, obj=None):
        return request.user.role in ('SUPER_ADMIN', 'PLATFORM_ADMIN')

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        obj.pk = 1
        super().save_model(request, obj, form, change)


@admin.register(IssuedDocument)
class IssuedDocumentAdmin(admin.ModelAdmin):
    list_display = ('kind', 'number', 'sha256', 'created_at')
    readonly_fields = ('kind', 'number', 'sha256', 'created_at')
    exclude = ('content',)
    def has_add_permission(self, request):
        return False
    def has_change_permission(self, request, obj=None):
        return False
    def has_delete_permission(self, request, obj=None):
        return False
