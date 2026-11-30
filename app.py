"""
Application Streamlit - Projet Data Collection
3 sections : Scraper | Données brutes | Dashboard  (+ formulaires Kobo / Google Forms)
"""
import os
import re
import sqlite3
import time

import pandas as pd
import plotly.express as px
import requests
import streamlit as st
from bs4 import BeautifulSoup

# ============================ CONFIGURATION ============================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "data", "data.db")
RAW_FILES = {
    "Books to Scrape": os.path.join(BASE_DIR, "data", "raw", "books_raw.csv"),
    "Gaaraas Auto": os.path.join(BASE_DIR, "data", "raw", "gaaraas_raw.csv"),
}
KOBO_URL = "https://ee.kobotoolbox.org/x/OK2xJQTQ"
GOOGLE_FORM_URL = ("https://docs.google.com/forms/d/e/"
                   "1FAIpQLSdEwOWwIT18QYbksCO-9TnP_HvXhKYIWYZVtrmH5BvP61eEvQ/viewform?usp=header")
# ======================================================================

HEADERS = {"User-Agent": "Mozilla/5.0 (projet-examen-data-collection)"}
RATINGS = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}
GAARAAS_URL = "https://www.gaaraas.com/fr/users/dakar-auto?page={page}"

st.set_page_config(page_title="Data Collection", page_icon="📊", layout="wide")


# ----------------------------- SCRAPING ------------------------------
def scrape_books(n_pages, with_details, progress):
    base = "https://books.toscrape.com/catalogue/"
    rows = []
    for p in range(1, n_pages + 1):
        r = requests.get(f"{base}page-{p}.html", headers=HEADERS, timeout=20)
        if r.status_code != 200:
            break
        r.encoding = "utf-8"
        soup = BeautifulSoup(r.text, "html.parser")
        items = soup.select("article.product_pod")
        for it in items:
            link = it.h3.a["href"]
            row = {
                "titre": it.h3.a["title"],
                "prix": float(re.sub(r"[^\d.]", "", it.select_one(".price_color").text)),
                "disponibilite": it.select_one(".availability").text.strip(),
                "note": RATINGS.get(it.select_one("p.star-rating")["class"][1]),
                "nombre_produits": len(items),
            }
            if with_details:
                d = requests.get(base + link, headers=HEADERS, timeout=20)
                d.encoding = "utf-8"
                ds = BeautifulSoup(d.text, "html.parser")
                table = {tr.th.text: tr.td.text for tr in ds.select("table tr")}
                crumbs = ds.select("ul.breadcrumb li")
                desc = ds.select_one("#product_description ~ p")
                row.update({
                    "categorie": crumbs[2].text.strip() if len(crumbs) > 2 else None,
                    "description": desc.text.strip() if desc else None,
                    "tax": float(re.sub(r"[^\d.]", "", table.get("Tax", "0")) or 0),
                    "nombre_reviews": int(table.get("Number of reviews", 0)),
                })
            rows.append(row)
        progress.progress(p / n_pages, text=f"Page {p}/{n_pages}")
        time.sleep(0.2)
    return pd.DataFrame(rows)


def parse_gaaraas_card(text):
    """Analyse le texte d'une annonce, quel que soit son découpage en lignes."""
    flat = re.sub(r"\s+", " ", text).strip()
    num = lambda s: int(re.sub(r"\D", "", s)) if s and re.search(r"\d", s) else None

    annee = marque = modele = None
    m = re.search(r"\b((?:19|20)\d{2}) (\S+) (.+?) (?=Dakar|PRIX|CFA|$)", flat)
    if m:
        annee, marque, modele = int(m.group(1)), m.group(2), m.group(3).strip()
    else:  # annonce sans année
        m = re.match(r"(\S+) (.+?) (?=Dakar|PRIX|CFA|$)", flat)
        if m:
            marque, modele = m.group(1), m.group(2).strip()

    p = re.search(r"CFA\s*([\d ]+\d)", flat)
    k = re.search(r"([\d ]*\d) ?KM\b", flat, re.I)
    return {
        "marque": marque, "modele": modele, "annee": annee,
        "prix": num(p.group(1)) if p else None,
        "kilometrage": num(k.group(1)) if k else None,
        "boite": "Manuelle" if "Manuelle" in flat else ("Automatique" if "Automatique" in flat else None),
        "region": "Dakar" if "Dakar" in flat else None,
    }


def _selenium_driver():
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
    opts = Options()
    for a in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"):
        opts.add_argument(a)
    if os.path.exists("/usr/bin/chromium"):
        opts.binary_location = "/usr/bin/chromium"
    if os.path.exists("/usr/bin/chromedriver"):
        return webdriver.Chrome(service=Service("/usr/bin/chromedriver"), options=opts)
    return webdriver.Chrome(options=opts)


def scrape_gaaraas(n_pages, progress):
    """1) essaie requests + BeautifulSoup ; 2) sinon repli sur Selenium (page dynamique)."""
    rows, driver = [], None
    for p in range(1, n_pages + 1):
        texts = []
        if driver is None:
            r = requests.get(GAARAAS_URL.format(page=p), headers=HEADERS, timeout=20)
            if r.status_code == 200:
                soup = BeautifulSoup(r.text, "html.parser")
                texts = [c.get_text(" ") for c in soup.select("a.common-ad-card")]
        if not texts:  # repli Selenium
            from selenium.webdriver.common.by import By
            if driver is None:
                driver = _selenium_driver()
            driver.get(GAARAAS_URL.format(page=p))
            time.sleep(2)
            texts = [c.text for c in driver.find_elements(By.CSS_SELECTOR, "a.common-ad-card")]
        if not texts:
            break  # plus d'annonces : fin de la pagination
        rows += [parse_gaaraas_card(t) for t in texts]
        progress.progress(p / n_pages, text=f"Page {p}/{n_pages} — {len(rows)} annonces")
    if driver:
        driver.quit()
    return pd.DataFrame(rows)


# ------------------------------ DONNEES ------------------------------
@st.cache_data(show_spinner=False)
def load_table(table):
    with sqlite3.connect(DB_PATH) as con:
        return pd.read_sql(f"SELECT * FROM {table}", con)


def csv_bytes(df):
    return df.to_csv(index=False).encode("utf-8-sig")


# ------------------------------ NAVIGATION ---------------------------
if "page" not in st.session_state:
    st.session_state.page = "scraper"

st.title("📊 Projet Data Collection")
c1, c2, c3 = st.columns(3)
if c1.button("🕷️ Scraper des données", width="stretch"):
    st.session_state.page = "scraper"
if c2.button("⬇️ Données brutes (Web Scraper)", width="stretch"):
    st.session_state.page = "brut"
if c3.button("📈 Dashboard (données nettoyées)", width="stretch"):
    st.session_state.page = "dashboard"

with st.sidebar:
    st.header("📝 Évaluer l'application")
    st.link_button("Formulaire Kobo", KOBO_URL, width="stretch")
    st.link_button("Formulaire Google Forms", GOOGLE_FORM_URL, width="stretch")

st.divider()
page = st.session_state.page

# ------------------------------ 1. SCRAPER ---------------------------
if page == "scraper":
    st.subheader("Scraper plusieurs pages")
    source = st.selectbox("Source", ["Books to Scrape", "Gaaraas Auto"])
    if source == "Books to Scrape":
        n_pages = st.slider("Nombre de pages (20 livres par page)", 1, 50, 3)
        details = st.checkbox("Récupérer aussi catégorie, description, tax, reviews (plus lent)")
    else:
        n_pages = st.slider("Nombre de pages (max 100, le site s'arrête avant)", 1, 100, 3)
        details = False
    if st.button("Lancer le scraping", type="primary"):
        bar = st.progress(0.0, text="Démarrage...")
        try:
            df = (scrape_books(n_pages, details, bar) if source == "Books to Scrape"
                  else scrape_gaaraas(n_pages, bar))
            st.session_state.scraped = df
        except Exception as e:
            st.error(f"Erreur pendant le scraping : {e}")
    if "scraped" in st.session_state:
        df = st.session_state.scraped
        st.success(f"{len(df)} lignes collectées")
        st.dataframe(df, width="stretch")
        st.download_button("Télécharger en CSV", csv_bytes(df), "scraping.csv", "text/csv")

# ------------------------------ 2. BRUT ------------------------------
elif page == "brut":
    st.subheader("Télécharger les données brutes (Web Scraper, non nettoyées)")
    for name, path in RAW_FILES.items():
        with st.container(border=True):
            st.markdown(f"**{name}**")
            if os.path.exists(path):
                raw = pd.read_csv(path)
                st.caption(f"{len(raw)} lignes · {raw.shape[1]} colonnes")
                st.dataframe(raw.head(20), width="stretch")
                with open(path, "rb") as f:
                    st.download_button(f"Télécharger {os.path.basename(path)}", f.read(),
                                       os.path.basename(path), "text/csv", key=name)
            else:
                st.warning(f"Fichier introuvable : {path}")

# ------------------------------ 3. DASHBOARD -------------------------
else:
    st.subheader("Dashboard des données nettoyées (Selenium)")
    source = st.radio("Source", ["Books to Scrape", "Gaaraas Auto"], horizontal=True)
    if st.button("🔄 Recharger les données"):
        st.cache_data.clear()

    # ---------- BOOKS ----------
    if source == "Books to Scrape":
        df = load_table("books")
        f1, f2, f3 = st.columns(3)
        cats = f1.multiselect("Catégories", sorted(df.categorie.dropna().unique()))
        notes = f2.multiselect("Notes", [1, 2, 3, 4, 5])
        pmin, pmax = float(df.prix.min()), float(df.prix.max())
        prix = f3.slider("Prix (£)", pmin, pmax, (pmin, pmax))
        if cats:
            df = df[df.categorie.isin(cats)]
        if notes:
            df = df[df.note.isin(notes)]
        df = df[df.prix.between(*prix)]

        k = st.columns(4)
        k[0].metric("Livres", len(df))
        k[1].metric("Prix moyen", f"£{df.prix.mean():.2f}" if len(df) else "-")
        k[2].metric("Note moyenne", f"{df.note.mean():.2f} / 5" if len(df) else "-")
        k[3].metric("Catégories", df.categorie.nunique())

        chart = st.radio("Graphique", ["Distribution des prix", "Livres par catégorie",
                                       "Prix moyen par catégorie", "Répartition des notes",
                                       "Prix selon la note"], horizontal=True)
        if len(df):
            if chart == "Distribution des prix":
                fig = px.histogram(df, x="prix", nbins=30, labels={"prix": "Prix (£)"})
            elif chart == "Livres par catégorie":
                d = df.categorie.value_counts().head(15).reset_index()
                d.columns = ["categorie", "nombre"]
                fig = px.bar(d, x="categorie", y="nombre")
            elif chart == "Prix moyen par catégorie":
                d = df.groupby("categorie").prix.mean().sort_values(ascending=False).head(15).reset_index()
                fig = px.bar(d, x="categorie", y="prix", labels={"prix": "Prix moyen (£)"})
            elif chart == "Répartition des notes":
                d = df.note.value_counts().sort_index().reset_index()
                d.columns = ["note", "nombre"]
                fig = px.pie(d, names="note", values="nombre")
            else:
                fig = px.box(df, x="note", y="prix", labels={"prix": "Prix (£)"})
            st.plotly_chart(fig, width="stretch")
        else:
            st.info("Aucune donnée avec ces filtres.")

    # ---------- GAARAAS ----------
    else:
        df = load_table("gaaraas").dropna(subset=["marque", "annee", "prix"])
        f1, f2, f3, f4 = st.columns(4)
        marques = f1.multiselect("Marques", sorted(df.marque.unique()))
        boites = f2.multiselect("Boîte de vitesses", sorted(df.boite.dropna().unique()))
        amin, amax = int(df.annee.min()), int(df.annee.max())
        annees = f3.slider("Année", amin, amax, (amin, amax))
        pmax = int(df.prix.max())
        prix = f4.slider("Prix (CFA)", 0, pmax, (0, pmax), step=100000)
        if marques:
            df = df[df.marque.isin(marques)]
        if boites:
            df = df[df.boite.isin(boites)]
        df = df[df.annee.between(*annees) & df.prix.between(*prix)]

        k = st.columns(4)
        k[0].metric("Annonces", len(df))
        k[1].metric("Prix moyen", f"{df.prix.mean():,.0f} CFA".replace(",", " ") if len(df) else "-")
        k[2].metric("Prix médian", f"{df.prix.median():,.0f} CFA".replace(",", " ") if len(df) else "-")
        k[3].metric("Km moyen", f"{df.kilometrage.mean():,.0f} km".replace(",", " ")
                    if df.kilometrage.notna().any() else "-")

        chart = st.radio("Graphique", ["Top marques", "Prix moyen par marque", "Boîte de vitesses",
                                       "Annonces par année", "Prix selon l'année",
                                       "Prix selon le kilométrage"], horizontal=True)
        if len(df):
            if chart == "Top marques":
                d = df.marque.value_counts().head(15).reset_index()
                d.columns = ["marque", "annonces"]
                fig = px.bar(d, x="marque", y="annonces")
            elif chart == "Prix moyen par marque":
                d = df.groupby("marque").prix.mean().sort_values(ascending=False).head(15).reset_index()
                fig = px.bar(d, x="marque", y="prix", labels={"prix": "Prix moyen (CFA)"})
            elif chart == "Boîte de vitesses":
                fig = px.pie(df, names="boite")
            elif chart == "Annonces par année":
                d = df.annee.astype(int).value_counts().sort_index().reset_index()
                d.columns = ["annee", "annonces"]
                fig = px.bar(d, x="annee", y="annonces")
            elif chart == "Prix selon l'année":
                fig = px.scatter(df, x="annee", y="prix", color="boite", hover_data=["marque", "modele"])
            else:
                fig = px.scatter(df.dropna(subset=["kilometrage"]), x="kilometrage", y="prix",
                                 color="boite", hover_data=["marque", "modele", "annee"])
            st.plotly_chart(fig, width="stretch")
        else:
            st.info("Aucune donnée avec ces filtres.")

    with st.expander("Voir les données filtrées"):
        st.dataframe(df, width="stretch")
    st.download_button("⬇️ Télécharger les données filtrées (CSV)", csv_bytes(df),
                       "donnees_filtrees.csv", "text/csv")
