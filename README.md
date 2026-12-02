# Poster panoramique des Pyrénées

Génère un poster de la chaîne des Pyrénées telle qu'on la voit depuis un point d'observation (ici Cintegabelle, 43°19′N 1°32′E), à partir d'un modèle numérique de terrain (MNT) local et de données OpenStreetMap. Le rendu est une vue « strates atmosphériques » : une silhouette par tranche de distance, brume, lumière rasante, étiquettes en éventail, graduations cardinales et cartouche de situation.

- Sorties : SVG et PDF (vectoriels), PNG haute définition (avec grain), PNG d'aperçu léger.
- Formats : presets `60x20` (défaut) et `60x30`.
- Thèmes : `day` et `night`, ajoutables à volonté.

> Ce document décrit `poster_v14.py`. Les noms de fichiers seront à mettre à jour après la refactorisation.

---

## 1. Prérequis et installation

- Python 3.10 ou plus récent (l'annotation `float | None` est utilisée).
- Dépendances :

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install numpy scipy matplotlib rasterio
```

- Polices (facultatif mais recommandé) : *Cormorant Garamond* et *Lato* (Google Fonts). Dépose les fichiers `.ttf` **statiques** (pas les polices variables) dans `fonts/`. Le script les détecte tout seul et se rabat sur Georgia, Arial ou DejaVu sinon.

## 2. Arborescence

```
.
├─ poster_v14.py          # script principal (configuration + rendu)
├─ dem_local.py           # lecture du MNT depuis les tuiles GeoTIFF locales
├─ get_summit.ps1         # télécharge les sommets nommés OSM  -> peaks_osm.json
├─ get_near.ps1           # télécharge églises / châteaux d'eau OSM -> near_osm.json
├─ download_cache.ps1     # télécharge les tuiles MNT  -> dem_tiles/        (⚠ à vérifier)
├─ dem_tiles/             # tuiles Copernicus GLO-30 (*.tif)
├─ fonts/                 # polices .ttf (facultatif)
├─ peaks_osm.json         # généré par get_summit.ps1
├─ near_osm.json          # généré par get_near.ps1
└─ out/                   # sorties (créé automatiquement)
```

## 3. Démarrage rapide

Les étapes 1 à 3 se font **une seule fois**, depuis un réseau qui n'est pas filtré.

1. Récupérer les tuiles MNT : `.\download_cache.ps1` (voir §4.3).
2. Récupérer les sommets OSM : `.\get_summit.ps1` (voir §4.1).
3. Récupérer les églises et châteaux d'eau proches : `.\get_near.ps1` (voir §4.2).
4. Lister les édifices proches et choisir leurs identifiants OSM : `python .\poster_v14.py --discover`.
5. Générer le poster : `python .\poster_v14.py --preview`.

Les fichiers sortent dans `out/`, par exemple `out/pyrenees_poster_60x20_night.png`.

---

## 4. Scripts auxiliaires

### 4.1 `get_summit.ps1`

Télécharge tous les sommets nommés (`natural=peak`) de la zone 41,7–43,1 °N × 0,0–3,0 °E via l'API Overpass, et les enregistre dans `peaks_osm.json`.

```powershell
$ua = "panoPy-poster/1.0 (projet perso ; ton.email@exemple.fr)"   # remplace par un vrai contact
$query = '[out:json][timeout:90];node["natural"="peak"]["name"](41.7,0.0,43.1,3.0);out;'
Invoke-WebRequest -Uri "https://overpass-api.de/api/interpreter" -Method Post `
    -Body @{ data = $query } -UserAgent $ua -TimeoutSec 120 -OutFile "peaks_osm.json"
```

- **Le User-Agent est obligatoire.** Depuis avril 2026, `overpass-api.de` répond `406 Not Acceptable` aux requêtes sans User-Agent identifiable. Indique le nom de l'application et un contact.
- Une seule exécution suffit. Si tu relances après un échec, attends au moins 30 secondes.
- Si le 406 persiste malgré le User-Agent, ton adresse IP est probablement bloquée. Passe par [overpass-turbo.eu](https://overpass-turbo.eu) avec la même requête, puis *Exporter → télécharger comme données OSM brutes (JSON)*, et enregistre le fichier sous le nom `peaks_osm.json`.
- Si tu élargis le champ de vue (`az_start`, `az_end`, `max_dist_m`), élargis aussi le rectangle `(sud, ouest, nord, est)`.

### 4.2 `get_near.ps1`

Télécharge les églises, chapelles et châteaux d'eau autour de l'observateur (rectangle 43,15–43,34 °N × 1,30–1,75 °E) et les enregistre dans `near_osm.json`.

```powershell
$ua = "panoPy-poster/1.0 (projet perso ; ton.email@exemple.fr)"
$bb = "43.15,1.30,43.34,1.75"
$query = @"
[out:json][timeout:60];
(
  nwr["man_made"="water_tower"]($bb);
  nwr["man_made"="storage_tank"]["content"="water"]($bb);
  nwr["man_made"="tower"]["tower:type"~"water"]($bb);
  nwr["amenity"="place_of_worship"]($bb);
  nwr["building"~"^(church|chapel)$"]($bb);
);
out center tags;
"@
Invoke-WebRequest -Uri "https://overpass-api.de/api/interpreter" -Method Post `
    -Body @{ data = $query } -UserAgent $ua -TimeoutSec 90 -OutFile "near_osm.json"
```

- `out center tags` fournit le centre des bâtiments (`way`), car ils n'ont pas de point unique.
- Les règles d'usage (User-Agent, délai, un seul appel) sont les mêmes que pour `get_summit.ps1`.

Ensuite :

```powershell
python .\poster_v14.py --discover
```

La commande liste les édifices situés dans le champ de vue à moins de 15 km (identifiant OSM, type, nom, azimut, distance, altitude du sol, angle). Repère le tien par son azimut et sa distance, puis recopie son identifiant dans `NEAR_POIS` (§6.5).

### 4.3 `download_cache.ps1`  ⚠ à vérifier

> Cette section repose sur mon hypothèse : le script télécharge les tuiles **Copernicus GLO-30** dans `dem_tiles/`. Corrige-la selon ce que fait réellement ton script.

Il récupère les 9 tuiles de 1° × 1° couvrant N41–N43 × E000–E002 (environ 30 à 60 Mo chacune), dans le dossier `dem_tiles/` :

```powershell
mkdir dem_tiles; cd dem_tiles
foreach ($lat in 41,42,43) { foreach ($lon in 0,1,2) {
  $n = "Copernicus_DSM_COG_10_N{0:00}_00_E{1:000}_00_DEM" -f $lat,$lon
  Invoke-WebRequest "https://copernicus-dem-30m.s3.amazonaws.com/$n/$n.tif" -OutFile "$n.tif"
}}
```

- Derrière un proxy d'entreprise, ajoute `-ProxyUseDefaultCredentials`, ou télécharge les tuiles depuis un autre réseau et copie-les.
- Si tu élargis le champ de vue vers l'ouest (par exemple `az_end` autour de 268° pour inclure Tarbes et Lourdes), il faut aussi les tuiles de longitude négative (`W001`). Le nom devient `..._N43_00_W001_00_DEM`.
- Le script lit toutes les tuiles `*.tif` du dossier. Une tuile manquante donne une altitude 0 sur sa zone, sans erreur.

### 4.4 `dem_local.py`

Module de lecture du MNT, appelé par le poster. Il fusionne toutes les tuiles de `dem_tiles/` en une mosaïque (environ 10 800 × 10 800 px pour 9 tuiles, soit près de 470 Mo en mémoire) et interpole bilinéairement l'altitude pour chaque couple (latitude, longitude). La fonction exposée est `fetch_elevations_local(coords)`, avec `coords` une liste de `(lat, lon)`.

---

## 5. Ligne de commande de `poster_v14.py`

| Option | Défaut | Effet |
|---|---|---|
| `--preset` | `60x20` | Format : `60x20`, `60x30`, une liste séparée par des virgules, ou `all`. |
| `--theme` | `all` | `day`, `night`, une liste, ou `all`. |
| `--outdir` | `out` | Dossier de sortie. Place-le hors d'un dossier synchronisé (OneDrive) pour éviter les verrous de fichier. |
| `--preview` | désactivé | Exporte aussi un PNG léger sans grain (`*_preview.png`). |
| `--preview-dpi` | `100` | Résolution de l'aperçu. |
| `--dpi` | `300` | Résolution du PNG final. |
| `--no-grain` | désactivé | Supprime le grain sur le PNG. |
| `--cartouche on\|off` | réglage du thème | Force l'affichage du cartouche de situation. |
| `--silhouette on\|off` | réglage du thème | Force la silhouette en filigrane dans le pied de page. |
| `--visibility silhouette\|layers` | `silhouette` | Test de visibilité des repères (voir §6.6, expérimental pour `layers`). |
| `--discover` | — | Liste les églises et châteaux d'eau proches, puis quitte. |

Exemples :

```powershell
python .\poster_v14.py --preview                              # 60x20, jour et nuit
python .\poster_v14.py --theme night --no-grain               # nuit seule, sans grain
python .\poster_v14.py --preset 60x30 --theme day --preview
python .\poster_v14.py --theme night --cartouche on --silhouette off
```

Fichiers produits : `out/pyrenees_poster_<preset>_<theme>.svg|pdf|png` et `..._preview.png`. L'écriture réessaie 4 fois en cas de verrou Windows, puis enregistre sous un nom horodaté.

---

## 6. Configuration

Toute la configuration est en tête de `poster_v14.py`. Le script est autonome : il ne dépend plus de `panorama_pyrennees.py`.

### 6.1 `OBS` : observateur et champ de vue

| Clé | Valeur | Rôle |
|---|---|---|
| `lat`, `lon` | 43.31943, 1.53543 | Position de l'observateur (degrés décimaux). |
| `alt_m` | 264.0 | Altitude de l'œil. Volontairement gonflée de 10 m pour dégager la vue ; cela compte aussi pour les repères proches (10 m à 5 km ≈ 0,1°). |
| `az_start`, `az_end` | 148.0, 252.0 | Bornes du champ en azimut (0° = nord, 90° = est, 180° = sud, 270° = ouest). **L'est est à gauche.** |
| `az_step` | 0.1 | Pas d'azimut du calcul. Plus fin = pointes lointaines mieux captées, calcul plus long. Valeur d'avant : 0.25. |
| `max_dist_m` | 165 000 | Portée maximale du calcul. |
| `dist_step_m` | 250 | Pas radial. Valeur d'avant : 500. |
| `refraction_k` | 0.13 | Coefficient de réfraction atmosphérique. |
| `earth_radius_m` | 6 371 000 | Rayon terrestre. |
| `place_name` | "Cintegabelle" | Nom affiché dans le pied de page. |
| `dpi` | 300 | Résolution par défaut. |

Le nombre de points du MNT vaut `((az_end − az_start)/az_step + 1) × (max_dist_m/dist_step_m)`. Avec les valeurs ci-dessus, cela donne 1 041 × 660 ≈ 687 000 points. Élargir le champ en azimut comprime l'échelle horizontale et serre les étiquettes.

### 6.2 `SECTORS` : massifs

Liste de `(nom, az_min, az_max, "top" | "bottom")`. Un crochet fin avec le nom en capitales espacées est tracé au-dessus du relief (`top`) ou dans le bandeau du bas (`bottom`). Les secteurs hors du champ sont ignorés. Les bornes de « MASSIF DU POSETS » et « HAUTES-PYRÉNÉES » sont des estimations à ajuster à l'œil.

### 6.3 `PEAKS` : sommets

Liste de `(nom affiché, niveau, altitude indicative ou None)`.

- **Niveau :** `"primary"` (étiquette en gras, apparaît dans le cartouche) ou `"secondary"` (italique gris).
- **Résolution par nom :** le script cherche le nom dans `peaks_osm.json` en ignorant accents et majuscules, ainsi que les mots du type *pic, tuc, mont, cap, puig…*. Les variantes catalanes, occitanes et espagnoles sont acceptées. Il recale ensuite sur le point culminant du MNT dans un rayon de `peak_snap_radius_m`.
- **Altitude indicative :** elle sert uniquement à départager les homonymes. Un candidat OSM dont l'altitude s'en écarte de plus de `hint_tol_m` (150 m) est rejeté. Avec `None`, le candidat le plus haut est retenu. La position et l'altitude affichées viennent d'OSM.

Pour ajouter un sommet : ajoute une ligne, puis lis la console (§7).

### 6.4 `NUDGE_DEG` : correction manuelle

`NUDGE_DEG = {"Posets": 0.2}` décale l'étiquette d'un sommet d'un nombre de degrés d'azimut (+ vers l'ouest/droite, − vers l'est/gauche). À réserver au cas où la ligne de diagnostic `↳` ne suffit pas à expliquer un écart.

### 6.5 `FIXED` et `NEAR_POIS` : autres repères

**`FIXED`** : liste de `(nom, lat, lon, altitude, niveau)`.

| Niveau | Rendu |
|---|---|
| `ski` | Losange, texte bleu-vert, préfixé « Ski · ». |
| `site` | Triangle, italique couleur `site` (ex. Château de Montségur). |
| `place` | Ville dans le **bandeau du bas**, avec sa distance. L'étiquette est recadrée pour rester dans le cadre. |

Un repère `ski` ou `site` masqué par un relief plus proche est tracé en **pointillés** avec un marqueur creux. Les repères hors du champ de vue sont ignorés avec un message. Les coordonnées des villes ont été saisies de mémoire : vérifie l'azimut et la distance dans la console.

**`NEAR_POIS`** : repères proches (églises, château d'eau), sous forme de dictionnaires :

| Clé | Rôle |
|---|---|
| `name` | Nom affiché. |
| `osm_id` | Identifiant dans `near_osm.json` (ex. `"way/249682648"`), obtenu avec `--discover`. |
| `lat`, `lon` | Alternative à `osm_id` si le repère n'est pas dans OSM. |
| `h_m` | Hauteur **ajoutée au-dessus de la crête**. 0 = posé sur la crête. La hauteur indiquée dans OSM n'est pas utilisée. |
| `ridge` | `True` : le repère est ancré sur la crête **dessinée** de sa strate de distance, et cette crête est mise en valeur par une ligne d'accent. |

Un repère proche est dessiné à son angle réel. S'il est sous le bas du cadre, il passe dans le bandeau avec sa distance.

### 6.6 `POSTER` : paramètres communs

**Relief et strates**

| Clé | Défaut | Rôle |
|---|---|---|
| `exaggeration` | `None` | `None` = automatique, plafonné par `exaggeration_max` du preset. Sinon, valeur fixe (ex. `5.0`). |
| `valley_pad_deg` | 0.5 (0.3 chez toi) | Marge sous la crête la plus basse. Plus elle est grande, plus les strates proches sont visibles et la plaine occupe de place. |
| `layer_edges_km` | `[0, 6, 11.5, 14, 20, 30, 42, 55, 70, 85, 100, 118, 140, 165]` | Bornes des strates de distance. La strate 11,5–14 km isole la crête de Saint-Julien et du château d'eau. |
| `smooth_deg` | 0.18 | Lissage des crêtes, en degrés d'azimut (indépendant de `az_step`). |
| `upsample` | 3 | Facteur de sur-échantillonnage des crêtes (interpolation PCHIP). |
| `haze_length_km` | 75 | Distance caractéristique de la brume. Plus petite = les plans lointains s'effacent plus vite. |
| `mist_depth_cm`, `mist_strength` | 1.8, 0.55 | Épaisseur et intensité de la brume sous chaque crête. |
| `relief_depth_cm`, `relief_smooth` | 2.2, 2.0 | Profondeur d'action et lissage de la lumière rasante. `relief_smooth` peut être surchargé par un thème. |
| `echo_n`, `echo_gap_cm` | 6, 0.16 | Nombre et écart des lignes d'écho (effet gravure) sous les crêtes proches. |

**Strate mise en valeur**

| Clé | Défaut | Rôle |
|---|---|---|
| `accent_layers_km` | `[(11.5, 14.0)]` | Strate(s) dont la crête est soulignée. |
| `accent_fade_deg` | 5.0 | Distance d'estompage de part et d'autre des repères `ridge`. |
| `near_snap` | `True` | Ancre les repères `ridge` sur la crête dessinée. |

**Étiquettes et visibilité**

| Clé | Défaut | Rôle |
|---|---|---|
| `label_gap_cm`, `label_name_alt_gap_cm`, `label_pad_cm` | 0.18, 0.14, 0.10 | Espacements (le dernier est l'écart minimal entre deux étiquettes voisines). |
| `show_secondary` | `True` | Affiche ou masque les sommets secondaires. |
| `hidden_tol_deg` | 0.12 | Tolérance avant de déclarer un sommet masqué. |
| `hidden_policy` | `"drop_secondary"` | Sommets masqués : `keep` (tous gardés), `drop_secondary` (secondaires supprimés), `drop` (tous supprimés). Les repères `ski` et `site` masqués restent en pointillés sauf avec `drop`. |
| `visibility` | `"silhouette"` | `silhouette` : masqué s'il est plus bas que la silhouette globale. `layers` (expérimental) : masqué seulement par une strate plus proche, trait posé sur sa propre crête. Le premier mode déclare masqué un sommet dont une montagne plus lointaine mais plus haute dépasse derrière. |
| `peak_snap_radius_m` | 400 | Rayon de recalage sur le point culminant du MNT. |
| `hint_tol_m` | 150 | Écart d'altitude toléré avec l'altitude indicative. |

**Complétion automatique des trous**

| Clé | Défaut | Rôle |
|---|---|---|
| `cand_prominence_deg` | 0.08 | Proéminence minimale d'une crête candidate. |
| `fill_gap_deg` | 1.6 | Une zone sans repère sur cet écart est comblée avec un sommet nommé dans OSM. |
| `max_auto` | 30 | Nombre maximal d'étiquettes automatiques. |

**Graduations, pied de page, textes**

| Clé | Défaut | Rôle |
|---|---|---|
| `compass_step_deg`, `compass_minor_deg` | 22.5, 5.0 | Pas des graduations nommées (SSE, S, SSO…) et des petits traits. Le nommage ne gère que les multiples de 22,5. |
| `compass_show_degrees` | `False` | Ajoute la valeur en degrés sous le nom cardinal. |
| `cartouche`, `footer_silhouette` | `True` | Valeurs par défaut, **surchargées par chaque thème**. |
| `title_rule` | `True` | Filet fin sous le titre. |
| `serif`, `sans` | listes | Polices candidates par ordre de préférence. |
| `title`, `data_credit` | "LES PYRÉNÉES", "Copernicus GLO-30" | Titre et crédit des données. |
| `output_base` | "pyrenees_poster" | Préfixe des fichiers de sortie. |
| `peaks_file`, `near_file` | `peaks_osm.json`, `near_osm.json` | Fichiers OSM. |

### 6.7 `PRESETS` : formats

Un preset contient les dimensions et les tailles qui en dépendent. Il est fusionné avec `POSTER` au lancement.

| Clé | 60x20 | 60x30 | Rôle |
|---|---|---|---|
| `poster_cm` | (60, 20) | (60, 30) | Largeur, hauteur en cm. |
| `margins_cm` | g1.6 d1.6 b3.4 h1.0 | g2.0 d2.0 b4.8 h1.6 | Marges autour du panorama. |
| `strip_cm` | 1.9 | 2.4 | Hauteur du bandeau du bas. |
| `sector_headroom_cm` | 1.5 | 2.0 | Place réservée aux massifs, en haut. |
| `exaggeration_max` | 6.5 | 8.0 | Plafond de l'exagération verticale. |
| `font_scale` | 1.0 | 1.2 | Échelle de toutes les polices. |
| `fan_cm` | 1.4 | 2.0 | Hauteur de la zone de diagonales des étiquettes. |
| `title_size`, `title_y_cm`, `sub_y_cm` | 21, 1.85, 0.95 | 28, 2.7, 1.3 | Titre et ligne de sous-titre. |
| `legend_y_cm`, `legend_width_cm` | 1.75, 9.5 | 2.6, 11.0 | Légende de distance. |
| `cartouche_cm` | (30, 0.65, 2.0) | (30, 0.9, 2.9) | Cartouche : centre x, bas y, hauteur. |
| `footer_sil_cm` | (14.5, 1.0, 11.0, 0.9) | (17.5, 1.4, 10.0, 1.2) | Silhouette : x, y, largeur, hauteur. |

Le 60×30 était jugé trop aéré et trop exagéré. Pour l'assagir, baisse `exaggeration_max` vers 6,5. Un nouveau preset s'ajoute en copiant un bloc.

### 6.8 `THEMES` : style visuel

Un thème contient une palette `colors` et des paramètres d'ambiance.

**Palette `colors`**

| Clé | Rôle |
|---|---|
| `paper`, `frame` | Fond de la page, cadre fin. |
| `sky_top`, `sky_mid`, `sky_horizon` | Dégradé du ciel (haut → horizon). |
| `glow` | Couleur de la lueur d'horizon. |
| `haze` | Couleur de la brume (plans lointains). |
| `near` | Couleur des plans proches. |
| `rim` | Teinte du liseré de crête. |
| `light`, `shade` | Teintes des versants éclairés et à l'ombre (lumière rasante). |
| `ground`, `ground_bottom` | Dégradé du bandeau du bas. |
| `ink`, `ink2` | Texte principal et secondaire. |
| `ski`, `site` | Couleurs des repères ski et des sites. |
| `sector` | Noms de massifs. |
| `cream` | Textes et filets dans le bandeau, étoiles. |
| `accent` | Crête mise en valeur, filets, repères proches. |
| `title` | Couleur du titre. |

**Paramètres d'ambiance**

| Clé | Jour | Nuit | Rôle |
|---|---|---|---|
| `relief_light` | 0.34 | 0.22 | Intensité de la lumière rasante. |
| `light_dir` | 1 | −1 | Sens d'éclairage : 1 = lumière de l'est (gauche), −1 = de l'ouest (droite). |
| `relief_smooth` | (commun) | 3.5 | Lissage de la lumière rasante. Plus grand = moins de stries. |
| `glow_az` | 152 | 232 | Azimut du centre de la lueur. Plus petit = plus à l'est (gauche). |
| `glow_width_deg` | 18 | 24 | Largeur de la lueur. |
| `glow_strength` | 0.75 | 0.30 | Intensité (0 = aucune). La lueur est maximale au ras de la crête. |
| `glow_height_cm` | 3.2 | 4.5 | Étalement vertical : plus grand = plus diffus. |
| `glow_smooth` | 0 | 8 | Adoucit les rayons verticaux du ciel. Unité : colonnes du ciel (480 sur tout le champ, ≈ 0,22° chacune). 8 ≈ 1,7°. |
| `accent_alpha`, `accent_lw`, `accent_halo` | 0.55, 0.7, 0 | 0.50, 0.7, 0 | Opacité, épaisseur et halo de la crête mise en valeur. |
| `cartouche`, `footer_silhouette` | oui, oui | non, non | Pied de page du thème. |
| `stars` | 0 | 450 | Nombre d'étoiles. |
| `grain`, `grain_strength`, `grain_rgb` | oui, 0.05, 40 | oui, 0.045, 235 | Grain de papier du PNG (couleur claire sur fond sombre). |

Pour créer une variante, copie un bloc de `THEMES`, renomme-le et change les couleurs. Il apparaît automatiquement dans `--theme`.

### 6.9 `STYLE` : typographie des étiquettes

Un style par niveau (`primary`, `secondary`, `ski`, `site`, `near`) ; `auto` reprend `secondary`.

| Clé | Rôle |
|---|---|
| `fam` | `serif` ou `sans` (familles choisies dans `POSTER`). |
| `size`, `alt_size` | Taille du nom et de la ligne secondaire (altitude ou distance), en points. Multipliées par `font_scale`. |
| `weight`, `style` | Graisse et italique. |
| `color` | Nom d'une clé de la palette (`ink`, `ink2`, `ski`, `site`, `accent`). |
| `stem_lw` | Épaisseur du trait de rappel. |

`MARKERS` associe un marqueur aux niveaux `ski` (losange), `site` (triangle) et `near` (rond).

---

## 7. Lire la console

| Symbole | Signification |
|---|---|
| `✗ introuvable dans OSM` | Le nom n'est pas dans `peaks_osm.json` (ou pas dans le champ de vue). Corrige l'orthographe ou retire le repère. |
| `✗ N candidat(s) OSM, tous à plus de … m` | Aucun candidat dont l'altitude concorde avec ton indicatif. Corrige l'indicatif ou mets `None`. |
| `✗ déjà utilisé` | Le même point OSM a déjà servi pour un autre repère. |
| `? N candidats ; retenu : …` | Plusieurs homonymes : vérifie que le retenu est le bon (coordonnées, altitude). |
| `⚠ OSM … m vs indicatif …` | L'altitude OSM s'écarte de plus de 100 m de ton indicatif. |
| `calé de X m (MNT …)` | Décalage appliqué pour retrouver le point culminant du MNT. Une altitude MNT inférieure de 10 à 40 m à celle d'OSM est normale (un MNT rabote les pointes). |
| `[masqué]` | Le sommet est derrière un relief plus proche. Les secondaires sont supprimés (`hidden_policy`), les autres tracés en pointillés. |
| `↳ attendu … silhouette ici … crête voisine …` | Diagnostic des sommets primaires : angle théorique, hauteur de la silhouette dessinée à cet azimut, crête voisine la plus haute avec son décalage. Un `⚠` signale une silhouette plus basse que le sommet attendu. |
| `→ cadre` / `→ bandeau du bas` | Position d'un repère proche. |
| `hors du champ de vue` | Repère ignoré (azimut hors de `az_start`–`az_end`). |
| `auto : …` | Sommet nommé ajouté automatiquement dans un trou. |
| `crête sans nom OSM` | Crête visible sans sommet nommé à moins de 1,2 km. |
| `Silhouette : … bas du cadre …` | Aide à régler `valley_pad_deg`. |
| `Exagération verticale : ×…` | Facteur appliqué, imprimé aussi sur le poster. |

---

## 8. Recettes de réglage

| Objectif | Réglage |
|---|---|
| Lueur plus douce | `glow_strength` plus bas, `glow_height_cm` plus haut, couleur `glow` plus désaturée. |
| Décaler la lueur vers l'est | `glow_az` plus petit (la nuit : 222 au lieu de 232). |
| Moins de rayons verticaux dans le ciel | `glow_smooth` plus haut (12–15). |
| Versants moins teintés | `relief_light` plus bas, ou `light` plus neutre. |
| Plus de relief | `exaggeration_max` plus haut (aspect moins réaliste). |
| Voir davantage de plaine et de strates proches | `valley_pad_deg` plus haut. |
| Étiquettes trop serrées | `show_secondary: False`, `label_pad_cm` plus petit, ou réduire le champ de vue. |
| Calcul plus rapide | `az_step` 0.25, `dist_step_m` 500, `upsample` 5. |
| Éviter un contrôle de visibilité trop sévère | `--visibility layers` (expérimental). |
| Poster sans éléments de pied de page | `--cartouche off --silhouette off`. |

---

## 9. Impression

- Format 60 × 20 cm à 300 dpi : environ 7 087 × 2 362 px. Les SVG et PDF sont vectoriels, y compris les textes.
- Le grain n'est appliqué qu'au PNG, pas aux SVG et PDF.
- À valider avec l'imprimeur : fond perdu (souvent 3 mm), profil couleur (CMJN), formats panoramiques acceptés. Les grands dégradés de ciel peuvent faire du *banding* à l'impression ; le grain l'atténue.
- Le PNG avec grain peut dépasser la limite de taille de certaines messageries : utilise `--preview` pour un aperçu léger.

## 10. Dépannage

| Symptôme | Cause probable | Solution |
|---|---|---|
| `406 Not Acceptable` sur Overpass | User-Agent absent ou standard, ou IP bloquée | User-Agent explicite ; sinon Overpass Turbo (voir §4.1). |
| Téléchargements bloqués | Proxy d'entreprise | Télécharger les fichiers depuis un autre réseau. Ne pas contourner un filtrage volontaire. |
| `Aucune tuile .tif dans dem_tiles/` | Tuiles absentes | Lancer `download_cache.ps1`. |
| Zone plate (altitude 0) | Tuile manquante pour cette zone | Ajouter les tuiles (ex. `W001` si le champ va vers l'ouest). |
| `OSError: [Errno 22]` à l'écriture | Verrou Windows (antivirus, aperçu, OneDrive) | Le script réessaie ; placer `--outdir` hors d'un dossier synchronisé. |
| Glyphes manquants (′ ″) | Police sans ces caractères | Le script utilise ’ et ” ; vérifier la police si le message revient. |
| Polices en gras ou différentes | Polices statiques absentes | Mettre les `.ttf` statiques dans `fonts/`. |
| Étiquette à côté du bon sommet | Sommet voisin plus haut dans la silhouette | Lire la ligne `↳` ; ajuster avec `NUDGE_DEG` si nécessaire. |
| Repère proche trop haut sur la crête | `h_m` trop élevé | Mettre `h_m` à 0. |

## 11. Données et crédits

- Altitudes : Copernicus GLO-30 (30 m), modèle de surface (inclut végétation et bâti).
- Sommets, églises, châteaux d'eau : © contributeurs OpenStreetMap (ODbL).
- Calcul de visibilité : courbure terrestre avec réfraction (k = 0,13), projection cylindrique (axe horizontal linéaire en azimut).
