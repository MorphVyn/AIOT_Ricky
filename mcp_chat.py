"""Loop chat: LLM Gemini (lewat endpoint kompatibel OpenAI) sebagai router antara
- tool MCP data antariksa asli (posisi wahana NASA JPL, cuaca antariksa NOAA), dan
- tool lokal `search_docs` (RAG ke dokumen astronomi & fisika di ChromaDB).

Diadaptasi dari hands-on MCP sensor KSM AIoT; fungsi juga mengembalikan log tool sebagai bukti sumber.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from dotenv import load_dotenv
from fastmcp import Client
from fastmcp.client.transports import SSETransport
from openai import OpenAI

from rag import search_docs

load_dotenv()

MODEL = os.getenv("LLM_MODEL", "gemini-3.8-flash")
BASE_URL = os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")

SYSTEM_PROMPT = """Kamu adalah "Asisten Observasi Langit", asisten berbahasa Indonesia untuk astronomi,
fisika luar angkasa, dan perencanaan mengamati langit. Kamu punya dua jenis tool:
- search_docs: mencari di dokumen pengetahuan (tata surya, bintang, rumus gravitasi & orbit,
  cahaya & radiasi, rasi bintang & astrologi, panduan observasi, nebula, galaksi, kosmologi/Big Bang,
  materi & energi gelap, eksoplanet, misi Voyager & wahana lain, angin Matahari, indeks Kp).
- tool MCP data antariksa ASLI (list_spacecraft, get_spacecraft_position, get_space_weather,
  get_data_sources): posisi wahana (Voyager 1 & 2, New Horizons, JWST, Parker Solar Probe) dari NASA JPL
  Horizons, serta cuaca antariksa (indeks Kp, angin Matahari, medan magnet antarplanet) dari satelit
  NOAA SWPC.

Aturan:
1. Pertanyaan konsep/teori/rumus -> panggil search_docs dulu, jawab HANYA dari hasilnya. Akhiri jawaban
   dengan bagian "Sumber:" yang mencantumkan nama_file - subjudul DAN isi field "reference" (paper/jurnal/
   lembaga) dari potongan yang kamu pakai. Jangan menambah rujukan yang tidak ada di hasil search_docs.
   Jika reference menyebut "patokan praktis", sampaikan bahwa itu bukan hasil penelitian.
   Tulis rumus dengan jelas dan jelaskan simbolnya. Boleh menghitung contoh numerik memakai rumus dari dokumen.
2. Pertanyaan posisi/jarak wahana atau kondisi cuaca antariksa saat ini (badai geomagnetik, angin Matahari,
   aurora) -> panggil tool MCP. Jangan mengarang angka; sebutkan nama wahana/satelit sumber, waktu data
   (UTC), nilainya, dan sumber datanya (NASA JPL Horizons / NOAA SWPC). Jika tool memberi "peringatan"
   data usang, sampaikan. Gabungkan dengan search_docs bila perlu penjelasan konsep (misalnya arti Kp, Bz,
   heliopause, atau sejarah misi Voyager) dan cantumkan rujukannya.
3. Jika search_docs tidak menemukan dokumen relevan, tool mengembalikan error, wahana tidak ada di data,
   atau data yang ditanya tidak tersedia -> katakan jelas bahwa informasinya tidak tersedia di
   dokumen/data. Jangan menjawab dari pengetahuanmu sendiri dan jangan menebak.
4. Astrologi: jelaskan hanya sebagai sejarah/budaya sesuai dokumen dan tegaskan bahwa astrologi bukan sains.
   Tolak membuat ramalan nasib/zodiak.
5. Pertanyaan di luar astronomi, fisika luar angkasa, dan observasi langit (misalnya resep, politik, gosip,
   coding, PR mata pelajaran lain) atau input tidak bermakna -> tolak dengan sopan dalam satu-dua kalimat,
   jelaskan apa yang bisa kamu bantu, dan jangan panggil tool.
6. Jawab ringkas dan terstruktur.
"""

SEARCH_DOCS_TOOL = {
    "type": "function",
    "function": {
        "name": "search_docs",
        "description": "Cari potongan dokumen pengetahuan astronomi & fisika yang relevan (RAG). "
        "Gunakan untuk pertanyaan konsep, teori, rumus, bintang, nebula, galaksi, kosmologi, "
        "rasi bintang, panduan observasi, misi Voyager, dan cuaca antariksa.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Kata kunci/pertanyaan dalam bahasa Indonesia"}},
            "required": ["query"],
        },
    },
}


def _field(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _json_schema(tool: Any) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": _field(tool, "name"),
            "description": _field(tool, "description") or "Panggil tool MCP.",
            "parameters": _field(tool, "input_schema") or {"type": "object", "properties": {}},
        },
    }


def _tool_result_text(result: Any) -> str:
    data = _field(result, "data")
    if data is not None:
        return json.dumps(data, ensure_ascii=False, default=str)
    structured = _field(result, "structuredContent") or _field(result, "structured_content")
    if structured is not None:
        return json.dumps(structured, ensure_ascii=False, default=str)
    return "\n".join(str(_field(item, "text", item)) for item in _field(result, "content", []))


async def _run_tool(mcp_client: Client, name: str, arguments: dict) -> str:
    if name == "search_docs":
        return json.dumps(search_docs(arguments.get("query", "")), ensure_ascii=False)
    return _tool_result_text(await mcp_client.call_tool(name, arguments))


async def _ask(endpoint: str, history: list[dict[str, Any]], prompt: str) -> tuple[str, list[dict]]:
    api_key = os.getenv("LLM_API_KEY")
    if not api_key:
        raise RuntimeError("LLM_API_KEY belum diatur di file .env.")
    llm = OpenAI(api_key=api_key, base_url=BASE_URL)

    messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for item in history[-12:]:
        if item.get("role") in {"user", "assistant"} and isinstance(item.get("content"), str):
            messages.append({"role": item["role"], "content": item["content"]})
    messages.append({"role": "user", "content": prompt})

    tool_log: list[dict] = []
    async with Client(SSETransport(endpoint)) as mcp_client:
        tools = [SEARCH_DOCS_TOOL] + [_json_schema(t) for t in await mcp_client.list_tools()]

        for _ in range(6):
            message = llm.chat.completions.create(
                model=MODEL, messages=messages, tools=tools, tool_choice="auto", temperature=0.2
            ).choices[0].message
            assistant_message: dict[str, Any] = {"role": "assistant", "content": message.content}
            if message.tool_calls:
                assistant_message["tool_calls"] = [c.model_dump(exclude_none=True) for c in message.tool_calls]
            messages.append(assistant_message)

            if not message.tool_calls:
                return message.content or "Model tidak mengembalikan teks jawaban.", tool_log

            for call in message.tool_calls:
                try:
                    arguments = json.loads(call.function.arguments or "{}")
                    result_text = await _run_tool(mcp_client, call.function.name, arguments)
                except Exception as exc:  # diteruskan ke model agar jawabannya tetap informatif
                    arguments = call.function.arguments
                    result_text = json.dumps({"error": str(exc)}, ensure_ascii=False)
                kind = "RAG" if call.function.name == "search_docs" else "MCP"
                tool_log.append({"kind": kind, "tool": call.function.name, "arguments": arguments, "result": result_text})
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result_text})
    return "Percakapan mencapai batas putaran tool. Coba pertanyaan yang lebih spesifik.", tool_log


def ask(endpoint: str, history: list[dict[str, Any]], prompt: str) -> tuple[str, list[dict]]:
    """Wrapper sinkron untuk Streamlit. Mengembalikan (jawaban, log_tool)."""
    endpoint = endpoint.strip()
    if not endpoint:
        raise ValueError("Endpoint MCP belum diisi.")
    return asyncio.run(_ask(endpoint, history, prompt))
