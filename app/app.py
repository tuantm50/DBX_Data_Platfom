"""Entry point: page router. The first page is called "Overall" in the sidebar (instead of the file name "app")."""
import streamlit as st

st.set_page_config(page_title="Data Audit", layout="wide")

PAGES = [
    st.Page("overall.py", title="Overall", icon=":material/dashboard:", default=True),
    st.Page("pages/1_Governance.py", title="Governance", icon=":material/inventory_2:"),
    st.Page("pages/2_Security.py", title="Security", icon=":material/lock:"),
    st.Page("pages/3_Metadata.py", title="Metadata", icon=":material/description:"),
    st.Page("pages/4_Quality_and_Architecture.py", title="Quality & Architecture", icon=":material/fact_check:"),
    st.Page("pages/5_Cost_and_Storage.py", title="Cost & Storage", icon=":material/payments:"),
    st.Page("pages/6_Backlog.py", title="Backlog", icon=":material/checklist:"),
    st.Page("pages/7_Governance_Actions.py", title="Governance Actions (Preview)", icon=":material/edit_note:"),
]
st.navigation(PAGES).run()
