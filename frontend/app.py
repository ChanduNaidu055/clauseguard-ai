import os
import requests
import streamlit as st


def get_api_base() -> str:
    try:
        if "API_BASE_URL" in st.secrets:
            return st.secrets["API_BASE_URL"].rstrip("/")
    except Exception:
        pass
    return os.getenv("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")


API_BASE = get_api_base()

RISK_BADGES = {
    "High": "🔴 High Risk",
    "Medium": "🟠 Medium Risk",
    "Low": "🔵 Low Risk",
}


def fetch_history():
    try:
        res = requests.get(f"{API_BASE}/history", timeout=15)
        res.raise_for_status()
        return res.json()
    except requests.RequestException:
        return []


def load_audit(doc_id: str):
    res = requests.get(f"{API_BASE}/history/{doc_id}", timeout=30)
    res.raise_for_status()
    return res.json()

def clear_history():
    res = requests.delete(f"{API_BASE}/history", timeout=20)
    res.raise_for_status()
    return res.json()


def render_red_flag(flag: dict):
    badge = RISK_BADGES.get(flag["risk_level"], flag["risk_level"])
    with st.container(border=True):
        col1, col2 = st.columns([4, 1])
        col1.markdown(f"**{flag['clause_title']}**")
        col2.markdown(f"**{badge}**")
        st.write(flag["explanation"])
        st.caption(f"Page {flag['page_number']} — \"{flag['quoted_text']}\"")


st.set_page_config(page_title="ClauseGuard AI", page_icon="🛡️", layout="wide")

if "current_audit" not in st.session_state:
    st.session_state.current_audit = None
if "chats" not in st.session_state:
    st.session_state.chats = {}

# Sidebar: Past Audit History
with st.sidebar:
    st.title("🛡️ ClauseGuard AI")
    st.caption("Contract & Policy Red-Flag Auditor")

    if st.button("+ New Document Audit", use_container_width=True):
        st.session_state.current_audit = None
        st.rerun()

    st.divider()
    st.subheader("Recent Audits")
    history = fetch_history()

    if not history:
        st.caption("No past audits yet.")
    else:
        for item in history:
            label = f"{item['filename']} ({item['overall_risk']})"
            if st.button(label, key=item["doc_id"], use_container_width=True):
                try:
                    st.session_state.current_audit = load_audit(item["doc_id"])
                    st.rerun()
                except requests.RequestException as exc:
                    st.error(f"Could not load audit: {exc}")

        st.divider()
        if st.button("Clear History", use_container_width=True, type="primary"):
            try:
                clear_history()
                st.session_state.current_audit = None
                st.session_state.chats = {}
                st.rerun()
            except requests.RequestException as exc:
                st.error(f"Could not clear history: {exc}")
# Main Area
st.header("Policy & Agreement Auditor")
st.write("Upload a rental agreement, offer letter, or insurance policy PDF to flag hidden risks and ask follow-up questions.")

uploaded_file = st.file_uploader("Choose a PDF document", type=["pdf"])

if uploaded_file and st.button("Run Red-Flag Audit", type="primary"):
    with st.spinner("Analyzing clauses and checking for red flags..."):
        try:
            files = {"file": (uploaded_file.name, uploaded_file.getvalue(), "application/pdf")}
            res = requests.post(f"{API_BASE}/audit", files=files, timeout=90)
            res.raise_for_status()
            st.session_state.current_audit = res.json()
            st.rerun()
        except requests.RequestException as exc:
            st.error(f"Audit request failed: {exc}")

audit = st.session_state.current_audit

if audit:
    st.divider()
    m1, m2, m3 = st.columns(3)
    m1.metric("Document Type", audit["document_type"])
    m2.metric("Overall Risk", audit["overall_risk"])
    m3.metric("Clauses Flagged", len(audit["red_flags"]))

    st.info(audit["summary"])

    tab_flags, tab_qa = st.tabs(["Flagged Clauses", "Ask About This Document"])

    with tab_flags:
        if not audit["red_flags"]:
            st.success("No major risk clauses detected in this document.")
        else:
            risk_order = {"High": 0, "Medium": 1, "Low": 2}
            sorted_flags = sorted(
                audit["red_flags"],
                key=lambda f: risk_order.get(f["risk_level"], 3),
            )
            for flag in sorted_flags:
                render_red_flag(flag)

    with tab_qa:
        doc_id = audit["doc_id"]
        doc_chat = st.session_state.chats.setdefault(doc_id, [])

        for msg in doc_chat:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

        question = st.chat_input("Ask about lock-in period, notice buyout, deposit refund...")
        if question:
            doc_chat.append({"role": "user", "content": question})
            with st.chat_message("user"):
                st.markdown(question)

            with st.chat_message("assistant"):
                with st.spinner("Searching document..."):
                    try:
                        res = requests.post(
                            f"{API_BASE}/ask",
                            json={"doc_id": doc_id, "question": question},
                            timeout=60,
                        )
                        res.raise_for_status()
                        data = res.json()
                        pages_str = ", ".join(str(p) for p in data["pages_referenced"])
                        reply = data["answer"]
                        if pages_str:
                            reply += f"\n\n*Sources: Page {pages_str}*"
                    except requests.RequestException as exc:
                        reply = f"Error reaching backend: {exc}"

                    st.markdown(reply)
                    doc_chat.append({"role": "assistant", "content": reply})