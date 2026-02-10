from __future__ import annotations

import os
from typing import Any

import httpx
import streamlit as st


def api_base() -> str:
    return st.session_state.get("api_base", os.environ.get("API_URL", "http://127.0.0.1:8000")).rstrip("/")


def request(method: str, path: str, **kwargs) -> tuple[int, Any]:
    url = f"{api_base()}{path}"
    with httpx.Client(timeout=30.0) as client:
        r = client.request(method, url, **kwargs)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, r.text


st.set_page_config(page_title="SOC Ticketing Lite", layout="wide")
st.title("SOC Ticketing Lite")
st.caption("Minimal GUI for ticketing, MITRE enrichment, and (optional) LLM response.")

with st.sidebar:
    st.subheader("API")
    st.session_state["api_base"] = st.text_input("Base URL", value=api_base(), help="Example: http://127.0.0.1:8001")

    st.markdown("---")
    st.subheader("Actions")
    refresh = st.button("Refresh tickets")

col_left, col_right = st.columns([1, 2], gap="large")

with col_left:
    st.subheader("Create ticket")
    title = st.text_input("Title", value="Suspicious admin login event 4672")
    description = st.text_area(
        "Description",
        value="Windows event 4672 observed on DC01 shortly after unusual VPN auth. Need triage.",
        height=160,
    )
    severity = st.selectbox("Severity", ["low", "medium", "high", "critical"], index=2)
    source = st.selectbox("Source", ["manual", "siem", "honeypot"], index=1)

    if st.button("Create"):
        code, data = request(
            "POST",
            "/tickets",
            json={
                "title": title,
                "description": description,
                "severity": severity,
                "source": source,
            },
        )
        if code >= 400:
            st.error(f"Create failed ({code}): {data}")
        else:
            st.success(f"Created ticket id={data.get('id')}")
            st.session_state["selected_id"] = data.get("id")

with col_right:
    st.subheader("Tickets")

    code, tickets = request("GET", "/tickets")
    if code >= 400:
        st.error(f"Failed to load tickets ({code}): {tickets}")
        st.stop()

    if not isinstance(tickets, list):
        st.error(f"Unexpected response: {tickets}")
        st.stop()

    options = {f"#{t['id']} · {t['severity']} · {t['title']}": t["id"] for t in tickets}
    selected_label = st.selectbox("Select ticket", list(options.keys()) if options else ["(no tickets)"])
    selected_id = options.get(selected_label)
    if selected_id:
        st.session_state["selected_id"] = selected_id

    selected_id = st.session_state.get("selected_id")
    if not selected_id:
        st.info("Create or select a ticket to see details.")
        st.stop()

    st.markdown("---")
    st.subheader(f"Ticket #{selected_id}")

    code, ticket = request("GET", f"/tickets/{selected_id}")
    if code >= 400:
        st.error(f"Failed to load ticket ({code}): {ticket}")
        st.stop()

    st.json(ticket)

    st.markdown("---")
    c1, c2, c3 = st.columns(3)

    with c1:
        if st.button("MITRE Enrich"):
            code, data = request("POST", f"/tickets/{selected_id}/enrich")
            st.write(f"Status: {code}")
            st.json(data)

    with c2:
        top_k = st.number_input("Similar top_k", min_value=1, max_value=25, value=5, step=1)
        if st.button("Find similar"):
            code, data = request("GET", f"/tickets/{selected_id}/similar", params={"top_k": int(top_k)})
            st.write(f"Status: {code}")
            st.json(data)

    with c3:
        llm_top_k = st.number_input("LLM context top_k", min_value=0, max_value=10, value=0, step=1)
        if st.button("Suggested response (LLM)"):
            code, data = request("POST", f"/tickets/{selected_id}/suggested-response", params={"top_k": int(llm_top_k)})
            st.write(f"Status: {code}")
            st.json(data)

