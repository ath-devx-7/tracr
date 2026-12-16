"""tracr dashboard. Start it from the project folder with: streamlit run app/main.py"""
import streamlit as st

st.set_page_config(page_title="tracr", layout="wide")
pages = [st.Page("views/queue.py", title="Queue", default=True), st.Page("views/case.py", title="Case"),
         st.Page("views/rings.py", title="Rings"), st.Page("views/account.py", title="Account"),
         st.Page("views/evaluation.py", title="Evaluation")]
st.navigation(pages).run()
