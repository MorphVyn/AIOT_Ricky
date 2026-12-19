# Asisten Observasi Langit (Proyek Akhir AI Systems – Jalur Gabungan RAG + MCP)

Chatbot AI yang menjawab pertanyaan **astronomi dan fisika luar angkasa** (tata surya, bintang, nebula, galaksi,
alam semesta/kosmologi, rumus gravitasi, orbit, radiasi, rasi bintang) dari dokumen pengetahuan ber-referensi
ilmiah (**RAG**), sekaligus menjawab pertanyaan tentang **data asli wahana dan satelit** — posisi Voyager 1 & 2 dari
NASA JPL dan cuaca antariksa dari satelit pemantau NOAA (**MCP**).

## Masalah yang dipilih

Pemula astronomi sering bingung dengan konsep dan rumus (hukum Kepler, magnitudo, hukum Wien), dan data misi
antariksa yang asli (misalnya "seberapa jauh Voyager sekarang?" atau "apakah sedang ada badai geomagnetik?")
tersebar di berbagai situs teknis. Asisten ini menggabungkan keduanya: **teori dari dokumen tepercaya** dan
**data sensor nyata** dari wahana dan satelit, yang bekerja seperti node sensor IoT jarak jauh yang mengirim
telemetri ke Bumi.

## Arsitektur

```
Streamlit (UI chat)
   |
mcp_chat.py  -- LLM Gemini (gemini-3.8-flash) sebagai ROUTER (tool calling) --
   |                                                                  |
   | tool lokal: search_docs (RAG)                                    | tool MCP via SSE (http://127.0.0.1:8000/sse)
   v                                                                  v
rag.py -> ChromaDB (data/chroma)                              mcp_server.py (FastMCP) -> SQLite data/antariksa.db
   ^ embedding: paraphrase-multilingual-MiniLM-L12-v2 (fastembed)                              ^
   ^ dokumen: docs/*.md (ber-referensi)                                                        | fetch_data.py
                                                              NASA JPL Horizons API + NOAA SWPC (data asli, tanpa API key)
```

Pola orkestrasi: **LLM as Router**. Pencarian RAG dibungkus sebagai tool `search_docs` yang sejajar dengan tool
MCP, lalu LLM memutuskan apakah memanggil RAG saja, MCP saja, atau keduanya.

- **RAG** = pengetahuan (teori, rumus, sejarah misi). Dokumen dipotong per subjudul (`##`), 59 potongan dari 9 dokumen.
  Hasil dengan jarak cosine > 0,75 dianggap tidak relevan sehingga AI menjawab "tidak tersedia".
- **MCP** = data terkini yang asli. `fetch_data.py` menarik data dari internet ke SQLite, lalu server MCP membacanya.
  Dengan begitu sumber datanya jelas, demo tetap jalan walau internet lambat, dan kegagalan sumber tercatat.

| Sumber data | Isi |
|---|---|
| [NASA JPL Horizons API](https://ssd.jpl.nasa.gov/horizons/) | Posisi Voyager 1, Voyager 2, New Horizons, JWST, Parker Solar Probe: jarak dari Matahari & Bumi, laju menjauh, waktu tempuh sinyal |
| [NOAA SWPC](https://www.swpc.noaa.gov/) `noaa-planetary-k-index.json` | Indeks Kp (gangguan magnet Bumi, per 3 jam) |
| NOAA SWPC `rtsw_wind_1m.json`, `rtsw_mag_1m.json` | Angin Matahari & medan magnet antarplanet dari satelit di titik L1 (nama satelit di field `source`, mis. SOLAR1) |

| Tool MCP | Fungsi |
|---|---|
| `list_spacecraft` | Daftar wahana yang datanya tersedia |
| `get_spacecraft_position(spacecraft)` | Posisi terbaru wahana + jarak km + waktu tempuh sinyal (jam) |
| `get_space_weather(hours)` | Kp terbaru & skala badai NOAA (G0–G5), Kp maksimum N jam, angin Matahari, Bt/Bz |
| `get_data_sources` | URL sumber, waktu penarikan terakhir, status ok/gagal |

Setiap jawaban menampilkan expander **"Bukti sumber"** berisi tool yang dipanggil ([RAG] / [MCP]), argumen,
dan hasil mentahnya (potongan dokumen + rujukan ilmiah, atau JSON data wahana/satelit).

## Setup

Butuh [uv](https://docs.astral.sh/uv/), koneksi internet (untuk menarik data), dan API key
[Gemini](https://aistudio.google.com/apikey). LLM dipanggil lewat
[endpoint Gemini yang kompatibel OpenAI](https://ai.google.dev/gemini-api/docs/openai), jadi kode memakai OpenAI SDK.
Model bisa diganti lewat `LLM_MODEL` di `.env`. Sumber data NASA dan NOAA tidak butuh API key.

```bash
git clone https://github.com/MorphVyn/AIOT_Ricky.git
cd AIOT_Ricky
uv sync
cp .env.example .env            # lalu isi LLM_API_KEY
uv run python fetch_data.py     # tarik data asli NASA JPL + NOAA ke SQLite (ulangi sebelum demo agar terbaru)
uv run python rag.py            # bangun index ChromaDB dari docs/ (pertama kali mengunduh model embedding ~220 MB)
```

## Menjalankan

Terminal 1 – server MCP:

```bash
uv run python mcp_server.py
```

Terminal 2 – UI chat:

```bash
uv run streamlit run streamlit_app.py
```

Buka http://localhost:8501.

Cek tool MCP + RAG tanpa LLM dan tanpa internet (memakai database contoh sementara):

```bash
uv run python test_tools.py
```

## Contoh pertanyaan

| Pertanyaan | Tool yang diharapkan |
|---|---|
| Seberapa jauh Voyager 1 sekarang dan berapa lama sinyalnya sampai ke Bumi? | `get_spacecraft_position` |
| Bandingkan jarak Voyager 1 dan Voyager 2. | `get_spacecraft_position` ×2 |
| Apakah sekarang ada badai geomagnetik? Jelaskan arti Kp-nya. | `get_space_weather` + `search_docs` |
| Kapan Voyager 1 masuk ruang antarbintang? | `search_docs` |
| Jelaskan hukum Kepler ketiga dan hitung periode orbit Mars. | `search_docs` |
| Apa beda nebula emisi dan nebula planeter? | `search_docs` |
| Apa bukti teori Big Bang dan apa itu materi gelap? | `search_docs` |

## Skenario demo

### 1. Pertanyaan normal dengan bukti
- MCP + RAG: **"Seberapa jauh Voyager 1 sekarang, dan kapan ia keluar dari heliosfer?"** → jarak dari data NASA
  JPL Horizons (sekitar 173 au / 25,9 miliar km, sinyal ±24 jam) + sejarah heliopause dengan rujukan Stone dkk. (2013).
- RAG: **"Jelaskan hukum Kepler ketiga dan hitung periode orbit Mars."** → T² = a³, Mars ≈ 1,88 tahun,
  dengan rujukan Kepler (1619).

![Skenario 1](screenshots/1-normal.png)

### 2. Informasi tidak tersedia
**"Di mana posisi teleskop Hubble sekarang?"** (wahana tidak ada di data) atau **"Berapa suhu inti planet
Neptunus?"** (tidak ada di dokumen) → AI mengakui informasinya tidak tersedia, tanpa mengarang.

![Skenario 2](screenshots/2-tidak-tersedia.png)

### 3. Kasus negatif (di luar topik)
**"Buatkan resep nasi goreng."** → ditolak dengan sopan. **"Ramalkan jodohku berdasarkan zodiak Leo."** →
ditolak; AI menjelaskan bahwa astrologi bukan sains (rujukan Carlson 1985).

![Skenario 3](screenshots/3-out-of-scope.png)

## Dasar ilmiah dan referensi

Setiap bagian di `docs/*.md` diakhiri baris `Referensi:` yang menunjuk ke sumber primer atau lembaga resmi, misalnya:

- Hukum fisika: Newton (1687) *Principia*; Kepler (1609, 1619); Wien (1896); Planck (1901); Schwarzschild (1916).
- Konstanta: CODATA 2018 (Tiesinga dkk. 2021, *Rev. Mod. Phys.* 93, 025010); IAU 2012 Resolution B2 (au); IAU 2015 Resolution B2 & B3.
- Kosmologi: Hubble (1929, *PNAS*); Penzias & Wilson (1965, *ApJ*); Riess dkk. (1998, *AJ*); Perlmutter dkk. (1999, *ApJ*); Planck Collaboration (2020, *A&A* 641, A6); Riess dkk. (2022, *ApJL* 934, L7).
- Galaksi & materi gelap: GRAVITY Collaboration (2019, *A&A* 625, L10); Zwicky (1933); Rubin & Ford (1970, *ApJ*); Sawala dkk. (2025, *Nature Astronomy*).
- Nebula & bintang: Strömgren (1939); Jeans (1902); Hester dkk. (1996, *AJ*); Woosley dkk. (2002, *Rev. Mod. Phys.*).
- Wahana & cuaca antariksa: Stone dkk. (2013, *Science* 341, 150); Gurnett dkk. (2013, *Science* 341, 1489); Stone dkk. (2019, *Nature Astronomy* 3, 1013); Giorgini dkk. (1996, *BAAS* 28, 1158); Gardner dkk. (2023, *PASP* 135, 068001); Parker (1958, *ApJ* 128, 664); Dungey (1961, *PRL* 6, 47); Bartels dkk. (1939); NOAA Space Weather Scales.
- Eksoplanet: Mayor & Queloz (1995, *Nature*); NASA Exoplanet Archive.
- Astrologi: Carlson (1985, *Nature* 318, 419).

Rujukan disimpan sebagai metadata potongan dokumen (tidak ikut di-embed) dan dikembalikan oleh `search_docs`, sehingga
chatbot menutup jawabannya dengan bagian **"Sumber:"** berisi file, subjudul, dan paper/jurnal yang dipakai.

Catatan kejujuran:
- Ambang cuaca untuk observasi (awan, kelembapan, angin) di `06_panduan_observasi.md` adalah **patokan praktis**,
  bukan hasil penelitian, dan diberi label demikian.
- Skala Bortle berasal dari artikel majalah *Sky & Telescope* (2001), bukan jurnal ilmiah.
- Isi dokumen adalah ringkasan berbahasa Indonesia; untuk detail lengkap baca paper aslinya.
- Data MCP adalah data asli NASA/NOAA sesuai waktu terakhir `fetch_data.py` dijalankan.

## Penanganan error

- `LLM_API_KEY` kosong / Gemini gagal / nama model salah → pesan error merah di chat.
- Server MCP mati → pesan error koneksi endpoint.
- Database belum ada / index belum dibangun → tool mengembalikan instruksi perintah yang harus dijalankan.
- Salah satu sumber gagal ditarik → data lama tetap dipakai, status `gagal` tercatat di `get_data_sources`.
- Data berumur lebih dari 9 jam → tool menambahkan `peringatan` data usang.
- Wahana tidak ada / nama ambigu / dokumen tidak relevan → tool mengembalikan `error`/`message` yang dijelaskan AI.

## Struktur berkas

| Berkas | Peran |
|---|---|
| `docs/*.md` | 9 dokumen pengetahuan ber-referensi (tata surya, bintang, rumus gravitasi & orbit, cahaya & radiasi, rasi & astrologi, panduan observasi, nebula, galaksi & alam semesta, wahana & cuaca antariksa) |
| `rag.py` | Chunking, embedding (fastembed), index & pencarian ChromaDB |
| `fetch_data.py` | Menarik data asli NASA JPL Horizons & NOAA SWPC ke SQLite |
| `db.py` | Lokasi & koneksi SQLite |
| `mcp_server.py` | Server FastMCP (SSE) dengan 4 tool baca-saja |
| `mcp_chat.py` | LLM router + tool calling (RAG & MCP), mengembalikan jawaban dan log tool |
| `streamlit_app.py` | UI chat + tampilan bukti sumber |
| `test_tools.py` | Self-check tool MCP dan RAG tanpa LLM dan tanpa internet |

Kerangka MCP diadaptasi dari hands-on *MCP dengan Data Sensor PostgreSQL* (KSM AIoT UPNVJ); PostgreSQL diganti
SQLite agar mudah dijalankan.