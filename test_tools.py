"""Self-check tool MCP + RAG tanpa LLM dan tanpa internet. Jalankan: uv run python test_tools.py

Memakai database sementara berisi contoh data, jadi data asli di data/antariksa.db tidak tersentuh.
"""

import asyncio
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ["DB_PATH"] = str(Path(tempfile.mkdtemp()) / "test.db")  # harus sebelum import db

from fastmcp import Client  # noqa: E402

import fetch_data  # noqa: E402
from mcp_server import kp_to_g_scale, mcp  # noqa: E402
from rag import DOCS_DIR, chunk_markdown, search_docs  # noqa: E402

# Potongan respons asli NASA JPL Horizons untuk Voyager 1 (19 Des 2026)
HORIZONS_SAMPLE = """
 Date__(UT)__HR:MN                   r        rdot             delta      deldot  1-way_down_LT
$$SOE
 2026-Dec-19 00:00      172.6775736296  16.8814981  173.471016352171  12.5201408  1442.71445028
$$EOE
"""


def seed_sample() -> None:
    now = datetime.now(timezone.utc)
    t = lambda h: (now - timedelta(hours=h)).strftime("%Y-%m-%d %H:%M")  # noqa: E731
    with sqlite3.connect(os.environ["DB_PATH"]) as conn:
        fetch_data.init_db(conn)
        conn.execute("INSERT INTO spacecraft_positions VALUES (?,?,?,?,?,?,?,?)",
                     ("Voyager 1", "-31", t(0), 172.68, 16.88, 173.47, 12.52, 1442.71))
        conn.execute("INSERT INTO spacecraft_positions VALUES (?,?,?,?,?,?,?,?)",
                     ("Voyager 2", "-32", t(0), 144.6, 15.2, 145.1, 10.1, 1206.8))
        conn.executemany("INSERT INTO kp_index VALUES (?,?,?)", [(t(9), 5.33, 8), (t(3), 1.0, 8)])
        conn.execute("INSERT INTO solar_wind VALUES (?,?,?,?,?)", (t(0), "SOLAR1", 304.4, 2.76, 34386))
        conn.execute("INSERT INTO imf VALUES (?,?,?,?)", (t(0), "SOLAR1", 4.46, -2.1))


async def main() -> None:
    epoch, r, _, delta, _, lt = fetch_data.parse_horizons(HORIZONS_SAMPLE)
    assert (epoch, r, delta, lt) == ("2026-12-19 00:00", 172.6775736296, 173.471016352171, 1442.71445028)
    assert kp_to_g_scale(1.0).startswith("G0") and kp_to_g_scale(4.67).startswith("G1")
    assert kp_to_g_scale(7.0).startswith("G3") and kp_to_g_scale(9.0).startswith("G5")

    seed_sample()
    async with Client(mcp) as c:
        names = {t.name for t in await c.list_tools()}
        assert names == {"list_spacecraft", "get_spacecraft_position", "get_space_weather", "get_data_sources"}, names
        v1 = (await c.call_tool("get_spacecraft_position", {"spacecraft": "voyager 1"})).data
        assert v1["spacecraft"] == "Voyager 1" and abs(v1["light_time_hours"] - 24.045) < 0.01, v1
        assert "peringatan" not in v1, v1
        ambiguous = (await c.call_tool("get_spacecraft_position", {"spacecraft": "Voyager"})).data
        assert "error" in ambiguous, ambiguous
        missing = (await c.call_tool("get_spacecraft_position", {"spacecraft": "Hubble"})).data
        assert "error" in missing and "Voyager 2" in missing["wahana_tersedia"], missing
        sw = (await c.call_tool("get_space_weather", {"hours": 24})).data
        assert sw["kp_terbaru"]["kp"] == 1.0 and sw["kp_maks_rentang"]["skala_noaa"].startswith("G1"), sw
        assert sw["medan_magnet_antarplanet_terbaru"]["catatan_bz"].startswith("Bz negatif"), sw

    assert any("Kepler III" in h["section"] for h in search_docs("rumus hukum Kepler ketiga periode orbit")["results"])
    assert search_docs("resep nasi goreng")["results"] == []
    voy = search_docs("kapan voyager 1 keluar dari heliopause")["results"]
    assert voy and voy[0]["source"] == "09_wahana_dan_cuaca_antariksa.md" and "Stone" in voy[0]["reference"], voy
    no_ref = [(c["source"], c["section"]) for p in DOCS_DIR.glob("*.md") for c in chunk_markdown(p) if not c["reference"]]
    assert not no_ref, f"Bagian tanpa referensi: {no_ref}"

    print(json.dumps({"voyager1": v1, "rag_voyager_top": voy[0]["section"]}, indent=2, ensure_ascii=False))
    print("Semua cek lulus.")


asyncio.run(main())
