"""Página de Streamlit que abre la aplicación Raíces Familiares (alojada en Render).
Configure en Streamlit Cloud → Settings → Secrets:  APP_URL = "https://su-app.onrender.com"
"""
import requests
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="Raíces Familiares", page_icon="🌳", layout="wide")
url = str(st.secrets.get("APP_URL", "")).rstrip("/")
st.title("Raíces Familiares")
if not url:
    st.warning("Falta el secreto APP_URL con la dirección de la aplicación.")
    st.stop()

st.link_button("Abrir la aplicación en pantalla completa", url)
st.caption("Recomendado para instalarla en el celular o la computadora. Algunos navegadores bloquean el inicio de sesión dentro de esta vista.")
with st.expander("Estado del servidor"):
    if st.button("Comprobar"):
        try:
            with st.spinner("Despertando el servidor (puede tardar hasta un minuto)…"):
                ok = requests.get(url + "/api/health", timeout=90).ok
            st.success("En línea") if ok else st.error("El servidor respondió con error")
        except Exception as e:
            st.error(f"No se pudo conectar: {e}")
components.iframe(url, height=900, scrolling=True)
