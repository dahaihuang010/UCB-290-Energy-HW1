# =============================================================================
# NOAA NCEI CDO API – Daily TMAX for California Stations
# =============================================================================
# API base URL : https://www.ncdc.noaa.gov/cdo-web/api/v2/data
# Dataset      : GHCND (Global Historical Climatology Network Daily)
# Variable     : TMAX (daily maximum temperature, standard / Fahrenheit)
# Date range   : March 1–31 for each year 2019–2025
# Station IDs  :
#   Los Angeles (LAX) – GHCND:USW00023174
#   Sacramento  (SMF) – GHCND:USW00023232
#   San Diego   (SAN) – GHCND:USW00023188
# Token        : register free at https://www.ncdc.noaa.gov/cdo-web/token
# Script run   : 2026-02-19
# Output files : weather_march.csv  (long)
#                weather_march_wide.csv  (wide + CA average)
# =============================================================================

import requests
import pandas as pd
import time
from datetime import date
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def _make_session(retries: int = 4, backoff: float = 2.0) -> requests.Session:
    """Return a requests Session with automatic retry/backoff on transient errors."""
    session = requests.Session()
    retry = Retry(
        total=retries,
        backoff_factor=backoff,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


SESSION = _make_session()

# ── Configuration ─────────────────────────────────────────────────────────────
TOKEN = "LYNofdEYfaFtKZLOXmmXFZIyzNHVrfDo"

STATIONS = {
    "Los_Angeles": "GHCND:USW00023174",
    "Sacramento":  "GHCND:USW00023232",
    "San_Diego":   "GHCND:USW00023188",
}

YEARS = list(range(2019, 2026))   # 2019 … 2025

BASE_URL = "https://www.ncdc.noaa.gov/cdo-web/api/v2/data"


# ── API helper ─────────────────────────────────────────────────────────────────
def fetch_noaa_tmax(station_id: str, start_date: str, end_date: str, token: str) -> list:
    """
    Fetch TMAX records from NOAA CDO API for a single station / date window.
    Handles offset pagination automatically (max 1 000 records per request).
    Returns a list of raw result dicts.
    """
    headers = {"token": token}
    all_records = []
    offset = 1
    limit = 1000

    while True:
        params = {
            "datasetid":  "GHCND",
            "stationid":  station_id,
            "datatypeid": "TMAX",
            "startdate":  start_date,
            "enddate":    end_date,
            "limit":      limit,
            "offset":     offset,
            "units":      "standard",   # Fahrenheit
        }
        try:
            resp = SESSION.get(BASE_URL, headers=headers, params=params, timeout=60)
        except requests.exceptions.Timeout:
            print("  [WARN] Request timed out even after retries – skipping this batch.")
            break
        except requests.exceptions.RequestException as exc:
            print(f"  [WARN] Network error: {exc} – skipping this batch.")
            break

        if resp.status_code != 200:
            print(f"  [ERROR] HTTP {resp.status_code}: {resp.text[:200]}")
            break

        payload = resp.json()
        results = payload.get("results", [])
        all_records.extend(results)

        metadata = payload.get("metadata", {}).get("resultset", {})
        total = int(metadata.get("count", 0))
        if offset + limit > total:
            break
        offset += limit
        time.sleep(0.5)

    return all_records


# ── Fetch data: March only for each year ──────────────────────────────────────
raw_rows = []

for city, station_id in STATIONS.items():
    print(f"\nFetching {city} ({station_id}):")
    for year in YEARS:
        start = f"{year}-03-01"
        end   = f"{year}-03-31"
        records = fetch_noaa_tmax(station_id, start, end, TOKEN)
        for r in records:
            raw_rows.append({
                "date": r["date"][:10],   # keep YYYY-MM-DD only
                "city": city,
                "TMAX": r["value"],
            })
        print(f"  {year}: {len(records)} record(s)")
        time.sleep(0.5)


# ── Build long-format dataframe ────────────────────────────────────────────────
df = pd.DataFrame(raw_rows)
df["date"] = pd.to_datetime(df["date"])
df["TMAX"] = pd.to_numeric(df["TMAX"], errors="coerce")

# Keep only TMAX rows (should already be the case, but safety guard)
df = df.dropna(subset=["TMAX"])

# Sort for readability
df = df.sort_values(["city", "date"]).reset_index(drop=True)

# ── Save long CSV ──────────────────────────────────────────────────────────────
long_path = "weather_march.csv"
df.to_csv(long_path, index=False, date_format="%Y-%m-%d")
print(f"\nSaved long format → {long_path}")


# ── Validation ─────────────────────────────────────────────────────────────────
print("\n" + "=" * 60)
print("VALIDATION")
print("=" * 60)

print(f"\nShape (long):  {df.shape}")
print(f"Date range:    {df['date'].min().date()} → {df['date'].max().date()}")
print(f"Stations:      {df['city'].unique().tolist()}")
print(f"Years covered: {sorted(df['date'].dt.year.unique().tolist())}")

# Expected dates for every March
expected_dates = pd.date_range("2019-03-01", "2025-03-31", freq="D")
expected_dates = expected_dates[expected_dates.month == 3]   # 31 × 7 = 217

print(f"\nExpected dates per station: 217  (31 days × 7 years)")

for city in STATIONS:
    city_df = df[df["city"] == city]
    actual_dates = set(city_df["date"])
    expected_set = set(expected_dates)
    missing = sorted(expected_set - actual_dates)
    print(f"\n{city}:")
    print(f"  Rows: {len(city_df)}  |  Missing dates: {len(missing)}")
    if missing:
        for d in missing:
            print(f"    Missing: {d.date()}")

# Anomaly check
print("\n--- Anomaly check (TMAX < 20 °F or > 110 °F) ---")
anomalies = df[(df["TMAX"] < 20) | (df["TMAX"] > 110)]
if anomalies.empty:
    print("  No anomalies detected.")
else:
    print(anomalies.to_string(index=False))


# ── Build wide-format dataframe ────────────────────────────────────────────────
wide = df.pivot_table(index="date", columns="city", values="TMAX", aggfunc="first")
wide.columns = [f"TMAX_{c}" for c in wide.columns]
wide = wide.reset_index()

# Ensure all three columns exist even if one station returned nothing
for col in ["TMAX_Los_Angeles", "TMAX_Sacramento", "TMAX_San_Diego"]:
    if col not in wide.columns:
        wide[col] = float("nan")

wide["TMAX_CA_avg"] = wide[
    ["TMAX_Los_Angeles", "TMAX_Sacramento", "TMAX_San_Diego"]
].mean(axis=1)

wide = wide.sort_values("date").reset_index(drop=True)

wide_path = "weather_march_wide.csv"
wide.to_csv(wide_path, index=False, date_format="%Y-%m-%d")
print(f"\nSaved wide format  → {wide_path}")
print(f"Shape (wide):  {wide.shape}")
print(f"\nSample (wide):\n{wide.head(10).to_string(index=False)}")
