import json
import os
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone

BASE = "https://api.indec.gob.ar/v1"
TOKEN = os.environ["INDEC_API_TOKEN"]


def fmt_month(p: str) -> str:
    p = str(p)
    return f"{p[:4]}-{p[4:6]}" if len(p) >= 6 else p


def fmt_quarter(p: str) -> str:
    p = str(p)
    return f"{p[:4]} T{p[4]}" if len(p) >= 5 else p


def fmt_semester(p: str) -> str:
    p = str(p)
    return f"{p[:4]} S{p[4]}" if len(p) >= 5 else p


def fetch_page(endpoint: str, params: dict) -> list:
    """Consulta paginada liviana (pausa de 0.5s para consumo responsable)."""
    rows, offset, limit = [], 0, 1000
    while True:
        q = dict(params)
        q["limit"] = limit
        q["offset"] = offset
        url = f"{BASE}/{endpoint}?{urllib.parse.urlencode(q)}"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Accept": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            batch = json.loads(resp.read().decode("utf-8"))
        rows.extend(batch)
        if len(batch) < limit:
            break
        offset += limit
        time.sleep(0.5)
    time.sleep(0.5)
    return rows


def to_float(v):
    return None if v is None else float(v)


def is_prov(obs) -> int:
    return 1 if (obs and "provisorio" in str(obs).lower()) else 0


def build_ipc():
    rows = fetch_page(
        "ipc_nacional",
        {
            "select": "periodo,nivel,descripcion,tipo_de_indicador,valor",
            "region": "eq.Nacional",
            "descripcion": "in.(Nivel General,Núcleo)",
            "tipo_de_indicador": "in.(v_m,v_ia,Indice)",
            "order": "periodo.asc",
        },
    )
    gen, core = defaultdict(dict), defaultdict(dict)
    for r in rows:
        p = fmt_month(r["periodo"])
        t, v = r["tipo_de_indicador"], to_float(r["valor"])
        if r["descripcion"] == "Nivel General":
            gen[p][t] = v
        elif r["descripcion"] == "Núcleo":
            core[p][t] = v
    ipc_gen = [[p, d.get("v_m"), d.get("v_ia"), d.get("Indice")] for p, d in sorted(gen.items()) if p >= "2016-12"]
    ipc_core = [[p, d.get("v_m"), d.get("v_ia")] for p, d in sorted(core.items()) if p >= "2017-01"]
    return ipc_gen, ipc_core


def build_wages():
    rows = fetch_page(
        "indice_salarios",
        {
            "select": "periodo,codigo,tipo_de_indicador,valor",
            "codigo": "in.(0,110,200)",
            "tipo_de_indicador": "in.(v_m,v_ia,Indice)",
            "order": "periodo.asc",
        },
    )
    buckets = {"0": defaultdict(dict), "110": defaultdict(dict), "200": defaultdict(dict)}
    for r in rows:
        c = str(r["codigo"])
        if c in buckets:
            buckets[c][fmt_month(r["periodo"])][r["tipo_de_indicador"]] = to_float(r["valor"])

    def pack(b):
        return [[p, d.get("v_m"), d.get("v_ia"), d.get("Indice")] for p, d in sorted(b.items()) if p >= "2016-12"]

    return pack(buckets["0"]), pack(buckets["110"]), pack(buckets["200"])


def build_baskets():
    rows = fetch_page(
        "valorizacion_canastas_cba_cbt",
        {
            "select": "periodo,codigo,valor",
            "codigo": "in.(CBT,CBT H2,CBA,CBA H2)",
            "tipo_de_indicador": "in.(CBT,CBA,Hogar 2)",
            "order": "periodo.asc",
        },
    )
    b = defaultdict(dict)
    for r in rows:
        b[fmt_month(r["periodo"])][r["codigo"]] = to_float(r["valor"])
    return [
        [p, d.get("CBT"), d.get("CBT H2"), d.get("CBA"), d.get("CBA H2")]
        for p, d in sorted(b.items())
        if p >= "2016-12"
    ]


def build_emae():
    rows = fetch_page(
        "estimador_mensual_de_actividad_economica_nivel_general",
        {
            "select": "periodo,tipo_de_indicador_descripcion,valor",
            "periodo": "gte.201601",
            "tipo_de_indicador_descripcion": "in.(Var % interanual serie original,Var % mensual serie desestacionalizada,Índice serie desestacionalizada)",
            "order": "periodo.asc",
        },
    )
    b = defaultdict(dict)
    for r in rows:
        b[fmt_month(r["periodo"])][r["tipo_de_indicador_descripcion"]] = to_float(r["valor"])
    return [
        [
            p,
            d.get("Var % interanual serie original"),
            d.get("Var % mensual serie desestacionalizada"),
            d.get("Índice serie desestacionalizada"),
        ]
        for p, d in sorted(b.items())
    ]


def build_ipi_manuf():
    rows = fetch_page(
        "ipi_manufacturero",
        {
            "select": "periodo,valor",
            "codigo_clanae_2004": "eq.D",
            "serie": "eq.Serie original",
            "tipo_de_indicador": "eq.Variación interanual",
            "order": "periodo.asc",
        },
    )
    return [[fmt_month(r["periodo"]), to_float(r["valor"])] for r in rows if str(r["periodo"]) >= "201601"]


def build_ipi_minero():
    rows = fetch_page(
        "ipi_minero",
        {
            "select": "periodo,valor",
            "codigo_clanae_2010": "eq.B",
            "serie": "eq.Serie Original",
            "tipo_de_indicador": "eq.Variación interanual",
            "order": "periodo.asc",
        },
    )
    return [[fmt_month(r["periodo"]), to_float(r["valor"])] for r in rows if str(r["periodo"]) >= "201701"]


def build_icc():
    rows = fetch_page(
        "icc_precios_construccion",
        {
            "select": "periodo,tipo_de_indicador,valor,observaciones",
            "codigo_apertura": "eq.0",
            "tipo_de_indicador": "in.(v_m,v_ia)",
            "periodo": "gte.201601",
            "order": "periodo.asc",
        },
    )
    b = defaultdict(lambda: {"prov": 0})
    for r in rows:
        p = fmt_month(r["periodo"])
        b[p][r["tipo_de_indicador"]] = to_float(r["valor"])
        if is_prov(r.get("observaciones")):
            b[p]["prov"] = 1
    return [[p, d.get("v_m"), d.get("v_ia"), d["prov"]] for p, d in sorted(b.items())]


def build_labor():
    rows = fetch_page(
        "mercado_trabajo_eph",
        {
            "select": "periodo,tasa_de_actividad,tasa_de_empleo,tasa_de_desocupacion,tasa_de_subocupacion,tasa_de_empleo_formal,tasa_de_empleo_informal,observaciones",
            "order": "periodo.asc",
        },
    )
    return [
        [
            fmt_quarter(r["periodo"]),
            to_float(r["tasa_de_actividad"]),
            to_float(r["tasa_de_empleo"]),
            to_float(r["tasa_de_desocupacion"]),
            to_float(r["tasa_de_subocupacion"]),
            to_float(r["tasa_de_empleo_formal"]),
            to_float(r["tasa_de_empleo_informal"]),
            is_prov(r.get("observaciones")),
        ]
        for r in rows
    ]


def build_poverty():
    rows = fetch_page(
        "pobreza_eph",
        {
            "select": "periodo,tasa_pobreza_personas,tasa_indigencia_personas,tasa_pobreza_hogares,tasa_indigencia_hogares,observaciones",
            "order": "periodo.asc",
        },
    )
    return [
        [
            fmt_semester(r["periodo"]),
            to_float(r["tasa_pobreza_personas"]),
            to_float(r["tasa_indigencia_personas"]),
            to_float(r["tasa_pobreza_hogares"]),
            to_float(r["tasa_indigencia_hogares"]),
            is_prov(r.get("observaciones")),
        ]
        for r in rows
    ]


def main():
    ipc_gen, ipc_core = build_ipc()
    wages_gen, wages_priv, wages_noreg = build_wages()
    data = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "ipc_gen": ipc_gen,
        "ipc_core": ipc_core,
        "wages_gen": wages_gen,
        "wages_priv": wages_priv,
        "wages_noreg": wages_noreg,
        "baskets": build_baskets(),
        "emae": build_emae(),
        "ipi_manuf": build_ipi_manuf(),
        "ipi_minero": build_ipi_minero(),
        "icc": build_icc(),
        "labor": build_labor(),
        "poverty": build_poverty(),
    }
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print("OK: data.json actualizado")


if __name__ == "__main__":
    main()
