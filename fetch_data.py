"""Tarik data ASLI dari internet ke SQLite (dibaca server MCP).

Sumber (gratis, tanpa API key):
- NASA JPL Horizons API   : posisi wahana (Voyager 1 & 2, New Horizons, JWST, Parker Solar Probe)
- NOAA SWPC (JSON publik) : indeks Kp, angin Matahari & medan magnet antarplanet dari satelit di titik L1

Jalankan: uv run python fetch_data.py   (ulangi kapan saja untuk memperbarui data)
Jika satu sumber gagal, data lama tetap ada dan kegagalannya dicatat di tabel data_sources.
"""

from __future__ import annotations

import json
import sqlite3
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from db import DB_PATH

AU_KM = 149_597_870.7
USER_AGENT = "observasi-langit-student-project"
HORIZONS_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"
KP_URL = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json"
WIND_URL = "https://services.swpc.noaa.gov/json/rtsw/rtsw_wind_1m.json"
MAG_URL = "https://services.swpc.noaa.gov/json/rtsw/rtsw_mag_1m.json"

# nama tampilan -> ID wahana di JPL Horizons
SPACECRAFT = {
    "Voyager 1": "-31",
    "Voyager 2": "-32",
    "New Horizons": "-98",
    "James Webb Space Telescope": "-170",
    "Parker Solar Probe": "-96",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS spacecraft_positions (
    spacecraft TEXT NOT NULL,
    horizons_id TEXT NOT NULL,
    epoch_utc TEXT NOT NULL,          -- waktu posisi (UTC)
    sun_distance_au REAL NOT NULL,    -- r: jarak dari Matahari
    sun_range_rate_kms REAL NOT NULL, -- rdot: + menjauhi Matahari
    earth_distance_au REAL NOT NULL,  -- delta: jarak dari Bumi
    earth_range_rate_kms REAL NOT NULL,
    light_time_min REAL NOT NULL,     -- waktu tempuh sinyal wahana -> Bumi
    PRIMARY KEY (spacecraft, epoch_utc)
);
CREATE TABLE IF NOT EXISTS kp_index (
    time_tag TEXT PRIMARY KEY,        -- UTC, interval 3 jam
    kp REAL NOT NULL,
    station_count INTEGER
);
CREATE TABLE IF NOT EXISTS solar_wind (
    time_tag TEXT PRIMARY KEY,        -- UTC, per menit
    source TEXT,                      -- satelit pengukur (mis. SOLAR1, DSCOVR, ACE)
    speed_kms REAL,
    density_pcc REAL,                 -- proton per cm^3
    temperature_k REAL
);
CREATE TABLE IF NOT EXISTS imf (
    time_tag TEXT PRIMARY KEY,        -- UTC, per menit
    source TEXT,
    bt_nt REAL,                       -- kuat medan magnet total (nT)
    bz_gsm_nt REAL                    -- komponen utara-selatan; negatif = mendukung badai geomagnetik
);
CREATE TABLE IF NOT EXISTS data_sources (
    name TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    fetched_at_utc TEXT NOT NULL,
    status TEXT NOT NULL,             -- 'ok' atau pesan error
    rows INTEGER NOT NULL
);
"""


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read().decode()


def parse_horizons(result: str) -> tuple[str, float, float, float, float, float]:
    """Ambil baris pertama antara $$SOE dan $$EOE: (tanggal, r, rdot, delta, deldot, light_time_min)."""
    if "$$SOE" not in result:
        raise ValueError(result.strip().splitlines()[-1] if result.strip() else "respons Horizons kosong")
    row = result.split("$$SOE", 1)[1].split("$$EOE", 1)[0].strip().splitlines()[0].split()
    # Format: YYYY-Mon-DD HH:MM [flag] r rdot delta deldot lt -> ambil 5 angka terakhir
    r, rdot, delta, deldot, lt = map(float, row[-5:])
    epoch = datetime.strptime(f"{row[0]} {row[1]}", "%Y-%b-%d %H:%M").strftime("%Y-%m-%d %H:%M")
    return epoch, r, rdot, delta, deldot, lt


def fetch_spacecraft(now: datetime) -> list[tuple]:
    rows, errors = [], []
    start = now.strftime("%Y-%m-%d %H:%M")
    stop = (now + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    for name, hid in SPACECRAFT.items():
        query = {
            "format": "json", "COMMAND": f"'{hid}'", "OBJ_DATA": "NO", "MAKE_EPHEM": "YES",
            "EPHEM_TYPE": "OBSERVER", "CENTER": "'500@399'",  # pengamat: pusat Bumi
            "START_TIME": f"'{start}'", "STOP_TIME": f"'{stop}'", "STEP_SIZE": "'1h'",
            "QUANTITIES": "'19,20,21'",  # jarak Matahari, jarak Bumi, waktu tempuh cahaya
        }
        try:
            data = json.loads(_get(f"{HORIZONS_URL}?{urllib.parse.urlencode(query)}"))
            rows.append((name, hid, *parse_horizons(data.get("result", ""))))
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    if errors and not rows:
        raise RuntimeError("; ".join(errors))
    if errors:
        print("  peringatan:", "; ".join(errors))
    return rows


def fetch_kp() -> list[tuple]:
    data = json.loads(_get(KP_URL))
    return [(d["time_tag"].replace("T", " ")[:16], float(d["Kp"]), d.get("station_count")) for d in data if d.get("Kp") is not None]


def fetch_wind() -> list[tuple]:
    # Beberapa satelit melapor bersamaan; 'active' menandai sumber operasional NOAA saat itu.
    return [
        (d["time_tag"].replace("T", " ")[:16], d.get("source"), d.get("proton_speed"), d.get("proton_density"), d.get("proton_temperature"))
        for d in json.loads(_get(WIND_URL))
        if d.get("active") and d.get("proton_speed") is not None
    ]


def fetch_mag() -> list[tuple]:
    return [
        (d["time_tag"].replace("T", " ")[:16], d.get("source"), d.get("bt"), d.get("bz_gsm"))
        for d in json.loads(_get(MAG_URL))
        if d.get("active") and d.get("bt") is not None
    ]


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def main() -> None:
    now = datetime.now(timezone.utc)
    jobs = [
        ("JPL Horizons (wahana)", HORIZONS_URL, lambda: fetch_spacecraft(now),
         "INSERT OR REPLACE INTO spacecraft_positions VALUES (?, ?, ?, ?, ?, ?, ?, ?)"),
        ("NOAA SWPC Kp index", KP_URL, fetch_kp, "INSERT OR REPLACE INTO kp_index VALUES (?, ?, ?)"),
        ("NOAA SWPC solar wind", WIND_URL, fetch_wind, "INSERT OR REPLACE INTO solar_wind VALUES (?, ?, ?, ?, ?)"),
        ("NOAA SWPC IMF", MAG_URL, fetch_mag, "INSERT OR REPLACE INTO imf VALUES (?, ?, ?, ?)"),
    ]
    with sqlite3.connect(DB_PATH) as conn:
        init_db(conn)
        for name, url, fetch, sql in jobs:
            try:
                rows = fetch()
                conn.executemany(sql, rows)
                status, count = "ok", len(rows)
            except Exception as exc:  # sumber lain tetap diproses; data lama tidak dihapus
                status, count = f"gagal: {exc}", 0
            conn.execute(
                "INSERT OR REPLACE INTO data_sources VALUES (?, ?, ?, ?, ?)",
                (name, url, now.strftime("%Y-%m-%d %H:%M"), status, count),
            )
            print(f"{name}: {status} ({count} baris)")
    print(f"Database: {DB_PATH}")


if __name__ == "__main__":
    main()
