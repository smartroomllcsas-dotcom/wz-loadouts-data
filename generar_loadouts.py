"""Genera loadouts.json con la meta semanal de Warzone desde wzstats.gg.

Fuentes (verificadas 2026-12-20, sin auth):
  1. https://wzstats.gg/  -> <script id="ng-state"> JSON -> varias "store:weapons-and-tier-lists-*"
     con tier list por modo + armas. Desde Season 1 (integracion MW4) la meta de Warzone vive
     en los modos "mw4" (Battle Royale) y "mw4Resurgence"; los modos de la era BO7
     (blackOpsRoyale, rankedResurgence, ironGauntlet) quedaron congelados en octubre.
  2. https://wzstats.gg/best-loadouts/{weaponId} -> ng-state con los builds del arma.
     Los builds de Warzone vienen con type "wz2"; los accesorios son claves por slot
     (optic, barrel, muzzle...) con {"slot", "name"}. El endpoint viejo
     app.wzstats.gg/v3/bor/builds/ devuelve [] para armas MW4.

Uso: python generar_loadouts.py [salida.json] [json_anterior]
Sale 0 si todo bien; 2 si el esquema de wzstats cambio; 3 si la lista de armas lleva
>= DIAS_ESTANCADO dias identica (meta congelada: probable modo equivocado). En 2 y 3 NO se
escribe la salida, asi el sitio sigue con el json previo y el cron avisa.
"""
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) wzcontrol-loadouts/1.1"}
MODOS = {
    "mw4": "Battle Royale",
    "mw4Resurgence": "Resurgence",
}
BUILD_TYPES = ("wz2",)           # tipo que wzstats usa para builds de Warzone
SLOTS_ORDEN = ("optic", "muzzle", "barrel", "underbarrel", "laser", "stock", "rearGrip",
               "magazine", "ammunition", "apex", "fireMods", "comb", "trigger")
MAX_ARMAS_POR_MODO = 15          # META + A hasta este tope
TIERS_INCLUIDOS = ("META", "A")
MAX_BYTES = 8 * 1024 * 1024      # tope por respuesta (defensa upstream comprometido)
MAX_TXT = 120                    # tope por string emitido
MAX_ACC = 12                     # tope de accesorios por build
DIAS_ESTANCADO = 21
ID_OK = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
FECHA_OK = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HOST_OK = "wzstats.gg"
NG_STATE = re.compile(r'<script id="ng-state" type="application/json">(.*?)</script>', re.S)


class SoloWzstats(urllib.request.HTTPRedirectHandler):
    """Solo sigue redirecciones https dentro de wzstats.gg (upstream comprometido no nos lleva a otro host)."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urllib.parse.urlparse(newurl)
        if u.scheme != "https" or u.hostname != HOST_OK:
            raise ValueError(f"redireccion fuera de {HOST_OK}: {newurl[:MAX_TXT]}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(SoloWzstats)


class Esquema(Exception):
    """El upstream no tiene la forma esperada: salida limpia con exit 2."""


def get(url, timeout=30):
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" or u.hostname != HOST_OK:
        raise ValueError(f"host no permitido: {url[:MAX_TXT]}")
    req = urllib.request.Request(url, headers=UA)
    with OPENER.open(req, timeout=timeout) as r:
        if urllib.parse.urlparse(r.geturl()).hostname != HOST_OK:
            raise ValueError("respuesta final fuera de wzstats.gg")
        data = r.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError(f"respuesta >{MAX_BYTES} bytes: {url}")
        return data.decode("utf-8", "replace")


def ng_state(html):
    m = NG_STATE.search(html)
    if not m:
        return None
    try:
        d = json.loads(m.group(1))
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def txt(v):
    """Solo strings acotados; cualquier otra cosa -> None."""
    return v[:MAX_TXT] if isinstance(v, str) else None


def builds_de(arma_id):
    """Primer build de Warzone publicado en la pagina del arma, como lista de accesorios."""
    state = ng_state(get(f"https://wzstats.gg/best-loadouts/{arma_id}"))
    if not state:
        raise ValueError("pagina de arma sin ng-state")
    for v in state.values():
        b = v.get("b") if isinstance(v, dict) else None
        if not (isinstance(b, dict) and isinstance(b.get("builds"), list)):
            continue
        for build in b["builds"]:
            if not isinstance(build, dict) or build.get("type") not in BUILD_TYPES:
                continue
            slots = [k for k, a in build.items() if isinstance(a, dict) and a.get("slot") and a.get("name")]
            slots.sort(key=lambda s: SLOTS_ORDEN.index(s) if s in SLOTS_ORDEN else len(SLOTS_ORDEN))
            acc = [{"slot": txt(s), "nombre": txt(build[s]["name"])} for s in slots[:MAX_ACC]]
            acc = [a for a in acc if a["nombre"]]
            if acc:
                return acc
    return []


def firma_armas(modos):
    ids = [[k, [a["id"] for a in m["armas"]]] for k, m in sorted(modos.items())]
    return hashlib.sha256(json.dumps(ids, ensure_ascii=False).encode()).hexdigest()[:16]


def fecha_valida(v, hoy):
    """YYYY-MM-DD real y no futura; si no, None."""
    if not (isinstance(v, str) and FECHA_OK.match(v)):
        return None
    try:
        datetime.fromisoformat(v)
    except ValueError:
        return None
    return v if v <= hoy else None


def main():
    try:
        return generar()
    except Esquema as e:
        print(f"ERROR: {e} (cambio de esquema)")
        return 2
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        print(f"ERROR: datos upstream malformados ({type(e).__name__}: {str(e)[:MAX_TXT]})")
        return 2


def generar():
    salida = sys.argv[1] if len(sys.argv) > 1 else "loadouts.json"
    anterior = sys.argv[2] if len(sys.argv) > 2 else "loadouts.json"

    state = ng_state(get("https://wzstats.gg/"))
    if not state:
        print("ERROR: no se encontro ng-state en wzstats.gg (cambio de esquema)")
        return 2

    stores = [v for v in state.values()
              if isinstance(v, dict) and isinstance(v.get("wzStatsTierList"), dict)
              and isinstance(v.get("weapons"), list)]
    if not stores:
        print("ERROR: ng-state sin wzStatsTierList/weapons (cambio de esquema)")
        return 2

    armas = {}
    for s in stores:
        for w in s["weapons"]:
            if isinstance(w, dict) and isinstance(w.get("id"), str) and ID_OK.match(w["id"]):
                armas.setdefault(w["id"], w)
    fechas = [s["wzStatsTierList"].get("updatedAt") for s in stores]
    fechas = [f[:40] for f in fechas if isinstance(f, str) and f]
    actualizado = max(fechas) if fechas else None

    data = {
        "generado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fuente": "wzstats.gg",
        "actualizado_fuente": actualizado,
        "modos": {},
    }

    for modo_key, modo_nombre in MODOS.items():
        tiers = next((s["wzStatsTierList"][modo_key] for s in stores
                      if isinstance(s["wzStatsTierList"].get(modo_key), dict)), None)
        if tiers is None:
            print(f"ERROR: modo {modo_key} ausente en tier list (cambio de esquema)")
            return 2
        lista = []
        for tier in TIERS_INCLUIDOS:
            ids_tier = tiers.get(tier, [])
            if not isinstance(ids_tier, list):
                raise Esquema(f"tier {tier} de {modo_key} no es lista")
            for wid in ids_tier:
                if len(lista) >= MAX_ARMAS_POR_MODO:
                    break
                w = armas.get(wid) if isinstance(wid, str) else None
                if not w:
                    continue
                try:
                    acc = builds_de(w["id"])
                except Exception as e:
                    print(f"  aviso: builds de {w.get('name')} fallo ({e}); se omite")
                    continue
                finally:
                    time.sleep(1.2)  # cortesia
                if not acc:
                    continue  # sin build de Warzone publicado: no sirve como loadout
                t = w.get("type") if isinstance(w.get("type"), dict) else {}
                pr = w.get("pickRate")
                lista.append({
                    "id": txt(w["id"]),
                    "nombre": txt(w.get("name")),
                    "tipo": txt(t.get("name")),
                    "tipo_full": txt(t.get("fullName")),
                    "categoria": txt(w.get("category")),
                    "tier": tier,
                    "nueva": bool(w.get("isNew")),
                    # wzstats a veces publica pickRate en 0 para todas (campo apagado): solo si >0
                    "pick_rate": round(pr, 1) if isinstance(pr, (int, float)) and pr > 0 else None,
                    "accesorios": acc,
                })
        if not lista:
            print(f"ERROR: 0 armas resueltas para {modo_key}")
            return 2
        data["modos"][modo_key] = {"nombre": modo_nombre, "armas": lista}

    # Guardia anti-meta-congelada: si la lista no cambia en DIAS_ESTANCADO dias, algo apunta mal.
    firma = firma_armas(data["modos"])
    hoy = data["generado"][:10]
    desde = hoy
    if os.path.exists(anterior):
        try:
            with open(anterior, encoding="utf-8") as f:
                prev = json.load(f)
            if isinstance(prev, dict) and prev.get("firma_armas") == firma:
                desde = fecha_valida(prev.get("sin_cambio_desde"), hoy) or hoy
        except (OSError, ValueError):
            pass
    data["firma_armas"] = firma
    data["sin_cambio_desde"] = desde
    dias = (datetime.fromisoformat(hoy) - datetime.fromisoformat(desde)).days
    if dias >= DIAS_ESTANCADO:
        print(f"ERROR: la lista de armas lleva {dias} dias identica (desde {desde}); revisar modos de wzstats")
        return 3

    with open(salida, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    total = sum(len(m["armas"]) for m in data["modos"].values())
    print(f"OK: {salida} con {total} armas en {len(data['modos'])} modos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
