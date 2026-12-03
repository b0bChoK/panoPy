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

Pour ajouter l'atelier graphique local :

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[ui]"
.\.venv\Scripts\python.exe -m panopy ui
```

Ouvrir **http://127.0.0.1:8501** dans le navigateur. Arrêter avec `Ctrl+C`.
Le serveur écoute uniquement sur cette machine ; les statistiques d'utilisation
Streamlit sont désactivées. Le rendu ne nécessite pas de connexion réseau.
Le port peut être changé avec `ui --port 8502`.

Pour retrouver les versions exactes validées sur Python 3.12.6 :

```powershell
.\.venv\Scripts\python.exe -m pip install -e . -c .\constraints-reference.txt
# Avec l'interface
.\.venv\Scripts\python.exe -m pip install -e ".[ui]" -c .\constraints-reference.txt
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
un aperçu aux exports SVG/PDF/PNG finaux. La commande **`preview`**, sans tirets,
produit uniquement les PNG légers, sans grain ni export final.

## Atelier local

À l'accueil, choisir **Créer un poster** ou **Ouvrir un projet**. La création
enregistre un nouveau YAML sans écraser un fichier existant et commence avec
des repères vides et des chemins OSM distincts. Les styles sont copiés depuis
le projet fourni à l'interface et peuvent ensuite être modifiés indépendamment.

1. **Point de vue et cadrage** : renseigner coordonnées et altitude de l'œil,
   orienter le regard, régler largeur et portée. Un schéma du secteur orienté
   nord est toujours affiché et actualisé à chaque modification valide, sans
   réseau ni calcul de terrain. Une **carte interactive de cadrage** affiche
   aussi le secteur et les arcs de distance. Son fond CARTO/OpenStreetMap est
   facultatif : activer **Afficher le fond de carte en ligne** pour le charger.
   Hors connexion, laisser cette option décochée ; contours, coordonnées et
   schéma restent disponibles. Vérifier/télécharger les tuiles, puis calculer
   le **relief seul**, sans fichiers OSM. Si la portée change, les strates sont
   adaptées et des accents peuvent être supprimés.
2. **Sommets et lieux** : préparer les extraits OSM ; renseigner séparément
   **nom du projet/application** et **contact** pour identifier les requêtes.
   Un tableau commun réunit sélections utilisateur et sommets automatiques
   issus du dernier aperçu : catégorie, importance, affichage, retrait,
   origine, direction, distance et visibilité estimée. Masquer conserve le
   repère ; retirer le supprime. Modifier un sommet automatique le rend
   persistant. Pour convertir un ancien repère sans position/altitude résolues,
   générer d'abord un aperçu complet. Un sommet converti ou retiré est exclu
   du remplissage automatique.
   La recherche commence localement ; si aucun résultat n'est trouvé et que
   l'option en ligne est autorisée, elle interroge OSM. Un autre bouton permet
   de compléter les résultats locaux. Les erreurs réseau sont signalées et
   les résultats locaux restent disponibles. Les résultats ne disparaissent
   pas après un ajout. Le bouton de proposition estime la visibilité des
   **tous les sommets de la base locale dans le cadrage**, sans limite de 30,
   avec une progression. Le tableau indique altitude OSM ou MNT, coordonnées,
   distance et sommet sélectionné le plus proche en direction. Un petit écart
   angulaire signale un risque de chevauchement, pas une collision certaine.
   Les calculs utilisent le MNT et restent approximatifs ; « exhaustive »
   concerne les extraits locaux, pas tous les sommets du monde.
   Sur le projet fourni : **6 340 sommets examinés en environ 12 s** sur la
   machine de validation ; cette durée dépend du terrain et de la portée.
   La section **Avancé : explorer tous les éléments de la base locale** inclut
   les objets sans nom, leurs types et coordonnées. Filtrer, sélectionner une
   ligne, afficher son emplacement sur la carte et personnaliser son nom
   avant l'ajout. Les objets hors cadrage restent consultables si le filtre
   correspondant est désactivé, mais ne sont pas ajoutables sans recadrer.
   Une sélection explicite conserve le sommet même si le modèle le juge masqué :
   son trait est alors en pointillés. Les lieux utilisent leur position et, si
   disponible, leur hauteur OSM ; ils peuvent apparaître dans le bandeau.
   Les ajouts automatiques historiques peuvent être désactivés ou retirés
   individuellement après un aperçu ; retirer un sommet sélectionné empêche
   aussi son ajout automatique.
3. **Ambiance et texte** : choisir Jour ou Nuit, personnaliser couleurs,
   lumière depuis la gauche/droite, relief, titre et sous-titre. Le sous-titre
   automatique utilise le nom du lieu ; il peut être personnalisé, avec ou
   sans coordonnées/altitude. Chaque thème conserve ses réglages.
   Un **échantillon permanent** utilise le vrai compositeur, un relief fictif
   et des exemples d'étiquettes, sans lire de DEM ni d'OSM. Il est actualisé
   automatiquement, mais ne valide ni visibilité ni encombrement réel.
   Dupliquer une mise en page pour créer un format personnalisé ; les
   dimensions incompatibles avec ses marges et encarts sont refusées.
4. **Aperçu et export** : générer un aperçu fidèle, zoomer et comparer les six
   dernières variantes en mémoire. Le mode rapide simplifie uniquement la grille
   horizontale ; l'export final garde la précision configurée.
   Choisir SVG, PDF et/ou PNG et exporter. Si les réglages appliqués, le couple
   format/thème ou les données ont changé, un nouvel aperçu est nécessaire.
   Les fichiers sont écrits dans le dossier configuré et téléchargeables.

Les réglages guidés sont **appliqués à chaque modification validée**
(validation du champ ou sortie de saisie). Les aperçus légers suivent ces
réglages ; les calculs de terrain et le rendu complet restent explicites.
Une configuration invalide affiche une erreur et laisse les derniers réglages
valides actifs. Dans **Avancé**, l'échantillon suit le brouillon valide,
mais **Appliquer les réglages** reste nécessaire pour modifier le projet.
Le YAML complet et les formulaires de création/identification ont aussi une
validation explicite.
Dans la barre latérale, **Enregistrer les réglages** sauvegarde une configuration
autonome, par défaut `edition.yaml`. Le remplacement d'un fichier existant
nécessite une autorisation explicite. Les modifications non enregistrées sont
signalées ; les styles partagés ne sont pas modifiés.

La rubrique **Avancé** conserve les paramètres détaillés, les tableaux et le
YAML complet. Les angles traversant le nord et l'antiméridien ne sont pas
encore pris en charge. La carte aide au cadrage et à la localisation ; les
positions des étiquettes restent calculées automatiquement.

La recherche locale utilise les extraits sommets/lieux existants et les lieux
déjà trouvés en ligne : ils ne contiennent pas toutes les villes, stations ou
autres objets OSM. La recherche en ligne est déclenchée
uniquement par une recherche soumise avec l'autorisation en ligne activée,
jamais à chaque frappe. Elle transmet le nom et l'enveloppe géographique du
panorama, avec l'identification/contact OSM, au **géocodeur Nominatim** configuré
par `data.geocoder_url`. Il recherche aussi villes, stations et sites.
**Overpass reste utilisé pour télécharger les extraits**, pas pour les recherches
par nom. Pour la station, chercher **Peyragudes** : « Peyragude » peut désigner
un homonyme situé ailleurs, qui est écarté s'il est hors cadrage.

Respecter les [conditions d'utilisation de Nominatim](https://operations.osmfoundation.org/policies/nominatim/) :
pas d'autocomplétion ni de recherches systématiques/en masse. Les appels sont
limités à un par seconde dans le processus, avec deux tentatives au maximum
pour les erreurs transitoires ; une limitation HTTP 429 n'est pas relancée.
Dans l'atelier, deux recherches distinctes sont espacées de cinq secondes et les
réponses gardées dix minutes en mémoire. Les lieux retournés dans le cadrage
sont conservés dans `places_cache.json`, à côté de `near_file`, pour les retrouver
localement après redémarrage. Ce cache n'est pas versionné. Le repère sélectionné
et son nom personnalisé sont sauvegardés dans le projet.
Un service indisponible reste signalé ; les fonctions locales ne dépendent ni
du géocodeur ni du fond de carte. Les téléchargements sont également explicites.

### Connexions HTTPS

Les recherches et téléchargements vérifient les certificats via les autorités
du **système d'exploitation** (`truststore`), sans modifier globalement Python.
Cela permet notamment d'utiliser les certificats approuvés par Windows.
Si une autorité privée n'est pas installée, demander son installation à
l'administrateur ou indiquer un fichier PEM approuvé avant de lancer panoPy :

```powershell
$env:REQUESTS_CA_BUNDLE = 'C:\certificats\autorites-approuvees.pem'
```

Une erreur de certificat reste bloquante pour la connexion concernée et
explique cette possibilité. Ne pas désactiver la vérification HTTPS.

### Évolutions différées

Après cette refonte :
- bibliothèque de projets et de palettes ;
- export d'un projet transportable avec ses ressources.

### Flux CLI et cache

```powershell
.\.venv\Scripts\python.exe -m panopy validate
.\.venv\Scripts\python.exe -m panopy preview --preset 60x20 --theme day
.\.venv\Scripts\python.exe -m panopy preview --quality fast
.\.venv\Scripts\python.exe -m panopy export --preset all --theme all --formats svg,pdf,png
.\.venv\Scripts\python.exe -m panopy discover
```

Les anciennes options restent acceptées. `--project` et les options de rendu
peuvent précéder ou suivre `preview`, `export`, `validate`, `discover` ou
`data fetch`.

Le cache persistant, activé par défaut, conserve les échantillons MNT puis les
profils, repères et mesures typographiques. Une palette ou un titre ne relance
pas ces calculs. Les paramètres concernés, le contenu des données/polices,
les versions des bibliothèques et le code de calcul font partie de ses clés.
Un changement de grille ou de terrain ne réutilise donc pas de profils périmés.
Les messages de préparation des étiquettes sont conservés et réaffichés même
sur un rendu utilisant le cache, dans **Diagnostics du dernier rendu** et en CLI.
Ils distinguent les repères désactivés, les sommets secondaires masqués, les
étiquettes retirées par la politique de visibilité et celles conservées en
pointillés (notamment avec affichage forcé), ainsi que les placements dans le
bandeau. Les messages issus du cache sont explicitement signalés comme tels.

Il se trouve dans `.panopy\cache` **à côté du YAML du projet**, pas nécessairement
à la racine du dépôt. `--cache-dir` choisit un autre emplacement ;
`--no-cache` désactive lecture et écriture. Un cache corrompu déclenche une
erreur indiquant le fichier à supprimer, sans repli silencieux.
Les aperçus ont leur propre `*_preview_effective.yaml` et manifeste pour ne pas
remplacer la traçabilité des exports finaux.

Sur le panorama fourni, les quatre aperçus fidèles ont été vérifiés identiques
pixel par pixel au chantier 1 : environ **14 s à froid / 8 s avec cache**
pour les quatre ensemble sur la machine de validation. Ces durées sont indicatives.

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
  cache.py        # échantillons MNT et préparation persistants
  workspace.py    # sauvegarde autonome et duplication de projets
  guide.py        # recherche et édition guidée des repères
  network.py      # connexions HTTPS avec certificats du système
  mapping.py      # carte de cadrage et localisation, fond en ligne facultatif
  preview.py      # secteur local, profils DEM et échantillon de style
  cli.py          # commandes et compatibilité historique
  ui.py           # atelier Streamlit local (option [ui])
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
# Forme équivalente avec sous-commandes
.\.venv\Scripts\python.exe -m panopy data fetch dem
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
.\.venv\Scripts\python.exe -m panopy init .\projects\nouvelle-vue\project.yaml `
  --from-project .\projects\cintegabelle\project.yaml --empty-landmarks
```

1. Adapter `observer` : coordonnées, altitude de l'oeil et champ.
2. Adapter les rectangles OSM, les chemins de données et `data.user_agent`.
3. Changer le titre, `output_base` et éventuellement `execution.outdir`.
4. Ajouter les repères et secteurs, initialement vides. Ajuster les strates
   à la portée souhaitée.
5. Les chemins OSM sont distincts grâce à `--empty-landmarks`. Les ressources
   MNT et polices restent partagées, sans copie des gros fichiers.
6. Préparer, valider, explorer puis générer :

```powershell
$projet = ".\projects\nouvelle-vue\project.yaml"
.\.venv\Scripts\python.exe -m panopy data fetch all --project $projet
.\.venv\Scripts\python.exe -m panopy validate --project $projet
.\.venv\Scripts\python.exe -m panopy discover --project $projet
.\.venv\Scripts\python.exe -m panopy ui --project $projet
```

La copie est un YAML autonome intégrant les valeurs des styles, avec chemins
relatifs quand possible et dossier de sortie distinct. Sa personnalisation ne
modifie pas Cintegabelle. Sans `--empty-landmarks`, `init` crée une variante
conservant les repères et sources OSM. Aucun fichier existant n'est écrasé sans
`--force`.

## Vérification et historique

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m compileall -q src
git log --oneline
```

Le tag Git local **`baseline-v14`** conserve toutes les anciennes versions,
les scripts auxiliaires et la documentation initiale. **`chantier-1`** conserve
le moteur refactoré ; **`chantier-2`** ajoute CLI, cache et atelier local.
Il n'y a pas de dépôt distant configuré par cette migration.
Git protège sources/configurations, pas les gros fichiers ignorés : prévoir
une sauvegarde séparée des ressources et exports.

Les références visuelles locales sont conservées dans `.panopy/reference`,
et la comparaison de migration dans `.panopy/migration`. Les sorties de
validation avec le terrain complété sont dans `out/chantier1`.
Les tests d'interface sont exécutés si l'option `[ui]` est installée.

## Impression et crédits

- SVG et PDF : sorties vectorielles avec dégradés/images d'ambiance incorporés ;
  les textes SVG sont convertis en tracés, les polices PDF incorporées.
- PNG 60×20 cm à 300 dpi : environ 7087×2362 pixels ; grain sur le PNG final seul.
- Vérifier avec l'imprimeur : fond perdu, profil couleur et format accepté.
- Terrain : Copernicus GLO-30, modèle de surface incluant végétation et bâti.
- Repères : © contributeurs OpenStreetMap, ODbL.
- Respecter les licences des polices et des données lors d'une redistribution.
