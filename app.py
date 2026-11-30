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
DB_PATHS = [os.path.join(BASE_DIR, "data", "data.db"), os.path.join(BASE_DIR, "data", "motos.db")]
RAW_FILES = {
    "Books to Scrape": os.path.join(BASE_DIR, "data", "raw", "books_raw.csv"),
    "Gaaraas Auto": os.path.join(BASE_DIR, "data", "raw", "gaaraas_raw.csv"),
    "Dakar-Auto Motos": os.path.join(BASE_DIR, "data", "raw", "motos_raw.csv"),
}
KOBO_URL = "https://ee.kobotoolbox.org/x/OK2xJQTQ"
GOOGLE_FORM_URL = ("https://docs.google.com/forms/d/e/"
                   "1FAIpQLSdEwOWwIT18QYbksCO-9TnP_HvXhKYIWYZVtrmH5BvP61eEvQ/viewform?usp=header")
# ======================================================================

HEADERS = {"User-Agent": "Mozilla/5.0 (projet-examen-data-collection)"}
RATINGS = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}
GAARAAS_URL = "https://www.gaaraas.com/fr/users/dakar-auto?page={page}"
MOTOS_URL = "https://dakar-auto.com/senegal/motos-and-scooters-3?&page={page}"
SOURCES = ["Books to Scrape", "Gaaraas Auto", "Dakar-Auto Motos"]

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



# ---- Dakar-Auto Motos & Scooters ----
def parse_moto_text(flat, url="", titre=""):
    """flat = texte de la carte, espaces réduits. url = lien de l'annonce."""
    flat = re.sub(r"\s+", " ", flat).strip()
    # état / catégorie / marque (slug) / ref viennent de l'URL
    m = re.search(r"/motos-and-scooters/(occasion|neuf)/([^/]+)/([^/]+)/[^/]+/annonce-(\d+)", url)
    etat, categorie, marque_slug, ref = (m.group(1), m.group(2), m.group(3), m.group(4)) if m else (None,)*4
    prix = re.search(r"(?<!\d)(\d{1,3}(?: \d{3})*)\s*F\s*CFA", flat)
    loc = re.search(r"F\s*CFA\s+(.+?)\s+Ref\.", flat)
    km = re.search(r"Ref\.\s*\d+\s+([\d ]*\d)\s*km", flat, re.I)
    pub = re.search(r"Passée,?\s*(il y a .+?)(?=\s+Par\s|\s*$)", flat)
    vend = re.search(r"\bPar\s+(.+?)(?=\s+Appeler|\s*$)", flat)
    if not ref:
        r2 = re.search(r"Ref\.\s*(\d+)", flat); ref = r2.group(1) if r2 else None
    return {
        "titre": titre, "etat": etat, "categorie": categorie, "marque_slug": marque_slug,
        "prix": (prix.group(1) + " F CFA") if prix else None,
        "localisation": loc.group(1) if loc else None,
        "ref": ref,
        "kilometrage": (km.group(1) + " km") if km else None,
        "publication": pub.group(1) if pub else None,
        "proprietaire": vend.group(1) if vend else None,
        "url": url,
    }

def clean_moto_row(r):
    r = {k: (None if pd.isna(v) else v) for k, v in r.items()}   # NaN -> None
    num = lambda s: int(re.sub(r"\D", "", str(s))) if s is not None and re.search(r"\d", str(s)) else None
    titre = (r.get("titre") or "").strip()
    ym = re.search(r"\b((?:19|20)\d{2})\b\s*$", titre)
    annee = int(ym.group(1)) if ym else None
    base = titre[:ym.start()].strip() if ym else titre
    slug = (r.get("marque_slug") or "").replace("-", " ")
    if slug and base.lower().startswith(slug.lower()):
        marque, modele = base[:len(slug)], base[len(slug):].strip()
    else:
        parts = base.split(" ", 1); marque = parts[0] if parts else None; modele = parts[1] if len(parts) > 1 else None
    loc = [p.strip() for p in str(r.get("localisation") or "").split(",")]
    quartier = loc[0] if loc and loc[0] else None
    ville = loc[-1] if len(loc) > 1 else None
    pub = str(r.get("publication") or "")
    pm = re.search(r"(\d+)\s*(jour|semaine|mois|ann)", pub)
    mult = {"jour": 1/30, "semaine": 0.25, "mois": 1, "ann": 12}
    anc = round(int(pm.group(1)) * mult[pm.group(2)], 1) if pm else None
    cap = lambda s: s.capitalize() if isinstance(s, str) else s
    return {
        "ref": num(r.get("ref")), "marque": marque, "modele": modele, "annee": annee,
        "etat": cap(r.get("etat")), "categorie": cap(r.get("categorie")),
        "prix": num(r.get("prix")), "kilometrage": num(r.get("kilometrage")),
        "quartier": quartier, "ville": ville, "publication": pub or None,
        "anciennete_mois": anc, "proprietaire": r.get("proprietaire"),
        "image_url": r.get("image"), "url": r.get("url"),
    }


def scrape_motos(n_pages, progress):
    rows = []
    for p in range(1, n_pages + 1):
        r = requests.get(MOTOS_URL.format(page=p), headers=HEADERS, timeout=20)
        if r.status_code != 200:
            break
        soup = BeautifulSoup(r.text, "html.parser")
        links = soup.select("h2 a[href*='/annonce-']")
        if not links:
            break  # fin de la pagination
        for a in links:
            card = a.find_parent(lambda t: "Ref." in t.get_text())
            if card is None:
                continue
            row = parse_moto_text(card.get_text(" "), a["href"], a.get_text(strip=True))
            img = card.select_one("img")
            row["image"] = (img.get("src") or img.get("data-src")) if img else None
            rows.append(row)
        progress.progress(p / n_pages, text=f"Page {p}/{n_pages} — {len(rows)} annonces")
        time.sleep(0.2)
    return pd.DataFrame(rows)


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
def load_table(*tables):
    """Cherche la première table existante (et non vide) dans data.db puis motos.db."""
    for table in tables:
        for path in DB_PATHS:
            if os.path.exists(path):
                with sqlite3.connect(path) as con:
                    has = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                      (table,)).fetchone()
                    if has:
                        df = pd.read_sql(f"SELECT * FROM {table}", con)
                        if len(df):
                            return df
    return None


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
    source = st.selectbox("Source", SOURCES)
    if source == "Books to Scrape":
        n_pages = st.slider("Nombre de pages (20 livres par page)", 1, 50, 3)
        details = st.checkbox("Récupérer aussi catégorie, description, tax, reviews (plus lent)")
    else:
        n_pages = st.slider("Nombre de pages (max 100, le site s'arrête avant)", 1, 100, 3)
        details = False
    if st.button("Lancer le scraping", type="primary"):
        bar = st.progress(0.0, text="Démarrage...")
        try:
            if source == "Books to Scrape":
                df = scrape_books(n_pages, details, bar)
            elif source == "Gaaraas Auto":
                df = scrape_gaaraas(n_pages, bar)
            else:
                df = pd.DataFrame([clean_moto_row(r) for r in scrape_motos(n_pages, bar).to_dict("records")])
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
    source = st.radio("Source", SOURCES, horizontal=True)
    if st.button("🔄 Recharger les données"):
        st.cache_data.clear()

    # ---------- BOOKS ----------
    if source == "Books to Scrape":
        df = load_table("books")
        if df is None:
            st.error("Table books introuvable dans data/data.db"); st.stop()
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
    elif source == "Gaaraas Auto":
        df = load_table("gaaraas")
        if df is None:
            st.error("Table gaaraas introuvable dans data/data.db"); st.stop()
        df = df.dropna(subset=["marque", "annee", "prix"])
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

    # ---------- MOTOS (table "motos" ou "dakar_auto") ----------
    else:
        df = load_table("motos", "dakar_auto")
        if df is None:
            st.info("Aucune table `motos` / `dakar_auto` dans la base.")
            st.stop()
        has = lambda c: c in df.columns and df[c].notna().any()
        # Harmoniser la casse des marques (ex. Bmw / BMW)
        canon = df.groupby(df.marque.str.lower()).marque.agg(lambda x: x.value_counts().idxmax())
        df["marque"] = df.marque.str.lower().map(canon)
        if has("region") and not has("ville"):
            df = df.rename(columns={"region": "ville"})
        st.caption("Les annonces dont l'année ou le prix n'est pas renseigné sont conservées "
                   "et simplement ignorées dans les graphiques qui en ont besoin.")

        f1, f2, f3 = st.columns(3)
        marques = f1.multiselect("Marques", sorted(df.marque.dropna().unique()))
        villes = f2.multiselect("Ville / région", sorted(df.ville.dropna().unique())) if has("ville") else []
        etats = f3.multiselect("État", sorted(df.etat.dropna().unique())) if has("etat") else []
        f4, f5 = st.columns(2)
        pmax = int(df.prix.max())
        prix = f4.slider("Prix (CFA)", 0, pmax, (0, pmax), step=50000)
        ann = df.annee.dropna()
        annees = None
        if len(ann):
            amin, amax = int(ann.min()), int(ann.max())
            annees = f5.slider("Année", amin, amax, (amin, amax))
        if marques:
            df = df[df.marque.isin(marques)]
        if villes:
            df = df[df.ville.isin(villes)]
        if etats:
            df = df[df.etat.isin(etats)]
        df = df[df.prix.between(*prix) | df.prix.isna()]
        if annees:
            df = df[df.annee.between(*annees) | df.annee.isna()]

        k = st.columns(4)
        k[0].metric("Annonces", len(df))
        k[1].metric("Prix moyen", f"{df.prix.mean():,.0f} CFA".replace(",", " ") if df.prix.notna().any() else "-")
        k[2].metric("Prix médian", f"{df.prix.median():,.0f} CFA".replace(",", " ") if df.prix.notna().any() else "-")
        k[3].metric("Marques", df.marque.nunique())

        charts = ["Top marques", "Prix moyen par marque", "Prix selon l'année", "Prix selon le kilométrage"]
        if has("ville"):
            charts.append("Annonces par ville")
        if has("etat"):
            charts.insert(2, "Neuf / Occasion")
        if has("categorie"):
            charts.insert(2, "Motos / Scooters")
        chart = st.radio("Graphique", charts, horizontal=True)
        if len(df):
            if chart == "Top marques":
                d = df.marque.value_counts().head(15).reset_index(); d.columns = ["marque", "annonces"]
                fig = px.bar(d, x="marque", y="annonces")
            elif chart == "Prix moyen par marque":
                d = df.dropna(subset=["prix"]).groupby("marque").prix.mean().sort_values(ascending=False).head(15).reset_index()
                fig = px.bar(d, x="marque", y="prix", labels={"prix": "Prix moyen (CFA)"})
            elif chart == "Neuf / Occasion":
                fig = px.pie(df, names="etat")
            elif chart == "Motos / Scooters":
                fig = px.pie(df, names="categorie")
            elif chart == "Annonces par ville":
                d = df.ville.value_counts().head(15).reset_index(); d.columns = ["ville", "annonces"]
                fig = px.bar(d, x="ville", y="annonces")
            elif chart == "Prix selon l'année":
                fig = px.scatter(df.dropna(subset=["annee", "prix"]), x="annee", y="prix",
                                 hover_data=["marque", "modele"])
            else:
                fig = px.scatter(df.dropna(subset=["kilometrage", "prix"]), x="kilometrage", y="prix",
                                 hover_data=["marque", "modele"])
            st.plotly_chart(fig, width="stretch")

            if has("image_url"):
                with st.expander("🖼️ Galerie d'annonces (8 premières)"):
                    gal = df.dropna(subset=["image_url", "prix"]).head(8)
                    cols = st.columns(4)
                    for i, (_, r) in enumerate(gal.iterrows()):
                        with cols[i % 4]:
                            st.image(r.image_url, caption=f"{r.marque} {r.modele} — {int(r.prix):,} CFA".replace(",", " "))
        else:
            st.info("Aucune donnée avec ces filtres.")

    with st.expander("Voir les données filtrées"):
        st.dataframe(df, width="stretch")
    st.download_button("⬇️ Télécharger les données filtrées (CSV)", csv_bytes(df),
                       "donnees_filtrees.csv", "text/csv")
