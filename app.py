"""Streamlit UI for Pitch to the AI Sharks.

Run:  streamlit run app.py
Needs GROQ_API_KEY in the environment / .env (free Groq key).
"""
import os

import streamlit as st

# On Streamlit Cloud there is no .env; copy keys from st.secrets into the
# environment BEFORE importing panel (it reads GROQ_MODEL at import time).
for _k in ("GROQ_API_KEY", "GROQ_MODEL", "CEREBRAS_API_KEY"):
    try:
        if _k in st.secrets and not os.getenv(_k):
            os.environ[_k] = str(st.secrets[_k])
    except Exception:  # no secrets file locally: fall back to .env
        pass

from guardrails import validate_pitch
from panel import QuotaExhaustedError, run_panel
from sharks import (MAX_SHARKS, add_custom_shark, all_sharks, load_custom_sharks,
                    remove_custom_shark)

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "sample_pitch.txt"), "r", encoding="utf-8") as f:
    SAMPLE = f.read()

st.set_page_config(page_title="Pitch to the AI Sharks", page_icon="🦈", layout="centered")
# The "Press Enter to submit form" hint overlaps typed text in the narrow sidebar.
st.markdown(
    "<style>[data-testid='InputInstructions'] {display: none;}</style>",
    unsafe_allow_html=True,
)

st.title("🦈 Pitch to the AI Sharks")
st.caption("Pitch your startup to a panel of AI investors. They judge it, argue, and make offers.")
custom_names: set[str] = {s.name for s in load_custom_sharks()}

with st.sidebar:
    st.subheader("The panel")
    for s in all_sharks():
        left, right = st.columns([5, 1])
        left.markdown(f"**{s.name}** — {s.title}")
        if s.name in custom_names and right.button("✕", key=f"rm_{s.name}", help=f"Remove {s.name}"):
            remove_custom_shark(s.name)
            st.rerun()

    with st.expander("➕ Add a shark"):
        with st.form("add_shark", clear_on_submit=True):
            new_name = st.text_input("Name", placeholder="e.g. Meera")
            new_title = st.text_input("Title", placeholder="e.g. The Impact Shark")
            new_persona = st.text_area(
                "Persona", max_chars=600,
                placeholder="e.g. Judges startups on social and environmental impact. Warm but demanding; asks for proof of real-world results.")
            if st.form_submit_button("Add to panel"):
                try:
                    add_custom_shark(new_name, new_title, new_persona)
                    st.rerun()
                except ValueError as err:
                    st.error(str(err))

pitch = st.text_area("Your pitch", value=SAMPLE, height=240)

if st.button("Face the Sharks 🦈", type="primary"):
    ok, reason = validate_pitch(pitch)
    if not ok:
        st.warning(f"⚠️ {reason}")
        st.stop()
    with st.spinner("The panel is deliberating…"):
        try:
            result = run_panel(pitch, all_sharks())
        except QuotaExhaustedError as e:
            st.warning(f"⏳ {e} Your pitch is still saved above.")
            st.stop()
        except Exception as e:  # Streamlit Cloud redacts errors; show the real one
            st.error(f"{type(e).__name__}: {e}")
            st.caption(f"Model in use: {os.getenv('GROQ_MODEL', 'openai/gpt-oss-120b')}")
            st.stop()

    st.subheader("The verdicts")
    for v in result["final"]:
        invest = v.stance.upper().startswith("INVEST")
        with st.container(border=True):
            st.markdown(f"### {'💰' if invest else '🚫'} {v.shark} — {'INVEST' if invest else 'PASS'}")
            if v.offer:
                st.markdown(f"**Offer:** {v.offer}")
            st.write(v.reasoning)

    st.divider()
    st.markdown("### 🎤 The Host")
    st.info(result["summary"])
