import json
import os
import sys
from datetime import datetime, timezone

# Seccions de Machiroku
SECTION_MAP = {
    'inici':           'Inici',
    'oferta':          'Oferta gastronòmica',
    'reserves':        'Reserves',
    'sobre-nosaltres': 'Sobre nosaltres',
    'contacte':        'Contacte',
    'admin':           'Admin',
    'legals':          'Avís legal',
    'privacitat':      'Privacitat',
    'cookies':         'Cookies',
}

def safe_get(data, key, default=None):
    if data is None:
        return default
    return data.get(key, default)

def extract_lang(path):
    """Extreu l'idioma d'una URL de Machiroku.
    Producció: /ca/inici/ → ca
    Staging:   /machiroku-web/ca/inici/ → ca
    """
    parts = [p for p in path.strip('/').split('/') if p]
    if parts and parts[0] in ('ca', 'es', 'en'):
        return parts[0]
    if len(parts) >= 2 and parts[1] in ('ca', 'es', 'en'):
        return parts[1]
    return 'ca'

def extract_section(path):
    """Extreu la secció principal d'una URL de Machiroku.
    Producció: /ca/oferta/ → oferta
    Staging:   /machiroku-web/ca/oferta/ → oferta
    """
    if not path:
        return 'inici'
    parts = [p for p in path.strip('/').split('/') if p]
    # Producció: /lang/seccio/
    if parts and parts[0] in ('ca', 'es', 'en'):
        return parts[1] if len(parts) >= 2 else 'inici'
    # Staging: /machiroku-web/lang/seccio/
    if len(parts) >= 3:
        return parts[2]
    elif len(parts) == 2:
        return parts[1]
    return 'inici'

def main():
    if len(sys.argv) < 5:
        print("Ús: process-analytics.py <input.json> <output.json> <start> <end>")
        sys.exit(1)

    input_file  = sys.argv[1]
    output_file = sys.argv[2]
    start_date  = sys.argv[3]
    end_date    = sys.argv[4]

    try:
        with open(input_file) as f:
            content = f.read().strip()
        if not content:
            print("⚠️  Fitxer d'entrada buit, generant analytics buit.")
            raw = {}
        else:
            raw = json.loads(content)
    except json.JSONDecodeError as e:
        print(f"❌ JSON invàlid: {e}")
        sys.exit(1)

    # Hits: estructura GoatCounter v0:
    #   {hits: [{path, stats: [{day, hourly, daily}], total, total_unique}]}
    hits_data = safe_get(raw, "hits_data") or {}
    hits = safe_get(hits_data, "hits") or []

    # Guard: si hits torna buit, conserva l'analytics existent.
    if not hits and os.path.exists(output_file):
        try:
            with open(output_file) as f:
                previous = json.load(f)
            if previous.get("hits") or previous.get("total", 0) > 0:
                print("WARN: hits buit; es conserva l'analytics existent")
                return
        except (json.JSONDecodeError, OSError):
            pass

    by_lang    = {}
    by_section = {}
    total      = 0
    hits_by_day = {}
    hits_pages = {}
    pages_daily = {}
    sections_daily = {}

    for path_item in hits:
        path    = path_item.get("path", "")
        lang    = extract_lang(path)
        section = extract_section(path)
        path_total = 0

        for stat in path_item.get("stats", []):
            date  = (stat.get("day") or "")[:10]
            count = stat.get("daily", 0)
            if not count:
                continue
            total += count
            path_total += count
            by_lang[lang]       = by_lang.get(lang, 0) + count
            by_section[section] = by_section.get(section, 0) + count
            if date:
                hits_by_day[date] = hits_by_day.get(date, 0) + count
                pages_daily.setdefault(path, {})
                pages_daily[path][date] = pages_daily[path].get(date, 0) + count
                sections_daily.setdefault(section, {})
                sections_daily[section][date] = sections_daily[section].get(date, 0) + count

        if path_total > 0:
            hits_pages[path] = hits_pages.get(path, 0) + path_total

    hits_by_day_list = [{"date": k, "count": v} for k, v in sorted(hits_by_day.items())]
    hits_top = sorted(
        [{"path": k, "count": v} for k, v in hits_pages.items()],
        key=lambda x: x["count"], reverse=True
    )[:30]

    # Total i serie diaria reals de /stats/total: /stats/hits nomes retorna les
    # 100 pagines mes visitades i la seva suma queda curta.
    _td = safe_get(raw, "total_data") or {}
    _tdays = {}
    for _st in (_td.get("stats") or []):
        _d = str(_st.get("day") or "")[:10]
        if len(_d) == 10:
            _tdays[_d] = int(_st.get("daily") or 0)
    if _tdays:
        _first = next((d for d, c in sorted(_tdays.items()) if c > 0), None)
        hits_by_day_list = [
            {"date": d, "count": c} for d, c in sorted(_tdays.items())
            if _first is None or d >= _first
        ]
    if _td.get("total"):
        total = int(_td["total"])

    # Browsers, systems, sizes, locations
    # GoatCounter API v0: GET /stats/{page} → {"stats": [{id, name, count}], "more": bool}
    browsers_raw  = safe_get(safe_get(raw, "browsers")  or {}, "stats") or []
    systems_raw   = safe_get(safe_get(raw, "systems")   or {}, "stats") or []
    sizes_raw     = safe_get(safe_get(raw, "sizes")     or {}, "stats") or []
    locations_raw = safe_get(safe_get(raw, "locations") or {}, "stats") or []

    def norm_items(items):
        out = []
        for item in items:
            # Camp name directe (API v0 actual) o camps legacy
            name = (item.get("name") or item.get("browser") or item.get("system") or
                    item.get("size") or item.get("location") or item.get("id") or "Desconegut")
            # Camp count directe (API v0 actual), o stats[].daily/count (format antic)
            count = item.get("count", 0)
            if not count:
                count = sum(
                    s.get("daily", 0) or s.get("count", 0)
                    for s in item.get("stats", [])
                ) or item.get("total", 0)
            if count > 0:
                out.append({"name": name, "id": item.get("id", name), "count": count})
        return sorted(out, key=lambda x: x["count"], reverse=True)

    output = {
        "generated":   datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
        "period":      {"start": start_date, "end": end_date},
        "total":       total,
        "hits_by_day": hits_by_day_list,
        "by_lang":     by_lang,
        "by_section":  by_section,
        "hits":        hits_top,
        "pages_daily": pages_daily,
        "sections_daily": sections_daily,
        "browsers":    norm_items(browsers_raw),
        "systems":     norm_items(systems_raw),
        "sizes":       norm_items(sizes_raw),
        "locations":   norm_items(locations_raw),
    }

    os.makedirs(os.path.dirname(os.path.abspath(output_file)), exist_ok=True)

    with open(output_file, "w") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print(f"✅ Analytics processats: {total} visites")
    print(f"   Idiomes: {by_lang}")
    print(f"   Seccions: {by_section}")

if __name__ == "__main__":
    main()
