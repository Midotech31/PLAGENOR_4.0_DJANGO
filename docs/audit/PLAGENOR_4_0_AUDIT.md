# PLAGENOR 4.0 — audit du 22 décembre 2026

**Développement `dev/plagenor-station-20261222` · non déployé · qualification incomplète.** Dernière qualification locale : 1 876 tests PostgreSQL, 28 tests SQLite ciblés et 9 parcours du stock sur `d780a9a`. [Mesures et contrôles](PLAGENOR_4_0_VERIFICATION.md) : les collisions de documents, la navigation du stock et les lectures répétées sont corrigées ; l’alerte de dépendance O05 reste ouverte. Branche locale d’origine : `audit/plagenor-20261222`. Les risques les plus sérieux reproduits sur données synthétiques concernent la remise d'un résultat, la réalité du débit et le double mouvement de stock. Des correctifs et des tests sont livrés. Aucun incident sur un dossier réel n'est déduit de ces essais. Décision de mise en service suspendue aux [conditions de reprise](PLAGENOR_4_0_HANDOVER.md).

**Résultat du lot initial.** 1 865 tests PostgreSQL réussis sans omission ; 303 scénarios navigateur réussis sur trois projets, plus recontrôle ciblé des libellés. Restent en particulier les preuves de libération scientifique, le contrôle nominatif d'affectation, le rapprochement institutionnel et la recette hébergée.

## Référence vérifiée avant modification

- Espace autorisé initialement sans dépôt. Clone limité à 40 niveaux, toutes branches, sans remise à zéro ; état propre. `main`, `origin/main`, HEAD distant (connecteur GitHub et Git) : **80b08bdd39b8bbf75ede17659a5c26d84240f12c**, 10 octobre 2026, PR 86. 41 références distantes dont le pointeur HEAD ; `v4.0.0-rc1` plus ancien (`cf33983`). Historique proche : charge préparée `822340c`, langue des tests `547eab8`, libellé d'affectation rapide `31ffcde`. Base séparée en lecture de comparaison. Ni README ni AGENTS/override dans ce dépôt ; consignes de session et CLAUDE.md examinées. Le HANDOVER.md de juin (`e83c6ec`) n'établit pas la version déployée.
- **Render** : connecteur en lecture, service `plagenor` (`srv-d8ti62n7f7vs73f4m010`), Docker/main, non suspendu, sonde `/readyz`. Déploiement affiché live `dep-db59mv7avr4c73etpss0`, 10 octobre 2026 20:11:56 UTC : même SHA complet. GET publics sur https://plagenor.onrender.com : `/healthz` → status ok (processus) ; `/readyz` → status ok, database ok, commit identique (SELECT 1). Constat ponctuel : ni schéma, ni persistance des pièces, ni sauvegarde, ni livraison SMTP démontrés. Pas de session métier, pas de consultation nominative.
- [Inventaire reproductible](INVENTORY.md) : 323 entrées URL dont trois délégations, 303 vues locales, 38 routes sans lien nommé littéral, 108 modèles, 109 formulaires, 21 inscriptions admin, 97 migrations avant correction. Y figurent aussi les services, champs conditionnels, rôles par transition, exports, tâches et intégrations. Une route non liée peut être utilisée par script ou redirection. La carte statique ne vaut pas test de toutes les permissions. [Vérifications](PLAGENOR_4_0_VERIFICATION.md) et [priorités](PLAGENOR_4_0_PLAN.md).

## Architecture observée

```mermaid
flowchart TD
  A["Navigateur FR / AR / EN"] --> B["Gunicorn et Django • plagenor/urls.py"]
  B --> C["accounts + dashboard + core/ibtikar"]
  B --> D["erp + CDC"]
  C --> E["core/workflow • transactions"]
  D --> F["erp/services • opérations"]
  E --> G["ORM • base configurée"]
  F --> G
  E --> H["notifications • après commit"]
  H --> I["Boîte interne / SMTP"]
  C --> J["documents • DOCX / LibreOffice"]
  J --> K["Fichiers locaux ou stockage objet"]
```

```mermaid
flowchart TD
  A["User + MemberProfile"] --> R["Request • canal, service, responsable"]
  R --> I["IbtikarSubmission • révisions et pièces"]
  R --> H["RequestHistory • transitions et débit"]
  R --> F["Invoice • circuit commercial"]
  R --> S["BiologicalSample • parent et événements"]
  R --> T["AnalysisRun"]
  S --> U["RunInput"]
  T --> U
  T --> V["RunRequirement / RunAllocation"]
  V --> W["StockReservation"]
  W --> X["StockContainer / StockLot"]
  X --> Y["StockMovement / StockEntry"]
  S --> L["Location • capacité"]
  X --> L
```

Les flèches indiquent les rattachements fonctionnels, pas des cardinalités. Le fichier de rapport de la demande n'est pas une version analytique signée par série. Gestion des médias et de la base distinctes : pas d'atomicité distribuée. Les effets post-commit peuvent échouer sans annuler l'écriture ; aucune garantie de livraison unique ou de relance durable observée.

```mermaid
flowchart TD
  A["Soumission"] --> B["IBTIKAR • pédagogie, finance, note et code"]
  A --> C["GENOCLAB • devis, accord, commande, facture"]
  B --> D["Affectation puis rendez-vous"]
  C --> D
  D --> E["Réception puis analyse"]
  E --> F["IBTIKAR"]
  E --> G["Commercial • paiement selon parcours"]
  F --> H["Rapport déposé"]
  G --> H
  H --> I["Revue enregistrée"]
  I --> J["Envoi au destinataire"]
  J --> K["Réception explicite du titulaire"]
  K --> L["Clôture ou archivage"]
  H --> M["Révision demandée"]
  M --> H
```

Trajet nominal du logiciel, sans valeur normative. Rejet, devis refusé, réaffectation, report de rendez-vous et variantes : voir graphe tabulaire dans l'inventaire. Annulation de série ≠ annulation du dossier. Une révision de fichier ne démontre pas une reprise analytique documentée. Aucune nouvelle obligation universelle de paiement préalable.

## Registre unique

D = défaut reproduit, R = risque non démontré sur dossier réel, P = décision institutionnelle, A = amélioration. Les fichiers sont relatifs au dépôt ; la colonne preuve renvoie aux tests et commandes du journal. **PASS** désigne le scénario local ciblé, jamais le domaine entier.

| ID · gravité · nature | Reproduction → constat / attendu et cause | Correction et principaux fichiers | Preuve / état |
|---|---|---|---|
| R01 P0 D · rapports | Déposer ou demander une révision puis consulter la pièce ; l'état seul et les chemins de consultation confondaient revue, diffusion et réception. Une ancienne revue ne doit pas libérer la nouvelle pièce. | `dashboard/views/{report,client,requester}.py`, gabarits : dernière chaîne de revue et d'envoi non forcés, droit du demandeur ou lien invité selon canal, aperçu interne distinct, confirmation explicite atomique, échec de stockage privé et réessayable. | `dashboard.test_report_boundaries`, `test_audit_routes` PASS |
| F01 P0 D · budget | Prix 80 DA et solde 27,15 : le plancher laissait croire à 80 débités. Reprise après absence de solde et concurrence pouvaient dissocier historique, indicateur et compte. | `core/{financial,workflow,models,admin}.py`, 0043 : verrouillage, attendu/appliqué distincts, unicité d'événement, pas de réécriture via admin. Confirmation administrative sans accusé bloquée. | `core.test_audit_integrity` et `test_settlement_postgres` PASS |
| S01 P0 D · stock et série | Réserver pour une série, consommer par le stock seul, inverser après confirmation ou rouvrir une réservation close : registres contradictoires. | `erp/services/{stock,consumption,procurement}.py` : débit de série dans son opération, invalidation de la proposition obsolète, contrôles de contexte verrouillés, refus de restitution incompatible, annulation légitime conservée. | `erp.test_stock_run_integrity` et `test_run_operation_guard` PASS |
| S02 P1 D · disponibilité | Lot expiré sans date limite dérivée, contenant détruit ou lieu inactif : libération, transfert inverse ou planning acceptaient une disponibilité fictive. | `erp/services/{planning,stock}.py` : vérifier le lot à nouveau ; regrouper les allocations par besoin au lieu de les relire en boucle. | `erp.test_consumption` et S01 PASS |
| S03 P1 D · confidentialité | Avec accès stock seul consulter tableau, recherche ou export : des motifs et références de demandes non autorisées pouvaient apparaître. | `erp/services/{reports,stock_reporting}.py`, `erp/stock_{forms,views}.py` et détail : limiter données, actions et liens au périmètre. | `erp.test_stock_run_integrity`, `test_reports` PASS |
| A01 P1 D · affectation | Préparer puis désactiver un membre, affecter par action générique, remplacer après refus, simuler une écriture échouée. Réponse antérieure et charge incohérentes, contrôles divergents. | `core/assignment.py`, `dashboard/views/{admin_ops,analyst}.py` : mode et motifs partagés, décision sur état courant, révocation/charge et historique atomiques. | `dashboard.test_assignment_lifecycle` PASS ; cas nominatif BLOCKED |
| A02 P1 D · organisation | Ouvrir une demande devenue inactive puis reprendre une ancienne action ou proposer une date invalide. Des liens et des entrées directes divergeaient. | `dashboard/appointments.py`, `erp/services/{links,biobank}.py`, vues et `templates/erp/request_actions.html` : contrôle du contexte ; stockage et deux planifications dans Organisation, IBTIKAR dans Documents, droits sur destination. | `dashboard.test_alternative_appointment`, A01 PASS |
| I01 P1 D · IBTIKAR | Corriger un formulaire archivé, rejouer un code, modifier une autre rubrique : filtres incomplets et attribution du tarif altérée. Un caractère non ASCII pouvait s'étendre en lettres acceptées. | `core/ibtikar/{forms,services,views}.py` : verrou, propriétaire/canal/révision, attribution, rejet explicite plutôt que conversion ambiguë, saisie d'origine dans la révision pour les champs concernés. | `core.test_ibtikar_{administrative,hybrid}`, `test_audit_integrity` PASS |
| B01 P1 D · routes parallèles | Aperçu DOCX d'un devis brouillon, ancien rapport transmis de nouveau, prix après clôture, archives et demande de révision partiellement écrite. Des raccourcis contournaient les règles spécialisées. | `dashboard/views/admin_ops.py`, `documents/views.py`, `core/workflow.py`, tableaux de bord : garde de phase, cohérence du paiement, transaction et motifs conservés hors journaux et messages techniques. | `dashboard.test_audit_routes` et `core.test_audit_integrity` PASS |
| D01 P1 D · dépendances | Audit des versions épinglées : alertes pour Django, Pillow et pypdf ; l'exposition de chaque chemin n'est pas démontrée. | `requirements.txt`, trois versions uniquement, réexamen des dépendances transitives. | pip-audit et pip check PASS à la date de l'essai |
| U01 P2 D · navigation | Réduire l'écran ; liens et changement de langue hors zone. Bouton de stockage restant en français en AR/EN. | `static/css/main.css`, catalogues gettext, navigation au clavier et sans JS. | `e2e/public-navigation.spec.js` et `assignment.spec.js` ; résultats détaillés au journal |
| U02 P2 D · impression | Convertir le modèle IBTIKAR en PDF ; grille Word contradictoire, séparateur large de 4,45 cm et titre replié. | `documents/document_design.py`, définition de grille et invalidation du cache. | `documents.test_document_preservation`, rendu comparé PASS |
| U03 P2 A · photos | Ouvrir WGS : le visuel repousse l'accès au-delà du premier écran. | `scripts/retouch_presentation.py`, `static/images/retouched/`, `templates/includes/service_*.html`, `static/css/service-access.css`. [Sources, dérivés, corrections](PHOTOS.md). | `e2e/equipment.spec.js` et [captures](screens/) |
| Q01 P0 R · libération | Réviser un dossier : impossible d'établir par le seul modèle la correspondance unique fichier brut → interprétation → version signée. Pouvoir administratif ≠ habilitation scientifique. | Avant qualification : spécifier les versions, preuves, corrections et délégations ; ne jamais déduire un résultat d'un dépôt. | BLOCKED : décision qualité et traçabilité de bout en bout |
| Q02 P1 P · périmètre et prix | Ni libellé de technique, ni tarif affiché, ni budget déclaré ne prouvent une habilitation ou un droit. | Valider registre de compétences, canaux, exemptions, arrondis, date d'effet, corrections et signatures ; pas de recalcul historique. | BLOCKED : autorités compétentes |
| O01 P1 R · exploitation | Durée des liens invités, anciennes pièces sans historique, accès financiers aux pièces, sauvegarde des médias, relance des courriels et journalisation des chemins hors application non attestés. | Revue d'accès et conservation, restauration incluant objets et test de livraison en environnement autorisé. | NOT TESTED en environnement hébergé |
| O02 P2 R · charge | Le cas mesuré de planning ne couvre pas les gros exports, l'historique volumineux ni toutes les listes. | Mesurer tailles, pagination et plans SQL sur un jeu synthétique dimensionné avant index supplémentaire. | NOT TESTED à l'échelle réelle |
| D02 P1 D · exports statistiques | Préparer deux téléchargements dans la même seconde sans lire le premier : le DOCX et le XLSX du premier contiennent les filtres ou le total du second. Nom partagé. | `dashboard/views/stats.py`, `documents/{generators,stats_excel}.py` : espace isolé par réponse, suppression à la fermeture ou en cas d’échec. | PASS, `StatsViewAndExportTests` |
| D03 P1 D · cache documentaire | Interrompre une copie : le chemin final incomplet reste visible. Deux rendus de même référence le même jour réutilisent leur source. | `documents/{views,generators}.py` : noms intermédiaires distincts, copie en zone temporaire et remplacement atomique, nettoyage même après échec. | PASS, `DocumentViewCoverageTests` |
| D04 P1 D · PDF | Une sortie sans PDF avec code 0 pouvait réutiliser un ancien homonyme ; un délai dépassé pouvait laisser tourner un descendant du lanceur. | `documents/pdf_converter.py` : répertoire propre, vérification de signature et remplacement du fichier, arrêt du groupe dédié sous POSIX. | PASS, `PdfConverterTests` ; pas d’affirmation sur UNO ou les descendants Windows |
| S04 P2 D · navigation stock | La pagination conservait seulement q/state et les liens de détail abandonnaient les filtres. Le magasinier changeait de périmètre sans le vouloir. | `templates/erp/{pagination,stock_list}.html` : conserver la recherche, le périmètre et les colonnes répétées ; réinitialiser la page lors du changement de vue. | PASS, `ScientificStockTests.test_stock_paging_and_drilldown_preserve_filter_and_multiple_columns` |
| O03 P2 D · lectures répétées | Compteurs individuels et relations relues dans les boucles des écrans administratifs. | `core/productivity.py`, `dashboard/views/{superadmin,admin_ops}.py` : agrégats filtrés et préchargement, sans changement du calcul de référence. | PASS, `OperationalDashboardMetricsTests`, mesures dans le journal |
| O04 P1 R · construction | `COPY . .` sans exclusion locale pouvait intégrer bases, variables privées et répertoire Git de la station. | `.dockerignore` : exclure données opérateur, caches et outillage. | PASS pour contexte Buildx avec témoins, image complète non construite localement |
| O05 P2 R · dépendance | [Avis Pillow GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9), publié le 21/12, actualisé le 22/12 : dépendance signalée, aucun appel à ImageMath trouvé dans le code suivi. | Surveiller la publication d’une version corrigée, réévaluer les dépendances indirectes et rejouer tests et audit. | FAIL pip-audit ; ne pas masquer l’alerte ni confondre présence du paquet et incident |

## Sources et limites scientifiques

- `CDC_PLAGENOR_Accreditation_ISO17025_Sanger_2026_VF_02-12_2026.pdf` (45 pages, consultation 27/SME/SDFM/SG/ESSBO/2026, CPTC p. 15 art. 01 ; extrait lignes 678–694, 783–784) : dernier périmètre **proposé** repéré, non médical, Sanger ABI 3500. Vérification de séquence/construction, identification microbienne sur matériel déclaré pur et caractérisation ciblée de variants humains ou non humains. NGS, fragments/STR, fabrication autonome d'amorces, MALDI-TOF, PCR autonome et diagnostic médical hors de cette portée. L'existence d'une prestation hors portée ne justifie pas son retrait du catalogue. Réception du marché ≠ validation de méthode ou décision ALGERAC. Ni exemplaire signé applicable ni preuve d'accréditation établis.
- `Prompt final — Audit et intégration complète des formulaires IBTIKAR dans PLAGENOR 4.0.md` (13–22, 463–487) et `RAPPORT_LIVRAISON_IBTIKAR_PLAGENOR_2026-09-19.md` (33–39, 64–80) : dix familles et rubriques demandeur, réception, opérateur, administration, institution. Ce sont des exigences ou comptes rendus à recouper ; `docs/ibtikar_forms.md`, `docs/IBTIKAR_FICHE_HYBRIDE.md` et `PLAGENOR_4.0_REFERENCE.md` décrivent l'application.
- `HANDOVER_PLAGENOR_4_0_GPT_WORK_2026-10-09.md`, rubrique Canaux (390–410) et `HANDOVER_PLAGENOR_4_0_2026-09-20.md` (369–376) : choix public académique IBTIKAR ou commercial GENOCLAB ; ventilation interne GENOCLAB / ESSBO OHB par exploitation. Le précédent traitement différencié de TVA, l'exemple 200 000 DZD de `PLAGENOR 4.docx` (69), `Ibtikar canvas PLAGENOR-ESSBO VF 2025.ods` (415) et `project_memory.md` (44, plancher et absence de solde) ne constituent pas une décision fiscale. Paramètres historiques dont 19 % inchangés. Pas de politique trouvée permettant d'assimiler estimation, réservation, engagement, liquidation et remboursement.
- Registre YAML et `core/ibtikar/definitions.json` : dix liens de prestation observés publiquement ; voir versions et sections par code dans l'inventaire. Les références fabricants [ABI 3500/3500xL, 4401661c](https://documents.thermofisher.com/TFS-Assets/LSG/manuals/4401661.pdf) et [MiSeq](https://www.illumina.com/systems/sequencing-platforms/miseq.html) identifient des familles d'appareils, pas le parc effectivement qualifié ni une version de procédure locale. Aucune nouvelle condition de méthode introduite.

| Famille | Constat logiciel et limite restant à qualifier par le responsable |
|---|---|
| SeqS / Seq02 | Champs par famille et pièces du dossier. Liaison indivisible entre orientation, identifiant d'amorce, référence versionnée, chromatogramme, ambiguïtés, interprétation et rapport amendé non démontrée. Un fichier accepté ne suffit pas à conclure. |
| IMT | Une pièce jointe générique ne démontre pas une méthode, une version de bibliothèque, une confiance justifiée ou le traitement d'un résultat non concluant. Aucun seuil déduit. |
| Illumina-Microbial-WGS | Exigence textuelle de pureté repérée (définition vers ligne 8891 et YAML vers 129). Pas de preuve positive de vérification à la réception établie ; ne pas confondre déclaration, éligibilité, qualité du traitement et interprétation. Validation de procédure en attente. |
| PS, PCR, CAN | Contrôles de formulaire, conservation des saisies concernées au lieu d'une conversion silencieuse ; alphabet, orientation, unités et critères par méthode à faire approuver. Aucun protocole déduit du code. |
| GDE, Lyoph, PSM | Schémas et impressions présents ; complétude service par service, méthode et disponibilité réelle à confirmer. PSM ne prouve pas l'existence d'autres prestations. |

Le modèle porte des observations, références documentaires, équipements, blocages de disponibilité, incidents et actions. Il ne suffit pas à démontrer la bonne version de SOP à la date du travail, une habilitation opposable, un étalonnage valide, la conservation de chaque brut ou la vérification d'efficacité d'une action corrective. Un dossier « fermé » ne prouve pas ces éléments. Une décision de portée, une validation technique, une revue scientifique et une décision administrative restent distinctes.

## Parcours, couverture et usage

| Module / rôles | État, variation et preuve locale | Fonctionnel / usage quotidien |
|---|---|---|
| Accès public, catalogue, invité, titulaire | FR/EN/AR, dix familles (schéma), deux canaux ; choix, brouillon, soumission, accès personnel, navigation et DOCX. `core.test_ibtikar_forms`, `core.test_ibtikar_hybrid`, navigateur. | Utilisable sur parcours testés ; terminologie et exhaustivité de traduction à relire. |
| Admin Ops, analyste, observateur | Code IBTIKAR ou facture GENOCLAB → affectation, confirmation/refus, remplacement, rendez-vous, état fermé, lien direct ; IMT trilingue navigateur. | Éligibilité logicielle vérifiée sur données fictives. Le cas réel et la validité du référentiel des compétences restent ouverts. |
| Stock, gestionnaire et délégué | Réception (lot, fournisseur, date, lieu, unité), quarantaine, libération, réservation, débit partiel, annulation, retour, correction, rapprochement. `erp.test_stock_scientific`, `test_operations`, S01–S03. | Fonctionnel dans les scénarios testés. Distinction physique/réservé/disponible indispensable : pour un contenant utilisable disponible = physique − réservé, un lot bloqué n'est pas une ressource. Unités non convertibles à garder séparées. Correction après confirmation de série à traiter par une procédure coordonnée ; usage réel à qualifier. |
| Biobanque, délégations de lieu | Réception depuis demande, filiation, capacité et position réservée, retour, transfert, consommation terminale et événements. `erp.test_biobank` et concurrence PG. | Parcours testés fonctionnels ; pas d'exclusivité universelle des lieux. Ergonomie en manipulation réelle et fiabilité des codes physiques non testées. |
| Planning, ressources et achats | Créneau adjacent, conflit, indisponibilité, maintenance, tâche récurrente, échantillon non reçu, manque de stock, commande et livraison partielle. `erp.test_{planning,consumption,procurement}`. | Contrôles utiles ; revalidation nécessaire après modification. Limite réelle de série et couverture des autorisations instrumentales non attestées. |
| CDC, Admin Ops, délégataire | Création native, délégation, version, prévisualisation, contrôle d'import, nouvelle tentative, export et restauration. `erp.test_cdc_workflow.CdcDelegationHttpTests.test_admin_ops_can_create_and_delegate_from_native_form`. | Préparation par Admin Ops déjà présente. Recette de marché et signature restent humaines. |
| Documents, finance, admins, client, analyste | Brouillon, accord/rejet, facture, dépôt, révision, revue, diffusion, confirmation, historique. IBTIKAR et commercial dont OHB. Tests R01/F01/B01, SMTP local seulement. | Parcours administratifs partiels ; diffusion clinique et conformité fiscale non établies. |
| Administration, notifications, reprise | Historique en lecture, transition forcée, échecs post-commit, restauration CDC. `core.test_audit_integrity`, `notifications.test_workflow_delivery`. | Rôles à réconcilier avec délégations ; pas de test du transport ou de la sauvegarde réels. |

La matrice croise des preuves complémentaires, pas toutes les combinaisons possibles de rôle × service × langue. Les vues d'exploitation restent volumineuses. Les règles redondantes ont été rapprochées pour les chemins démontrés (affectation, rendez-vous, code, pièces et stock). Reste à maîtriser la dérive entre gabarits, transitions génériques, mises à jour directes et signaux. Ni refonte de pile ni nouvel index spéculatif.
