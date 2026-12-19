import os
import re
import sqlite3
import subprocess
from datetime import datetime

DB_HISTO_PATH = "histo.db"
FICHIER_SORTIE = "histo.txt"

# ======================= CONFIG =======================
DATE_BILAN = "16-12-2026"   # 0 = aujourd'hui | ou mets une date précise ex: "16-12-2026"
PAGE_CODE = 0               # 0 = toutes les pages | ou ex: "bmbj", "bmfr", "bmmg"
TOP_N = 100                 # Nombre d'artistes dans le classement des fidèles (0 = tous)
CHERCHER_ARTISTE = ""       # Nom ou ID pour voir ses dates exactes (ex: "dixon")
OUVRIR_BLOC_NOTES = 1       # 1 = ouvre histo.txt | 0 = console uniquement
# ======================================================

# Sécurité anti-oubli de guillemets
if isinstance(DATE_BILAN, int) and DATE_BILAN not in (0, 1):
    raise SystemExit(
        f"❌ Tu as oublié les guillemets autour de la date !\n"
        f"👉 Écris : DATE_BILAN = \"16-12-2026\" (avec les guillemets, et non {DATE_BILAN})."
    )


def _init_histo_tables(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS publications (
            artiste_id TEXT,
            nom TEXT,
            page_code TEXT,
            date_pub TEXT,
            heure_pub TEXT,
            contenu_id TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stars_evenements (
            page_code TEXT,
            date_jour TEXT,
            nb_posts INTEGER,
            heure_pub TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stars_participants (
            page_code TEXT,
            date_jour TEXT,
            artiste_id TEXT,
            nom TEXT
        )
    """)


def enregistrer_publication(artiste_id, nom, page_code, date_pub, contenu_id=""):
    heure_pub = datetime.now().strftime("%H:%M:%S")
    conn = sqlite3.connect(DB_HISTO_PATH, timeout=30)
    try:
        cur = conn.cursor()
        _init_histo_tables(cur)
        cols = [c[1] for c in cur.execute('PRAGMA table_info("publications")').fetchall()]
        if "contenu_id" in cols and "heure_pub" in cols:
            cur.execute(
                "INSERT INTO publications (artiste_id, nom, page_code, date_pub, heure_pub, contenu_id) VALUES (?, ?, ?, ?, ?, ?)",
                (artiste_id, nom, page_code, date_pub, heure_pub, contenu_id),
            )
        elif "heure_pub" in cols:
            cur.execute(
                "INSERT INTO publications (artiste_id, nom, page_code, date_pub, heure_pub) VALUES (?, ?, ?, ?, ?)",
                (artiste_id, nom, page_code, date_pub, heure_pub),
            )
        else:
            cur.execute(
                "INSERT INTO publications (artiste_id, nom, page_code, date_pub) VALUES (?, ?, ?, ?)",
                (artiste_id, nom, page_code, date_pub),
            )
        conn.commit()
    finally:
        conn.close()


def enregistrer_aime_ta_star(page_code, date_jour, nb_posts, participants):
    heure_pub = datetime.now().strftime("%H:%M:%S")
    conn = sqlite3.connect(DB_HISTO_PATH, timeout=30)
    try:
        cur = conn.cursor()
        _init_histo_tables(cur)
        cols_ev = [c[1] for c in cur.execute('PRAGMA table_info("stars_evenements")').fetchall()]

        existant = cur.execute(
            "SELECT nb_posts FROM stars_evenements WHERE page_code = ? AND date_jour = ?",
            (page_code, date_jour),
        ).fetchone()

        if existant:
            nouveau_nb = (existant[0] or 0) + int(nb_posts)
            if "heure_pub" in cols_ev:
                cur.execute(
                    "UPDATE stars_evenements SET nb_posts = ?, heure_pub = ? WHERE page_code = ? AND date_jour = ?",
                    (nouveau_nb, heure_pub, page_code, date_jour),
                )
            else:
                cur.execute(
                    "UPDATE stars_evenements SET nb_posts = ? WHERE page_code = ? AND date_jour = ?",
                    (nouveau_nb, page_code, date_jour),
                )
        else:
            if "heure_pub" in cols_ev:
                cur.execute(
                    "INSERT INTO stars_evenements (page_code, date_jour, nb_posts, heure_pub) VALUES (?, ?, ?, ?)",
                    (page_code, date_jour, int(nb_posts), heure_pub),
                )
            else:
                cur.execute(
                    "INSERT INTO stars_evenements (page_code, date_jour, nb_posts) VALUES (?, ?, ?)",
                    (page_code, date_jour, int(nb_posts)),
                )

        for art_id, nom in participants:
            deja = cur.execute(
                "SELECT 1 FROM stars_participants WHERE page_code = ? AND date_jour = ? AND artiste_id = ?",
                (page_code, date_jour, art_id),
            ).fetchone()
            if not deja:
                cur.execute(
                    "INSERT OR IGNORE INTO stars_participants (page_code, date_jour, artiste_id, nom) VALUES (?, ?, ?, ?)",
                    (page_code, date_jour, art_id, nom),
                )
        conn.commit()
    finally:
        conn.close()


def normaliser_date(val):
    """Transforme n'importe quel format (YYYY-MM-DD, D/M/Y, D-M-Y) en JJ-MM-AAAA."""
    if not val:
        return None
    s = str(val).strip().split()[0]
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%y", "%d/%m/%y"):
        try:
            return datetime.strptime(s, fmt).strftime("%d-%m-%Y")
        except ValueError:
            pass
    parts = re.split(r"[-/]", s)
    if len(parts) == 3:
        if len(parts[0]) == 4:
            y, m, d = parts
        else:
            d, m, y = parts
        if len(y) == 2:
            y = "20" + y
        try:
            return f"{int(d):02d}-{int(m):02d}-{int(y):04d}"
        except Exception:
            pass
    return s


def detecter_table_et_colonne_date(cur):
    """Trouve la bonne table de publications et sa colonne de date."""
    tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    table_cible = "publications" if "publications" in tables else next((t for t in tables if t not in ("sqlite_sequence", "stars_evenements", "stars_participants")), None)

    if not table_cible:
        return "publications", "date_pub", []

    cols = [c[1] for c in cur.execute(f'PRAGMA table_info("{table_cible}")').fetchall()]
    col_date = "date_pub" if "date_pub" in cols else next((c for c in ("date", "date_jour", "jour", "mois") if c in cols), cols[0])

    dates_brutes = [r[0] for r in cur.execute(f'SELECT DISTINCT "{col_date}" FROM "{table_cible}" WHERE "{col_date}" IS NOT NULL LIMIT 10').fetchall()]
    return table_cible, col_date, dates_brutes


def ouvrir_fichier(chemin):
    if not os.path.isfile(chemin):
        return
    try:
        subprocess.Popen(["notepad.exe", chemin])
    except Exception:
        if hasattr(os, "startfile"):
            os.startfile(chemin)


def main():
    if not os.path.isfile(DB_HISTO_PATH):
        raise SystemExit(f"❌ Base introuvable : '{DB_HISTO_PATH}'.")

    conn = sqlite3.connect(DB_HISTO_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    table_pub, col_date, echantillon_dates = detecter_table_et_colonne_date(cur)

    date_voulue_norm = normaliser_date(
        datetime.now().strftime("%d-%m-%Y")
        if DATE_BILAN in (0, None, "", "0")
        else str(DATE_BILAN).strip()
    )

    page_filtre = None if PAGE_CODE in (0, None, "", "0") else str(PAGE_CODE).strip()

    cols_table = [c[1] for c in cur.execute(f'PRAGMA table_info("{table_pub}")').fetchall()]
    col_art_id = "artiste_id" if "artiste_id" in cols_table else "id"
    col_nom = "nom" if "nom" in cols_table else col_art_id
    col_page = "page_code" if "page_code" in cols_table else "page"
    col_ct = "contenu_id" if "contenu_id" in cols_table else "''"

    rows_all = cur.execute(f"""
        SELECT rowid, "{col_art_id}" AS artiste_id, "{col_nom}" AS nom,
               "{col_page}" AS page_code, "{col_date}" AS date_brute, {col_ct} AS contenu_id
        FROM "{table_pub}"
    """).fetchall()

    pubs_du_jour = []
    dates_toutes = set()

    for r in rows_all:
        d_norm = normaliser_date(r["date_brute"])
        if d_norm:
            dates_toutes.add(d_norm)
            if d_norm == date_voulue_norm:
                if not page_filtre or r["page_code"].lower() == page_filtre.lower():
                    pubs_du_jour.append(r)

    tables_bd = [t[0] for t in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    stars_posts_par_page = {}
    stars_part_par_page = {}

    if "stars_evenements" in tables_bd:
        for r in cur.execute("SELECT page_code, date_jour, nb_posts FROM stars_evenements").fetchall():
            if normaliser_date(r["date_jour"]) == date_voulue_norm:
                p = r["page_code"]
                if not page_filtre or p.lower() == page_filtre.lower():
                    stars_posts_par_page[p] = stars_posts_par_page.get(p, 0) + r["nb_posts"]

    if "stars_participants" in tables_bd:
        for r in cur.execute("SELECT page_code, date_jour, artiste_id FROM stars_participants").fetchall():
            if normaliser_date(r["date_jour"]) == date_voulue_norm:
                p = r["page_code"]
                if not page_filtre or p.lower() == page_filtre.lower():
                    stars_part_par_page[p] = stars_part_par_page.get(p, 0) + 1

    pages_du_jour = sorted(set(r["page_code"] for r in pubs_du_jour) | set(stars_posts_par_page.keys()))
    titre_page = f"Page : '{page_filtre}'" if page_filtre else "Toutes les pages"

    rapport = [
        "========================================================================================",
        f"📊 BILAN QUOTIDIEN DU {date_voulue_norm} — {titre_page}",
        f"Table utilisée : '{table_pub}' (colonne date: '{col_date}')",
        "========================================================================================",
        f"{'Page':<10} | {'Posts Solo':^12} | {'Posts Stars':^13} | {'TOTAL POSTS':^13} | {'Artistes dans Stars':^20}",
        "----------------------------------------------------------------------------------------",
    ]

    total_solos = 0
    total_stars_posts = 0
    total_tous_posts = 0
    total_artistes_stars = 0

    for p in pages_du_jour:
        nb_solo = sum(1 for r in pubs_du_jour if r["page_code"] == p)
        nb_stars_p = stars_posts_par_page.get(p, 0)
        nb_stars_a = stars_part_par_page.get(p, 0)
        tot_p = nb_solo + nb_stars_p

        total_solos += nb_solo
        total_stars_posts += nb_stars_p
        total_tous_posts += tot_p
        total_artistes_stars += nb_stars_a

        rapport.append(
            f"{p:<10} | {nb_solo:^12} | {nb_stars_p:^13} | {tot_p:^13} | {nb_stars_a:^20}"
        )

    if not pages_du_jour:
        rapport.append(f"          Aucune publication trouvée pour le {date_voulue_norm}.")
        if dates_toutes:
            triees = sorted(dates_toutes, key=lambda x: datetime.strptime(x, "%d-%m-%Y"), reverse=True)
            rapport.append(f"          Dates trouvées dans {table_pub} : {', '.join(triees[:10])}")
        elif echantillon_dates:
            rapport.append(f"          Exemples de dates brutes en BD : {', '.join(str(d) for d in echantillon_dates[:5])}")

    rapport.append("----------------------------------------------------------------------------------------")
    rapport.append(
        f"{'TOTAL':<10} | {total_solos:^12} | {total_stars_posts:^13} | {total_tous_posts:^13} | {total_artistes_stars:^20}"
    )
    rapport.append("========================================================================================\n")

    if pubs_du_jour:
        rapport.append(f"📋 DÉTAIL DES {len(pubs_du_jour)} POST(S) DU {date_voulue_norm} :")
        for i, r in enumerate(pubs_du_jour, start=1):
            ct = f" ({r['contenu_id']})" if r["contenu_id"] else ""
            rapport.append(f"   {i:>2}. {r['nom']} ({r['artiste_id']}) [{r['page_code']}]{ct}")
        rapport.append("")

    texte_complet = "\n".join(rapport) + "\n"
    print(texte_complet)

    with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
        f.write(texte_complet)

    conn.close()

    if OUVRIR_BLOC_NOTES:
        ouvrir_fichier(FICHIER_SORTIE)


if __name__ == "__main__":
    main()