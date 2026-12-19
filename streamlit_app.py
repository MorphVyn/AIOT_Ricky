"""UI chat Streamlit untuk Asisten Observasi Langit (RAG + MCP)."""

from __future__ import annotations

import json

import streamlit as st

from mcp_chat import MODEL, ask

st.set_page_config(page_title="Asisten Observasi Langit", page_icon=":material/nights_stay:", layout="centered")
st.title(":material/nights_stay: Asisten Observasi Langit")
st.caption("Tanya teori & rumus astronomi: bintang, nebula, galaksi, alam semesta (RAG dari dokumen) atau data asli wahana Voyager (NASA JPL) dan cuaca antariksa dari satelit (NOAA) lewat MCP.")

with st.sidebar:
    st.header("Koneksi MCP")
    endpoint = st.text_input("MCP endpoint", value="http://127.0.0.1:8000/sse")
    st.caption(f"LLM: {MODEL}")
    st.markdown(
        "**Contoh pertanyaan**\n"
        "- Jelaskan hukum Kepler ketiga dan hitung periode orbit Mars.\n"
        "- Kenapa ada bintang biru dan bintang merah?\n"
        "- Apa beda nebula emisi dan nebula planeter?\n"
        "- Apa bukti teori Big Bang?\n"
        "- Seberapa jauh Voyager 1 sekarang dan berapa lama sinyalnya sampai ke Bumi?\n"
        "- Bandingkan jarak Voyager 1 dan Voyager 2.\n"
        "- Apakah sekarang ada badai geomagnetik? Jelaskan arti Kp-nya.\n"
        "- Di mana posisi teleskop Hubble sekarang?\n"
        "- Berapa suhu inti planet Neptunus?\n"
        "- Apakah zodiak bisa meramal jodoh?\n"
        "- Buatkan resep nasi goreng."
    )
    if st.button("Bersihkan percakapan", width="stretch"):
        st.session_state.messages = []

if "messages" not in st.session_state:
    st.session_state.messages = []


def show_tools(tool_log: list[dict]) -> None:
    if not tool_log:
        st.caption("Tidak ada tool yang dipanggil.")
        return
    kinds = ", ".join(sorted({t["kind"] for t in tool_log}))
    with st.expander(f"Bukti sumber: {len(tool_log)} pemanggilan tool ({kinds})"):
        for item in tool_log:
            st.markdown(f"**[{item['kind']}] `{item['tool']}`** argumen: `{json.dumps(item['arguments'], ensure_ascii=False)}`")
            st.code(json.dumps(json.loads(item["result"]), ensure_ascii=False, indent=2) if item["result"].startswith(("{", "[")) else item["result"], language="json", wrap_lines=True)


for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if message["role"] == "assistant" and "tools" in message:
            show_tools(message["tools"])

if prompt := st.chat_input("Contoh: seberapa jauh Voyager 1 sekarang?"):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        tool_log: list[dict] = []
        try:
            with st.spinner("Mencari dokumen, membaca data antariksa, dan bertanya ke LLM..."):
                answer, tool_log = ask(endpoint, st.session_state.messages[:-1], prompt)
            st.markdown(answer)
            show_tools(tool_log)
        except Exception as exc:
            answer = f"Koneksi atau permintaan gagal: {exc} Periksa LLM_API_KEY, server MCP, database (fetch_data.py), dan index dokumen."
            st.error(answer)
    st.session_state.messages.append({"role": "assistant", "content": answer, "tools": tool_log})
