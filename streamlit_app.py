import threading

import streamlit as st

from close0.ui import Handler, ThreadingHTTPServer, current

st.set_page_config(page_title="Day-Zero Close", layout="wide", initial_sidebar_state="collapsed")


@st.cache_resource
def local_review_server():
    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    return http


st.markdown(
    '<style>header[data-testid="stHeader"]{display:none}.block-container{max-width:none;padding:0}iframe{border:0;height:100dvh}body{overflow:hidden}[data-testid=stAppViewContainer],[data-testid=stApp]{background:#f6f8f8}[data-testid=stVerticalBlock]{gap:0}</style>',
    unsafe_allow_html=True,
)
with st.sidebar:
    st.subheader("Run evidence")
    st.download_button("Download summary", (current() / "summary.json").read_bytes(), "summary.json")
    st.caption("Synthetic data, sandbox ledger")
url = f"http://127.0.0.1:{local_review_server().server_port}"
if hasattr(st, "iframe"):
    st.iframe(url, height=1000, alt="Day-Zero Close finance workspace")
else:
    import streamlit.components.v1 as components

    components.iframe(url, height=1000, scrolling=True)
