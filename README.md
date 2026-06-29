# HouseInspector

Streamlit app for finding nearby HEMA, LIDL, ALDI, Albert Heijn shops and train/metro stations around a searched location in and around Rotterdam.

## What it does

- Lets you enter a postcode or street/address query.
- Lets you pick a search radius up to 40 km.
- Suggests matching addresses while you type in a dropdown search box.
- Shows nearby shops and stations as clickable map points only.
- Displays a static Folium map view of the chosen location and search radius.
- Bus stops can be toggled on and off with a checkbox.

## Setup

1. Install dependencies:

	`pip install -r requirements.txt`

2. Build the local CSV database:

	`python scripts/build_poi_csv.py`

3. Run the app:

	`streamlit run app.py`

## Data source

The POI database is generated from OpenStreetMap data within a 40 km radius around Rotterdam Centraal and stored locally in `data/poi_locations.csv`.