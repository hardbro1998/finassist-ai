"""FinAssist screens: Upload, Chat, Dashboard. Talks to the FastAPI backend only."""

import json
import os

import pandas as pd
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000")
TIMEOUT = 120

st.set_page_config(page_title="FinAssist", layout="wide")


def _headers() -> dict:
    return {"X-User": st.session_state.get("user_name") or "demo-user"}


def _error(response: requests.Response) -> str:
    try:
        return response.json().get("detail", response.text)
    except ValueError:
        return response.text


def api_get(path: str, params: dict | None = None):
    r = requests.get(f"{API_URL}{path}", params=params, headers=_headers(), timeout=TIMEOUT)
    if r.status_code >= 400:
        st.error(_error(r))
        return None
    return r.json()


def api_post(path: str, **kwargs):
    r = requests.post(f"{API_URL}{path}", headers=_headers(), timeout=TIMEOUT, **kwargs)
    if r.status_code >= 400:
        st.error(_error(r))
        return None
    return r.json()


with st.sidebar:
    st.title("FinAssist")
    st.text_input("Your name (for the audit log)", key="user_name", value="demo-user")
    page = st.radio("Screen", ["Upload", "Chat", "Dashboard"])
    st.caption("Synthetic data only. A person makes every final decision.")


# ---------- Upload ----------

FIELD_LABELS = {
    "invoice_number": "Invoice number",
    "invoice_date": "Invoice date (YYYY-MM-DD)",
    "vendor_name": "Vendor name",
    "subtotal": "Subtotal (INR)",
    "tax": "Tax (INR)",
    "total": "Total (INR)",
    "bank_account": "Bank account",
    "po_number": "PO number (optional)",
    "vendor_gstin": "Vendor GSTIN (optional)",
}


def upload_page():
    st.header("Upload an invoice")
    uploaded = st.file_uploader("Invoice PDF (text-based, up to 5 MB)", type=["pdf"])
    if uploaded is None:
        return

    corrections = {}
    with st.expander("Missing or wrong values? Fill them in and resubmit", expanded=False):
        for key, label in FIELD_LABELS.items():
            corrections[key] = st.text_input(label, key=f"corr_{key}")

    if st.button("Check invoice", type="primary"):
        filtered = {k: v for k, v in corrections.items() if v.strip()}
        with st.spinner("Reading and checking the invoice"):
            r = requests.post(
                f"{API_URL}/invoices",
                files={"file": (uploaded.name, uploaded.getvalue(), "application/pdf")},
                data={"corrections": json.dumps(filtered)},
                headers=_headers(),
                timeout=TIMEOUT,
            )
        if r.status_code >= 400:
            st.error(_error(r))
            return
        st.session_state["last_result"] = r.json()

    result = st.session_state.get("last_result")
    if not result:
        return

    if result.get("status") == "Needs correction":
        st.warning("Some required values could not be read. Fill them in above and check again.")
        st.write("Missing: " + ", ".join(FIELD_LABELS.get(k, k) for k in result["missing_fields"]))
        st.json(result.get("fields", {}))
        return

    st.subheader(f"{result['invoice_number']}  ·  {result['status']}")
    cols = st.columns(4)
    cols[0].metric("Total (INR)", f"{float(result['total']):,.2f}")
    cols[1].metric("Vendor", result["vendor_name"] or "-")
    cols[2].metric("PO", result["po_number"] or "none")
    cols[3].metric("Flags", len(result["flags"]))

    if result["flags"]:
        st.table(pd.DataFrame(result["flags"]).rename(columns={"rule_code": "Rule", "detail": "Detail"}))
    st.markdown("**Explanation**")
    st.write(result["explanation"])
    st.info(f"Invoice id {result['invoice_id']}. Use the Dashboard to approve or reject it.")


# ---------- Chat ----------

def chat_page():
    st.header("Ask a policy question")
    invoices = api_get("/invoices") or []
    options = {"No invoice": None}
    for inv in invoices:
        options[f"{inv['invoice_number']} · {inv['vendor_name']} (id {inv['invoice_id']})"] = inv["invoice_id"]
    choice = st.selectbox("Attach an invoice (optional)", list(options.keys()))

    question = st.text_input("Question", placeholder="When must an invoice be held?")
    if st.button("Ask", type="primary") and question.strip():
        payload = {"question": question.strip(), "invoice_id": options[choice]}
        with st.spinner("Searching the policy"):
            result = api_post("/chat", json=payload)
        if result:
            st.session_state["last_answer"] = {**result, "question": question.strip()}

    answer = st.session_state.get("last_answer")
    if answer:
        st.write(answer["answer"])
        if answer["sources"]:
            st.markdown("**Sources:** " + ", ".join(f"Section {s['section']} ({s['title']})" for s in answer["sources"]))
        rating = st.radio("Rate this answer", [1, 2, 3, 4, 5], horizontal=True, index=None, key="rating")
        if rating and st.button("Save rating"):
            r = requests.post(
                f"{API_URL}/feedback",
                json={"question": answer["question"], "answer": answer["answer"][:4000], "rating": rating},
                headers=_headers(), timeout=TIMEOUT,
            )
            if r.status_code < 300:
                st.success("Thanks, the rating is saved.")
            else:
                st.error(_error(r))


# ---------- Dashboard ----------

def dashboard_page():
    st.header("Invoices")
    rows = api_get("/invoices")
    if rows is None:
        return
    if not rows:
        st.info("No invoices yet. Upload one on the Upload screen.")
        return

    df = pd.DataFrame(rows)
    counts = df["status"].value_counts()
    cols = st.columns(4)
    cols[0].metric("Total invoices", len(df))
    cols[1].metric("Ready for approval", int(counts.get("Ready for approval", 0)))
    cols[2].metric("Flagged for review", int(counts.get("Flagged for review", 0)))
    cols[3].metric("Total value (INR)", f"{float(df['total'].sum()):,.2f}")
    st.dataframe(df, use_container_width=True, hide_index=True)

    st.subheader("Review one invoice")
    selected = st.selectbox("Invoice id", df["invoice_id"].tolist())
    detail = api_get(f"/invoices/{selected}")
    if not detail:
        return
    st.write(f"**{detail['invoice_number']}** from {detail['vendor_name']} · status: {detail['status']}")
    if detail["flags"]:
        st.table(pd.DataFrame(detail["flags"]).rename(columns={"rule_code": "Rule", "detail": "Detail"}))
    st.write(detail["explanation"] or "No explanation stored.")

    if detail["flags"] and st.button("Draft vendor email"):
        draft = api_post(f"/invoices/{selected}/email")
        if draft:
            st.text_area("Draft (not sent)", draft["draft"], height=260)

    if detail["status"] in ("Ready for approval", "Flagged for review"):
        comment = st.text_area("Comment (required)", key=f"comment_{selected}")
        c1, c2 = st.columns(2)
        if c1.button("Approve", key=f"approve_{selected}"):
            if api_post(f"/invoices/{selected}/decision", json={"decision": "Approved", "comment": comment}):
                st.rerun()
        if c2.button("Reject", key=f"reject_{selected}"):
            if api_post(f"/invoices/{selected}/decision", json={"decision": "Rejected", "comment": comment}):
                st.rerun()
    else:
        st.success(f"Decision: {detail['status']}. Comment: {detail['decision_comment']}")


if page == "Upload":
    upload_page()
elif page == "Chat":
    chat_page()
else:
    dashboard_page()
