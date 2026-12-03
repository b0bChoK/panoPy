from __future__ import annotations

import difflib
import json
import re
import unicodedata
import warnings
from pathlib import Path


_STOP = {'la', 'ski', 'du', 'pic', 'rochers', 'l', 'des', 'le', 'les', 'de', 'tuc', 'sarrat', 'del', 'mont', 'el', 'roc', 'tosa', 'cap', 'rocher', 'dels', 'puig', 'pica', 'd'}

def _tokens(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", s)

def _key(s):
    t = [w for w in _tokens(s) if w not in _STOP]
    return " ".join(t or _tokens(s))

def _same_key(ka, kb):
    sa, sb = set(ka.split()), set(kb.split())
    if ka == kb or (sa and sb and (sa <= sb or sb <= sa)):
        return True
    return abs(len(ka) - len(kb)) <= 3 and ka[:2] == kb[:2] \
        and difflib.SequenceMatcher(None, ka, kb).ratio() >= 0.85

def load_osm(path):
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Donnees OSM absentes : {p}. Preparer les donnees avant le rendu.")
    payload = json.loads(p.read_text(encoding="utf-8-sig"))
    return parse_osm(payload, str(p))


def save_osm(path: Path, payload: dict) -> None:
    parse_osm(payload, str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".part")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def parse_osm(payload, source):
    p = source
    out = []
    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
        raise ValueError(f"{p} : reponse OSM invalide (liste elements absente)")
    if payload.get("remark"):
        raise ValueError(f"{p} : erreur Overpass : {payload['remark']}")
    for el in payload["elements"]:
        if (not isinstance(el, dict) or el.get("type") not in ("node", "way", "relation")
                or not isinstance(el.get("id"), int) or isinstance(el.get("id"), bool)):
            raise ValueError(f"{p} : objet OSM invalide (type et id requis)")
        center = el.get("center", {})
        if not isinstance(center, dict) or not isinstance(el.get("tags", {}), dict):
            raise ValueError(f"{p} : center/tags OSM invalides pour {el['type']}/{el['id']}")
        lat = el.get("lat", center.get("lat"))
        lon = el.get("lon", center.get("lon"))
        if lat is None or lon is None:
            warnings.warn(f"{p} : {el['type']}/{el['id']} ignore, coordonnees absentes", stacklevel=2)
            continue
        if (isinstance(lat, bool) or isinstance(lon, bool)
                or not isinstance(lat, (int, float)) or not isinstance(lon, (int, float))
                or not -90 <= lat <= 90 or not -180 <= lon <= 180):
            raise ValueError(f"{p} : coordonnees OSM invalides pour {el['type']}/{el['id']}")
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in el.get("tags", {}).items()):
            raise ValueError(f"{p} : tags OSM invalides pour {el['type']}/{el['id']}")
        out.append(dict(key=f"{el['type']}/{el['id']}", lat=lat, lon=lon, tags=el.get("tags", {})))
    return out

def parse_num(v):
    try:
        return float(str(v).replace(",", ".").split()[0])
    except (ValueError, IndexError):
        return float("nan")

def load_peaks(path):
    out = []
    for p in load_osm(path):
        if "name" in p["tags"]:
            p["name"] = p["tags"]["name"]
            p["ele"] = parse_num(p["tags"].get("ele", ""))
            p["nkey"] = _key(p["name"])
            out.append(p)
    return out
