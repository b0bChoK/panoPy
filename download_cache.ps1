mkdir dem_tiles; cd dem_tiles
foreach ($lat in 41,42,43) { foreach ($lon in 0,1,2) {
  $n = "Copernicus_DSM_COG_10_N{0:00}_00_E{1:000}_00_DEM" -f $lat,$lon
  Invoke-WebRequest "https://copernicus-dem-30m.s3.amazonaws.com/$n/$n.tif" -OutFile "$n.tif"
}}
