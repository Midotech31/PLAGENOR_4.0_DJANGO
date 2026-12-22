# Passation — PLAGENOR 4.0 — 22 décembre 2026

**NOT DEPLOYED / NON DÉPLOYÉ. Décision : pas de mise en production sur la seule base de ces essais.**

## Suite sur station — 22 décembre 2026

**Branche de développement GitHub : `dev/plagenor-station-20261222`. Non déployée.** La passation initiale ci-dessous décrit le premier lot local `a824ded`, avant synchronisation. GitHub et Render indiquaient `80b08bdd39b8bbf75ede17659a5c26d84240f12c` sur main. La station conserve les commits détaillés sur `work/plagenor-station-20261222` ; le connecteur GitHub regroupe les commits, avec comparaison des arbres Git complets avant publication.

| Source locale | Commit de contenu GitHub | Objet |
|---|---|---|
| `a824ded7cda6ae1902e00d79b39d8d01dcf0e6f7` | `395c1246ab67875171865467bc1d4ebe53c525b6` | Audit initial et correctifs associés, historique détaillé plus bas. |
| `8ac30e315a524ec0fdfc225bfe8c3647276fc97e` | `579428bc834319bc21ac6dd408cf4eb535cc9a9b` | 1e4414c, fb7fcb1, 8fdaa54 : navigation et requêtes ; eee948c, 29583e2 : PDF ; 8ac30e3 : contexte Docker. |
| `d780a9a6d1f2e0c75759ee8d8d55247deaaa3060` | `872a44d01da084ec4d248538a07e614df0b23d95` | 2b9c9ed, 359c5c7, d780a9a : isolation et reprise après erreur documentaire ; tests de configuration. Arbre applicatif `e037ad3e0fe988b8eae5b32de3658e4635d21876`. |

Seuls les quatre rapports d’audit suivent ce dernier arbre. Vérifier les versions avec `git fetch origin dev/plagenor-station-20261222` puis `git diff --exit-code work/plagenor-station-20261222 FETCH_HEAD` sur la station. Les deux historiques ont des identifiants différents ; éviter de fusionner ces deux représentations entre elles. Pour poursuivre depuis GitHub, partir de la branche distante dans un espace de travail propre. Sur la station, la branche locale détaillée et le répertoire de test privé ne font pas partie des fichiers à envoyer.

Aucune migration nouvelle depuis `a824ded`. La migration 0043 du premier lot reste à qualifier avant toute fusion. Retour du lot station : repartir de l’arbre de `395c124` dans un espace distinct. Avant livraison : traiter O05, contrôler la CI du SHA distant, revalider les téléchargements sur le stockage de recette, puis lever les réserves ci-dessous. Aucune action entreprise sur une base ou un compte réel.

## Passation initiale (avant la reprise sur station)

- Référence observée GitHub et Render : `80b08bdd39b8bbf75ede17659a5c26d84240f12c`. Local `main` inchangée. Branche de travail `audit/plagenor-20261222`. Dernier changement de code et tests : `2f209a63eedf36e277099da113edba8962f0ed45`. La tête de livraison inclut ensuite les documents et les captures ; l'identifier par `git rev-parse audit/plagenor-20261222` ou `git bundle list-heads ../PLAGENOR_4_0_local.bundle`.
- Implémenté et contrôlé localement : voir [audit et registre unique](PLAGENOR_4_0_AUDIT.md), [inventaire](INVENTORY.md), [plan](PLAGENOR_4_0_PLAN.md), [journal](PLAGENOR_4_0_VERIFICATION.md), [photographies et correspondances](PHOTOS.md) et [captures](screens/). Aucun dépôt distant, compte réel, rôle, stock, pièce hébergée, branche publiée ou instance distante modifié. Aucune préproduction, aucun déploiement, aucune dépense.
- L'affectation IMT et le placement nominal des quatre actions existaient déjà dans la base. Des chemins divergents et des états obsolètes ont été corrigés. Pour un compte donné, vérifier le dossier dans l'état attendu (IBTIKAR_CODE_SUBMITTED / INVOICE_GENERATED, ou remplacement ou réaffectation autorisés), puis les motifs affichés sous les critères d'éligibilité. Un texte de technique compatible, même dans les deux langues, ne suffit pas pour attester une habilitation. Pas de compte nominatif dans les essais ou les preuves.

## Changements par groupe

| Révisions locales | Contenu et point de contrôle |
|---|---|
| 3a8d770 | Trois versions de dépendances concernées par l'audit. Tester le conteneur de recette et les convertisseurs natifs avant toute publication. |
| 53c312d, 2d92aa2 | IBTIKAR, observations et contrôle de prix, administration de consultation, règlement et migration unique 0043. |
| b5f3aa2, 3e88c33 | Séparation lecture/revue/réception, historique d'envoi, tiers refusés, objet manquant ou indisponible. |
| 5f439d1, afad249 | Affectation, réponse, réaffectation, liens de contexte et créneaux ; critères et raisons communs. |
| d43a90c, f93de00 | Liens série–stock–demande, rapprochement, rapports, clôture, achats et disponibilité de planning. |
| c53dade, 0a7e813, d7869ba, 5453c23, 2f209a6 | Photos et cartes, navigation, textes AR/EN, impression commune IBTIKAR, contrôle des libellés en navigateur. |
| 5dbc503, 8ed8918, 299027e | Suites de revue : routes parallèles, justificatifs privés, permissions et motifs de révision. |
| 89405d5, feb1919, 2601e2f | Contrats de tests actualisés et renforcés (dossiers persistés, destinataire, devis, saisies, réservation). |
| 4dd0705, d0e3653 et livraison documentaire | Carte reproductible, rapport, priorités, preuves et passation. |

Pour l'inventaire exact des fichiers : `git diff --name-status 80b08bdd..audit/plagenor-20261222` ; détail par commit : `git log --reverse --stat 80b08bdd..audit/plagenor-20261222`.

## Données et retour arrière

- `core/migrations/0043_settlement_evidence.py` ajoute deux montants décimaux nullables (12,2) dans RequestHistory : `ibtikar_expected` et `ibtikar_applied`. Attendu positif uniquement sur COMPLETED pour l'événement enregistré, appliqué compris entre 0 et attendu ou NULL si solde absent ; unicité partielle par demande. Un enregistrement antérieur avec deux NULL ne permet pas d'inférer un montant. Pas de reconstitution. L'indicateur historique existant est conservé ; confirmer séparément les cas anciens avant toute réouverture. Les contraintes ne protègent pas à elles seules contre les interventions SQL privilégiées.
- Un dossier ancien sans historique suffisant de revue/envoi peut perdre l'accès externe. Faire examiner sa chaîne de preuve et la pièce réellement revue ; ne pas fabriquer d'événement pour rétablir un lien. Les pièces restent dans leur stockage ; pas de migration des médias. Prévoir le contrôle des nouvelles révisions conservant les valeurs initiales selon les droits et la durée de conservation approuvés.
- Stock : aucun mouvement de régularisation, aucun nouveau solde initial. Un débit associé à une série confirmée ne doit plus être annulé par un mouvement isolé. Faire valider une procédure de contrepassation coordonnée ; distinguer une réservation annulée de matière réellement consommée.
- Avant une future installation autorisée : fenêtre de maintenance, sauvegarde cohérente base et médias, essai de restauration avec versions compatibles, estimation de la durée de verrouillage de 0043 et des traitements de démarrage. Éviter une période avec anciens et nouveaux écrivains simultanés. Vérifier cache des documents, traductions compilées et collecte des statiques. En cas d'incident, geler les écritures, conserver preuves et nouvelles transactions, privilégier une correction compatible ou une restauration **dans une cible distincte** avec rapprochement. Une inversion de 0043 effacerait les nouveaux montants ; un simple retour de code pourrait réintroduire les anciens débits. Aucun retour arrière en production effectué.

## Reprise exacte

Le fichier `PLAGENOR_4_0_local.bundle` contient l'historique **incrémental** de la branche et les captures, pas une base de données, des dépendances installées ou le dépôt initial. Son prérequis est le SHA complet de référence. Sur une copie **autorisée** qui contient déjà cet objet, se placer à la racine et mettre le bundle dans le dossier parent. Si la branche de livraison est déjà présente, se limiter à vérifier son SHA. Sinon choisir un nouveau nom libre ; les commandes suivantes ne déploient rien et ne remplacent aucun fichier du répertoire courant.

```sh
git status --short --branch
git cat-file -t 80b08bdd39b8bbf75ede17659a5c26d84240f12c
git bundle verify ../PLAGENOR_4_0_local.bundle
git bundle list-heads ../PLAGENOR_4_0_local.bundle
git fetch --no-tags ../PLAGENOR_4_0_local.bundle refs/heads/audit/plagenor-20261222:refs/heads/revue/plagenor-20261222
git diff --check 80b08bdd..revue/plagenor-20261222
```

Pour rejouer, utiliser uniquement une copie de développement isolée de la branche livrée, environnement Python neuf, sans .env ni secrets hérités, stockage jetable, dépendances `requirements-dev.txt` et `npm ci`, gettext, LibreOffice, PostgreSQL jetable et navigateurs locaux. Le journal détaille les versions et les options de la session. **Ne pas exécuter les commandes ci-dessous dans un environnement de production.** Exemple local SQLite sans variables héritées, dans un shell de test dont PATH ne référence que les outils autorisés :

```sh
localqa() {
  test ! -e .env || return 1
  env -i PATH="$PATH" LANG=C.UTF-8 PYTHON_DOTENV_DISABLED=1 DEBUG=true \
    SECRET_KEY=disposable-local-only PUBLIC_BASE_URL=https://qa.invalid \
    ALLOWED_HOSTS=localhost,127.0.0.1,testserver AWS_EC2_METADATA_DISABLED=true \
    EMAIL_BACKEND=django.core.mail.backends.locmem.EmailBackend "$@"
}
localqa python manage.py check
localqa python manage.py makemigrations --check --dry-run
localqa python manage.py compilemessages -l ar -l en --ignore=node_modules
localqa python -m coverage run manage.py test --noinput -v 2
localqa python -m coverage report --fail-under=100
localqa env CI=true PLAYWRIGHT_BROWSERS_PATH="$PWD/../browsers" node_modules/.bin/playwright test --retries=0 --reporter=line
```

En complément, **après création et contrôle d'une instance jetable indépendante** d'écoute 127.0.0.1:55486 uniquement, rôle local agent autorisé à créer la base de test, base auditqa vide et médias locaux, reproduire la suite PostgreSQL. Ce n'est pas la base de restauration ni celle de l'hébergeur.

```sh
localqa env DATABASE_URL=postgresql://agent@127.0.0.1:55486/auditqa DATABASE_SSL_REQUIRE=false \
  DEBUG=false REQUIRE_SMTP=false REQUIRE_PERSISTENT_MEDIA_STORAGE=false SECURE_SSL_REDIRECT=false \
  TOTP_ENCRYPTION_KEY="$(python -c 'import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')" \
  python manage.py test --noinput -v 2
```

### Portes de sortie encore ouvertes

- [ ] Arbitrages Q01 et Q02 écrits et datés ; habilitation du signataire et traçabilité de l'original jusqu'à l'amendement vérifiées.
- [ ] Vérification institutionnelle de la situation du compte signalé et revue des liens invités, comptes privilégiés et archives atypiques.
- [ ] Recette multi-rôle sur un environnement autorisé, correction et retour de série confirmée, tests utilisateurs avec stock et emplacements représentatifs, revue FR/AR/EN y compris impressions.
- [ ] CI et image de déploiement exactes, volumes, restauration conjointe médias/base, observabilité, relance du courrier, décision HSTS et essai de reprise qualifiés.
- [ ] Décision explicite du responsable avant toute migration distante ou publication. **Aucune de ces opérations n'est lancée ni programmée.**
