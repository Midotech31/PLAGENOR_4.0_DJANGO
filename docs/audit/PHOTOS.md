# Photographies de présentation — contrôle local du 22 décembre 2026

**8 sources du site, 16 dérivés WebP.** Les JPEG du commit
`80b08bdd39b8bbf75ede17659a5c26d84240f12c` restent intacts. Le contrôle porte sur
les fichiers livrés avec l’application, pas sur une photothèque privée. Aucun
fichier n’a été envoyé en production.

## Correspondance et corrections

Le code est celui du registre `services_registry/*.yaml`, pas une déclaration
de disponibilité ou d’accréditation. Chaque nom renvoie au JPEG original, puis
aux deux rendus. Les valeurs Y indiquent la moyenne en niveaux de gris
(Pillow, 0–255) avant et après retouche et encodage pleine définition.

| Service | Source | WebP natif | WebP réduit | Y | Intervention |
|---|---|---|---|---|---|
| EGTP-Illumina-Microbial-WGS | [miseq.jpg](../../static/images/equipment/miseq.jpg) | [2048 × 1536](../../static/images/retouched/miseq.webp) | [960 × 720](../../static/images/retouched/miseq-960.webp) | 143,4 → 155,3 | Éclaircir les tons moyens de la paillasse et du poste à contre-jour, atténuer le vert des gris. |
| EGTP-Seq02 | [sanger-3500.jpg](../../static/images/equipment/sanger-3500.jpg) | [2048 × 1536](../../static/images/retouched/sanger-3500.webp) | [960 × 720](../../static/images/retouched/sanger-3500-960.webp) | 147,8 → 160,1 | Relever les gris et les blancs en retrait, réchauffer très légèrement les neutres. |
| EGTP-SeqS | [genetic-analyzer-3500.jpg](../../static/images/equipment/genetic-analyzer-3500.jpg) | [1490 × 1117](../../static/images/retouched/genetic-analyzer-3500.webp) | [960 × 720](../../static/images/retouched/genetic-analyzer-3500-960.webp) | 181,8 → 179,2 | Adoucir les hautes lumières et la dominante chaude, sans reconstruire les blancs écrêtés. |
| EGTP-IMT | [maldi-biotyper.jpg](../../static/images/equipment/maldi-biotyper.jpg) | [2048 × 1536](../../static/images/retouched/maldi-biotyper.webp) | [960 × 720](../../static/images/retouched/maldi-biotyper-960.webp) | 148,8 → 153,9 | Éclaircir légèrement les tons moyens et neutraliser le fond gris-jaune. |
| EGTP-Lyoph | [lyophilisateur.jpg](../../static/images/equipment/lyophilisateur.jpg) | [2048 × 1536](../../static/images/retouched/lyophilisateur.webp) | [960 × 720](../../static/images/retouched/lyophilisateur-960.webp) | 157,5 → 160,2 | Relever les ombres sans blanchir la blouse, équilibrer les gris. |
| EGTP-PS | [mermade-4.jpg](../../static/images/equipment/mermade-4.jpg) | [2048 × 1536](../../static/images/retouched/mermade-4.webp) | [960 × 720](../../static/images/retouched/mermade-4-960.webp) | 161,1 → 166,3 | Éclaircir modérément les ombres, réduire la dominante verdâtre des tons neutres. |
| EGTP-CAN | [scandrop-2.jpg](../../static/images/equipment/scandrop-2.jpg) | [2048 × 1536](../../static/images/retouched/scandrop-2.webp) | [960 × 720](../../static/images/retouched/scandrop-2-960.webp) | 138,8 → 142,0 | Légère ouverture des demi-teintes, sans amplifier les rouges. |
| EGTP-PCR | [thermocycleur.jpg](../../static/images/equipment/thermocycleur.jpg) | [2048 × 1536](../../static/images/retouched/thermocycleur.webp) | [960 × 720](../../static/images/retouched/thermocycleur-960.webp) | 147,7 → 150,2 | Équilibrer les gris et tempérer les reflets du boîtier. |

**Occurrences.** Le composant `templates/includes/service_equipment.html` est
utilisé par l’accueil, `/services/`, `/service/<code>/` et
`/service/<code>/detail/` selon les prestations proposées. Les vues du 3500
sont distinctes. La photo de contrôle qualité montre un ScanDrop². Sept
images montrent aussi le personnel et les locaux. Le dépôt ne fournit pas
de série autonome de portraits ou de vues de salles. Les entrées EGTP-GDE
et EGTP-PSM n’ont pas de photo associée dans le registre.

**Hors traitement.** `chemidoc-mp.jpg` (2048 × 1536) n’est pas référencé par
les fiches et montre un gel à l’écran : aucun dérivé. Logos, captures,
gabarits de documents, dépôts d’utilisateurs et résultats sont exclus. Les
hautes lumières déjà saturées de la vue sans opérateur du 3500 et les petites
inscriptions floues ne sont pas récupérables ; un original de meilleure
qualité serait nécessaire pour un agrandissement fin, pas pour ces vignettes.

## Reproduction et vérification

- Depuis la racine : `python scripts/retouch_presentation.py`. Les huit SHA-256
  complets et les réglages sont dans [le script](../../scripts/retouch_presentation.py).
  Un JPEG remplacé est refusé. Seuls les dérivés sous `static/images/retouched/`
  sont écrits. Aucun recours au réseau, à des captures ou à la génération.
- Correction de luminosité identique sur les trois canaux, limitée par la
  marge disponible ; balance limitée aux quasi-neutres (au plus deux niveaux
  par canal). Aucune modification géométrique ou locale des visages, mains,
  vêtements, matériels ou textes. Pas de lissage ni d’accentuation ajoutée :
  les petits caractères et bords étaient déjà contrastés. Réduction Lanczos,
  cadrage entier, largeur 960, hauteur arrondie au pixel. WebP qualité 91,
  méthode 6, sans EXIF.
- **PASS, fichiers** : comparaison visuelle avant/après des huit vues à
  500 px de large avec les versions réduites et de quatre zones à 100 %
  par photo avec le WebP natif (32 paires : profils et mains lorsqu’ils sont
  visibles, boîtiers, marquages, écrans et contours). Pas de halo ni de
  déformation perceptible sur ces zones. Les agrandissements de contrôle ne
  sont pas conservés dans le rapport. Ce contrôle visuel n’est pas un
  étalonnage colorimétrique.
- **PASS, reproductibilité** : décodage et contrôle des dimensions des
  16 fichiers ; régénération dans un répertoire temporaire avec Pillow 12.3.0
  et libwebp 1.6.0 identique octet par octet aux fichiers produits avec
  Pillow 13.0.0 et le même codec. `git diff -- static/images/equipment` vide.
- **Poids cumulé pour huit fichiers d’une taille donnée** : 3 549 020 octets
  pour les JPEG, 2 008 170 en WebP natif (−43,4 %), 656 388 à 960 px
  (−81,5 %). Il s’agit de poids sur disque, pas d’une mesure de temps de
  chargement. Les contrôles de page sont distincts du contrôle des fichiers.
