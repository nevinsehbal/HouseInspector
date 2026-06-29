from __future__ import annotations

from html import escape
from pathlib import Path

import folium
import numpy as np
import pandas as pd
import requests
import streamlit as st
import streamlit.components.v1 as components
from geopy.geocoders import Nominatim
from streamlit_searchbox import st_searchbox


APP_TITLE = "HouseInspector"
ROTTERDAM_CENTRAL = (51.9244, 4.4686)
DEFAULT_RADIUS_KM = 5
BASE_DIR = Path(__file__).resolve().parent
DATA_PATH = BASE_DIR / "data" / "poi_locations.csv"
GEOCODER_USER_AGENT = "houseinspector-streamlit"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
OVERPASS_FALLBACK_URL = "https://overpass.kumi.systems/api/interpreter"
DEFAULT_LOCATION_OPTIONS = [
    "Rotterdam Centraal",
    "Rotterdam Blaak",
    "Rotterdam Alexander",
    "Rotterdam Zuid",
]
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


st.set_page_config(page_title=APP_TITLE, layout="wide")

st.markdown(
        """
        <style>
            .block-container {
                padding-top: 1rem;
                padding-bottom: 1rem;
            }
            .stTextInput input {
                font-size: 16px;
            }
            .suggestion-box {
                max-height: 220px;
                overflow-y: auto;
                border: 1px solid rgba(49, 51, 63, 0.15);
                border-radius: 0.75rem;
                padding: 0.25rem;
                background: rgba(255, 255, 255, 0.8);
            }
            @media (max-width: 768px) {
                .block-container {
                    padding-left: 0.6rem;
                    padding-right: 0.6rem;
                }
                .stButton > button {
                    width: 100%;
                }
                .suggestion-box {
                    max-height: 180px;
                }
            }
        </style>
        """,
        unsafe_allow_html=True,
)


@st.cache_data(show_spinner=False)
def load_poi_data(path: str, file_mtime: float) -> pd.DataFrame:
    data = pd.read_csv(path)
    required_columns = {
        "name",
        "category",
        "brand",
        "line_refs",
        "metro_lines",
        "street",
        "house_number",
        "postcode",
        "city",
        "lat",
        "lon",
    }
    missing = required_columns.difference(data.columns)
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(sorted(missing))}")

    data = data.copy()
    if "line_refs" not in data.columns:
        data["line_refs"] = ""
    if "metro_lines" not in data.columns:
        data["metro_lines"] = ""
    data["line_refs"] = data["line_refs"].fillna("").astype(str).replace({"nan": ""})
    data["metro_lines"] = data["metro_lines"].fillna("").astype(str).replace({"nan": ""})
    data["lat"] = pd.to_numeric(data["lat"], errors="coerce")
    data["lon"] = pd.to_numeric(data["lon"], errors="coerce")
    data = data.dropna(subset=["lat", "lon"])
    return data


@st.cache_data(show_spinner=False)
def geocode_location(query: str) -> dict | None:
    geocoder = Nominatim(user_agent="houseinspector-streamlit")
    location = geocoder.geocode(f"{query}, Netherlands", country_codes="nl", timeout=10)
    if location is None:
        return None
    return {
        "display_name": location.address,
        "lat": float(location.latitude),
        "lon": float(location.longitude),
    }


@st.cache_data(show_spinner=False)
def suggest_locations(query: str, limit: int = 8) -> list[tuple[str, dict[str, str | float]]]:
    cleaned_query = " ".join(query.split())
    if len(cleaned_query) < 3:
        return []

    geocoder = Nominatim(user_agent=GEOCODER_USER_AGENT)
    suggestions = geocoder.geocode(
        f"{cleaned_query}, Netherlands",
        country_codes="nl",
        exactly_one=False,
        limit=limit,
        timeout=10,
    )
    if not suggestions:
        return []

    return [
        (
            suggestion.address,
            {
                "label": suggestion.address,
                "lat": float(suggestion.latitude),
                "lon": float(suggestion.longitude),
            },
        )
        for suggestion in suggestions
    ]


def fetch_overpass_payload(query: str, timeout_seconds: int = 120) -> dict | None:
    headers = {"Accept": "application/json", "User-Agent": "HouseInspector/1.0 (Streamlit app)"}
    last_error: Exception | None = None
    for url in (OVERPASS_URL, OVERPASS_FALLBACK_URL):
        try:
            response = requests.post(url, data={"data": query}, headers=headers, timeout=timeout_seconds)
            response.raise_for_status()
            return response.json()
        except Exception as error:
            last_error = error
    if last_error is not None:
        st.warning(f"Some live POI data could not be loaded right now: {last_error}")
    return None


def fetch_bus_stops(center_lat: float, center_lon: float, radius_km: float) -> pd.DataFrame:
    radius_meters = int(radius_km * 1000)
    overpass_query = f"""
[out:json][timeout:90];
(
  node["highway"="bus_stop"](around:{radius_meters},{center_lat},{center_lon});
  way["highway"="bus_stop"](around:{radius_meters},{center_lat},{center_lon});
  relation["highway"="bus_stop"](around:{radius_meters},{center_lat},{center_lon});
);
out center tags;
""".strip()

    payload = fetch_overpass_payload(overpass_query, timeout_seconds=120)
    if payload is None:
        return pd.DataFrame(columns=["source_id", "source_type", "category", "brand", "name", "line_refs", "metro_lines", "street", "house_number", "postcode", "city", "lat", "lon"])

    rows: list[dict[str, object]] = []
    for element in payload.get("elements", []):
        tags = element.get("tags", {})
        center = element.get("center", {})
        lat = center.get("lat", element.get("lat"))
        lon = center.get("lon", element.get("lon"))
        if lat is None or lon is None:
            continue
        rows.append(
            {
                "source_id": f"{element.get('type')}:{element.get('id')}",
                "source_type": element.get("type", ""),
                "category": "Bus stop",
                "brand": "",
                "name": str(tags.get("name", tags.get("local_ref", "Bus stop"))).strip() or "Bus stop",
                "line_refs": "",
                "metro_lines": "",
                "street": str(tags.get("addr:street", "")).strip(),
                "house_number": str(tags.get("addr:housenumber", "")).strip(),
                "postcode": str(tags.get("addr:postcode", "")).strip(),
                "city": str(tags.get("addr:city", "")).strip(),
                "lat": float(lat),
                "lon": float(lon),
            }
        )

    if not rows:
        return pd.DataFrame(columns=["source_id", "source_type", "category", "brand", "name", "line_refs", "metro_lines", "street", "house_number", "postcode", "city", "lat", "lon"])
    return pd.DataFrame(rows)


def fetch_overpass_rows(query: str, timeout_seconds: int = 120) -> list[dict[str, object]]:
    payload = fetch_overpass_payload(query, timeout_seconds=timeout_seconds)
    if payload is None:
        return []

    rows: list[dict[str, object]] = []
    for element in payload.get("elements", []):
        tags = element.get("tags", {})
        center = element.get("center", {})
        lat = center.get("lat", element.get("lat"))
        lon = center.get("lon", element.get("lon"))
        if lat is None or lon is None:
            continue
        rows.append(
            {
                "source_id": f"{element.get('type')}:{element.get('id')}",
                "source_type": element.get("type", ""),
                "tags": tags,
                "lat": float(lat),
                "lon": float(lon),
            }
        )
    return rows


def fetch_mosques(center_lat: float, center_lon: float, radius_km: float) -> pd.DataFrame:
    radius_meters = int(radius_km * 1000)
    overpass_query = f"""
[out:json][timeout:90];
(
  node["amenity"="place_of_worship"]["religion"~"^(muslim|islam)$",i](around:{radius_meters},{center_lat},{center_lon});
  way["amenity"="place_of_worship"]["religion"~"^(muslim|islam)$",i](around:{radius_meters},{center_lat},{center_lon});
  relation["amenity"="place_of_worship"]["religion"~"^(muslim|islam)$",i](around:{radius_meters},{center_lat},{center_lon});
  node["amenity"="place_of_worship"]["name"~"(mosque|masjid|مسجد)",i](around:{radius_meters},{center_lat},{center_lon});
  way["amenity"="place_of_worship"]["name"~"(mosque|masjid|مسجد)",i](around:{radius_meters},{center_lat},{center_lon});
  relation["amenity"="place_of_worship"]["name"~"(mosque|masjid|مسجد)",i](around:{radius_meters},{center_lat},{center_lon});
);
out center tags;
""".strip()

    rows: list[dict[str, object]] = []
    for element in fetch_overpass_rows(overpass_query, timeout_seconds=120):
        tags = element["tags"]
        rows.append(
            {
                "source_id": element["source_id"],
                "source_type": element["source_type"],
                "category": "Mosque",
                "brand": "",
                "name": str(tags.get("name", tags.get("official_name", "Mosque"))).strip() or "Mosque",
                "line_refs": "",
                "metro_lines": "",
                "street": str(tags.get("addr:street", "")).strip(),
                "house_number": str(tags.get("addr:housenumber", "")).strip(),
                "postcode": str(tags.get("addr:postcode", "")).strip(),
                "city": str(tags.get("addr:city", "")).strip(),
                "lat": float(element["lat"]),
                "lon": float(element["lon"]),
            }
        )

    if not rows:
        return pd.DataFrame(columns=["source_id", "source_type", "category", "brand", "name", "line_refs", "metro_lines", "street", "house_number", "postcode", "city", "lat", "lon"])
    return pd.DataFrame(rows)


@st.cache_data(show_spinner=False)
def geocode_single_location(query: str) -> dict | None:
    geocoder = Nominatim(user_agent=GEOCODER_USER_AGENT)
    location = geocoder.geocode(f"{query}, Netherlands", country_codes="nl", timeout=10)
    if location is None:
        return None
    return {
        "label": location.address,
        "lat": float(location.latitude),
        "lon": float(location.longitude),
    }


def haversine_distance_km(lat1: float, lon1: float, lat2: np.ndarray, lon2: np.ndarray) -> np.ndarray:
    earth_radius_km = 6371.0088
    lat1_rad = np.radians(lat1)
    lon1_rad = np.radians(lon1)
    lat2_rad = np.radians(lat2)
    lon2_rad = np.radians(lon2)

    delta_lat = lat2_rad - lat1_rad
    delta_lon = lon2_rad - lon1_rad
    a = np.sin(delta_lat / 2) ** 2 + np.cos(lat1_rad) * np.cos(lat2_rad) * np.sin(delta_lon / 2) ** 2
    return 2 * earth_radius_km * np.arcsin(np.sqrt(a))


def add_distances(data: pd.DataFrame, center_lat: float, center_lon: float) -> pd.DataFrame:
    data = data.copy()
    data["distance_km"] = haversine_distance_km(center_lat, center_lon, data["lat"].to_numpy(), data["lon"].to_numpy())
    return data.sort_values("distance_km", kind="mergesort")


def format_address(row: pd.Series) -> str:
    parts = [
        row.get("street"),
        row.get("house_number"),
        row.get("postcode"),
        row.get("city"),
    ]
    return ", ".join(str(part) for part in parts if pd.notna(part) and str(part).strip())


def icon_for_category(category: str) -> tuple[str, str]:
    mapping = {
        "HEMA": ("shopping-bag", "red"),
        "LIDL": ("shopping-basket", "blue"),
        "ALDI": ("shopping-cart", "purple"),
        "Albert Heijn": ("shopping-cart", "cadetblue"),
        "Dirk": ("shopping-cart", "darkpurple"),
        "PLUS": ("shopping-cart", "green"),
        "Zeeman": ("shopping-bag", "pink"),
        "Kruidvat": ("shopping-bag", "orange"),
        "Xenos": ("shopping-bag", "lightblue"),
        "Hoogvliet": ("shopping-cart", "gray"),
        "Train station": ("train", "darkgreen"),
        "Metro station": ("subway", "orange"),
        "Bus station": ("bus", "lightred"),
        "Bus stop": ("bus", "lightred"),
        "Mosque": ("mosque", "darkblue"),
    }
    return mapping.get(category, ("map-marker", "gray"))


def build_map(center_lat: float, center_lon: float, radius_km: float, nearby: pd.DataFrame, location_label: str) -> folium.Map:
    folium_map = folium.Map(
        location=[center_lat, center_lon],
        zoom_start=13,
        tiles="CartoDB positron",
        control_scale=True,
        zoom_control=True,
        dragging=True,
        scrollWheelZoom=True,
        doubleClickZoom=True,
        boxZoom=True,
        keyboard=True,
        tap=True,
        prefer_canvas=True,
    )

    folium.Circle(
        location=[center_lat, center_lon],
        radius=radius_km * 1000,
        color="#1f77b4",
        weight=2,
        fill=True,
        fill_color="#1f77b4",
        fill_opacity=0.08,
    ).add_to(folium_map)

    folium.Marker(
        [center_lat, center_lon],
        popup=folium.Popup(f"<b>Selected location</b><br>{escape(location_label)}", max_width=260),
        tooltip="Selected location",
        icon=folium.Icon(icon="star", prefix="fa", color="darkred"),
    ).add_to(folium_map)

    if not nearby.empty:
        for _, row in nearby.iterrows():
            icon_name, color = icon_for_category(str(row["category"]))
            line_refs = str(row.get("line_refs", "")).strip()
            metro_lines = str(row.get("metro_lines", "")).strip()
            line_detail = ""
            if line_refs:
                line_detail = f"<br>Lines: {escape(line_refs)}"
            elif metro_lines:
                line_detail = f"<br>Lines: {escape(metro_lines)}"
            elif str(row["category"]) == "Metro station":
                line_detail = f"<br>Lines: {escape(resolve_metro_lines(str(row['name'])))}"
            category_detail = str(row["category"])
            if category_detail == "Metro station":
                category_detail = f"Metro station: {escape(str(row['name']))}"
            popup_html = (
                f"<b>{escape(str(row['name']))}</b><br>"
                f"{escape(category_detail)}{line_detail}<br>"
                f"{escape(format_address(row))}<br>"
                f"{float(row['distance_km']):.2f} km away"
            )
            folium.Marker(
                [float(row["lat"]), float(row["lon"])],
                popup=folium.Popup(popup_html, max_width=300),
                tooltip=f"{row['category']} - {row['name']}",
                icon=folium.Icon(icon=icon_name, prefix="fa", color=color),
            ).add_to(folium_map)

    lat_delta = radius_km / 110.574
    lon_scale = 111.320 * max(np.cos(np.radians(center_lat)), 0.1)
    lon_delta = radius_km / lon_scale
    folium_map.fit_bounds(
        [
            [center_lat - lat_delta, center_lon - lon_delta],
            [center_lat + lat_delta, center_lon + lon_delta],
        ]
    )
    return folium_map


def normalize_selected_location(selected_value: object, typed_query: str) -> dict | None:
    if isinstance(selected_value, dict):
        return selected_value
    if isinstance(selected_value, tuple) and len(selected_value) == 2 and isinstance(selected_value[1], dict):
        return selected_value[1]
    if isinstance(selected_value, str) and selected_value.strip():
        return geocode_single_location(selected_value.strip())
    if typed_query.strip():
        return geocode_single_location(typed_query.strip())
    return None


def resolve_metro_lines(station_name: str) -> str:
    for key, lines in METRO_LINE_HINTS.items():
        if key.lower() in station_name.lower():
            return lines
    return ""


st.title("HouseInspector")
st.write("Search nearby shops, stations, mosques and markets around a postcode or street.")

if not DATA_PATH.exists():
    st.error("The local POI database is missing. Run `python scripts/build_poi_csv.py` first.")
    st.stop()

poi_data = load_poi_data(str(DATA_PATH), DATA_PATH.stat().st_mtime)

left, right = st.columns([3, 1])
with left:
    selected_location = st_searchbox(
        suggest_locations,
        key="location_searchbox",
        label="Location",
        placeholder="Start typing a postcode or street name",
        help="Suggestions update as you type.",
        default_options=DEFAULT_LOCATION_OPTIONS,
        default_use_searchterm=True,
        default_searchterm="",
        debounce=120,
        rerun_on_update=True,
        edit_after_submit="option",
        clear_on_submit=False,
    )
with right:
    radius_km = st.slider("Search radius (km)", min_value=1, max_value=40, value=DEFAULT_RADIUS_KM, step=1)
    include_bus = st.checkbox("Show bus stations and stops", value=False)

search_pressed = st.button("Search", type="primary")

if search_pressed:
    geocoded = normalize_selected_location(selected_location, "")
    if geocoded is None:
        st.warning("Enter a postcode or street and pick a suggestion first.")
        st.stop()

    center_lat = float(geocoded["lat"])
    center_lon = float(geocoded["lon"])
    nearby = add_distances(poi_data, center_lat, center_lon)
    nearby = nearby[nearby["distance_km"] <= radius_km].reset_index(drop=True)

    if not include_bus:
        nearby = nearby[~nearby["category"].isin({"Bus station", "Bus stop"})].reset_index(drop=True)
    else:
        bus_stops = fetch_bus_stops(center_lat, center_lon, radius_km)
        if not bus_stops.empty:
            bus_stops = add_distances(bus_stops, center_lat, center_lon)
            bus_stops = bus_stops[bus_stops["distance_km"] <= radius_km].reset_index(drop=True)
            nearby = pd.concat([nearby, bus_stops], ignore_index=True)
            nearby = nearby.drop_duplicates(subset=["category", "name", "lat", "lon"]).reset_index(drop=True)
            nearby = add_distances(nearby, center_lat, center_lon)

    mosques = fetch_mosques(center_lat, center_lon, radius_km)
    if not mosques.empty:
        mosques = add_distances(mosques, center_lat, center_lon)
        mosques = mosques[mosques["distance_km"] <= radius_km].reset_index(drop=True)
        nearby = pd.concat([nearby, mosques], ignore_index=True)
        nearby = nearby.drop_duplicates(subset=["category", "name", "lat", "lon"]).reset_index(drop=True)
        nearby = add_distances(nearby, center_lat, center_lon)

    map_html = build_map(center_lat, center_lon, radius_km, nearby, str(geocoded["label"])).get_root().render()
    components.html(map_html, height=700, scrolling=False)

    if nearby.empty:
        st.caption("No matching locations were found within the selected radius.")
