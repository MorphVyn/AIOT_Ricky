"""Server MCP (FastMCP, SSE): tool baca-saja data ASLI wahana antariksa (NASA JPL Horizons)
dan cuaca antariksa dari satelit (NOAA SWPC). Data ditarik ke SQLite oleh fetch_data.py."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from fastmcp import FastMCP

from db import connect_db

mcp = FastMCP("Data Wahana & Cuaca Antariksa")

AU_KM = 149_597_870.7
STALE_HOURS = 9  # data lebih tua dari ini ditandai usang (Kp terbit per 3 jam + jeda publikasi)


def kp_to_g_scale(kp: float) -> str:
    """Skala badai geomagnetik NOAA: Kp 5=G1, 6=G2, 7=G3, 8=G4, 9=G5 (Kp dibulatkan, mis. 5- = 4,67 -> 5)."""
    level = round(kp)
    if level >= 5:
        return f"G{min(level, 9) - 4} (badai geomagnetik)"
    return "G0 (tidak ada badai geomagnetik)"


def _age_note(time_utc: str) -> dict[str, Any]:
    age_h = (datetime.now(timezone.utc) - datetime.strptime(time_utc, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)).total_seconds() / 3600
    note = {"umur_data_jam": round(age_h, 1)}
    if age_h > STALE_HOURS:
        note["peringatan"] = f"Data berumur {age_h:.0f} jam, mungkin usang. Jalankan: uv run python fetch_data.py"
    return note


def _names(conn) -> list[str]:
    return [r["spacecraft"] for r in conn.execute("SELECT DISTINCT spacecraft FROM spacecraft_positions ORDER BY 1")]


@mcp.tool
def list_spacecraft() -> list[dict[str, Any]]:
    """Daftar wahana antariksa yang datanya tersedia (dari NASA JPL Horizons) dan waktu data terakhirnya."""
    with connect_db() as conn:
        rows = conn.execute(
            "SELECT spacecraft, horizons_id, MAX(epoch_utc) AS last_epoch_utc FROM spacecraft_positions GROUP BY spacecraft ORDER BY spacecraft"
        ).fetchall()
    return [dict(r) for r in rows]


@mcp.tool
def get_spacecraft_position(spacecraft: str) -> dict[str, Any]:
    """Posisi terbaru satu wahana (mis. 'Voyager 1'): jarak dari Matahari & Bumi (au dan km),
    laju menjauh, dan waktu tempuh sinyal ke Bumi. Sumber: NASA JPL Horizons."""
    with connect_db() as conn:
        names = _names(conn)
        match = [n for n in names if n.lower() == spacecraft.strip().lower()] or [
            n for n in names if spacecraft.strip().lower() in n.lower()
        ]
        if len(match) != 1:
            return {"error": f"Wahana '{spacecraft}' tidak ada di data (atau ambigu).", "wahana_tersedia": names}
        row = conn.execute(
            "SELECT * FROM spacecraft_positions WHERE spacecraft = ? ORDER BY epoch_utc DESC LIMIT 1", (match[0],)
        ).fetchone()
    r = dict(row)
    return r | {
        "earth_distance_km": round(r["earth_distance_au"] * AU_KM),
        "sun_distance_km": round(r["sun_distance_au"] * AU_KM),
        "light_time_hours": round(r["light_time_min"] / 60, 3),
        "arah_gerak": "menjauhi Matahari" if r["sun_range_rate_kms"] > 0 else "mendekati Matahari",
        "sumber": "NASA JPL Horizons API",
    } | _age_note(r["epoch_utc"])


@mcp.tool
def get_space_weather(hours: int = 24) -> dict[str, Any]:
    """Kondisi cuaca antariksa terbaru: indeks Kp & skala badai geomagnetik NOAA, Kp maksimum N jam terakhir,
    serta angin Matahari (kecepatan, kerapatan) dan medan magnet antarplanet (Bt, Bz) dari satelit di titik L1.
    Sumber: NOAA Space Weather Prediction Center."""
    hours = max(1, min(hours, 168))
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M")
    with connect_db() as conn:
        kp = conn.execute("SELECT * FROM kp_index ORDER BY time_tag DESC LIMIT 1").fetchone()
        kp_max = conn.execute("SELECT MAX(kp) AS kp_max, COUNT(*) AS n FROM kp_index WHERE time_tag >= ?", (cutoff,)).fetchone()
        wind = conn.execute("SELECT * FROM solar_wind ORDER BY time_tag DESC LIMIT 1").fetchone()
        wind_avg = conn.execute(
            "SELECT ROUND(AVG(speed_kms)) AS avg_speed_kms, MAX(speed_kms) AS max_speed_kms FROM solar_wind WHERE time_tag >= ?", (cutoff,)
        ).fetchone()
        mag = conn.execute("SELECT * FROM imf ORDER BY time_tag DESC LIMIT 1").fetchone()
    if kp is None and wind is None and mag is None:
        return {"error": "Belum ada data cuaca antariksa. Jalankan: uv run python fetch_data.py"}
    result: dict[str, Any] = {"sumber": "NOAA SWPC", "rentang_jam": hours}
    if kp:
        result["kp_terbaru"] = dict(kp) | {"skala_noaa": kp_to_g_scale(kp["kp"])} | _age_note(kp["time_tag"])
        if kp_max["n"]:
            result["kp_maks_rentang"] = {"kp": kp_max["kp_max"], "skala_noaa": kp_to_g_scale(kp_max["kp_max"])}
    if wind:
        result["angin_matahari_terbaru"] = dict(wind) | dict(wind_avg)
    if mag:
        result["medan_magnet_antarplanet_terbaru"] = dict(mag) | {
            "catatan_bz": "Bz negatif (ke selatan) memudahkan badai geomagnetik" if (mag["bz_gsm_nt"] or 0) < 0 else "Bz positif/utara"
        }
    return result


@mcp.tool
def get_data_sources() -> list[dict[str, Any]]:
    """Daftar sumber data (URL), kapan terakhir ditarik, dan statusnya (ok/gagal)."""
    with connect_db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM data_sources ORDER BY name")]


if __name__ == "__main__":
    mcp.run(
        transport="sse",
        host=os.getenv("MCP_HOST", "127.0.0.1"),
        port=int(os.getenv("MCP_PORT", "8000")),
        path="/sse",
    )
