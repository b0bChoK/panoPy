# panoPy — posters panoramiques

Génère un poster stylisé d'un panorama depuis un point d'observation, à partir
de tuiles de terrain locales et de données OpenStreetMap : strates de distance,
brume, lumière rasante, sommets et repères, étiquettes en éventail et cartouche.

Le projet fourni reproduit les réglages de la dernière version historique pour
**les Pyrénées vues depuis Cintegabelle**, en formats 60×20 et 60×30 cm, jour/nuit.
Les réglages sont désormais en YAML ; aucune modification du Python n'est
nécessaire pour changer le point de vue.

## Installation

Python **3.10+**. L'environnement de référence a été vérifié sous Windows avec
Python **3.12.6**. Depuis la racine du dépôt, dans PowerShell :

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

Pour retrouver les versions exactes validées sur Python 3.12.6 :

```powershell
.\.venv\Scripts\python.exe -m pip install -e . -c .\constraints-reference.txt
```

`pyproject.toml` est la source unique des dépendances ; `requirements.txt`
reste disponible comme raccourci d'installation. `scipy` et `rasterio` sont
maintenant explicitement déclarés.

## Relancer Cintegabelle

Les données locales et les polices déjà présentes restent utilisables.
Les extraits OSM se trouvent dans le dossier du projet.

```powershell
# Vérifier la configuration et la couverture des données
.\.venv\Scripts\python.exe -m panopy --validate

# Format historique 60x20, jour et nuit, avec aperçu supplémentaire
.\.venv\Scripts\python.exe -m panopy --preview

# Tous les formats et thèmes
.\.venv\Scripts\python.exe -m panopy --preset all --theme all --preview
```

Après activation de l'environnement, `panopy` est équivalent à
`python -m panopy`.

Les sorties sont dans `out` :

```text
pyrenees_poster_60x20_day.svg
pyrenees_poster_60x20_day.pdf
pyrenees_poster_60x20_day.png
pyrenees_poster_60x20_day_preview.png
pyrenees_poster_60x20_day_effective.yaml
pyrenees_poster_60x20_day_manifest.json
```

Le YAML effectif contient tous les réglages résolus pour cet export ; le
manifeste enregistre les versions et les empreintes des données, des polices,
du moteur et des fichiers produits.

```powershell
# Rejouer un export sans dépendre des fichiers de style d'origine
.\.venv\Scripts\python.exe -m panopy `
  --project .\out\pyrenees_poster_60x20_day_effective.yaml
```

Les snapshots utilisent des chemins absolus sur cette machine. Pour déplacer
un projet sur une autre machine, copier le projet, les styles et les ressources,
puis adapter leurs chemins dans le projet source.

**Important :** `--preview` conserve le comportement historique : il **ajoute**
un aperçu aux exports SVG/PDF/PNG finaux. Le mode « aperçu seul » et l'interface
interactive appartiennent au chantier 2.

## Organisation

```text
src/panopy/
  config.py       # schémas, validation YAML et résolution des chemins
  terrain.py      # lecture du MNT, sans cache global partagé entre projets
  geometry.py     # projection, courbure, réfraction et échantillonnage
  osm.py          # lecture OSM et résolution des noms
  prepare.py      # profils, visibilité, repères et mesures des étiquettes
  drawing.py      # outils graphiques communs
  render.py       # composition et exports
  engine.py       # orchestration et traçabilité des exports
  data.py         # préparation explicite des tuiles et extraits OSM
  cli.py          # point d'entrée
projects/cintegabelle/
  project.yaml    # observateur, données, styles et options d'exécution
  landmarks.yaml  # sommets, secteurs, villes et repères proches
  data/           # extraits OSM conservés avec le projet
styles/
  render.yaml
  typography.yaml
  formats/
  themes/
docs/configuration.md
tests/
```

Les dossiers locaux `dem_tiles`, `fonts`, `res`, `out`, `.venv` et `.panopy`
ne sont pas versionnés. Ils n'ont pas été supprimés par la refactorisation.
Les sources Python, les configurations et les extraits OSM sont versionnés.

## Configurer

Commencer par `projects/cintegabelle/project.yaml` :

- `observer` : position, altitude et champ de vue ;
- `data` : chemins, zones OSM et identification des téléchargements ;
- `landmarks` : fichier des repères ;
- `styles` : fichiers des formats, thèmes et typographie ;
- `poster` : réglages propres au panorama, dont titre et strates ;
- `execution` : formats/thèmes sélectionnés, résolution et dossier de sortie.

Les chemins configurés sont relatifs à **ce fichier**, pas au terminal.
Les clés inconnues, doublons YAML et paramètres incohérents sont rejetés.

Voir le [guide complet des paramètres](docs/configuration.md) pour les unités,
priorités, réglages graphiques et exemples de repères.

### Options courantes

```powershell
.\.venv\Scripts\python.exe -m panopy --theme night --no-grain
.\.venv\Scripts\python.exe -m panopy --preset 60x30 --theme day --preview
.\.venv\Scripts\python.exe -m panopy --cartouche on --silhouette off
.\.venv\Scripts\python.exe -m panopy --visibility layers
.\.venv\Scripts\python.exe -m panopy --discover
.\.venv\Scripts\python.exe -m panopy --help
```

Les options absentes conservent la valeur du projet. `--no-preview` et `--grain`
permettent de désactiver explicitement les réglages inverses du YAML.
`--outdir`, lorsqu'il est fourni en CLI, est relatif au terminal.
Le mode de visibilité `layers` reste expérimental.

## Préparer les données

Le rendu ne fait **aucun appel réseau**. La préparation est une action séparée :

```powershell
# Télécharger seulement les tuiles manquantes calculées pour le point de vue
.\.venv\Scripts\python.exe -m panopy --fetch dem

# Renseigner d'abord data.user_agent avec une identification et un contact
.\.venv\Scripts\python.exe -m panopy --fetch peaks
.\.venv\Scripts\python.exe -m panopy --fetch near

# Tous les jeux de données, sans remplacer les fichiers existants
.\.venv\Scripts\python.exe -m panopy --fetch all

# Rafraîchissement volontaire : peut changer le rendu
.\.venv\Scripts\python.exe -m panopy --fetch peaks --overwrite-data
```

Les trois anciens scripts PowerShell sont remplacés par ces commandes ; leurs
zones et requêtes ont été reprises dans la configuration et le module de données.
Les imports manuels de GeoTIFF et de JSON Overpass restent possibles.
Respecter les limites des services ; les erreurs HTTP sont remontées sans
remplacer un fichier valide par une réponse d'erreur.

Les polices historiques sont *Cormorant Garamond* et *Lato*. Conserver les TTF
locaux pour le même rendu. En leur absence, les familles de repli configurées
sont utilisées, ce qui peut modifier les textes et leur placement.

### Correction de couverture acceptée pendant la migration

Le champ actuel atteint environ **−0,39° de longitude**, alors que les neuf
tuiles initiales s'arrêtaient à 0°. L'ancien lecteur prolongeait l'altitude du
bord hors de la mosaïque. Avec accord de l'utilisateur, la tuile **N42/W001**
a été ajoutée. Désormais, une couverture insuffisante ou du nodata dans les
points calculés déclenche une erreur explicite.

Avant cet ajout, la migration a été comparée à données identiques : les profils,
les étiquettes, les quatre PNG finaux et leurs aperçus étaient identiques à la
version initiale. Un éventuel changement après ajout de N42/W001 vient donc de
la correction des données, pas d'un nouveau réglage artistique.

## Créer un autre point de vue

```powershell
Copy-Item -Recurse .\projects\cintegabelle .\projects\nouvelle-vue
```

1. Adapter `observer` : coordonnées, altitude de l'oeil et champ.
2. Adapter les rectangles OSM, les chemins de données et `data.user_agent`.
3. Changer le titre, `output_base` et éventuellement `execution.outdir`.
4. Remplacer les repères et secteurs de `landmarks.yaml`, ou commencer avec des
   listes vides et `nudge_deg: {}`. Ajuster les strates à la portée souhaitée.
5. Supprimer les **copies** des anciens extraits OSM, ou les rafraîchir avec
   `--overwrite-data` pour ne pas réutiliser les données de Cintegabelle.
6. Préparer, valider, explorer puis générer :

```powershell
$projet = ".\projects\nouvelle-vue\project.yaml"
.\.venv\Scripts\python.exe -m panopy --project $projet --fetch all
.\.venv\Scripts\python.exe -m panopy --project $projet --validate
.\.venv\Scripts\python.exe -m panopy --project $projet --discover
.\.venv\Scripts\python.exe -m panopy --project $projet --preview
```

La duplication à ce niveau conserve les références relatives aux styles
communs. Copier aussi un thème avant de le personnaliser uniquement pour ce
nouveau projet.

## Vérification et historique

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m compileall -q src
git log --oneline
```

Le tag Git local **`baseline-v14`** conserve toutes les anciennes versions,
les scripts auxiliaires et la documentation initiale. Il n'y a pas de dépôt
distant configuré par cette migration.

Les références visuelles locales sont conservées dans `.panopy/reference`,
et la comparaison de migration dans `.panopy/migration`. Les sorties de
validation avec le terrain complété sont dans `out/chantier1`.

## Impression et crédits

- SVG et PDF : sorties vectorielles avec dégradés/images d'ambiance incorporés ;
  les textes SVG sont convertis en tracés, les polices PDF incorporées.
- PNG 60×20 cm à 300 dpi : environ 7087×2362 pixels ; grain sur le PNG final seul.
- Vérifier avec l'imprimeur : fond perdu, profil couleur et format accepté.
- Terrain : Copernicus GLO-30, modèle de surface incluant végétation et bâti.
- Repères : © contributeurs OpenStreetMap, ODbL.
- Respecter les licences des polices et des données lors d'une redistribution.
