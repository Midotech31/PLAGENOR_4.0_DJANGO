"""Render the 2026-12-22 baseline from Git objects; no Django imports or live data."""
import ast
from collections import Counter, defaultdict
from functools import cache
import json
from pathlib import Path
import re
import subprocess

BASE = '80b08bdd39b8bbf75ede17659a5c26d84240f12c'
ROOT = Path(__file__).resolve().parents[1]
APPS = ('accounts', 'core', 'dashboard', 'documents', 'erp', 'notifications', 'plagenor')


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT).decode('utf-8-sig')


@cache
def source(path):
    return git('show', f'{BASE}:{path}')


@cache
def tree(path):
    return ast.parse(source(path), path)


def assigned(path, name):
    for node in tree(path).body:
        if isinstance(node, ast.AnnAssign) and ast.unparse(node.target) == name:
            return node.value
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == name:
            return node.value
    raise LookupError((path, name))


def urls(module, files, prefix='/'):
    """Walk include() in declaration order; delegated Django routes appear once."""
    path = module.replace('.', '/') + '.py'
    aliases = {}
    for node in tree(path).body:
        if isinstance(node, ast.ImportFrom):
            package = module.rsplit('.', node.level)[0] if node.level else ''
            imports = '.'.join(filter(None, (package, node.module)))
            for item in node.names:
                aliases[item.asname or item.name] = imports + '.' + item.name
    namespace = next((n.value.value + ':' for n in tree(path).body
                      if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == 'app_name'), '')
    for call in assigned(path, 'urlpatterns').elts:
        if ast.unparse(call.func) != 'path':
            raise ValueError(ast.unparse(call))
        route = prefix + ast.literal_eval(call.args[0])
        view = ast.unparse(call.args[1]).removesuffix('.as_view()')
        if view.startswith('include('):
            inc = ast.literal_eval(call.args[1].args[0])
            if inc.startswith('django.'):
                yield route, '—', inc, 'Django'
            else:
                yield from urls(inc, files, route)
            continue
        if view == 'admin.site.urls':
            yield route, '—', 'SystemAdminSite', 'Django'
            continue
        name = namespace + next(ast.literal_eval(k.value) for k in call.keywords if k.arg == 'name')
        first, *parts = view.split('.')
        symbol = '.'.join([aliases[first], *parts])
        if symbol.startswith('django.'):
            yield route, name, symbol, 'Django'
            continue
        mod, func = symbol.rsplit('.', 1)
        stem = mod.replace('.', '/')
        target = stem + '.py' if stem + '.py' in files else stem + '/__init__.py'
        obj = next(n for n in tree(target).body if getattr(n, 'name', '') == func)
        tags = [ast.unparse(d) for d in obj.decorator_list]
        if isinstance(obj, ast.ClassDef):
            tags += [ast.unparse(b) for b in obj.bases]
        yield route, name, f'{symbol}:{obj.lineno}', ', '.join(tags) or '—'


def fields(paths):
    """Local Django declarations, not framework or automatically generated models."""
    groups = defaultdict(lambda: defaultdict(list))
    for path in paths:
        for item in ast.walk(tree(path)):
            if isinstance(item, ast.ClassDef):
                bases = {ast.unparse(b).split('.')[-1] for b in item.bases}
                if bases & {'Model', 'AbstractUser', 'Record', 'ImmutableRecord', 'CodedRecord'}:
                    abstract = any(isinstance(n, ast.ClassDef) and n.name == 'Meta'
                                   and any(ast.unparse(stmt) == 'abstract = True' for stmt in n.body)
                                   for n in item.body)
                    if not abstract:
                        groups['Modèles'][path].append(item.name)
                if any(b.endswith(('Form', 'FormSet')) for b in bases):
                    groups['Formulaires et jeux de formulaires'][path].append(item.name)
            if isinstance(item, ast.Call) and ast.unparse(item.func) in ('admin.register', 'admin.site.register'):
                groups['Modèles enregistrés dans l’administration technique'][path].append(ast.unparse(item.args[0]))
            if isinstance(item, ast.Call) and ast.unparse(item.func).endswith('formset_factory'):
                groups['Fabriques de jeux de formulaires'][path].append(f'{ast.unparse(item.args[0])} (L{item.lineno})')
    return groups


def data_controls(profile):
    """Count explicit ORM declarations, not database state or implicit FK indexes."""
    controls = Counter()
    for path in profile:
        for node in ast.walk(tree(path)):
            if not isinstance(node, ast.Call):
                continue
            for k in node.keywords:
                if k.arg == 'on_delete':
                    controls[ast.unparse(k.value).split('.')[-1]] += 1
            field = ast.unparse(node.func).split('.')[-1]
            if field in {'Index', 'CheckConstraint', 'UniqueConstraint'}:
                controls[field] += 1
            if field == 'DecimalField':
                spec = {k.arg: ast.unparse(k.value) for k in node.keywords}
                controls['Decimal(%s,%s)' % (spec.get('max_digits'), spec.get('decimal_places'))] += 1
    return ', '.join(f'{label} : {controls[label]}' for label in sorted(controls))


def erp_choices(model_paths):
    for path in model_paths:
        if not path.startswith('erp/models/'):
            continue
        for obj in tree(path).body:
            if not isinstance(obj, ast.ClassDef):
                continue
            for child in obj.body:
                if not isinstance(child, ast.ClassDef) or child.name not in {'Status', 'Stage', 'Kind', 'Mode'}:
                    continue
                yield obj.name + '.' + child.name, child


def choice_names(node):
    return ', '.join(n.targets[0].id for n in node.body if isinstance(n, ast.Assign))


def edges():
    perms = assigned('core/workflow.py', 'ROLE_PERMISSIONS')
    admins = ast.literal_eval(assigned('core/workflow.py', '_ADMINS'))
    roles = {}
    for key, value in zip(perms.keys, perms.values, strict=True):
        if isinstance(value, ast.BinOp) and ast.unparse(value.left) == '_ADMINS':
            names = admins + ast.literal_eval(value.right)
        else:
            names = admins if ast.unparse(value) == '_ADMINS' else ast.literal_eval(value)
        roles[ast.literal_eval(key)] = ', '.join(names)
    grouped = defaultdict(list)
    for channel in ('IBTIKAR', 'GENOCLAB'):
        graph = ast.literal_eval(assigned('core/state_machine.py', channel + '_TRANSITIONS'))
        for start, ends in graph.items():
            for end in sorted(ends):
                grouped[start, end].append(channel)
    for (start, end), channels in grouped.items():
        yield ' + '.join(channels), start, end, roles.get((start, end), 'ABSENT')


def table(header, rows):
    print('| ' + ' | '.join(header) + ' |')
    print('|' + '---|' * len(header))
    for row in rows:
        print('| ' + ' | '.join('`' + x.replace('|', r'\|') + '`' for x in row) + ' |')
    print()


def main():
    files = git('ls-tree', '-r', '--name-only', BASE).splitlines()
    application = [f for f in files if f.split('/')[0] in APPS and f.endswith('.py')
                   and not Path(f).name.startswith('test') and '/tests/' not in f and '/migrations/' not in f]
    html = [f for f in files if 'templates/' in f and f.endswith('.html')]
    tags = set()
    for template in html:
        tags.update(re.findall(r"""{%\s*url\s+['"]([\w:-]+)['"]""", source(template)))
    routes = list(urls('plagenor.urls', files))
    handlers = {r[2] for r in routes if r[3] != 'Django'}
    missing_tags = sum(1 for r in routes if r[1] not in tags)
    groups = fields(application)
    print(f"""# Inventaire de référence — PLAGENOR 4.0

Révision Git `{BASE}`. Reconstruction : `python scripts/audit_inventory.py > docs/audit/INVENTORY.md` à la racine du dépôt contenant cette révision. Lecture des objets Git sans import de Django. Ce relevé **précède les corrections** ; les essais et écarts sont dans le rapport de vérification.

Les {len(routes)} entrées incluent trois délégations Django (administration, traduction, catalogue JavaScript). Les autres pointent vers {len(handlers)} vues locales distinctes. Pour {missing_tags} entrées au total, aucune balise de lien nommée littérale n’a été trouvée dans les gabarits. Les contrôles indiqués sont des indices de lecture, pas une preuve de refus côté serveur.

## Domaines et contrôles à rapprocher

- `plagenor/urls.py` distribue les routes. Configuration `plagenor/settings.py` : FR, EN, AR ; Africa/Algiers. Préférence de compte, CSP, authentification, sessions, CSRF et changement de mot de passe via middlewares. Le bootstrap de sessions de test n’est présent que dans `plagenor/urls_e2e.py`, exclu du décompte des routes.
- `dashboard/views/*.py` : `superadmin_required` → SUPER_ADMIN ; `admin_required` → SUPER_ADMIN ou PLATFORM_ADMIN ; `finance_required` → FINANCE ou SUPER_ADMIN ; `analyst_required` → MEMBER. Les deux décorateurs `requester_required` et `client_required` admettent CLIENT et REQUESTER actifs. L’objet, le canal et l’état doivent encore être vérifiés. `plagenor/admin.py` exige un membre du personnel actif avec le rôle SUPER_ADMIN pour le site technique.
- `core/ibtikar/views.py` : propriétaire, administration, finance, analyste affecté ou informé selon `may_read` ; invités via jeton de la demande. Édition et compléments séparés. `documents/views.py` contrôle le téléchargement par objet. Les médias et rapports passent par `dashboard/views/report.py` ; un lien à jeton n’atteste pas une validation scientifique.
- `erp/permissions.py` : les deux administrateurs actifs sont gestionnaires. Les rôles MEMBER et FINANCE relèvent aussi de l’équipe ; délégations actives, catégorie, lieu, tâche et demande modulent les droits. Lire conjointement `erp/services/{{links,work,cdc}}.py` pour l’affectation, la lecture des observateurs, les coûts et les visas. Sections ERP dynamiques : articles, catégories, unités, tiers, types de lieu, lieux et délégations.
- Les signaux `accounts/signals.py` et `core/signals.py` créent le profil membre, recalculent la charge après enregistrement/suppression et suspendent l’affichage des estimations sur certaines modifications de tarifs. Les mises à jour de masse ne déclenchent pas automatiquement `post_save`.

## Services et schémas

`services_registry/` et `core/ibtikar/definitions.json`. Les numéros de version proviennent du code ; aucune homologation de méthode n’en découle. Les nombres de champs incluent ceux qui sont conditionnels et ne mesurent pas la complétude d’un dossier. Le catalogue effectif dépend de `Service.active` et du canal.

""".rstrip() + '\n')
    definitions = json.loads(source('core/ibtikar/definitions.json'))['services']
    catalogue = []
    for path in files:
        if path.startswith('services_registry/') and path.endswith('.yaml'):
            data = dict(re.findall(r'^(service_code|version): (.+)$', source(path), re.M))
            code = data['service_code']
            schema = definitions[code]
            counts = '/'.join(str(len(schema[k])) for k in ('applicant', 'parameters', 'samples', 'staff', 'attachments'))
            catalogue.append((code, schema['title']['fr'], data['version'].strip('"'), schema['source_version'],
                              counts, '/'.join(sorted(schema['title']))))
    table(('Code', 'Intitulé', 'YAML', 'Source indiquée par le schéma', 'Demandeur/paramètres/échantillons/personnel/pièces', 'Titres'), catalogue)
    print("""## Documents et intégrations

- `documents/generators.py` : fiche IBTIKAR (moteur commun `ibtikar_canonical.py`), note de plateforme, devis, réception, états statistiques et facture. `genoclab_layout.py` et `archives.py` : mise en page commerciale et conservation d’originaux ; `stats_excel.py` : classeur statistique. Gabarits et blocs éditables ; convertisseur PDF LibreOffice dans `pdf_converter.py`. Ne pas confondre un rapport déposé et une pièce générée.
- `erp/cdc/` + `erp/services/cdc*.py` : CDC, clauses, annexes, révisions, génération et échanges tableurs. Modèles `erp/assets/models/` : équipements, réactifs, travaux. `erp/services/stock_exports.py`, `report_exports.py`, `reports.py` : inventaires, distributions, achats/besoins ; `identification.py` : QR et étiquettes. Les imports Excel/CSV passent par la prévisualisation puis la confirmation.
- `docker-entrypoint.sh` : collecte des statiques, mise à niveau stock, migration TOTP, initialisation des services/contenus/administration, import d’inventaire conditionnel en arrière-plan puis Gunicorn. Ce fichier n’a pas été exécuté pour dresser cet inventaire.
- PostgreSQL configurable, SQLite de développement ; WhiteNoise ; stockage local ou compatible S3 via `plagenor/storages.py`. `/healthz` vérifie le processus et `/readyz` exécute une simple requête SQL. SMTP et Sentry configurables ; aucune file de tâches durable repérée pour les effets après validation de transaction. Envois de courriels et notifications internes : `notifications/`, `core/workflow.py`, `core/services/`. Le résumé ERP est une commande, sans planification démontrée ici.
- `.github/workflows/db-backup.yml` : déclenchements sur certains changements, sur demande ou lundi 03:00 UTC ; validation OIDC GitHub dans `plagenor/github_backup.py` et sauvegarde PostgreSQL. Une configuration versionnée ne prouve ni son activation, ni la durabilité des médias, ni la restauration. Les fonctions de reprise et les scripts d’initialisation ne sont pas des commandes de vérification.
- `erp/models/safety.py` représente des documents de type certificat/protocole, leur empreinte et le remplacement d’une pièce. `AvailabilityBlock` représente une indisponibilité, `AnalysisRun.COMPLETED` la confirmation des consommations. Ces seuls enregistrements ne démontrent ni étalonnage valide, ni méthode qualifiée, ni libération d’un résultat. Pas de modèle spécialisé trouvé pour l’efficacité des actions correctives, la révision attribuée d’une interprétation ou le rattachement d’un fichier brut à une version de résultat.

## Objets et interfaces d’administration

Déclarations explicites repérées dans les modules de modèles (hors index implicites, migrations et contrôles SQL spécifiques). Un contrôle déclaré ne prouve pas qu’il est appliqué sur un serveur.
""")
    for app in APPS:
        models = [p for p in groups['Modèles'] if p.startswith(app + '/')]
        if models:
            print(f'- **{app}** : ' + data_controls(models) + '.')
    print('''
Les lignes de `RequestHistory` et soumissions IBTIKAR dépendent de la demande par CASCADE ; la suppression d’un acteur peut laisser une attribution nulle (SET_NULL). L’ERP utilise notamment PROTECT pour les écritures et leurs références. Ne pas assimiler les deux mécanismes. Les profils de consommation conservent une référence de protocole. La série en conserve un instantané ; aucun lien obligatoire à un visa de méthode n’en découle.
''')
    print('<details><summary>Classes, fabriques, migrations, commandes et modules</summary>\n')
    for title, mapping in groups.items():
        print(f'### {title} ({sum(map(len, mapping.values()))})\n')
        for path, names in sorted(mapping.items()):
            print(f'- `{path}` : ' + ', '.join(names))
        print()
    print('### Migrations et commandes locales\n')
    for app in APPS:
        migrations = [f for f in files if re.match(app + r'/migrations/\d+.*\.py$', f)]
        commands = [Path(f).stem for f in application if f.startswith(app + '/management/commands/')
                    and not f.endswith('__init__.py')]
        if migrations:
            special = [Path(f).name[:4] for f in migrations if re.search(r'migrations\.Run(Python|SQL)\(', source(f))]
            print(f'- **{app}** : {len(migrations)} migrations, dernière par nom `{Path(migrations[-1]).stem}`. '
                  'RunPython/RunSQL repérés : ' + (', '.join(special) or '—') + '.')
        if commands:
            print(f'- **{app}** — commandes : ' + ', '.join(commands) + '.')
    print('\n### Modules Python par répertoire (hors migrations, tests et fichiers d’initialisation)\n')
    by_dir = defaultdict(list)
    for path in application:
        if not path.endswith('__init__.py'):
            by_dir[str(Path(path).parent)].append(Path(path).stem)
    for folder, names in sorted(by_dir.items()):
        print(f'- `{folder}` : ' + ', '.join(names))
    print('\n### Autres points d’entrée et fichiers clients\n')
    for folder in ('static/js/', 'static/vendor/', 'static/css/', 'scripts/', ''):
        names = [f.removeprefix(folder) for f in files if f.startswith(folder)
                 and '/' not in f.removeprefix(folder) and f.endswith(('.css', '.js', '.py', '.sh'))
                 and not f.endswith('__init__.py')]
        print(f'- `{folder or "./"}` : ' + ', '.join(names))
    print('\n### États, catégories et droits ERP (identifiants Python)\n')
    permissions = next(n for n in tree('erp/models/access.py').body if getattr(n, 'name', '') == 'Capability')
    print('- Capability : ' + choice_names(permissions))
    for label, choices in erp_choices(groups['Modèles']):
        print(f'- {label} : ' + choice_names(choices))
    print('\n</details>\n\n## Transitions déclarées et rôles\n')
    print("""Lecture de `core/state_machine.py` et `core/workflow.py` : les états terminaux n’ont pas de ligne sortante. S’ajoutent les préconditions, le contrôle du titulaire et de l’affectation, l’adaptation du rôle client/demandeur propriétaire, la dérogation Superadmin motivée et le cas particulier de révision commerciale déjà réglée (`_paid_revision`). Il ne s’agit pas d’une matrice institutionnelle approuvée.
""")
    print('<details><summary>Afficher la matrice des transitions</summary>\n')
    table(('Canal', 'Départ', 'Arrivée', 'Rôles déclarés'), edges())
    print('</details>')
    print('## Résolution des URL de production\n')
    print(f"""Ordre de déclaration, inclusions internes développées. Vue : module.symbole et ligne du fichier de référence. La colonne « HTML » cherche seulement les appels littéraux à la balise URL nommée dans {len(html)} gabarits ; « — » peut désigner un lien dynamique, un formulaire sur la même URL, une redirection, une API ou un accès direct. Une case sans décorateur ne signifie pas accès libre : vérifier aussi les contrôles internes, hérités, middleware et services. La colonne n’infère aucune autorisation de l’existence d’un bouton.
""")
    print('<details><summary>Afficher toutes les routes, y compris API, administration et médias</summary>\n')
    table(('Chemin', 'Nom', 'Vue', 'Décorateurs ou bases', 'HTML'),
          ((*row, 'oui' if row[1] in tags else '—') for row in routes))
    print('</details>')


if __name__ == '__main__':
    main()
