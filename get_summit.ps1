# get_summit.ps1 — sommets nommés des Pyrénées (OSM) -> peaks_osm.json
$ua = "panoPy-poster/1.0 (projet perso ; b0b_ChOK@yahoo.fr)"   # <- mets ton vrai contact

$query = '[out:json][timeout:90];node["natural"="peak"]["name"](41.7,0.0,43.1,3.0);out;'

Invoke-WebRequest -Uri "https://overpass-api.de/api/interpreter" `
    -Method Post `
    -Body @{ data = $query } `
    -UserAgent $ua `
    -TimeoutSec 120 `
    -OutFile "peaks_osm.json"

(Get-Content peaks_osm.json -Raw | ConvertFrom-Json).elements.Count | ForEach-Object { "$_ sommets nommés récupérés" }