import json, os, sys, tempfile, importlib.util
spec = importlib.util.spec_from_file_location("g", os.path.join(os.path.dirname(__file__), "..", "generar_loadouts.py"))
g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)
g.time.sleep = lambda s: None
def ng(d): return '<script id="ng-state" type="application/json">' + json.dumps(d) + '</script>'
def store(tl): return {"store:x": {"wzStatsTierList": tl, "weapons": [{"id": "axion-mw4", "name": "AXION", "type": {"name": "AR"}}]}}
build = {"b": {"builds": [{"type": "mw4", "optic": {"slot": "optic", "name": "MP"}}, {"type": "wz2", "optic": {"slot": "optic", "name": "LOCUS"}, "barrel": {"slot": "barrel", "name": "B40"}}]}}
GOOD = {"updatedAt": "2026-12-18T00:00:00Z", "mw4": {"META": ["axion-mw4"]}, "mw4Resurgence": {"META": ["axion-mw4"]}}
def run(home, prev=None):
    def fake(url, timeout=30): return ng(home) if url.endswith("wzstats.gg/") else ng({"k": build})
    g.get = fake
    d = tempfile.mkdtemp(); out = os.path.join(d, "o.json"); pv = os.path.join(d, "p.json")
    if prev is not None: open(pv, "w").write(prev if isinstance(prev, str) else json.dumps(prev))
    sys.argv = ["x", out, pv]
    rc = g.main()
    return rc, (json.load(open(out)) if os.path.exists(out) else None)
ok = True
def check(name, cond):
    global ok; print(("PASS " if cond else "FAIL ") + name); ok &= bool(cond)
rc, d = run(store(GOOD)); check("happy path rc0 + wz2 build", rc == 0 and [a["nombre"] for a in d["modos"]["mw4"]["armas"][0]["accesorios"]] == ["LOCUS", "B40"])
firma = d["firma_armas"]; hoy = d["generado"][:10]
check("malformed ng-state list -> 2", run(["x"])[0] == 2)
check("tier no-lista -> 2, sin salida", run(store({**GOOD, "mw4": {"META": None}})) == (2, None))
check("id no-string ignorado (resurg vacio -> 2)", run(store({**GOOD, "mw4Resurgence": {"META": [{"x": 1}]}}))[0] == 2)
check("updatedAt int no rompe", run(store({**GOOD, "updatedAt": 5}))[0] == 0)
check("prev lista no rompe", run(store(GOOD), prev=[1, 2])[0] == 0)
check("prev fecha futura se ignora", run(store(GOOD), prev={"firma_armas": firma, "sin_cambio_desde": "2999-01-01"})[1]["sin_cambio_desde"] == hoy)
check("prev fecha basura se ignora", run(store(GOOD), prev={"firma_armas": firma, "sin_cambio_desde": "2026-13-45"})[1]["sin_cambio_desde"] == hoy)
check("estancado 30 dias -> 3 sin salida", run(store(GOOD), prev={"firma_armas": firma, "sin_cambio_desde": "2026-11-01"}) == (3, None))
check("firma distinta resetea", run(store(GOOD), prev={"firma_armas": "otra", "sin_cambio_desde": "2026-11-01"})[1]["sin_cambio_desde"] == hoy)
try: g.SoloWzstats().redirect_request(None, None, 302, "", {}, "http://169.254.169.254/x"); check("redirect bloqueado", False)
except ValueError: check("redirect bloqueado", True)
import importlib; g2 = importlib.util.module_from_spec(spec); spec.loader.exec_module(g2)
try: g2.get("https://evil.com/"); check("host ajeno bloqueado", False)
except ValueError: check("host ajeno bloqueado", True)
print("ALL OK" if ok else "FALLOS")
