# Configuration

Tous les fichiers sont en YAML UTF-8. Les commentaires commencent par `#`, les
booleens sont `true`/`false`, et `null` designe un reglage automatique lorsqu'il
est autorise. Les cles inconnues, dupliquees et les valeurs incoherentes sont
rejetees avant le rendu.

Le schema valide les types et les contraintes ; sa definition de reference se
trouve dans `src/panopy/config.py`. Il ne faut pas modifier le Python pour changer
un projet, un theme, un format ou un style d'etiquette.

## 1. Organisation et priorites

`projects/cintegabelle/project.yaml` reference :

- `landmarks.yaml` pour les reperes et les massifs ;
- `styles.render` pour les reglages communs ;
- `styles.formats` et `styles.themes` pour les formats et les ambiances ;
- `styles.typography` pour les etiquettes et les marqueurs.

Tous les chemins du projet sont relatifs a `project.yaml`, y compris les chemins
des fichiers de style, des donnees et de la sortie. Un fichier de style contient
des valeurs, pas d'autres chemins. Les snapshots `*_effective.yaml` utilisent
des chemins absolus pour pouvoir etre relances depuis n'importe quel repertoire
sur la meme machine.

Priorites :

1. `styles.render` fournit les valeurs communes ;
2. `project.yaml: poster` surcharge ces valeurs pour le point de vue ;
3. le format fournit ses dimensions et sa mise en page ;
4. le theme fournit sa palette et son ambiance. `relief_smooth`, `cartouche` et
   `footer_silhouette` peuvent remplacer les valeurs communes ;
5. les options CLI explicitement fournies remplacent celles de `execution`.
   `--cartouche` et `--silhouette` ont le dernier mot sur le theme.

Une option CLI absente ne remplace jamais une valeur configuree.
Exceptions de chemin volontaires : `--outdir` et `--cache-dir` sont relatifs au
repertoire courant lorsqu'ils sont fournis en CLI.

Les projets autonomes (`kind: resolved`) integrent directement les valeurs des
styles et des reperes. `init` et les sauvegardes de l'interface utilisent ce
format pour ne pas modifier les styles partages. Les chemins y sont relatifs
au YAML quand possible ; un chemin sur un autre disque Windows reste absolu.
Les ressources ne sont pas incorporees : les copier separement pour deplacer
le projet vers une autre machine.

## 2. Observateur

| Champ | Role |
|---|---|
| `lat`, `lon` | Position en degres decimaux WGS84. |
| `alt_m` | Altitude absolue de l'oeil, pas hauteur au-dessus du sol. |
| `az_start`, `az_end` | Champ horizontal ; 0=N, 90=E, 180=S, 270=O. L'est est a gauche du poster actuel. |
| `az_step` | Pas du calcul horizontal, en degres. |
| `max_dist_m`, `dist_step_m` | Portee et pas radial en metres. |
| `refraction_k` | Coefficient de refraction, entre 0 inclus et 1 exclu. |
| `earth_radius_m` | Rayon terrestre utilise dans les calculs. |
| `place_name` | Lieu affiche en pied de page. |
| `dpi` | DPI de travail de la figure et des mesures typographiques. Conserve a 300 pour le projet historique. |

Le DPI de l'export est defini separement dans `execution.dpi`.
Le champ traversant le nord (`az_end <= az_start`) et l'antimeridien ne sont pas
encore pris en charge : ils produisent une erreur explicite.

A Cintegabelle, `alt_m: 264` conserve les 10 m ajoutes historiquement pour
degager la vue. Ce choix est artistique et modifie aussi les reperes proches.

La grille actuelle comporte 1041 azimuts et 660 distances, soit 687060 points.
Une grille plus grossiere accelere le calcul mais peut rater des pointes.

## 3. Donnees

| Champ | Role |
|---|---|
| `dem_dir` | Dossier de tuiles GeoTIFF EPSG:4326, actuellement Copernicus GLO-30. |
| `fonts_dir` | Dossier des polices TTF. Absence signalee, avec repli sur les polices systeme. |
| `peaks_file`, `near_file` | Extraits OSM JSON, importables manuellement. |
| `peaks_bbox`, `near_bbox` | Rectangles Overpass `[sud, ouest, nord, est]`. A adapter pour un nouveau lieu. |
| `user_agent` | Identification et contact pour les telechargements et recherches OSM. Le placeholder bloque les nouveaux appels. |
| `overpass_url` | URL HTTPS de l'interpreteur Overpass, facultative. |
| `geocoder_url` | URL HTTPS de recherche par nom ; par defaut `https://nominatim.openstreetmap.org/search`. Independant d'Overpass. |

Dans l'atelier, `user_agent` est compose depuis deux champs : nom du
projet/application et contact. Ces informations identifient les requetes
aupres d'OSM, sans modifier le texte du poster.
Les connexions HTTPS utilisent les certificats du systeme via `truststore`.
`REQUESTS_CA_BUNDLE` peut designer un fichier PEM approuve ; la verification
des certificats reste active. La recherche locale fonctionne avec les extraits
disponibles et signale les fichiers absents ; les fichiers malformes produisent
toujours une erreur.

La recherche par nom utilise Nominatim pour les sommets, villes, stations et
sites. Elle est bornee a l'enveloppe du cadrage puis les objets hors secteur
sont ecartes. Les homonymes sont proposes separement ; pour la station de ski,
l'orthographe est « Peyragudes ». Les extraits OSM ne contiennent pas tous les
lieux : l'absence locale n'est pas une erreur du geocodeur.
Respecter les [conditions Nominatim](https://operations.osmfoundation.org/policies/nominatim/) :
identification, attribution, un appel par seconde maximum, cache et recherches
individuelles explicites, sans autocompletion ni collecte systematique.
Les resultats dans le cadrage sont stockes dans `places_cache.json` a cote de
`near_file`, sans modifier les extraits. Ils rejoignent la base locale.
Le tableau avance inclut aussi les objets sans nom ; leur nom peut etre
personnalise au moment de la selection. Les coordonnees et le repere selectionne
restent dans le projet sauvegarde, independamment du cache.

La proposition de sommets visibles examine tous les sommets locaux dans le
cadrage, sans telechargement ni plafond de candidats. Les altitudes manquantes
sont estimees sur le MNT et distinguees de celles d'OSM. La proximite angulaire
aux sommets selectionnes est indicative ; elle ne mesure pas la largeur reelle
des textes. Modifier le cadrage ou le terrain demande de relancer l'estimation.
La carte interactive et le schema de cadrage sont calcules sans MNT.
Le fond de carte CARTO/OpenStreetMap est facultatif et charge en ligne dans le
navigateur ; le desactiver hors connexion conserve les contours et reperes.

Les tuiles necessaires sont calculees automatiquement depuis le secteur de vue,
avec une marge conservative pour les recherches locales de cretes. Elles ne
sont pas limitees au rectangle historique N41-N43 / E000-E002.
Les longitudes negatives utilisent `W001`, etc.

La validation controle la couverture des tuiles. Lors de l'echantillonnage,
un trou nodata ou un point hors de la mosaique provoque une erreur, jamais une
altitude inventee a 0 ni une prolongation du bord. Une altitude reelle de 0 m
reste valide.

`--fetch` laisse les fichiers presents intacts sauf avec `--overwrite-data`.
Les nouveaux fichiers sont valides avant remplacement atomique ; un echec
HTTP/Overpass laisse les anciennes donnees en place. Il n'y a pas de
telechargement implicite pendant le rendu.

Les donnees OSM peuvent etre obtenues dans Overpass Turbo et enregistrees aux
chemins configures. Les sommets utilisent `natural=peak` avec un nom ; les
edifices proches utilisent `out center tags` pour inclure les centres des ways.
Le module `src/panopy/data.py` contient les requetes exactes.

## 4. Reperes et secteurs

### Sommets : `peaks`

```yaml
peaks:
  - name: Pic de Soularac
    tier: primary
    altitude_hint_m: 2368
  - name: Pic de Mariola
    tier: secondary
    altitude_hint_m: null
```

La recherche ignore les accents et les mots courants comme pic, mont ou tuc.
L'altitude indicative departage les homonymes ; `hint_tol_m` limite l'ecart
accepte. Sans indice, le candidat le plus haut est favorise.
Le recalage sur le MNT cherche le point culminant dans `peak_snap_radius_m`.
L'altitude affichee reste celle d'OSM lorsqu'elle est connue.

Pour les sommets choisis dans l'atelier, `osm_id`, `lat`, `lon` et `osm_alt_m`
enregistrent l'objet et les coordonnees precisement selectionnes. Un changement
de l'extrait OSM ne choisit pas silencieusement un homonyme. `force_display: true`
maintient une etiquette meme lorsque la politique exclut les sommets masques ;
le trait reste pointille si le modele le considere masque. Les anciennes
configurations restent valides et conservent leur resolution par nom.
Un sommet defini par coordonnees peut aussi ne pas avoir d'identifiant OSM,
notamment apres conversion d'un site selectionne.
`excluded_peaks` contient les noms retires par l'atelier, que le remplissage
automatique ne doit pas rajouter. Ajouter de nouveau un sommet le retire de
cette liste.

`nudge_deg` decale manuellement l'etiquette, pas la montagne :

```yaml
nudge_deg:
  Posets: 0.2
```

Une valeur positive decale vers la droite/ouest. Lire d'abord les diagnostics
de visibilite avant d'utiliser cette correction.

### Reperes fixes : `fixed`

Chaque entree contient `name`, `lat`, `lon`, `alt_m`, `tier`.
Les niveaux sont `ski` (losange), `site` (triangle) et `place` (ville dans le
bandeau avec sa distance). Un ski/site masque conserve son marqueur creux et
ses pointilles selon le comportement historique.

Les sommets, reperes fixes et reperes proches acceptent `enabled: false` pour
les masquer sans perdre leurs parametres. La valeur par defaut est `true`.
Un sommet desactive n'est pas reintegre par le remplissage automatique.
Le tableau guide permet de changer categorie et importance, masquer ou retirer.
Un sommet automatique modifie devient un repere explicite ; une conversion
necessite des coordonnees et une altitude resolues. Les positions connues sont
conservees apres sauvegarde. Les lieux proches conservent hauteur et ancrage
tant que leur categorie ne change pas ; convertir en lieu fixe ou site change
volontairement la semantique de leur placement.

### Reperes proches : `near`

```yaml
near:
  - name: Eglise Saint-Julien
    osm_id: way/249682648
    h_m: 0
    ridge: true
```

Utiliser soit `osm_id`, soit `lat` et `lon` ensemble.
`h_m` est la hauteur ajoutee au-dessus de la crete lorsqu'elle est ancree ;
la hauteur OSM est ignoree. `ridge: true` ancre sur la strate dessinee lorsque
`near_snap` est active et contribue a la zone de crete accentuee.
Un repere sous le cadre descend dans le bandeau.

`--discover` liste les edifices du champ a moins de 15 km avec identifiant,
azimut, distance, altitude du sol et angle apparent.

### Massifs : `sectors`

Chaque entree contient `name`, `az_min`, `az_max`, `position: top|bottom`.
Les secteurs hors du champ sont ignores. Plusieurs limites historiques restent
des estimations artistiques, notamment Posets et Hautes-Pyrenees.

## 5. Relief, ambiance commune et etiquettes

| Parametres | Role |
|---|---|
| `exaggeration` | `null` = automatique, plafonnee par `exaggeration_max` du format ; sinon facteur positif. |
| `valley_pad_deg` | Marge sous la crete la plus basse ; 0.3 pour Cintegabelle. |
| `layer_edges_km` | Bornes croissantes des strates, de 0 jusqu'a la portee maximale au moins. |
| `accent_layers_km`, `accent_fade_deg` | Intervalles accentues et estompage horizontal. |
| `near_snap` | Ancrage des reperes `ridge` sur la strate dessinee. |
| `smooth_deg`, `upsample` | Lissage horizontal et surechantillonnage PCHIP. |
| `haze_length_km` | Distance caracteristique d'effacement des plans lointains. |
| `mist_depth_cm`, `mist_strength` | Profondeur et intensite de la brume sous les cretes. |
| `relief_depth_cm`, `relief_smooth` | Profondeur et lissage de la lumiere rasante. |
| `echo_n`, `echo_gap_cm` | Nombre et espacement des lignes d'echo. |
| `label_gap_cm`, `label_name_alt_gap_cm`, `label_pad_cm` | Espacement relief/texte, nom/altitude et etiquettes voisines. |
| `show_secondary` | Affichage des sommets secondaires. |
| `hidden_tol_deg` | Tolerance angulaire avant de declarer un repere masque. |
| `hidden_policy` | `keep`, `drop_secondary` ou `drop` pour les sommets et les ajouts automatiques. |
| `visibility` | `silhouette` historique ou `layers` experimental. |
| `peak_snap_radius_m`, `hint_tol_m` | Rayon de recalage et tolerance des altitudes indicatives. |
| `cand_prominence_deg`, `fill_gap_deg`, `max_auto` | Detection des cretes et comblement des trous avec des noms OSM. |
| `compass_step_deg`, `compass_minor_deg` | Graduations majeures et mineures ; les majeures sont des multiples de 22.5 degres. |
| `compass_show_degrees` | Affichage des valeurs numeriques des azimuts. |
| `cartouche`, `footer_silhouette`, `title_rule` | Elements du pied de page et filet sous le titre. |
| `serif`, `sans` | Polices par ordre de preference. |
| `title`, `data_credit`, `output_base` | Titre, credit et prefixe des sorties. |
| `subtitle` | `null` conserve « Vue depuis {place_name} » ; une chaine remplace ce texte, une chaine vide l'omet. |
| `subtitle_coordinates`, `subtitle_altitude` | Ajout des coordonnees et de l'altitude au sous-titre, `true` par defaut. |

Le sous-titre automatique utilise `observer.place_name`, pas le nom du fichier
projet. Les valeurs par defaut conservent exactement le pied de page historique.
Les credits a droite restent distincts et doivent respecter les licences des
donnees.

Le mode `silhouette` compare au profil global : une montagne plus lointaine
peut donc faire declarer un sommet masque. Le mode `layers` ne compare qu'aux
strates plus proches et demeure experimental ; la refactorisation ne change
pas cet algorithme.

## 6. Formats

Copier un fichier de `styles/formats`, puis ajouter sa reference dans
`styles.formats` du projet.
Dans l'atelier, « Creer un format personnalise » duplique un format existant :
nom nouveau, largeur et hauteur. Les marges, tailles et positions sont
conservees, pas redimensionnees automatiquement. Verifier l'echantillon et
adapter les details dans Avance. Les formats sans place pour le relief ou
dont les encarts sortent des dimensions sont rejetes.

Les cles restent celles du script initial : `poster_cm`, `margins_cm`
(`left`, `right`, `bottom`, `top`), `strip_cm`, `sector_headroom_cm`,
`exaggeration_max`, `font_scale`, `fan_cm`, `title_size`, `title_y_cm`,
`sub_y_cm`, `legend_y_cm`, `legend_width_cm`, `cartouche_cm` et `footer_sil_cm`.

`cartouche_cm` = `[centre_x, bas_y, hauteur]`.
`footer_sil_cm` = `[x, y, largeur, hauteur]`.
Les dimensions sont en cm ; les tailles de police sont en points.
Les valeurs 60x20 et 60x30 historiques sont conservees, y compris le plafond
d'exageration de 8 pour le 60x30.

## 7. Themes et typographie

Copier un fichier de `styles/themes`, puis ajouter sa reference au projet.

La palette `colors` contient : `paper`, `frame`, `sky_top`, `sky_mid`,
`sky_horizon`, `glow`, `haze`, `near`, `rim`, `light`, `shade`, `ground`,
`ground_bottom`, `ink`, `ink2`, `ski`, `site`, `sector`, `cream`, `accent`,
`title`. Chaque couleur utilise `"#RRGGBB"` : conserver les guillemets YAML.

L'ambiance se regle avec `relief_light`, `light_dir` (-1 ou 1),
`relief_smooth` facultatif, `glow_az`, `glow_width_deg`, `glow_strength`,
`glow_height_cm`, `glow_smooth`, `accent_alpha`, `accent_lw`, `accent_halo`,
`cartouche`, `footer_silhouette`, `stars`, `grain`, `grain_strength`,
`grain_rgb`, `stars_seed` et `grain_seed`.

Les graines historiques sont 11 pour les etoiles et 7 pour le grain.
La lueur nocturne est centree sur 222 degres, de largeur 28 degres.
`glow_smooth` est exprime en colonnes du ciel (480 pour tout le champ).
Le grain concerne uniquement le PNG final ; les apercus, PDF et SVG restent
sans grain.

`styles/typography.yaml` contient :

- `labels`, avec les niveaux `primary`, `secondary`, `ski`, `site`, `near`,
  `auto`. Chaque style definit `fam`, `size`, `weight`, `style`, `color`,
  `alt_size` et `stem_lw`. `color` reference une cle de la palette ;
- `markers`, qui associe les niveaux `ski`, `site`, `near` aux symboles.

## 8. Execution et reproduction

`execution` contient `presets`, `themes` (listes non vides), `outdir`, `dpi`,
`preview`, `preview_dpi`, `no_grain` et, facultativement, `cartouche`,
`silhouette`, `visibility`.

Parametres du flux de travail (les anciennes configurations restent valides) :

| Champ | Defaut et role |
|---|---|
| `mode` | `export` : fichiers finaux ; `preview` : PNG d'apercu uniquement. |
| `preview_quality` | `faithful` : grille originale ; `fast` : pas horizontal au moins 0.25 degre si le champ le permet. Sans effet sur l'export final. |
| `formats` | `[svg, pdf, png]` : types d'exports finaux, distincts des noms de formats de poster dans `presets`. |
| `use_cache` | `true` : cache persistant des calculs. |
| `cache_dir` | `null` : `.panopy/cache` a cote du YAML du projet. Sinon chemin relatif au YAML. |

`preview: true` ajoute toujours un apercu aux exports finaux. Ce n'est pas
equivalent a `mode: preview`. La CLI `preview` force ce dernier mode ;
`export` force le mode final, sans changer les reglages artistiques.
`--formats png` ne genere ni SVG ni PDF. `--preset all` et `--theme all`
selectionnent tous les noms declares dans le projet.

Chaque couple format/theme exporte son `*_effective.yaml` autonome et son
`*_manifest.json` : versions Python/dependances et empreintes SHA-256 des donnees,
polices, modules du moteur et fichiers generes. Les donnees et les polices ne
sont pas incorporees dans le YAML : les conserver pour reproduire le resultat.
Le manifeste documente les empreintes ; il ne restaure ni ne telecharge les
anciennes donnees automatiquement.

Si un verrou Windows empeche une ecriture, les tentatives et l'eventuel nom
horodate sont affiches. Le manifeste enregistre les chemins effectivement ecrits.
Un dossier de sortie hors OneDrive est recommande.

Le mode apercu ecrit `*_preview_effective.yaml` et `*_preview_manifest.json`.
En mode rapide, le YAML effectif trace la grille simplifiee reellement utilisee.
Pour l'export precis, repartir du projet source : le snapshot rapide contient
volontairement ce pas grossier.

## 9. Cache et interface locale

Le cache comporte deux niveaux :

- `samples/*.npz` : elevations exactes aux coordonnees demandees, avec empreintes
  du contenu des tuiles et de l'implementation du lecteur ;
- `preparation/*.npz` : profils lisses, reperes et mesures des etiquettes,
  dependants de l'observateur, de la grille, des reglages de preparation,
  des reperes, d'OSM, des polices choisies et du code.

Les versions pertinentes de NumPy/SciPy/Rasterio/Matplotlib sont prises en compte.
Changer le titre, une couleur ou la lumiere reutilise la preparation ; changer
une mesure typographique ou le lissage la recalcule en reutilisant les
echantillons MNT quand leurs coordonnees restent identiques. Les fichiers sont
compresses et lus sans pickle. Les ecritures du cache sont atomiques.
Le cache peut grossir avec les variantes ; il est regenerable et non versionne.
Fermer les rendus avant de supprimer ses fichiers.

`--no-cache` permet une verification sans lire/ecrire ce cache. Une erreur de
lecture indique precisement le fichier a supprimer ; aucune donnee de terrain
n'est inventee pour masquer un probleme.

Dans l'interface guidee, **Appliquer** valide les champs et met a jour la configuration
en memoire ; **Enregistrer** ecrit un YAML. Generer un apercu ne sauvegarde pas
les modifications dans le projet source, mais ecrit l'image et sa provenance.
Les variantes de comparaison restent en memoire pendant la session ; sauvegarder
les configurations a conserver. Seuls les reglages appliques sont rendus :
penser a appliquer les modifications d'un formulaire avant l'apercu.

L'export porte sur le couple format/theme selectionne. Il est bloque si aucun
apercu correspondant aux reglages et donnees actuels n'existe. Un apercu rapide
est clairement signale et ne diminue pas la precision de l'export final.
Les boutons de preparation des donnees et de recherche OSM en ligne sont les
seules actions reseau de l'application ; aucun fond de carte distant n'est charge.
La recherche en ligne envoie le nom et la zone du panorama a Overpass uniquement
sur demande et conserve les coordonnees du resultat choisi. La recherche locale
se limite aux deux extraits existants. La proposition de sommets teste jusqu'a
30 candidats locaux classes par altitude OSM connue ; la visibilite est estimee par echantillonnage
du MNT et peut manquer des details ou des objets non representes.
