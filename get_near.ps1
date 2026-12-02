# get_near.ps1 — églises, châteaux d'eau, réservoirs autour de Cintegabelle -> near_osm.json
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
