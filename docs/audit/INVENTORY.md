# Inventaire de référence — PLAGENOR 4.0

Révision Git `80b08bdd39b8bbf75ede17659a5c26d84240f12c`. Reconstruction : `python scripts/audit_inventory.py > docs/audit/INVENTORY.md` à la racine du dépôt contenant cette révision. Lecture des objets Git sans import de Django. Ce relevé **précède les corrections** ; les essais et écarts sont dans le rapport de vérification.

Les 323 entrées incluent trois délégations Django (administration, traduction, catalogue JavaScript). Les autres pointent vers 303 vues locales distinctes. Pour 38 entrées au total, aucune balise de lien nommée littérale n’a été trouvée dans les gabarits. Les contrôles indiqués sont des indices de lecture, pas une preuve de refus côté serveur.

## Domaines et contrôles à rapprocher

- `plagenor/urls.py` distribue les routes. Configuration `plagenor/settings.py` : FR, EN, AR ; Africa/Algiers. Préférence de compte, CSP, authentification, sessions, CSRF et changement de mot de passe via middlewares. Le bootstrap de sessions de test n’est présent que dans `plagenor/urls_e2e.py`, exclu du décompte des routes.
- `dashboard/views/*.py` : `superadmin_required` → SUPER_ADMIN ; `admin_required` → SUPER_ADMIN ou PLATFORM_ADMIN ; `finance_required` → FINANCE ou SUPER_ADMIN ; `analyst_required` → MEMBER. Les deux décorateurs `requester_required` et `client_required` admettent CLIENT et REQUESTER actifs. L’objet, le canal et l’état doivent encore être vérifiés. `plagenor/admin.py` exige un membre du personnel actif avec le rôle SUPER_ADMIN pour le site technique.
- `core/ibtikar/views.py` : propriétaire, administration, finance, analyste affecté ou informé selon `may_read` ; invités via jeton de la demande. Édition et compléments séparés. `documents/views.py` contrôle le téléchargement par objet. Les médias et rapports passent par `dashboard/views/report.py` ; un lien à jeton n’atteste pas une validation scientifique.
- `erp/permissions.py` : les deux administrateurs actifs sont gestionnaires. Les rôles MEMBER et FINANCE relèvent aussi de l’équipe ; délégations actives, catégorie, lieu, tâche et demande modulent les droits. Lire conjointement `erp/services/{links,work,cdc}.py` pour l’affectation, la lecture des observateurs, les coûts et les visas. Sections ERP dynamiques : articles, catégories, unités, tiers, types de lieu, lieux et délégations.
- Les signaux `accounts/signals.py` et `core/signals.py` créent le profil membre, recalculent la charge après enregistrement/suppression et suspendent l’affichage des estimations sur certaines modifications de tarifs. Les mises à jour de masse ne déclenchent pas automatiquement `post_save`.

## Services et schémas

`services_registry/` et `core/ibtikar/definitions.json`. Les numéros de version proviennent du code ; aucune homologation de méthode n’en découle. Les nombres de champs incluent ceux qui sont conditionnels et ne mesurent pas la complétude d’un dossier. Le catalogue effectif dépend de `Service.active` et du canal.

| Code | Intitulé | YAML | Source indiquée par le schéma | Demandeur/paramètres/échantillons/personnel/pièces | Titres |
|---|---|---|---|---|---|
| `EGTP-CAN` | `Contrôle qualité des acides nucléiques` | `1.0` | `V01 / 22.10.2025` | `14/3/9/12/2` | `ar/en/fr` |
| `EGTP-GDE` | `Extraction d’ADN génomique` | `V01 / 21.07.2025` | `V01 / 21.07.2025` | `14/6/12/12/4` | `ar/en/fr` |
| `EGTP-Illumina-Microbial-WGS` | `Séquençage du génome entier microbien` | `1.0` | `V01 / 24.10.2025` | `14/1/10/12/3` | `ar/en/fr` |
| `EGTP-IMT` | `Identification MALDI-TOF` | `1.2` | `V02 / 02.11.2025` | `14/0/16/12/3` | `ar/en/fr` |
| `EGTP-Lyoph` | `Lyophilisation` | `1.0` | `V01 / 29.10.2025` | `14/1/18/12/3` | `ar/en/fr` |
| `EGTP-PCR` | `Amplification PCR` | `1.0` | `V01 / 21.07.2025` | `14/7/13/12/3` | `ar/en/fr` |
| `EGTP-PS` | `Synthèse d’amorces` | `1.0` | `V01 / 21.07.2025` | `14/5/10/12/2` | `ar/en/fr` |
| `EGTP-PSM` | `Prestation sur mesure` | `V01 / 21.01.2026` | `V01 / 21.01.2026` | `14/6/9/12/3` | `ar/en/fr` |
| `EGTP-Seq02` | `Identification microbienne par séquençage` | `1.0` | `V02 / 28.02.2026` | `14/9/13/12/4` | `ar/en/fr` |
| `EGTP-SeqS` | `Séquençage Sanger` | `1.0` | `V02 / 24.01.2026` | `14/6/6/12/2` | `ar/en/fr` |

## Documents et intégrations

- `documents/generators.py` : fiche IBTIKAR (moteur commun `ibtikar_canonical.py`), note de plateforme, devis, réception, états statistiques et facture. `genoclab_layout.py` et `archives.py` : mise en page commerciale et conservation d’originaux ; `stats_excel.py` : classeur statistique. Gabarits et blocs éditables ; convertisseur PDF LibreOffice dans `pdf_converter.py`. Ne pas confondre un rapport déposé et une pièce générée.
- `erp/cdc/` + `erp/services/cdc*.py` : CDC, clauses, annexes, révisions, génération et échanges tableurs. Modèles `erp/assets/models/` : équipements, réactifs, travaux. `erp/services/stock_exports.py`, `report_exports.py`, `reports.py` : inventaires, distributions, achats/besoins ; `identification.py` : QR et étiquettes. Les imports Excel/CSV passent par la prévisualisation puis la confirmation.
- `docker-entrypoint.sh` : collecte des statiques, mise à niveau stock, migration TOTP, initialisation des services/contenus/administration, import d’inventaire conditionnel en arrière-plan puis Gunicorn. Ce fichier n’a pas été exécuté pour dresser cet inventaire.
- PostgreSQL configurable, SQLite de développement ; WhiteNoise ; stockage local ou compatible S3 via `plagenor/storages.py`. `/healthz` vérifie le processus et `/readyz` exécute une simple requête SQL. SMTP et Sentry configurables ; aucune file de tâches durable repérée pour les effets après validation de transaction. Envois de courriels et notifications internes : `notifications/`, `core/workflow.py`, `core/services/`. Le résumé ERP est une commande, sans planification démontrée ici.
- `.github/workflows/db-backup.yml` : déclenchements sur certains changements, sur demande ou lundi 03:00 UTC ; validation OIDC GitHub dans `plagenor/github_backup.py` et sauvegarde PostgreSQL. Une configuration versionnée ne prouve ni son activation, ni la durabilité des médias, ni la restauration. Les fonctions de reprise et les scripts d’initialisation ne sont pas des commandes de vérification.
- `erp/models/safety.py` représente des documents de type certificat/protocole, leur empreinte et le remplacement d’une pièce. `AvailabilityBlock` représente une indisponibilité, `AnalysisRun.COMPLETED` la confirmation des consommations. Ces seuls enregistrements ne démontrent ni étalonnage valide, ni méthode qualifiée, ni libération d’un résultat. Pas de modèle spécialisé trouvé pour l’efficacité des actions correctives, la révision attribuée d’une interprétation ou le rattachement d’un fichier brut à une version de résultat.

## Objets et interfaces d’administration

Déclarations explicites repérées dans les modules de modèles (hors index implicites, migrations et contrôles SQL spécifiques). Un contrôle déclaré ne prouve pas qu’il est appliqué sur un serveur.

- **accounts** : CASCADE : 3, CheckConstraint : 1, Decimal(10,2) : 1, SET_NULL : 2.
- **core** : CASCADE : 10, CheckConstraint : 15, Decimal(12,2) : 13, Decimal(14,2) : 1, Decimal(4,2) : 1, Index : 8, SET_NULL : 16, UniqueConstraint : 3.
- **documents** : CASCADE : 2, Index : 1, SET_NULL : 3, UniqueConstraint : 1.
- **erp** : CASCADE : 2, CheckConstraint : 69, Decimal(18,2) : 6, Decimal(18,6) : 37, Decimal(24,9) : 6, Decimal(5,2) : 5, Decimal(6,2) : 1, Decimal(7,2) : 10, Decimal(8,2) : 1, Index : 28, PROTECT : 218, UniqueConstraint : 30.
- **notifications** : CASCADE : 1, Index : 2, SET_NULL : 1.

Les lignes de `RequestHistory` et soumissions IBTIKAR dépendent de la demande par CASCADE ; la suppression d’un acteur peut laisser une attribution nulle (SET_NULL). L’ERP utilise notamment PROTECT pour les écritures et leurs références. Ne pas assimiler les deux mécanismes. Les profils de consommation conservent une référence de protocole. La série en conserve un instantané ; aucun lien obligatoire à un visa de méthode n’en découle.

<details><summary>Classes, fabriques, migrations, commandes et modules</summary>

### Modèles enregistrés dans l’administration technique (21)

- `accounts/admin.py` : User, MemberProfile, Technique, PointsHistory, Cheer
- `core/admin.py` : Service, Request, Invoice, Message, RevenueArchive, ServiceFormField, RequestHistory, RequestComment, PlatformContent, PaymentMethod, ServicePricing, FinancialVisibility, IssuedDocument
- `documents/admin.py` : ServiceTemplate, TemplatePlaceholder
- `notifications/admin.py` : Notification

### Formulaires et jeux de formulaires (109)

- `accounts/forms.py` : RegistrationForm
- `accounts/views.py` : ForcePasswordForm
- `core/forms.py` : ServiceAdminForm, ServiceTextForm, ServiceCreateForm, ServiceFieldAdminForm
- `core/guest_forms.py` : GuestContactForm
- `core/ibtikar/forms.py` : SchemaForm, SampleFormSet
- `erp/alert_forms.py` : AlertPolicyForm, AlertActionForm
- `erp/biobank_forms.py` : SampleReceiveForm, SampleTransferForm, AliquotForm, SampleActionForm, PositionReservationForm, TemperatureForm, IncidentForm, IncidentResolutionForm, MassTransferForm
- `erp/cdc_completion_forms.py` : ReuseFilterForm, ReuseSelectionForm, ReuseRowForm, FinancialImportForm, TableRowForm
- `erp/cdc_exchange_views.py` : WorkbookForm, LotCreateForm, ConfirmForm, ArrangeItemForm
- `erp/cdc_forms.py` : CdcCreateForm, ConsultationForm, CdcLotForm, CdcItemForm, CdcDecisionForm, CdcApprovalForm, CdcParagraphForm, CdcDuplicateForm, CdcArchiveForm, CdcProcurementForm, CdcRequirementForm, CdcCriterionForm, CdcClauseSelectionForm, CdcReviewForm, CdcClauseDefinitionForm, CdcClauseRevisionForm
- `erp/consumption_forms.py` : ProfileForm, RuleForm, RunCreateForm, RunReserveForm, RunConfirmForm, RunCancelForm, RunProcurementForm
- `erp/forms.py` : VersionedForm, UnitForm, CategoryForm, PartyForm, LocationTypeForm, ArticleForm, LocationForm, GrantForm, ConversionForm, PriceForm
- `erp/import_forms.py` : ImportUploadForm, ImportApplyForm, ImportCancelForm, ImportMappingForm
- `erp/inventory_forms.py` : LegacyInventoryReviewForm
- `erp/planning_forms.py` : ScheduleForm, ActivityCreateForm, DependencyForm, ReadinessForm, ResourceForm, UnavailabilityForm, UnavailabilityEndForm
- `erp/preparation_forms.py` : PreparationForm, IngredientForm
- `erp/procurement_forms.py` : PlanCreateForm, PlanArticleForm, PlanDecisionForm, PlanActionForm, CdcFromPlanForm, OrderCreateForm, OrderLineForm, OrderReceiptForm, OrderDateForm
- `erp/report_forms.py` : ReportFilterForm
- `erp/safety_forms.py` : DocumentForm, HazardForm, ChemicalForm, StorageRuleForm
- `erp/stock_forms.py` : ReceiptForm, ControlForm, OpenForm, RemoveForm, TransferForm, ReserveForm, ReasonForm, AliquotForm, DispatchForm, DispatchLineForm, ReturnForm, InventoryForm, CountForm, InventoryDecisionForm
- `erp/work_forms.py` : OperationForm, WorkForm, DelegationForm, WorkTransitionForm, WorkCommentForm

### Modèles (108)

- `accounts/models.py` : User, Technique, MemberProfile, PointsHistory, Cheer
- `core/ibtikar/models.py` : IbtikarSubmission, IbtikarAttachment, IbtikarRevision
- `core/models.py` : FinancialVisibility, RateLimitBucket, Service, ServiceFormField, ServicePricing, Request, RequestHistory, RequestComment, Invoice, PlatformContent, Announcement, PaymentMethod, Message, SequenceCounter, RevenueArchive, IssuedDocument
- `documents/models.py` : ServiceTemplate, TemplatePlaceholder, DocumentBlock
- `erp/models/access.py` : AccessGrant
- `erp/models/alerts.py` : AlertPolicy, AlertAcknowledgement, AlertDigest
- `erp/models/biobank.py` : StoragePosition, PositionReservation, BiologicalSample, SampleEvent, StorageIncident, TemperatureReading, StorageTransfer
- `erp/models/catalog.py` : Unit, Party, Category, Article, ArticleConversion, PriceObservation
- `erp/models/cdc.py` : CdcDossier, CdcLot, CdcItem, CdcRevision, CdcGeneration, CdcApproval, CdcWorkbookPreview, CdcReusePreview, CdcRequirement, CdcCriterion, CdcClause, CdcClauseRevision, CdcClauseSelection, CdcReviewDecision
- `erp/models/common.py` : AuditEvent, TreeLock
- `erp/models/consumption.py` : ConsumptionProfile, ConsumptionRule, AnalysisRun, RunRequirement, RunInput, RunOperation, RunAllocation, RunConsumption, RunBiologyEvent
- `erp/models/imports.py` : ImportBatch, ImportMapping
- `erp/models/inventory.py` : InventoryCampaign, InventoryLine
- `erp/models/legacy_inventory.py` : LegacyInventoryRecord
- `erp/models/planning.py` : PlanningResource, EquipmentInventorySource, ActivitySchedule, ActivityDependency, AvailabilityBlock
- `erp/models/procurement.py` : ProcurementPlan, ForecastObservation, ProcurementLine, ProcurementRequirementLink, ProcurementRevision, PurchaseOrder, PurchaseOrderLine, PurchaseReceiptLink, ProcurementCdcItemLink
- `erp/models/safety.py` : ResourceDocument, HazardTag, ChemicalProfile, StorageSafetyRule
- `erp/models/stock.py` : StockLot, StockContainer, StockMovement, StockEntry, StockReceipt, StockReservation, StockDispatch, StockDispatchLine, StockReturn, InternalPreparation
- `erp/models/storage.py` : LocationType, Location, LocationClosure
- `erp/models/work.py` : WorkItem, WorkComment
- `notifications/models.py` : Notification

### Fabriques de jeux de formulaires (4)

- `core/ibtikar/forms.py` : SchemaForm (L161)
- `erp/cdc_completion_forms.py` : ReuseRowForm (L76)
- `erp/preparation_forms.py` : IngredientForm (L46)
- `erp/stock_forms.py` : DispatchLineForm (L216)

### Migrations et commandes locales

- **accounts** : 16 migrations, dernière par nom `0016_clear_existing_mfa_enrollment`. RunPython/RunSQL repérés : 0013, 0016.
- **accounts** — commandes : migrate_totp_secrets.
- **core** : 42 migrations, dernière par nom `0042_commercial_document_defaults`. RunPython/RunSQL repérés : 0011, 0013, 0015, 0016, 0021, 0024, 0025, 0028, 0031, 0032, 0033, 0034, 0035, 0036, 0037, 0038, 0040, 0042.
- **core** — commandes : archive_revenue, backup_db, create_docx_templates, ensure_superuser, restore_db, seed_accounts, seed_content, seed_demo_request, seed_notifications, seed_services, verify_email_delivery.
- **documents** : 4 migrations, dernière par nom `0004_servicetemplate_active_constraint`. RunPython/RunSQL repérés : 0003.
- **erp** : 32 migrations, dernière par nom `0032_import_mapping_validation`. RunPython/RunSQL repérés : 0002, 0008, 0011, 0015, 0018, 0024, 0028, 0031.
- **erp** — commandes : bootstrap_plagenor_inventory, send_erp_alert_digest.
- **notifications** : 3 migrations, dernière par nom `0003_alter_notification_notification_type`. RunPython/RunSQL repérés : —.

### Modules Python par répertoire (hors migrations, tests et fichiers d’initialisation)

- `accounts` : admin, apps, countries, forms, models, signals, totp, urls, views
- `accounts/management/commands` : migrate_totp_secrets
- `core` : admin, apps, assignment, audit, bilan, catalogue, commercial, db_backup, document_probe, exceptions, financial, forms, guest_forms, media_paths, models, pricing, productivity, qrcode_utils, ratelimit, registry, sequences, service_eligibility, signals, state_machine, stats, translation, upload_validation, uploads, views, workflow
- `core/ibtikar` : bridge, forms, legacy, models, pricing, schema, services, urls, views, workspace
- `core/management/commands` : archive_revenue, backup_db, create_docx_templates, ensure_superuser, restore_db, seed_accounts, seed_content, seed_demo_request, seed_notifications, seed_services, verify_email_delivery
- `core/services` : genoclab, ibtikar
- `core/templatetags` : cms, ibtikar_tags, icons, online
- `dashboard` : admin, apps, context_processors, middleware, models, urls, urls_public, utils, views_public
- `dashboard/templatetags` : dashboard_extras
- `dashboard/views` : admin_ops, analyst, client, finance, messaging, pricing_api, qrcode_view, report, requester, service_form_api, stats, superadmin
- `documents` : admin, apps, archives, build_default_templates, document_contracts, document_design, docx_helpers, generators, genoclab_layout, ibtikar_canonical, ibtikar_reference, models, pdf_converter, stats_excel, template_storage, urls, views, watermark
- `erp` : alert_forms, alert_views, apps, biobank_forms, biobank_views, cdc_completion_forms, cdc_completion_views, cdc_exchange_views, cdc_forms, cdc_views, consumption_forms, consumption_views, forms, identification, import_forms, import_views, inventory_forms, inventory_views, permissions, planning_forms, planning_views, preparation_forms, preparation_views, procurement_forms, procurement_views, report_forms, report_views, safety_forms, safety_views, stock_forms, stock_queries, stock_views, table_probe, urls, views, work_forms, work_views
- `erp/cdc` : catalog, common_data, consultation, docengine, financial, governance_annex, institutional, lot_catalog, lot_workbook, procurement, schedule_adapter, source_noise, word_layout
- `erp/management/commands` : bootstrap_plagenor_inventory, send_erp_alert_digest
- `erp/models` : access, alerts, biobank, catalog, cdc, common, consumption, imports, inventory, legacy_inventory, planning, procurement, safety, stock, storage, work
- `erp/services` : access, alerts, biobank, bulk_imports, catalog, cdc, cdc_exchange, cdc_exports, cdc_finance, cdc_reuse, cdc_tables, cold_storage, common, consumption, distributions, forecast_engine, import_mapping, inventory, legacy_inventory, links, planning, preparations, procurement, purchases, report_exports, reports, safety, stock, stock_exports, stock_reporting, storage, table_intake, work
- `erp/templatetags` : erp_access, erp_permissions
- `notifications` : admin, apps, emails, models, services, urls, views
- `plagenor` : admin, admin_apps, asgi, github_backup, health, settings, settings_e2e, storages, urls, urls_e2e, wsgi

### Autres points d’entrée et fichiers clients

- `static/js/` : admin-editor-recovery.js, alpine-components.js, app.js, cost-calculator.js, erp-biobank.js, erp-cdc.js, erp-identify.js, form-validation.js, guest-form.js, ibtikar-forms.js, password-visibility.js, service-form.js, stock-dispatch.js
- `static/vendor/` : alpine-csp-3.17.4.min.js, chart-4.4.0.umd.min.js, htmx-1.9.12.min.js
- `static/css/` : erp-labels.css, erp.css, ibtikar-forms.css, main.css, service-access.css
- `scripts/` : production_inventory_bootstrap.py, production_stock_upgrade.py, qualify_cdc_restore.py, run-e2e-server.sh, seed_assignment_e2e.py
- `./` : backup_plagenor.py, build.sh, check_sqlite_data.py, docker-entrypoint.sh, export_data.py, export_requests.py, export_services.py, export_users.py, fix_and_import_requests.py, import_data.py, import_services_to_supabase.py, manage.py, playwright.config.js, transfer_services.py

### États, catégories et droits ERP (identifiants Python)

- Capability : VIEW_CATALOG, EDIT_CATALOG, VIEW_STORAGE, EDIT_STORAGE, VIEW_COST, EDIT_COST, VIEW_STOCK, RECEIVE_STOCK, CONSUME_STOCK, TRANSFER_STOCK, RESERVE_STOCK, CONTROL_STOCK, INVENTORY, VIEW_BIOBANK, MANAGE_BIOBANK, VIEW_PLANNING, EDIT_PLANNING, REVIEW_CDC_TECHNICAL, REVIEW_CDC_ADMIN, REVIEW_CDC_FINANCIAL, APPROVE_CDC
- BiologicalSample.Status : STORED, OUT, QUARANTINE, EXHAUSTED, SHIPPED, DESTROYED
- SampleEvent.Kind : RECEIPT, ALIQUOT, TRANSFER, CHECK_OUT, RETURN, CONSUMPTION, ANALYSIS, QUARANTINE, RELEASE, SHIPMENT, DESTRUCTION
- CdcRequirement.Kind : MANDATORY, MINIMUM, PREFERRED, SCORED, INFORMATIONAL, ELIMINATORY
- CdcClauseRevision.Status : DRAFT, ACTIVE, RETIRED
- CdcReviewDecision.Stage : TECHNICAL, ADMIN_LEGAL, FINANCIAL
- AnalysisRun.Status : PLANNED, RESERVED, COMPLETED, CANCELLED
- ImportBatch.Kind : CATALOG, INITIAL, RECEIPTS, LOCATIONS, SAMPLES, PRICES, PLAN, TEMPERATURE
- ImportBatch.Status : PREVIEW, APPLIED, CANCELLED
- LegacyInventoryRecord.Kind : EQUIPMENT, CHEMICAL, CONSUMABLE, REAGENT
- PlanningResource.Kind : EQUIPMENT, ROOM, OTHER
- PurchaseOrder.Status : DRAFT, CONFIRMED, PARTIAL, RECEIVED, CANCELLED
- ResourceDocument.Kind : SDS, CERTIFICATE, PROTOCOL, EVIDENCE, OTHER
- StorageSafetyRule.Mode : PROHIBITED, INCOMPATIBLE
- StockLot.Status : PENDING, QUARANTINE, AVAILABLE, REJECTED, RECALLED, DESTROYED
- StockMovement.Kind : INITIAL, RECEIPT, CONSUMPTION, TRANSFER, RESERVATION, RELEASE, RETURN, CORRECTION, INVENTORY, LOSS, BREAKAGE, CONTAMINATION, EXPIRY, DESTRUCTION, EXIT, PREPARATION
- StockDispatch.Mode : EXIT, INTERNAL
- WorkItem.Kind : INVENTORY, CDC, RECEIPT, TEMPERATURE, PLAN, CONTROL, ANALYSIS, MAINTENANCE, QUALITY, TRAINING, MEETING, OTHER
- WorkItem.Status : DRAFT, ASSIGNED, IN_PROGRESS, SUBMITTED, CHANGES_REQUESTED, APPROVED, CANCELLED

</details>

## Transitions déclarées et rôles

Lecture de `core/state_machine.py` et `core/workflow.py` : les états terminaux n’ont pas de ligne sortante. S’ajoutent les préconditions, le contrôle du titulaire et de l’affectation, l’adaptation du rôle client/demandeur propriétaire, la dérogation Superadmin motivée et le cas particulier de révision commerciale déjà réglée (`_paid_revision`). Il ne s’agit pas d’une matrice institutionnelle approuvée.

<details><summary>Afficher la matrice des transitions</summary>

| Canal | Départ | Arrivée | Rôles déclarés |
|---|---|---|---|
| `IBTIKAR` | `DRAFT` | `SUBMITTED` | `SUPER_ADMIN, PLATFORM_ADMIN, REQUESTER` |
| `IBTIKAR` | `SUBMITTED` | `REJECTED` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `IBTIKAR` | `SUBMITTED` | `VALIDATION_PEDAGOGIQUE` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `IBTIKAR` | `VALIDATION_PEDAGOGIQUE` | `REJECTED` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `IBTIKAR` | `VALIDATION_PEDAGOGIQUE` | `VALIDATION_FINANCE` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `IBTIKAR` | `VALIDATION_FINANCE` | `PLATFORM_NOTE_GENERATED` | `SUPER_ADMIN, PLATFORM_ADMIN, FINANCE` |
| `IBTIKAR` | `VALIDATION_FINANCE` | `REJECTED` | `SUPER_ADMIN, PLATFORM_ADMIN, FINANCE` |
| `IBTIKAR` | `PLATFORM_NOTE_GENERATED` | `IBTIKAR_SUBMISSION_PENDING` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `IBTIKAR` | `IBTIKAR_SUBMISSION_PENDING` | `IBTIKAR_CODE_SUBMITTED` | `SUPER_ADMIN, PLATFORM_ADMIN, REQUESTER` |
| `IBTIKAR` | `IBTIKAR_CODE_SUBMITTED` | `ASSIGNED` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `IBTIKAR + GENOCLAB` | `ASSIGNED` | `APPOINTMENT_PROPOSED` | `SUPER_ADMIN, PLATFORM_ADMIN, MEMBER` |
| `IBTIKAR + GENOCLAB` | `APPOINTMENT_PROPOSED` | `APPOINTMENT_CONFIRMED` | `SUPER_ADMIN, PLATFORM_ADMIN, MEMBER, REQUESTER, CLIENT` |
| `IBTIKAR + GENOCLAB` | `APPOINTMENT_CONFIRMED` | `SAMPLE_RECEIVED` | `SUPER_ADMIN, PLATFORM_ADMIN, MEMBER` |
| `IBTIKAR + GENOCLAB` | `SAMPLE_RECEIVED` | `ANALYSIS_STARTED` | `SUPER_ADMIN, PLATFORM_ADMIN, MEMBER` |
| `IBTIKAR + GENOCLAB` | `ANALYSIS_STARTED` | `ANALYSIS_FINISHED` | `SUPER_ADMIN, PLATFORM_ADMIN, MEMBER` |
| `IBTIKAR` | `ANALYSIS_FINISHED` | `REPORT_UPLOADED` | `SUPER_ADMIN, PLATFORM_ADMIN, MEMBER` |
| `IBTIKAR + GENOCLAB` | `REPORT_UPLOADED` | `ANALYSIS_STARTED` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `IBTIKAR + GENOCLAB` | `REPORT_UPLOADED` | `REPORT_VALIDATED` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `IBTIKAR` | `REPORT_VALIDATED` | `SENT_TO_REQUESTER` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `IBTIKAR` | `SENT_TO_REQUESTER` | `COMPLETED` | `SUPER_ADMIN, PLATFORM_ADMIN, REQUESTER` |
| `IBTIKAR` | `COMPLETED` | `CLOSED` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `GENOCLAB` | `REQUEST_CREATED` | `QUOTE_DRAFT` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `GENOCLAB` | `REQUEST_CREATED` | `REJECTED` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `GENOCLAB` | `QUOTE_DRAFT` | `QUOTE_SENT` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `GENOCLAB` | `QUOTE_DRAFT` | `REJECTED` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `GENOCLAB` | `QUOTE_SENT` | `QUOTE_REJECTED_BY_CLIENT` | `SUPER_ADMIN, PLATFORM_ADMIN, CLIENT` |
| `GENOCLAB` | `QUOTE_SENT` | `QUOTE_VALIDATED_BY_CLIENT` | `SUPER_ADMIN, PLATFORM_ADMIN, CLIENT` |
| `GENOCLAB` | `QUOTE_VALIDATED_BY_CLIENT` | `ORDER_UPLOADED` | `SUPER_ADMIN, PLATFORM_ADMIN, CLIENT` |
| `GENOCLAB` | `ORDER_UPLOADED` | `INVOICE_GENERATED` | `SUPER_ADMIN, PLATFORM_ADMIN, FINANCE` |
| `GENOCLAB` | `INVOICE_GENERATED` | `ASSIGNED` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `GENOCLAB` | `QUOTE_REJECTED_BY_CLIENT` | `QUOTE_DRAFT` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `GENOCLAB` | `ANALYSIS_FINISHED` | `PAYMENT_PENDING` | `SUPER_ADMIN, PLATFORM_ADMIN, MEMBER` |
| `GENOCLAB` | `PAYMENT_PENDING` | `PAYMENT_PROOF_UPLOADED` | `SUPER_ADMIN, PLATFORM_ADMIN, CLIENT` |
| `GENOCLAB` | `PAYMENT_PROOF_UPLOADED` | `PAYMENT_CONFIRMED` | `SUPER_ADMIN, PLATFORM_ADMIN, FINANCE` |
| `GENOCLAB` | `PAYMENT_PROOF_UPLOADED` | `PAYMENT_PENDING` | `SUPER_ADMIN, PLATFORM_ADMIN, FINANCE` |
| `GENOCLAB` | `PAYMENT_CONFIRMED` | `REPORT_UPLOADED` | `SUPER_ADMIN, PLATFORM_ADMIN, MEMBER` |
| `GENOCLAB` | `REPORT_VALIDATED` | `SENT_TO_CLIENT` | `SUPER_ADMIN, PLATFORM_ADMIN` |
| `GENOCLAB` | `SENT_TO_CLIENT` | `COMPLETED` | `SUPER_ADMIN, PLATFORM_ADMIN, CLIENT` |
| `GENOCLAB` | `COMPLETED` | `ARCHIVED` | `SUPER_ADMIN, PLATFORM_ADMIN` |

</details>
## Résolution des URL de production

Ordre de déclaration, inclusions internes développées. Vue : module.symbole et ligne du fichier de référence. La colonne « HTML » cherche seulement les appels littéraux à la balise URL nommée dans 171 gabarits ; « — » peut désigner un lien dynamique, un formulaire sur la même URL, une redirection, une API ou un accès direct. Une case sans décorateur ne signifie pas accès libre : vérifier aussi les contrôles internes, hérités, middleware et services. La colonne n’infère aucune autorisation de l’existence d’un bouton.

<details><summary>Afficher toutes les routes, y compris API, administration et médias</summary>

| Chemin | Nom | Vue | Décorateurs ou bases | HTML |
|---|---|---|---|---|
| `/healthz` | `healthz` | `plagenor.health.healthz:21` | `never_cache` | `—` |
| `/readyz` | `readyz` | `plagenor.health.readyz:26` | `never_cache` | `—` |
| `/ops/github/database-backup/` | `github_database_backup` | `plagenor.github_backup.github_database_backup:85` | `csrf_exempt, never_cache, require_POST` | `—` |
| `/admin/` | `—` | `SystemAdminSite` | `Django` | `—` |
| `/accounts/login/` | `accounts:login` | `accounts.views.CustomLoginView:44` | `method_decorator(rate_limit('login', limit=20, window=300), name='dispatch'), LoginView` | `oui` |
| `/accounts/logout/` | `accounts:logout` | `accounts.views.CustomLogoutView:94` | `LogoutView` | `oui` |
| `/accounts/register/` | `accounts:register` | `accounts.views.RegisterView:139` | `method_decorator(rate_limit('register', limit=5, window=3600), name='dispatch'), CreateView` | `oui` |
| `/accounts/profile/` | `accounts:profile` | `accounts.views.profile:152` | `login_required` | `oui` |
| `/accounts/convert-guest/` | `accounts:convert_guest` | `accounts.views.convert_guest:199` | `rate_limit('guest_convert', limit=5, window=3600)` | `oui` |
| `/accounts/convert-guest/verify/<str:token>/` | `accounts:convert_guest_verify` | `accounts.views.convert_guest_verify:251` | `—` | `—` |
| `/accounts/force-change-password/` | `accounts:force_change_password` | `accounts.views.force_change_password:322` | `login_required` | `—` |
| `/accounts/password-reset/` | `accounts:password_reset` | `accounts.views.ForgotPasswordView:102` | `method_decorator(rate_limit('pwreset', limit=5, window=3600), name='dispatch'), PasswordResetView` | `oui` |
| `/accounts/password-reset/done/` | `accounts:password_reset_done` | `accounts.views.ForgotPasswordDoneView:110` | `PasswordResetDoneView` | `—` |
| `/accounts/password-reset/confirm/<uidb64>/<token>/` | `accounts:password_reset_confirm` | `accounts.views.ForgotPasswordConfirmView:114` | `PasswordResetConfirmView` | `oui` |
| `/accounts/password-reset/complete/` | `accounts:password_reset_complete` | `accounts.views.ForgotPasswordCompleteView:134` | `PasswordResetCompleteView` | `—` |
| `/accounts/2fa/verify/` | `accounts:two_factor_verify` | `accounts.views.two_factor_verify:392` | `rate_limit('2fa', limit=10, window=300)` | `—` |
| `/accounts/2fa/setup/` | `accounts:two_factor_setup` | `accounts.views.two_factor_setup:428` | `login_required, rate_limit('2fa_setup', limit=10, window=300)` | `oui` |
| `/accounts/2fa/disable/` | `accounts:two_factor_disable` | `accounts.views.two_factor_disable:464` | `login_required, rate_limit('2fa_disable', limit=5, window=300)` | `oui` |
| `/erp/stock/dashboard/` | `erp:stock-dashboard` | `erp.stock_views.stock_dashboard:262` | `login_required, require_GET` | `oui` |
| `/erp/stock/export/` | `erp:stock-export` | `erp.stock_views.stock_export:279` | `login_required, require_GET` | `oui` |
| `/erp/stock/distributions/` | `erp:dispatch-list` | `erp.stock_views.dispatch_list:342` | `login_required, require_GET` | `oui` |
| `/erp/stock/distributions/new/` | `erp:dispatch-create` | `erp.stock_views.dispatch_create:307` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/stock/distribution-sources/` | `erp:dispatch-sources` | `erp.stock_views.dispatch_sources:330` | `login_required, require_GET` | `oui` |
| `/erp/stock/distributions/<uuid:pk>/` | `erp:dispatch-detail` | `erp.stock_views.dispatch_detail:348` | `login_required, require_GET` | `oui` |
| `/erp/stock/returns/<int:pk>/` | `erp:stock-return` | `erp.stock_views.stock_return:369` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc-items/<uuid:pk>/arrange/` | `erp:cdc-item-arrange` | `erp.cdc_exchange_views.item_arrange:153` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/` | `erp:index` | `erp.views.index:80` | `login_required, require_GET` | `oui` |
| `/erp/identify/` | `erp:identify` | `erp.identification.identify:73` | `login_required, require_GET` | `oui` |
| `/erp/identify/<slug:kind>/<uuid:pk>/` | `erp:identify-target` | `erp.identification.identify_target:99` | `login_required, require_GET` | `—` |
| `/erp/labels/<slug:kind>/<uuid:pk>/` | `erp:label` | `erp.identification.label:122` | `login_required, require_GET` | `oui` |
| `/erp/labels/<slug:kind>/<uuid:pk>/qr.png` | `erp:qr-image` | `erp.identification.qr_image:106` | `login_required, require_GET` | `oui` |
| `/erp/reports/` | `erp:reports` | `erp.report_views.report_home:17` | `login_required, require_GET` | `oui` |
| `/erp/preparations/new/` | `erp:preparation-create` | `erp.preparation_views.preparation_create:17` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/preparations/<int:pk>/` | `erp:preparation-detail` | `erp.preparation_views.preparation_detail:35` | `login_required, require_GET` | `oui` |
| `/erp/resource-documents/<slug:target_kind>/<uuid:target_id>/` | `erp:resource-documents` | `erp.safety_views.document_list:28` | `login_required, require_GET` | `oui` |
| `/erp/resource-documents/<slug:target_kind>/<uuid:target_id>/upload/` | `erp:resource-document-upload` | `erp.safety_views.document_upload:44` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/resource-document/<uuid:pk>/` | `erp:resource-document-download` | `erp.safety_views.document_download:62` | `login_required, require_GET` | `oui` |
| `/erp/safety/` | `erp:safety` | `erp.safety_views.safety_home:77` | `login_required, require_GET` | `oui` |
| `/erp/safety/hazards/new/` | `erp:hazard-new` | `erp.safety_views.hazard_edit:85` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/safety/hazards/<uuid:pk>/` | `erp:hazard-edit` | `erp.safety_views.hazard_edit:85` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/safety/rules/new/` | `erp:storage-rule-new` | `erp.safety_views.rule_edit:103` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/safety/rules/<uuid:pk>/` | `erp:storage-rule-edit` | `erp.safety_views.rule_edit:103` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/articles/<uuid:pk>/safety/` | `erp:chemical-edit` | `erp.safety_views.chemical_edit:121` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/alerts/` | `erp:alerts` | `erp.alert_views.alert_list:17` | `login_required, require_GET` | `oui` |
| `/erp/alerts/policy/` | `erp:alert-policy` | `erp.alert_views.alert_policy:32` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/alerts/<slug:signature>/` | `erp:alert-action` | `erp.alert_views.alert_action:52` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/imports/` | `erp:imports` | `erp.import_views.import_home:30` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/imports/mapping/<uuid:pk>/` | `erp:import-mapping` | `erp.import_views.import_mapping:133` | `login_required, require_http_methods(['GET', 'POST'])` | `—` |
| `/erp/imports/template/<slug:kind>/` | `erp:import-template` | `erp.import_views.template_download:54` | `login_required, require_GET` | `oui` |
| `/erp/imports/<uuid:pk>/` | `erp:import-detail` | `erp.import_views.import_detail:65` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/imports/<uuid:pk>/cancel/` | `erp:import-cancel` | `erp.import_views.import_cancel:87` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/imports/<uuid:pk>/report/` | `erp:import-report` | `erp.import_views.import_report:104` | `login_required, require_GET` | `oui` |
| `/erp/procurement/` | `erp:procurement-list` | `erp.procurement_views.plan_list:48` | `login_required, require_GET` | `—` |
| `/erp/procurement/new/` | `erp:procurement-create` | `erp.procurement_views.plan_create:61` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/procurement/<uuid:pk>/` | `erp:procurement-detail` | `erp.procurement_views.plan_detail:78` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/procurement/<uuid:pk>/export/` | `erp:procurement-export` | `erp.procurement_views.plan_export:280` | `login_required, require_GET` | `oui` |
| `/erp/procurement/<uuid:pk>/articles/new/` | `erp:procurement-article` | `erp.procurement_views.plan_article:104` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/procurement/lines/<uuid:pk>/` | `erp:procurement-line` | `erp.procurement_views.plan_line:121` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/procurement/lines/<uuid:pk>/forecast/` | `erp:forecast-detail` | `erp.procurement_views.forecast_detail:140` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/procurement/<uuid:pk>/cdc/` | `erp:procurement-cdc` | `erp.procurement_views.cdc_from_plan:163` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/procurement/<uuid:pk>/order/` | `erp:order-create` | `erp.procurement_views.order_create:180` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/orders/<uuid:pk>/` | `erp:order-detail` | `erp.procurement_views.order_detail:197` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/orders/<uuid:order_id>/lines/new/` | `erp:order-line-new` | `erp.procurement_views.order_line:222` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/orders/<uuid:order_id>/lines/<uuid:pk>/` | `erp:order-line-edit` | `erp.procurement_views.order_line:222` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/orders/lines/<uuid:pk>/receive/` | `erp:order-receive` | `erp.procurement_views.order_receive:243` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/orders/<uuid:pk>/delivery-date/` | `erp:order-date` | `erp.procurement_views.order_date:263` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/planning/` | `erp:planning` | `erp.planning_views.planning_home:67` | `login_required, require_GET` | `oui` |
| `/erp/planning/new/` | `erp:activity-create` | `erp.planning_views.activity_create:119` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/planning/activities/<uuid:pk>/` | `erp:activity-detail` | `erp.planning_views.activity_detail:164` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/planning/activities/<uuid:pk>/schedule/` | `erp:activity-schedule` | `erp.planning_views.activity_schedule:142` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/planning/activities/<uuid:pk>/dependencies/` | `erp:activity-dependencies` | `erp.planning_views.dependencies_edit:186` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/planning/resources/` | `erp:planning-resources` | `erp.planning_views.resource_list:204` | `login_required, require_GET` | `oui` |
| `/erp/planning/resources/new/` | `erp:resource-create` | `erp.planning_views.resource_edit:212` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/planning/resources/<uuid:pk>/` | `erp:resource-edit` | `erp.planning_views.resource_edit:212` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/planning/unavailability/new/` | `erp:unavailability-create` | `erp.planning_views.unavailability_create:229` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/planning/unavailability/<uuid:pk>/end/` | `erp:unavailability-end` | `erp.planning_views.unavailability_end:244` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/runs/` | `erp:run-list` | `erp.consumption_views.run_list:29` | `login_required, require_GET` | `oui` |
| `/erp/runs/request/<uuid:request_id>/new/` | `erp:run-create` | `erp.consumption_views.run_create:42` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/runs/<uuid:pk>/` | `erp:run-detail` | `erp.consumption_views.run_detail:58` | `login_required, require_GET` | `oui` |
| `/erp/runs/<uuid:pk>/procurement/` | `erp:run-procurement` | `erp.consumption_views.run_procurement:73` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/runs/<uuid:pk>/<slug:operation>/` | `erp:run-operation` | `erp.consumption_views.run_operation:86` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/profiles/` | `erp:profile-list` | `erp.consumption_views.profile_list:127` | `login_required, require_GET` | `oui` |
| `/erp/profiles/new/` | `erp:profile-create` | `erp.consumption_views.profile_edit:136` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/profiles/<uuid:pk>/` | `erp:profile-detail` | `erp.consumption_views.profile_detail:154` | `login_required, require_GET` | `oui` |
| `/erp/profiles/<uuid:pk>/edit/` | `erp:profile-edit` | `erp.consumption_views.profile_edit:136` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/profiles/<uuid:profile_id>/rules/new/` | `erp:rule-create` | `erp.consumption_views.rule_edit:164` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/profiles/<uuid:profile_id>/rules/<uuid:pk>/` | `erp:rule-edit` | `erp.consumption_views.rule_edit:164` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/biobank/` | `erp:sample-list` | `erp.biobank_views.sample_list:46` | `login_required, require_GET` | `oui` |
| `/erp/biobank/receive/` | `erp:sample-receive` | `erp.biobank_views.sample_receive:96` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/biobank/requests/<uuid:request_id>/` | `erp:sample-sources` | `erp.biobank_views.source_list:63` | `login_required, require_GET` | `oui` |
| `/erp/biobank/requests/<uuid:request_id>/receive/<str:source_key>/` | `erp:sample-source-receive` | `erp.biobank_views.sample_receive:96` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/biobank/samples/<uuid:pk>/` | `erp:sample-detail` | `erp.biobank_views.sample_detail:130` | `login_required, require_GET` | `oui` |
| `/erp/biobank/samples/<uuid:pk>/<slug:operation>/` | `erp:sample-operation` | `erp.biobank_views.sample_operation:147` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/biobank/positions/` | `erp:position-options` | `erp.biobank_views.position_options:181` | `login_required, require_GET` | `oui` |
| `/erp/biobank/maps/` | `erp:storage-maps` | `erp.biobank_views.storage_maps:197` | `login_required, require_GET` | `oui` |
| `/erp/biobank/maps/<uuid:pk>/` | `erp:storage-grid` | `erp.biobank_views.storage_grid:223` | `login_required, require_GET` | `oui` |
| `/erp/biobank/positions/<uuid:pk>/reserve/` | `erp:position-reserve` | `erp.biobank_views.position_reserve:240` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/biobank/temperatures/new/` | `erp:temperature-create` | `erp.biobank_views.temperature_create:257` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/biobank/incidents/` | `erp:cold-incidents` | `erp.biobank_views.cold_incidents:280` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/biobank/incidents/<uuid:pk>/resolve/` | `erp:incident-resolve` | `erp.biobank_views.incident_resolve:300` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/biobank/transfers/new/` | `erp:mass-transfer` | `erp.biobank_views.mass_transfer:317` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/biobank/transfers/<uuid:pk>/` | `erp:mass-transfer-detail` | `erp.biobank_views.mass_transfer_detail:347` | `login_required, require_GET` | `—` |
| `/erp/cdc/<uuid:pk>/catalogue/` | `erp:cdc-catalogue` | `erp.cdc_completion_views.catalogue:32` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/tables/` | `erp:cdc-tables` | `erp.cdc_completion_views.tables:134` | `login_required, require_GET` | `oui` |
| `/erp/cdc/<uuid:pk>/tables/add/` | `erp:cdc-table-add` | `erp.cdc_completion_views.table_add:165` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/tables/remove/<int:index>/` | `erp:cdc-table-remove` | `erp.cdc_completion_views.table_remove:193` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/import/` | `erp:cdc-import-home` | `erp.cdc_completion_views.import_home:214` | `login_required, require_GET` | `oui` |
| `/erp/cdc/<uuid:pk>/guide/` | `erp:cdc-guide` | `erp.cdc_completion_views.guide:223` | `login_required, require_GET` | `oui` |
| `/erp/cdc/<uuid:pk>/finances/` | `erp:cdc-finance` | `erp.cdc_completion_views.finance:92` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/finances/download/` | `erp:cdc-financial-download` | `erp.cdc_completion_views.financial_download:118` | `login_required, require_GET` | `oui` |
| `/erp/cdc/reuse-preview/<uuid:pk>/` | `erp:cdc-reuse-preview` | `erp.cdc_completion_views.reuse_preview:67` | `login_required, require_http_methods(['GET', 'POST'])` | `—` |
| `/erp/cdc/<uuid:pk>/excel/` | `erp:cdc-workbook` | `erp.cdc_exchange_views.workbook:63` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/excel/download/` | `erp:cdc-workbook-download` | `erp.cdc_exchange_views.workbook_download:88` | `login_required, require_GET` | `oui` |
| `/erp/cdc/excel-preview/<uuid:pk>/` | `erp:cdc-workbook-preview` | `erp.cdc_exchange_views.workbook_preview:106` | `login_required, require_http_methods(['GET', 'POST'])` | `—` |
| `/erp/cdc/<uuid:pk>/lots/new/` | `erp:cdc-lot-create` | `erp.cdc_exchange_views.lot_create:133` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc-lots/<uuid:pk>/retained/` | `erp:cdc-lot-toggle` | `erp.cdc_exchange_views.lot_toggle:176` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc-revisions/<uuid:pk>/restore/` | `erp:cdc-revision-restore` | `erp.cdc_exchange_views.revision_restore:194` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/clauses-library/` | `erp:cdc-clause-library` | `erp.cdc_views.cdc_clause_library:475` | `login_required, require_GET` | `oui` |
| `/erp/cdc/clauses-library/new/` | `erp:cdc-clause-create` | `erp.cdc_views.cdc_clause_edit:487` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/clauses-library/<uuid:pk>/edit/` | `erp:cdc-clause-edit` | `erp.cdc_views.cdc_clause_edit:487` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/clauses-library/<uuid:pk>/revision/` | `erp:cdc-clause-revision` | `erp.cdc_views.cdc_clause_revision:507` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/` | `erp:cdc-list` | `erp.cdc_views.cdc_list:60` | `login_required, require_GET` | `—` |
| `/erp/cdc/new/` | `erp:cdc-create` | `erp.cdc_views.cdc_create:80` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/` | `erp:cdc-detail` | `erp.cdc_views.cdc_detail:99` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/governance/` | `erp:cdc-governance` | `erp.cdc_views.cdc_governance:352` | `login_required, require_GET` | `oui` |
| `/erp/cdc/<uuid:pk>/criteria/export/` | `erp:cdc-criteria-export` | `erp.cdc_views.cdc_criteria_export:367` | `login_required, require_GET` | `oui` |
| `/erp/cdc/<uuid:dossier_id>/criteria/new/` | `erp:cdc-criterion-create` | `erp.cdc_views.cdc_criterion_edit:412` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:dossier_id>/criteria/<uuid:pk>/` | `erp:cdc-criterion-edit` | `erp.cdc_views.cdc_criterion_edit:412` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:dossier_id>/clauses/select/` | `erp:cdc-clause-select` | `erp.cdc_views.cdc_clause_select:436` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/review/` | `erp:cdc-review` | `erp.cdc_views.cdc_review:455` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/duplicate/` | `erp:cdc-duplicate` | `erp.cdc_views.cdc_duplicate:312` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/archive/` | `erp:cdc-archive` | `erp.cdc_views.cdc_archive:325` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/procurement/` | `erp:cdc-procurement` | `erp.cdc_views.cdc_procurement:336` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/information/` | `erp:cdc-consultation` | `erp.cdc_views.cdc_consultation:146` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/approve/` | `erp:cdc-approve` | `erp.cdc_views.cdc_approve:222` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc/<uuid:pk>/clauses/` | `erp:cdc-clauses` | `erp.cdc_views.cdc_clauses:268` | `login_required, require_GET` | `oui` |
| `/erp/cdc/<uuid:pk>/paragraph/` | `erp:cdc-paragraph` | `erp.cdc_views.cdc_paragraph:287` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc-lots/<uuid:pk>/` | `erp:cdc-lot` | `erp.cdc_views.cdc_lot:166` | `login_required, require_GET` | `oui` |
| `/erp/cdc-lots/<uuid:pk>/edit/` | `erp:cdc-lot-edit` | `erp.cdc_views.cdc_lot_edit:181` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc-lots/<uuid:lot_id>/items/new/` | `erp:cdc-item-new` | `erp.cdc_views.cdc_item_edit:199` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc-lots/<uuid:lot_id>/items/<uuid:pk>/` | `erp:cdc-item-edit` | `erp.cdc_views.cdc_item_edit:199` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc-items/<uuid:item_id>/requirements/new/` | `erp:cdc-requirement-create` | `erp.cdc_views.cdc_requirement_edit:386` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc-items/<uuid:item_id>/requirements/<uuid:pk>/` | `erp:cdc-requirement-edit` | `erp.cdc_views.cdc_requirement_edit:386` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/cdc-generations/<uuid:pk>/<slug:extension>/` | `erp:cdc-download` | `erp.cdc_views.cdc_download:242` | `login_required, require_GET` | `oui` |
| `/erp/cdc-revisions/<uuid:pk>/` | `erp:cdc-revision` | `erp.cdc_views.cdc_revision:258` | `login_required, require_GET` | `oui` |
| `/erp/stock/` | `erp:stock-list` | `erp.stock_views.stock_list:37` | `login_required, require_GET` | `oui` |
| `/erp/receipts/new/` | `erp:receipt-create` | `erp.stock_views.receipt_create:88` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/stock/ledger/` | `erp:ledger` | `erp.stock_views.ledger:206` | `login_required, require_GET` | `oui` |
| `/erp/stock/reconcile/` | `erp:reconcile` | `erp.stock_views.reconcile:236` | `login_required, require_GET` | `oui` |
| `/erp/stock/<uuid:pk>/` | `erp:stock-detail` | `erp.stock_views.stock_detail:106` | `login_required, require_GET` | `oui` |
| `/erp/stock/<uuid:pk>/<slug:action>/` | `erp:stock-action` | `erp.stock_views.stock_action:137` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/stock-lots/<uuid:pk>/control/` | `erp:lot-control` | `erp.stock_views.lot_control:244` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/reservations/<uuid:pk>/release/` | `erp:reservation-release` | `erp.stock_views.reservation_release:170` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/movements/<uuid:pk>/reverse/` | `erp:movement-reverse` | `erp.stock_views.movement_reverse:189` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/inventories/` | `erp:inventory-list` | `erp.inventory_views.inventory_list:29` | `login_required, require_GET` | `oui` |
| `/erp/inventories/source-trace/` | `erp:initial-inventory-trace` | `erp.inventory_views.initial_inventory_trace:36` | `login_required, require_GET` | `oui` |
| `/erp/inventories/source-trace/<uuid:pk>/review/` | `erp:initial-inventory-review` | `erp.inventory_views.initial_inventory_review:107` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/inventories/new/` | `erp:inventory-create` | `erp.inventory_views.inventory_create:155` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/inventories/<uuid:pk>/` | `erp:inventory-detail` | `erp.inventory_views.inventory_detail:173` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/inventory-lines/<uuid:pk>/count/` | `erp:inventory-count` | `erp.inventory_views.inventory_count:213` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/tasks/` | `erp:work-list` | `erp.work_views.work_list:22` | `login_required, require_GET` | `oui` |
| `/erp/tasks/new/` | `erp:work-create` | `erp.work_views.work_create:43` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/tasks/<uuid:pk>/` | `erp:work-detail` | `erp.work_views.work_detail:61` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/tasks/<uuid:pk>/delegate/` | `erp:work-delegate` | `erp.work_views.work_delegate:110` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/locations/<uuid:pk>/` | `erp:location` | `erp.views.location_detail:238` | `login_required, require_GET` | `oui` |
| `/erp/audit/` | `erp:audit` | `erp.views.audit_trail:229` | `login_required, require_GET` | `oui` |
| `/erp/articles/<uuid:pk>/` | `erp:article` | `erp.views.article_detail:178` | `login_required, require_GET` | `oui` |
| `/erp/articles/<uuid:pk>/price/` | `erp:price` | `erp.views.price_create:212` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/articles/<uuid:article_id>/conversions/new/` | `erp:conversion_new` | `erp.views.conversion_edit:192` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/articles/<uuid:article_id>/conversions/<uuid:pk>/` | `erp:conversion_edit` | `erp.views.conversion_edit:192` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/<slug:section>/` | `erp:list` | `erp.views.record_list:119` | `login_required, require_GET` | `oui` |
| `/erp/<slug:section>/new/` | `erp:create` | `erp.views.record_edit:143` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/erp/<slug:section>/<uuid:pk>/edit/` | `erp:edit` | `erp.views.record_edit:143` | `login_required, require_http_methods(['GET', 'POST'])` | `oui` |
| `/ibtikar/request/<uuid:pk>/code/` | `ibtikar:code` | `core.ibtikar.views.submit_code:303` | `require_POST, never_cache, rate_limit('ibtikar_reference', limit=20, window=3600)` | `—` |
| `/ibtikar/guest/<uuid:token>/code/` | `ibtikar:guest_code` | `core.ibtikar.views.submit_code:303` | `require_POST, never_cache, rate_limit('ibtikar_reference', limit=20, window=3600)` | `—` |
| `/ibtikar/` | `ibtikar:index` | `core.ibtikar.views.index:69` | `—` | `oui` |
| `/ibtikar/new/<str:code>/` | `ibtikar:new` | `core.ibtikar.views.editor:104` | `never_cache, rate_limit('ibtikar_form_save', limit=30, window=3600)` | `oui` |
| `/ibtikar/request/<uuid:pk>/` | `ibtikar:detail` | `core.ibtikar.views.detail:182` | `never_cache` | `oui` |
| `/ibtikar/request/<uuid:pk>/edit/` | `ibtikar:edit` | `core.ibtikar.views.editor:104` | `never_cache, rate_limit('ibtikar_form_save', limit=30, window=3600)` | `—` |
| `/ibtikar/request/<uuid:pk>/staff/` | `ibtikar:staff` | `core.ibtikar.views.staff_editor:221` | `never_cache` | `oui` |
| `/ibtikar/guest/<uuid:token>/` | `ibtikar:guest_detail` | `core.ibtikar.views.detail:182` | `never_cache` | `—` |
| `/ibtikar/guest/<uuid:token>/edit/` | `ibtikar:guest_edit` | `core.ibtikar.views.editor:104` | `never_cache, rate_limit('ibtikar_form_save', limit=30, window=3600)` | `—` |
| `/ibtikar/attachment/<uuid:pk>/` | `ibtikar:attachment` | `core.ibtikar.views.attachment:249` | `never_cache` | `—` |
| `/ibtikar/estimate/<str:code>/` | `ibtikar:estimate` | `core.ibtikar.views.estimate:268` | `require_POST, never_cache, rate_limit('ibtikar_estimate', limit=120, window=300)` | `—` |
| `/dashboard/ops/services/` | `dashboard:ops_services` | `dashboard.views.admin_ops.services:1142` | `admin_required` | `oui` |
| `/dashboard/` | `dashboard:router` | `dashboard.views.dashboard_router:6` | `login_required` | `oui` |
| `/dashboard/home/` | `dashboard:superadmin` | `dashboard.views.superadmin.index:37` | `superadmin_required` | `oui` |
| `/dashboard/home/user/<int:pk>/toggle/` | `dashboard:superadmin_user_toggle` | `dashboard.views.superadmin.user_toggle_active:216` | `superadmin_required` | `oui` |
| `/dashboard/home/member/<int:pk>/toggle/` | `dashboard:superadmin_member_toggle` | `dashboard.views.superadmin.member_toggle_available:228` | `superadmin_required` | `oui` |
| `/dashboard/home/member/<int:pk>/techniques/` | `dashboard:superadmin_member_techniques` | `dashboard.views.superadmin.member_assign_techniques:240` | `superadmin_required` | `oui` |
| `/dashboard/home/service/create/` | `dashboard:superadmin_service_create` | `dashboard.views.superadmin.service_create:252` | `superadmin_required` | `oui` |
| `/dashboard/home/service/<uuid:pk>/delete/` | `dashboard:superadmin_service_delete` | `dashboard.views.superadmin.service_delete:277` | `superadmin_required` | `oui` |
| `/dashboard/home/service/<uuid:pk>/reactivate/` | `dashboard:superadmin_service_reactivate` | `dashboard.views.superadmin.service_reactivate:355` | `superadmin_required` | `oui` |
| `/dashboard/home/technique/create/` | `dashboard:superadmin_technique_create` | `dashboard.views.superadmin.technique_create:288` | `superadmin_required` | `oui` |
| `/dashboard/home/technique/<int:pk>/delete/` | `dashboard:superadmin_technique_delete` | `dashboard.views.superadmin.technique_delete:310` | `superadmin_required` | `oui` |
| `/dashboard/home/technique/<int:pk>/edit/` | `dashboard:superadmin_technique_edit` | `dashboard.views.superadmin.technique_edit:321` | `superadmin_required` | `oui` |
| `/dashboard/home/technique/<int:pk>/reactivate/` | `dashboard:superadmin_technique_reactivate` | `dashboard.views.superadmin.technique_reactivate:343` | `superadmin_required` | `oui` |
| `/dashboard/home/user/<int:pk>/reset-2fa/` | `dashboard:superadmin_reset_2fa` | `dashboard.views.superadmin.reset_2fa:469` | `superadmin_required` | `oui` |
| `/dashboard/home/announcement/create/` | `dashboard:superadmin_announcement_create` | `dashboard.views.superadmin.announcement_create:415` | `superadmin_required` | `oui` |
| `/dashboard/home/announcement/<int:pk>/toggle/` | `dashboard:superadmin_announcement_toggle` | `dashboard.views.superadmin.announcement_toggle:447` | `superadmin_required` | `oui` |
| `/dashboard/home/announcement/<int:pk>/delete/` | `dashboard:superadmin_announcement_delete` | `dashboard.views.superadmin.announcement_delete:459` | `superadmin_required` | `oui` |
| `/dashboard/home/content/update/` | `dashboard:superadmin_content_update` | `dashboard.views.superadmin.content_update:380` | `superadmin_required` | `—` |
| `/dashboard/home/content/save/` | `dashboard:superadmin_content_save` | `dashboard.views.superadmin.content_save:496` | `superadmin_required` | `oui` |
| `/dashboard/home/content/delete-key/` | `dashboard:superadmin_content_delete_key` | `dashboard.views.superadmin.content_delete_key:539` | `superadmin_required` | `oui` |
| `/dashboard/home/content/<int:pk>/delete/` | `dashboard:superadmin_content_delete` | `dashboard.views.superadmin.content_delete:367` | `superadmin_required` | `—` |
| `/dashboard/home/service/<uuid:pk>/edit/` | `dashboard:superadmin_service_edit` | `dashboard.views.superadmin.service_edit:650` | `admin_required` | `oui` |
| `/dashboard/home/template/<str:template_type>/download/` | `dashboard:superadmin_template_download` | `dashboard.views.superadmin.download_template:1090` | `superadmin_required` | `—` |
| `/dashboard/home/backup/` | `dashboard:superadmin_backup` | `dashboard.views.superadmin.backup_now:886` | `superadmin_required` | `oui` |
| `/dashboard/home/user/create/` | `dashboard:superadmin_user_create` | `dashboard.views.superadmin.create_user:923` | `superadmin_required` | `oui` |
| `/dashboard/home/user/<int:pk>/edit/` | `dashboard:superadmin_user_edit` | `dashboard.views.superadmin.user_edit:971` | `superadmin_required` | `oui` |
| `/dashboard/home/force-transition/<uuid:pk>/` | `dashboard:superadmin_force_transition` | `dashboard.views.superadmin.force_transition_view:1019` | `superadmin_required` | `oui` |
| `/dashboard/home/budget-override/<uuid:pk>/` | `dashboard:superadmin_budget_override` | `dashboard.views.superadmin.budget_override_view:1039` | `superadmin_required` | `oui` |
| `/dashboard/home/payment-method/create/` | `dashboard:superadmin_payment_method_create` | `dashboard.views.superadmin.add_payment_method:1055` | `superadmin_required` | `oui` |
| `/dashboard/home/template-upload/` | `dashboard:superadmin_template_upload` | `dashboard.views.superadmin.upload_template:1078` | `superadmin_required` | `—` |
| `/dashboard/home/reset-revenue/` | `dashboard:superadmin_reset_revenue` | `dashboard.views.superadmin.reset_revenue:1110` | `superadmin_required` | `oui` |
| `/dashboard/home/restore/` | `dashboard:superadmin_restore` | `dashboard.views.superadmin.restore_db:1156` | `superadmin_required` | `oui` |
| `/dashboard/home/export-emails/` | `dashboard:superadmin_export_emails` | `dashboard.views.superadmin.export_emails:1126` | `superadmin_required` | `oui` |
| `/dashboard/home/user/<int:pk>/reset/` | `dashboard:superadmin_reset_account` | `dashboard.views.superadmin.reset_account:1204` | `superadmin_required` | `oui` |
| `/dashboard/ops/` | `dashboard:admin_ops` | `dashboard.views.admin_ops.index:38` | `admin_required` | `oui` |
| `/dashboard/ops/request/<uuid:pk>/` | `dashboard:admin_request_detail` | `dashboard.views.admin_ops.request_detail:198` | `admin_required` | `oui` |
| `/dashboard/ops/transition/<uuid:pk>/` | `dashboard:admin_transition` | `dashboard.views.admin_ops.transition_request:247` | `admin_required` | `oui` |
| `/dashboard/ops/assign/<uuid:pk>/` | `dashboard:admin_assign` | `dashboard.views.admin_ops.assign_request:262` | `admin_required` | `oui` |
| `/dashboard/ops/observers/<uuid:pk>/` | `dashboard:admin_manage_observers` | `dashboard.views.admin_ops.manage_observers:536` | `admin_required` | `oui` |
| `/dashboard/ops/platform-note/<uuid:pk>/` | `dashboard:admin_platform_note` | `dashboard.views.admin_ops.platform_note_view:398` | `login_required` | `oui` |
| `/dashboard/ops/quote/<uuid:pk>/download/` | `dashboard:download_quote` | `dashboard.views.admin_ops.download_quote:466` | `login_required` | `oui` |
| `/dashboard/ops/invoice/<uuid:pk>/download/` | `dashboard:download_invoice` | `dashboard.views.admin_ops.download_invoice:504` | `login_required` | `oui` |
| `/dashboard/ops/points/<int:member_pk>/` | `dashboard:admin_award_points` | `dashboard.views.admin_ops.award_points:608` | `admin_required` | `oui` |
| `/dashboard/ops/cheer/<int:member_pk>/` | `dashboard:admin_send_cheer` | `dashboard.views.admin_ops.send_cheer:669` | `admin_required` | `oui` |
| `/dashboard/ops/gift/<int:member_pk>/` | `dashboard:admin_upload_gift` | `dashboard.views.admin_ops.upload_gift:641` | `admin_required` | `oui` |
| `/dashboard/ops/report/<uuid:pk>/` | `dashboard:admin_report_review` | `dashboard.views.admin_ops.report_review:706` | `admin_required` | `oui` |
| `/dashboard/ops/cost/<uuid:pk>/` | `dashboard:admin_adjust_cost` | `dashboard.views.admin_ops.adjust_cost:745` | `admin_required` | `oui` |
| `/dashboard/ops/appointment/<uuid:pk>/` | `dashboard:admin_modify_appointment` | `dashboard.views.admin_ops.modify_appointment:685` | `admin_required` | `oui` |
| `/dashboard/ops/invoice/<uuid:pk>/cancel/` | `dashboard:cancel_invoice` | `dashboard.views.admin_ops.cancel_invoice:1125` | `login_required` | `oui` |
| `/dashboard/api/service/<str:service_code>/estimate/` | `dashboard:cost_estimate` | `dashboard.views.service_form_api.cost_estimate:194` | `require_POST, never_cache` | `oui` |
| `/dashboard/ops/financial-visibility/` | `dashboard:financial_visibility` | `dashboard.views.admin_ops.financial_visibility:1099` | `admin_required` | `oui` |
| `/dashboard/ops/billing/<uuid:pk>/` | `dashboard:admin_assign_billing` | `dashboard.views.admin_ops.assign_billing:1086` | `admin_required, transaction.atomic` | `oui` |
| `/dashboard/ops/quote/<uuid:pk>/` | `dashboard:admin_prepare_quote` | `dashboard.views.admin_ops.prepare_quote:802` | `admin_required, transaction.atomic` | `oui` |
| `/dashboard/ops/invoice/<uuid:pk>/` | `dashboard:admin_generate_invoice` | `dashboard.views.admin_ops.generate_invoice:931` | `admin_required` | `oui` |
| `/dashboard/ops/payment/<uuid:pk>/` | `dashboard:admin_confirm_payment` | `dashboard.views.admin_ops.confirm_payment:1053` | `admin_required` | `oui` |
| `/dashboard/analyst/` | `dashboard:analyst` | `dashboard.views.analyst.index:28` | `analyst_required` | `oui` |
| `/dashboard/analyst/accept/<uuid:pk>/` | `dashboard:analyst_accept` | `dashboard.views.analyst.accept_task:132` | `analyst_required` | `oui` |
| `/dashboard/analyst/decline/<uuid:pk>/` | `dashboard:analyst_decline` | `dashboard.views.analyst.decline_task:147` | `analyst_required` | `oui` |
| `/dashboard/analyst/action/<uuid:pk>/` | `dashboard:analyst_action` | `dashboard.views.analyst.workflow_action:183` | `analyst_required` | `oui` |
| `/dashboard/analyst/upload/<uuid:pk>/` | `dashboard:analyst_upload_report` | `dashboard.views.analyst.upload_report:370` | `analyst_required` | `oui` |
| `/dashboard/analyst/appointment/<uuid:pk>/` | `dashboard:analyst_suggest_appointment` | `dashboard.views.analyst.suggest_appointment:212` | `analyst_required` | `oui` |
| `/dashboard/analyst/alt-date/<uuid:pk>/accept/` | `dashboard:analyst_accept_alt_date` | `dashboard.views.analyst.accept_alt_date:278` | `analyst_required` | `oui` |
| `/dashboard/analyst/alt-date/<uuid:pk>/decline/` | `dashboard:analyst_decline_alt_date` | `dashboard.views.analyst.decline_alt_date:329` | `analyst_required` | `oui` |
| `/dashboard/analyst/request/<uuid:pk>/` | `dashboard:analyst_request_detail` | `dashboard.views.analyst.request_detail:248` | `analyst_required` | `oui` |
| `/dashboard/analyst/collect-gift/` | `dashboard:analyst_collect_gift` | `dashboard.views.analyst.collect_gift:412` | `analyst_required` | `oui` |
| `/dashboard/finance/` | `dashboard:finance` | `dashboard.views.finance.index:27` | `finance_required` | `oui` |
| `/dashboard/finance/validate/<uuid:pk>/` | `dashboard:finance_validate` | `dashboard.views.finance.validate_budget:78` | `finance_required` | `oui` |
| `/dashboard/finance/payment/<uuid:pk>/` | `dashboard:finance_payment_status` | `dashboard.views.finance.update_payment_status:109` | `finance_required` | `oui` |
| `/dashboard/requester/` | `dashboard:requester` | `dashboard.views.requester.index:28` | `requester_required` | `oui` |
| `/dashboard/requester/request/<uuid:pk>/` | `dashboard:requester_request_detail` | `dashboard.views.requester.request_detail:81` | `requester_required` | `oui` |
| `/dashboard/requester/create/` | `dashboard:requester_create` | `dashboard.views.requester.create_request:190` | `requester_required` | `—` |
| `/dashboard/requester/confirm/<uuid:pk>/` | `dashboard:requester_confirm` | `dashboard.views.requester.confirm_receipt:206` | `requester_required` | `oui` |
| `/dashboard/requester/rate/<uuid:pk>/` | `dashboard:requester_rate` | `dashboard.views.requester.rate_service:312` | `requester_required` | `oui` |
| `/dashboard/requester/appointment/<uuid:pk>/confirm/` | `dashboard:requester_confirm_appointment` | `dashboard.views.requester.confirm_appointment:243` | `requester_required` | `oui` |
| `/dashboard/requester/ibtikar-code/<uuid:pk>/` | `dashboard:requester_ibtikar_code` | `dashboard.views.requester.submit_ibtikar_code:289` | `requester_required` | `oui` |
| `/dashboard/requester/declare-balance/` | `dashboard:requester_declare_balance` | `dashboard.views.requester.declare_ibtikar_balance:149` | `requester_required` | `oui` |
| `/dashboard/requester/alt-date/<uuid:pk>/` | `dashboard:requester_alt_date` | `dashboard.views.requester.suggest_alternative_date:252` | `requester_required` | `oui` |
| `/dashboard/client/` | `dashboard:client` | `dashboard.views.client.index:30` | `client_required` | `oui` |
| `/dashboard/client/request/<uuid:pk>/` | `dashboard:client_request_detail` | `dashboard.views.client.request_detail:80` | `client_required` | `oui` |
| `/dashboard/client/create/` | `dashboard:client_create` | `dashboard.views.client.create_request:144` | `client_required` | `oui` |
| `/dashboard/client/quote/<uuid:pk>/accept/` | `dashboard:client_accept_quote` | `dashboard.views.client.accept_quote:197` | `client_required` | `oui` |
| `/dashboard/client/quote/<uuid:pk>/reject/` | `dashboard:client_reject_quote` | `dashboard.views.client.reject_quote:211` | `client_required` | `oui` |
| `/dashboard/client/order/<uuid:pk>/upload/` | `dashboard:client_upload_order` | `dashboard.views.client.upload_order:224` | `client_required` | `oui` |
| `/dashboard/client/payment/<uuid:pk>/upload/` | `dashboard:client_upload_payment` | `dashboard.views.client.upload_payment_receipt:258` | `client_required` | `oui` |
| `/dashboard/client/appointment/<uuid:pk>/confirm/` | `dashboard:client_confirm_appointment` | `dashboard.views.client.confirm_appointment:292` | `client_required` | `oui` |
| `/dashboard/client/confirm/<uuid:pk>/` | `dashboard:client_confirm` | `dashboard.views.client.confirm_receipt:301` | `client_required` | `oui` |
| `/dashboard/client/rate/<uuid:pk>/` | `dashboard:client_rate` | `dashboard.views.client.rate_service:374` | `client_required` | `oui` |
| `/dashboard/client/alt-date/<uuid:pk>/` | `dashboard:client_alt_date` | `dashboard.views.client.suggest_alternative_date:337` | `client_required` | `oui` |
| `/dashboard/api/service-form/<str:service_code>/` | `dashboard:service_form_fragment` | `dashboard.views.service_form_api.service_form_fragment:12` | `—` | `—` |
| `/dashboard/api/service/<uuid:service_pk>/pricing/` | `dashboard:pricing_list_api` | `dashboard.views.pricing_api.pricing_list:159` | `admin_required, never_cache, require_GET` | `—` |
| `/dashboard/api/service/<uuid:service_pk>/pricing/add/` | `dashboard:pricing_add_api` | `dashboard.views.pricing_api.pricing_add:173` | `admin_required, never_cache, require_POST` | `—` |
| `/dashboard/api/pricing/<int:pricing_pk>/` | `dashboard:pricing_update_api` | `dashboard.views.pricing_api.pricing_update:192` | `admin_required, never_cache, require_POST` | `—` |
| `/dashboard/api/pricing/<int:pricing_pk>/delete/` | `dashboard:pricing_delete_api` | `dashboard.views.pricing_api.pricing_delete:211` | `admin_required, never_cache, require_POST` | `—` |
| `/dashboard/qr/<uuid:pk>/` | `dashboard:report_qr` | `dashboard.views.qrcode_view.report_qr:11` | `login_required` | `oui` |
| `/dashboard/message/<uuid:pk>/` | `dashboard:send_message` | `dashboard.views.messaging.send_message:11` | `login_required` | `oui` |
| `/dashboard/audit-log/` | `dashboard:audit_log` | `dashboard.views.superadmin.audit_log:554` | `superadmin_required` | `oui` |
| `/dashboard/revenue-archives/` | `dashboard:revenue_archives` | `dashboard.views.superadmin.revenue_archives:908` | `superadmin_required` | `oui` |
| `/dashboard/stats/` | `dashboard:stats` | `dashboard.views.stats.stats_view:44` | `login_required` | `oui` |
| `/dashboard/stats/export/` | `dashboard:stats_export` | `dashboard.views.stats.stats_export:63` | `login_required` | `oui` |
| `/documents/ibtikar-form/<uuid:request_id>/` | `documents:ibtikar_form` | `documents.views.ibtikar_form_view:202` | `login_required` | `oui` |
| `/documents/guest/ibtikar-form/<uuid:token>/` | `documents:guest_ibtikar_form` | `documents.views.guest_ibtikar_form_view:212` | `—` | `oui` |
| `/documents/platform-note/<uuid:request_id>/` | `documents:platform_note` | `documents.views.platform_note_view:231` | `login_required` | `oui` |
| `/documents/quote/<uuid:request_id>/` | `documents:quote` | `documents.views.quote_view:242` | `login_required` | `—` |
| `/documents/reception-form/<uuid:request_id>/` | `documents:reception_form` | `documents.views.reception_form_view:255` | `login_required` | `oui` |
| `/documents/templates/` | `documents:template_list` | `documents.views.template_list:270` | `admin_required` | `oui` |
| `/documents/templates/create/` | `documents:template_create` | `documents.views.template_create:360` | `admin_required` | `oui` |
| `/documents/templates/<int:pk>/` | `documents:template_detail` | `documents.views.template_detail:398` | `admin_required` | `oui` |
| `/documents/templates/<int:pk>/edit/` | `documents:template_edit` | `documents.views.template_edit:406` | `admin_required` | `oui` |
| `/documents/templates/<int:pk>/delete/` | `documents:template_delete` | `documents.views.template_delete:460` | `admin_required` | `oui` |
| `/documents/templates/<int:pk>/toggle/` | `documents:template_toggle` | `documents.views.template_toggle_active:475` | `admin_required` | `oui` |
| `/documents/blocks/` | `documents:block_list` | `documents.views.block_list:500` | `admin_required` | `oui` |
| `/documents/blocks/create/` | `documents:block_create` | `documents.views.block_create:656` | `admin_required` | `oui` |
| `/documents/blocks/<int:pk>/edit/` | `documents:block_edit` | `documents.views.block_edit:661` | `admin_required` | `oui` |
| `/documents/blocks/<int:pk>/delete/` | `documents:block_delete` | `documents.views.block_delete:666` | `admin_required` | `oui` |
| `/documents/blocks/<int:pk>/toggle/` | `documents:block_toggle` | `documents.views.block_toggle_active:676` | `admin_required` | `oui` |
| `/notifications/<int:pk>/click/` | `notifications:click` | `notifications.views.notification_click:18` | `login_required` | `oui` |
| `/notifications/mark-all-read/` | `notifications:mark_all_read` | `notifications.views.mark_all_read:92` | `login_required` | `oui` |
| `/i18n/` | `—` | `django.conf.urls.i18n` | `Django` | `—` |
| `/jsi18n/` | `javascript-catalog` | `django.views.i18n.JavaScriptCatalog` | `Django` | `oui` |
| `/report/<uuid:token>/` | `report_view` | `dashboard.views.report.report_viewer:34` | `—` | `oui` |
| `/report/<uuid:token>/delivered/` | `report_mark_delivered` | `dashboard.views.report.mark_report_delivered:53` | `require_POST, rate_limit('report_delivery', limit=30, window=3600)` | `oui` |
| `/report/<uuid:token>/rate/` | `report_rate` | `dashboard.views.report.rate_report:102` | `rate_limit('report_rating', limit=10, window=3600)` | `oui` |
| `/report/<uuid:token>/acknowledge/` | `report_acknowledge` | `dashboard.views.report.acknowledge_citation:127` | `require_POST, rate_limit('report_citation', limit=20, window=3600)` | `oui` |
| `/report/<uuid:token>/download/` | `report_download` | `dashboard.views.report.download_report:139` | `—` | `oui` |
| `/media/reports/<path:path>` | `protected_report_media` | `dashboard.views.report.protected_report_media:184` | `—` | `—` |
| `/media/<path:path>` | `serve_media` | `dashboard.views.report.serve_media:261` | `—` | `—` |
| `/` | `home` | `dashboard.views_public.home:29` | `—` | `oui` |
| `/about/` | `about` | `dashboard.views_public.about:34` | `—` | `oui` |
| `/services/` | `services` | `dashboard.views_public.services:81` | `—` | `oui` |
| `/contact/` | `contact` | `dashboard.views_public.contact:118` | `—` | `oui` |
| `/help/` | `help` | `dashboard.views_public.help_center:122` | `—` | `oui` |
| `/track/` | `track` | `dashboard.views_public.track:86` | `—` | `oui` |
| `/guest-submit/` | `guest_submit` | `dashboard.views_public.guest_submit:188` | `rate_limit('guest_submit', limit=10, window=3600)` | `oui` |
| `/track/ibtikar-code/<uuid:token>/` | `guest_ibtikar_code` | `dashboard.views_public.guest_ibtikar_code:348` | `—` | `oui` |
| `/service/<str:service_code>/detail/` | `service_detail` | `dashboard.views_public.service_detail:133` | `—` | `oui` |
| `/service/<str:service_code>/` | `service_landing` | `dashboard.views_public.service_landing:144` | `—` | `oui` |
| `/switch-language/` | `switch_language` | `dashboard.views_public.switch_language:376` | `require_POST` | `—` |
| `/confidentialite/` | `privacy` | `dashboard.views_public.privacy:38` | `—` | `oui` |
| `/mes-donnees/export/` | `export_my_data` | `dashboard.views_public.export_my_data:44` | `—` | `oui` |

</details>
