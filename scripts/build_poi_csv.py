from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

import requests


OUTPUT_PATH = Path(__file__).resolve().parents[1] / "data" / "poi_locations.csv"
ROTTERDAM_CENTRAL_LAT = 51.9244
ROTTERDAM_CENTRAL_LON = 4.4686
RADIUS_METERS = 40000
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OVERPASS_FALLBACK_URL = "https://overpass.kumi.systems/api/interpreter"
SHOP_BRANDS = ["HEMA", "LIDL", "ALDI", "Albert Heijn", "Dirk", "PLUS", "Zeeman", "Kruidvat", "Xenos", "Hoogvliet"]
METRO_LINE_HINTS = {
    "Alexander": "A, B, C",
    "Beurs": "A, B, C, D, E",
    "Blaak": "A, B, C, D",
    "Capelsebrug": "A, B, C",
    "De Terp": "A, B, C",
    "Graskruid": "A, B, C",
    "Nesselande": "A, B, C",
    "Prinsenlaan": "A, B, C",
    "Schiedam Centrum": "A, B, C, D, E",
    "Slinge": "D, E",
    "Spangen": "A, B, C, D, E",
    "Oostplein": "A, B, C, D",
    "Kralingse Zoom": "A, B, C",
    "Voorschoterlaan": "A, B, C",
    "Gerdesiaweg": "A, B, C, D",
    "Merkenhaven": "A, B, C",
    "Binnenhof": "A",
    "Nieuwerkerk": "B",
    "Zuidplein": "D, E",
}


def overpass_query() -> str:
    brand_regex = "^(" + "|".join(re.escape(brand) for brand in SHOP_BRANDS) + ")$"
    return f"""
[out:json][timeout:180];
(
    nwr["brand"~"{brand_regex}",i](around:{RADIUS_METERS},{ROTTERDAM_CENTRAL_LAT},{ROTTERDAM_CENTRAL_LON});
    nwr["name"~"{brand_regex}",i](around:{RADIUS_METERS},{ROTTERDAM_CENTRAL_LAT},{ROTTERDAM_CENTRAL_LON});
    nwr["railway"="station"](around:{RADIUS_METERS},{ROTTERDAM_CENTRAL_LAT},{ROTTERDAM_CENTRAL_LON});
    nwr["station"="subway"](around:{RADIUS_METERS},{ROTTERDAM_CENTRAL_LAT},{ROTTERDAM_CENTRAL_LON});
    nwr["public_transport"="station"](around:{RADIUS_METERS},{ROTTERDAM_CENTRAL_LAT},{ROTTERDAM_CENTRAL_LON});
    nwr["amenity"="bus_station"](around:{RADIUS_METERS},{ROTTERDAM_CENTRAL_LAT},{ROTTERDAM_CENTRAL_LON});
);
out center tags;
""".strip()


def shop_queries() -> list[str]:
    queries: list[str] = []
    for brand in SHOP_BRANDS:
        queries.append(
            f"""
[out:json][timeout:90];
(
    nwr["brand"="{brand}"](around:{RADIUS_METERS},{ROTTERDAM_CENTRAL_LAT},{ROTTERDAM_CENTRAL_LON});
    nwr["name"="{brand}"](around:{RADIUS_METERS},{ROTTERDAM_CENTRAL_LAT},{ROTTERDAM_CENTRAL_LON});
    {"nwr[\"name\"~\"^AH \",i](around:" + str(RADIUS_METERS) + "," + str(ROTTERDAM_CENTRAL_LAT) + "," + str(ROTTERDAM_CENTRAL_LON) + ");" if brand == "Albert Heijn" else ""}
);
out center tags;
""".strip()
        )
    return queries


def station_query() -> str:
    return f"""
[out:json][timeout:120];
(
    nwr["railway"="station"](around:{RADIUS_METERS},{ROTTERDAM_CENTRAL_LAT},{ROTTERDAM_CENTRAL_LON});
    nwr["station"="subway"](around:{RADIUS_METERS},{ROTTERDAM_CENTRAL_LAT},{ROTTERDAM_CENTRAL_LON});
    nwr["public_transport"="station"](around:{RADIUS_METERS},{ROTTERDAM_CENTRAL_LAT},{ROTTERDAM_CENTRAL_LON});
    nwr["amenity"="bus_station"](around:{RADIUS_METERS},{ROTTERDAM_CENTRAL_LAT},{ROTTERDAM_CENTRAL_LON});
);
out center tags;
""".strip()


def normalize_category(tags: dict[str, Any]) -> str | None:
    brand = str(tags.get("brand", "")).strip()
    name = str(tags.get("name", "")).strip()
    upper_name = name.upper()
    upper_brand = brand.upper()

    if "HEMA" in upper_brand or "HEMA" in upper_name:
        return "HEMA"
    if "LIDL" in upper_brand or "LIDL" in upper_name:
        return "LIDL"
    if "ALDI" in upper_brand or "ALDI" in upper_name:
        return "ALDI"
    if "ALBERT HEIJN" in upper_brand or "ALBERT HEIJN" in upper_name or name.startswith("AH "):
        return "Albert Heijn"
    if "DIRK" in upper_brand or "DIRK" in upper_name:
        return "Dirk"
    if upper_brand == "PLUS" or upper_name.startswith("PLUS ") or upper_name == "PLUS":
        return "PLUS"
    if "ZEEMAN" in upper_brand or "ZEEMAN" in upper_name:
        return "Zeeman"
    if "KRUIDVAT" in upper_brand or "KRUIDVAT" in upper_name:
        return "Kruidvat"
    if "XENOS" in upper_brand or "XENOS" in upper_name:
        return "Xenos"
    if "HOOGVLIET" in upper_brand or "HOOGVLIET" in upper_name:
        return "Hoogvliet"

    railway = str(tags.get("railway", "")).strip().lower()
    station = str(tags.get("station", "")).strip().lower()
    public_transport = str(tags.get("public_transport", "")).strip().lower()
    amenity = str(tags.get("amenity", "")).strip().lower()
    religion = str(tags.get("religion", "")).strip().lower()
    lower_name = name.lower()

    if station == "subway" or public_transport == "station" and str(tags.get("subway", "")).strip().lower() == "yes":
        return "Metro station"
    if any(token.lower() in lower_name for token in METRO_LINE_HINTS):
        return "Metro station"

    if railway == "station" and station != "subway":
        return "Train station"
    if amenity == "bus_station":
        return "Bus station"
    if amenity == "place_of_worship" and (religion in {"muslim", "islam"} or any(token in lower_name for token in ("mosque", "masjid", "مسجد"))):
        return "Mosque"

    return None


def address_from_tags(tags: dict[str, Any]) -> dict[str, str]:
    return {
        "street": str(tags.get("addr:street", "")).strip(),
        "house_number": str(tags.get("addr:housenumber", "")).strip(),
        "postcode": str(tags.get("addr:postcode", "")).strip(),
        "city": str(tags.get("addr:city", "")).strip(),
    }


def fetch_data() -> list[dict[str, Any]]:
    headers = {
        "Accept": "application/json",
        "User-Agent": "HouseInspector/1.0 (Streamlit app)"
    }

    rows: list[dict[str, Any]] = []
    query_functions = [station_query, *shop_queries()]
    for query in query_functions:
        payload: dict[str, Any] | None = None
        last_error: Exception | None = None
        for url in (OVERPASS_URL, OVERPASS_FALLBACK_URL):
            try:
                response = requests.post(url, data={"data": query}, headers=headers, timeout=180)
                response.raise_for_status()
                payload = response.json()
                break
            except Exception as error:
                last_error = error

        if payload is None:
            raise RuntimeError(f"Failed to fetch Overpass data for query: {last_error}")

        for element in payload.get("elements", []):
            tags = element.get("tags", {})
            category = normalize_category(tags)
            if category is None:
                continue

            center = element.get("center", {})
            lat = center.get("lat", element.get("lat"))
            lon = center.get("lon", element.get("lon"))
            if lat is None or lon is None:
                continue

            address = address_from_tags(tags)
            line_refs = extract_line_refs(tags)
            name = str(tags.get("name", tags.get("brand", ""))).strip()
            rows.append(
                {
                    "source_id": f"{element.get('type')}:{element.get('id')}",
                    "source_type": element.get("type", ""),
                    "category": category,
                    "brand": str(tags.get("brand", tags.get("name", ""))).strip(),
                    "name": name,
                    "line_refs": ", ".join(line_refs),
                    "metro_lines": metro_line_hints(name, category),
                    "street": address["street"],
                    "house_number": address["house_number"],
                    "postcode": address["postcode"],
                    "city": address["city"],
                    "lat": float(lat),
                    "lon": float(lon),
                }
            )

    return rows


def deduplicate(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, float, float]] = set()
    output: list[dict[str, Any]] = []
    for row in rows:
        key = (
            row["category"],
            row["name"],
            round(float(row["lat"]), 6),
            round(float(row["lon"]), 6),
        )
        if key in seen:
            continue
        seen.add(key)
        output.append(row)
    return output


def main() -> None:
    rows = deduplicate(fetch_data())
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    fieldnames = [
        "source_id",
        "source_type",
        "category",
        "brand",
        "name",
        "line_refs",
        "metro_lines",
        "street",
        "house_number",
        "postcode",
        "city",
        "lat",
        "lon",
    ]

    with OUTPUT_PATH.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} rows to {OUTPUT_PATH}")


def extract_line_refs(tags: dict[str, Any]) -> list[str]:
    raw_values = [
        str(tags.get("route_ref", "")),
        str(tags.get("ref", "")),
        str(tags.get("line", "")),
    ]
    line_refs: list[str] = []
    for raw_value in raw_values:
        for token in re.split(r"[;,/|]+", raw_value):
            cleaned = token.strip()
            if not cleaned:
                continue
            cleaned = cleaned.replace("RET ", "")
            if cleaned not in line_refs:
                line_refs.append(cleaned)
    return line_refs


def metro_line_hints(name: str, category: str) -> str:
    if category != "Metro station":
        return ""
    station_name = name.replace("Metrostation", "").replace("Metro Station", "").strip()
    for key, lines in METRO_LINE_HINTS.items():
        if key.lower() in station_name.lower():
            return lines
    return ""


if __name__ == "__main__":
    main()
