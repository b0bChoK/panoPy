# dem_robust.py — téléchargement DEM avec journal incrémental et reprise
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import requests

from panorama_pyrennees import CONFIG

API_URL = "https://api.opentopodata.org/v1/srtm30m"
BATCH_SIZE = 100          # maximum de l'API publique
MIN_INTERVAL_S = 1.1      # 1 requête/seconde max
MAX_RETRIES = 8
BACKOFF_BASE_S = 2.0
BACKOFF_MAX_S = 120.0
TIMEOUT_S = (10, 40)      # (connexion, lecture)


class DemDownloadInterrupted(RuntimeError):
    """Téléchargement interrompu ; la progression est conservée dans le journal."""


def _key(lat: float, lon: float) -> str:
    return f"{lat:.5f},{lon:.5f}"


def _journal_path(cache_path: Path) -> Path:
    return cache_path.parent / (cache_path.name + ".journal")


def _load_store(cache_path: Path, journal_path: Path) -> tuple[dict[str, float], int]:
    store: dict[str, float] = {}
    if cache_path.exists():
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            store.update({k: float(v) for k, v in raw.items()})
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            print(f"    ⚠ Cache illisible ({exc}) : seul le journal sera utilisé.", flush=True)
    n_journal = 0
    if journal_path.exists():
        with journal_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    key, val = json.loads(line)
                    store[key] = float(val)
                    n_journal += 1
                except (json.JSONDecodeError, ValueError, TypeError):
                    continue  # dernière ligne tronquée par une coupure
    return store, n_journal


def _append_journal(journal_path: Path, lines: list[str]) -> None:
    with journal_path.open("a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _compact(store: dict[str, float], cache_path: Path, journal_path: Path) -> None:
    tmp = cache_path.parent / (cache_path.name + ".tmp")
    tmp.write_text(json.dumps(store), encoding="utf-8")
    os.replace(tmp, cache_path)  # atomique
    journal_path.unlink(missing_ok=True)


def _request_batch(session: requests.Session, coords: list[tuple[float, float]]) -> list[float | None]:
    params = {"locations": "|".join(f"{la:.5f},{lo:.5f}" for la, lo in coords)}
    last_err = "inconnue"
    for attempt in range(1, MAX_RETRIES + 1):
        wait = min(BACKOFF_MAX_S, BACKOFF_BASE_S * 2 ** (attempt - 1))
        try:
            r = session.get(API_URL, params=params, timeout=TIMEOUT_S)
            if r.status_code == 429:
                ra = r.headers.get("Retry-After", "")
                wait = max(wait, float(ra)) if ra.isdigit() else max(wait, 30.0)
                last_err = "HTTP 429 (limite de débit ou quota journalier)"
            elif r.status_code >= 500:
                last_err = f"HTTP {r.status_code}"
            elif r.status_code >= 400:
                raise DemDownloadInterrupted(f"Erreur client HTTP {r.status_code} : {r.text[:200]}")
            else:
                payload = r.json()
                results = payload.get("results", [])
                if payload.get("status") == "OK" and len(results) == len(coords):
                    return [None if it.get("elevation") is None else float(it["elevation"]) for it in results]
                last_err = f"réponse invalide : {str(payload)[:120]}"
        except (requests.ConnectionError, requests.Timeout,
                requests.exceptions.ChunkedEncodingError, ValueError) as exc:
            last_err = f"{type(exc).__name__}: {exc}"
        print(f"    ⚠ Tentative {attempt}/{MAX_RETRIES} échouée ({last_err}) — nouvelle tentative dans {wait:.0f}s",
              flush=True)
        time.sleep(wait)
    raise DemDownloadInterrupted(
        f"Échec après {MAX_RETRIES} tentatives ({last_err}). "
        "La progression est sauvegardée : relance simplement le script pour reprendre."
    )


def fetch_elevations_robust(coords: list[tuple[float, float]]) -> list[float]:
    cache_path = Path(CONFIG["cache_path"])
    journal_path = _journal_path(cache_path)
    store, n_journal = _load_store(cache_path, journal_path)

    keys = [_key(la, lo) for la, lo in coords]
    seen: set[str] = set()
    missing: list[tuple[float, float]] = []
    for k, (la, lo) in zip(keys, coords):
        if k not in store and k not in seen:
            seen.add(k)
            missing.append((la, lo))

    total_batches = (len(missing) + BATCH_SIZE - 1) // BATCH_SIZE
    print(f"    Cache DEM : {len(keys) - len(missing)}/{len(keys)} points disponibles "
          f"(dont {n_journal} issus d'un journal), {len(missing)} à télécharger "
          f"({total_batches} requêtes).", flush=True)

    session = requests.Session()
    t_start = time.monotonic()
    try:
        for b, start in enumerate(range(0, len(missing), BATCH_SIZE), start=1):
            t0 = time.monotonic()
            batch = missing[start:start + BATCH_SIZE]
            elevs = _request_batch(session, batch)
            lines = []
            for (la, lo), el in zip(batch, elevs):
                val = 0.0 if el is None else el   # None = mer / donnée absente
                k = _key(la, lo)
                store[k] = val
                lines.append(json.dumps([k, val]))
            _append_journal(journal_path, lines)

            done = min(start + BATCH_SIZE, len(missing))
            elapsed = time.monotonic() - t_start
            eta = elapsed / b * (total_batches - b)
            print(f"    DEM : lot {b}/{total_batches} ({done}/{len(missing)} pts, "
                  f"{100 * done / len(missing):.1f}%) — reste ~{eta / 60:.1f} min", flush=True)
            time.sleep(max(0.0, MIN_INTERVAL_S - (time.monotonic() - t0)))
    except KeyboardInterrupt:
        print("\n    Interrompu : progression conservée dans le journal.", flush=True)
        raise
    finally:
        session.close()

    if missing or journal_path.exists():
        _compact(store, cache_path, journal_path)
        print(f"    Cache fusionné dans {cache_path.name}.", flush=True)
    return [store[k] for k in keys]
