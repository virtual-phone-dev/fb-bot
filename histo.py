import os
import sqlite3
import subprocess
from datetime import datetime

DB_HISTO_PATH = "histo.db"
FICHIER_SORTIE = "histo.txt"

# ======================= CONFIG =======================
DATE_BILAN = None           # None = aujourd'hui | ou date précise ex: "15-12-2026"
PAGE_CODE = None            # None = toutes les pages | ou ex: "bmbj", "bmfr", "bmmg"
TOP_N = 100                 # Nombre d'artistes dans le classement des fidèles
CHERCHER_ARTISTE = ""       # Nom ou ID pour voir ses dates exactes (ex: "dixon")
OUVRIR_BLOC_NOTES = 1       # 1 = ouvre histo.txt | 0 = console uniquement
# ======================================================


def init_db():
    conn = sqlite3.connect(DB_HISTO_PATH)
    cur = conn.cursor()

    # 1. Publications solo (vidéos / photos des artistes)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS publications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            artiste_id TEXT NOT NULL,
            nom TEXT NOT NULL,
            page_code TEXT NOT NULL,
            date_pub TEXT NOT NULL,
            heure_pub TEXT,
            contenu_id TEXT,
            UNIQUE(artiste_id, date_pub, contenu_id)
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pub_artiste ON publications(artiste_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pub_date ON publications(date_pub)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pub_page ON publications(page_code)")

    # 2. Événements Aime ta star (nombre de posts carrousels publiés par page et par jour)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stars_evenements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            page_code TEXT NOT NULL,
            date_jour TEXT NOT NULL,
            nb_posts INTEGER NOT NULL DEFAULT 0,
            heure_pub TEXT,
            UNIQUE(page_code, date_jour)
        )
    """)

    # 3. Artistes ayant participé à Aime ta star chaque jour
    cur.execute("""
        CREATE TABLE IF NOT EXISTS stars_participants (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            page_code TEXT NOT NULL,
            date_jour TEXT NOT NULL,
            artiste_id TEXT NOT NULL,
            nom TEXT,
            UNIQUE(page_code, date_jour, artiste_id)
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_stars_date ON stars_participants(date_jour)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_stars_page ON stars_participants(page_code)")

    conn.commit()
    conn.close()


def enregistrer_publication(artiste_id, nom, page_code, date_pub, contenu_id=None):
    """Appelé par robot-publier.py après chaque vidéo publiée."""
    init_db()
    conn = sqlite3.connect(DB_HISTO_PATH)
    cur = conn.cursor()
    heure_actuelle = datetime.now().strftime("%H:%M:%S")
    cur.execute("""
        INSERT OR IGNORE INTO publications (artiste_id, nom, page_code, date_pub, heure_pub, contenu_id)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (artiste_id, nom, page_code, date_pub, heure_actuelle, contenu_id or ""))
    conn.commit()
    conn.close()


def enregistrer_aime_ta_star(page_code, date_jour, nb_posts_carrousels, artistes_participants):
    """
    Appelé par aime-ta-stars.py :
    - artistes_participants : liste de tuples [(id, nom), ...] ou [id, ...]
    """
    init_db()
    conn = sqlite3.connect(DB_HISTO_PATH)
    cur = conn.cursor()
    heure_actuelle = datetime.now().strftime("%H:%M:%S")

    cur.execute("""
        INSERT INTO stars_evenements (page_code, date_jour, nb_posts, heure_pub)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(page_code, date_jour) DO UPDATE SET
            nb_posts = nb_posts + excluded.nb_posts,
            heure_pub = excluded.heure_pub
    """, (page_code, date_jour, nb_posts_carrousels, heure_actuelle))

    for item in artistes_participants:
        if isinstance(item, (list, tuple)):
            art_id, art_nom = item[0], item[1]
        else:
            art_id, art_nom = str(item), str(item)

        cur.execute("""
            INSERT OR IGNORE INTO stars_participants (page_code, date_jour, artiste_id, nom)
            VALUES (?, ?, ?, ?)
        """, (page_code, date_jour, art_id, art_nom))

    conn.commit()
    conn.close()


def ouvrir_fichier(chemin):
    if not os.path.isfile(chemin):
        return
    try:
        subprocess.Popen(["notepad.exe", chemin])
    except Exception:
        if hasattr(os, "startfile"):
            os.startfile(chemin)


def main():
    init_db()
    date_du_jour = DATE_BILAN or datetime.now().strftime("%d-%m-%Y")

    conn = sqlite3.connect(DB_HISTO_PATH)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Cas 1 : Recherche d'un artiste en particulier
    if CHERCHER_ARTISTE.strip():
        cle = CHERCHER_ARTISTE.strip().lower()
        slug = cle.replace(" ", "-")

        lignes_art = cur.execute("""
            SELECT nom, page_code, date_pub, heure_pub, contenu_id
            FROM publications
            WHERE LOWER(artiste_id) = ? OR LOWER(nom) = ?
            ORDER BY rowid DESC
        """, (slug, cle)).fetchall()

        stars_art = cur.execute("""
            SELECT date_jour, page_code FROM stars_participants
            WHERE LOWER(artiste_id) = ? OR LOWER(nom) = ?
            ORDER BY date_jour DESC
        """, (slug, cle)).fetchall()

        if not lignes_art and not stars_art:
            conn.close()
            print(f"ℹ️ Aucun historique trouvé pour '{CHERCHER_ARTISTE}'.")
            return

        nom_aff = (lignes_art[0]["nom"] if lignes_art else stars_art[0]["artiste_id"])
        rapport = [
            f"👤 HISTORIQUE DE : {nom_aff} ({slug})",
            f"🎬 Publications solos : {len(lignes_art)} post(s)",
            f"⭐ Passages dans Aime ta star : {len(stars_art)} fois\n",
            "📅 Détail des publications solo :",
        ]
        for r in lignes_art:
            ct = f" ({r['contenu_id']})" if r["contenu_id"] else ""
            rapport.append(f"   - {r['date_pub']} à {r['heure_pub']} [{r['page_code']}]{ct}")

        if stars_art:
            rapport.append("\n⭐ Détail Aime ta star :")
            for s in stars_art:
                rapport.append(f"   - {s['date_jour']} [{s['page_code']}]")

        texte = "\n".join(rapport) + "\n"
        print(texte)
        with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
            f.write(texte)
        conn.close()
        if OUVRIR_BLOC_NOTES:
            ouvrir_fichier(FICHIER_SORTIE)
        return

    # Cas 2 : Tableau Quotidien par page + Total Réseau
    # Récupère toutes les pages qui ont eu une activité ce jour-là
    pages_actives = set()
    rows_solo = cur.execute("""
        SELECT page_code, COUNT(id) AS nb_solo, COUNT(DISTINCT artiste_id) AS nb_art_solo
        FROM publications
        WHERE date_pub = ?
        GROUP BY page_code
    """, (date_du_jour,)).fetchall()
    solo_par_page = {r["page_code"]: (r["nb_solo"], r["nb_art_solo"]) for r in rows_solo}
    pages_actives.update(solo_par_page.keys())

    rows_stars_ev = cur.execute("""
        SELECT page_code, nb_posts FROM stars_evenements WHERE date_jour = ?
    """, (date_du_jour,)).fetchall()
    stars_posts_par_page = {r["page_code"]: r["nb_posts"] for r in rows_stars_ev}
    pages_actives.update(stars_posts_par_page.keys())

    rows_stars_part = cur.execute("""
        SELECT page_code, COUNT(DISTINCT artiste_id) AS nb_part
        FROM stars_participants
        WHERE date_jour = ?
        GROUP BY page_code
    """, (date_du_jour,)).fetchall()
    stars_part_par_page = {r["page_code"]: r["nb_part"] for r in rows_stars_part}
    pages_actives.update(stars_part_par_page.keys())

    if PAGE_CODE:
        pages_a_afficher = [PAGE_CODE]
    else:
        pages_a_afficher = sorted(pages_actives)

    rapport = [
        "========================================================================================",
        f"📊 BILAN QUOTIDIEN DU {date_du_jour} — POSTS & AIME TA STAR",
        "========================================================================================",
        f"{'Page':<10} | {'Posts Solo':^12} | {'Posts Stars':^13} | {'TOTAL POSTS':^13} | {'Artistes dans Stars':^20}",
        "----------------------------------------------------------------------------------------",
    ]

    total_solos = 0
    total_stars_posts = 0
    total_tous_posts = 0
    total_artistes_stars = 0

    for p in pages_a_afficher:
        p_solo, _ = solo_par_page.get(p, (0, 0))
        p_stars_post = stars_posts_par_page.get(p, 0)
        p_stars_art = stars_part_par_page.get(p, 0)
        total_p = p_solo + p_stars_post

        total_solos += p_solo
        total_stars_posts += p_stars_post
        total_tous_posts += total_p
        total_artistes_stars += p_stars_art

        rapport.append(
            f"{p:<10} | {p_solo:^12} | {p_stars_post:^13} | {total_p:^13} | {p_stars_art:^20}"
        )

    if not pages_a_afficher:
        rapport.append("          Aucune publication enregistrée pour cette date.")

    rapport.append("----------------------------------------------------------------------------------------")
    rapport.append(
        f"{'TOTAL':<10} | {total_solos:^12} | {total_stars_posts:^13} | {total_tous_posts:^13} | {total_artistes_stars:^20}"
    )
    rapport.append("========================================================================================\n")

    # Cas 3 : Classement général des fidèles (Top fidèles)
    filtre_sql = "WHERE page_code = ?" if PAGE_CODE else ""
    params_sql = (PAGE_CODE,) if PAGE_CODE else ()
    top_fideles = cur.execute(f"""
        SELECT artiste_id, nom, page_code, COUNT(DISTINCT date_pub) AS nb_jours, MAX(date_pub) AS dernier
        FROM publications
        {filtre_sql}
        GROUP BY artiste_id
        ORDER BY nb_jours DESC, nom ASC
        LIMIT {TOP_N}
    """, params_sql).fetchall()

    if top_fideles:
        rapport.append(f"🏆 TOP {len(top_fideles)} ARTISTES LES PLUS PUBLIÉS (JOURS DISTINCTS) :")
        for i, a in enumerate(top_fideles, start=1):
            rapport.append(f"   {i:>3}. {a['nom']:<25} ({a['artiste_id']}) [{a['page_code']}] : {a['nb_jours']} jour(s) — dernier: {a['dernier']}")

    texte_complet = "\n".join(rapport) + "\n"
    print(texte_complet)

    with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
        f.write(texte_complet)

    conn.close()

    if OUVRIR_BLOC_NOTES:
        ouvrir_fichier(FICHIER_SORTIE)


if __name__ == "__main__":
    main()