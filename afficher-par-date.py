import os
import re
import sqlite3
import subprocess
from datetime import datetime

DB_PATH = "bm.db"
DOSSIER_SORTIES = "sorties_chef"
FICHIER_PAGES_PARALLELE = "liste-pages-mode-parallele.txt"
FICHIER_SORTIE = "afficher-par-date.txt"   # précédé du code page : {page}-afficher-par-date.txt

# ======================= CONFIG =======================
# toutes_pages :
#   1 = pages actives (= 1) dans liste-pages-mode-parallele.txt
#   2 = toutes les pages de bm.db
#   0 = uniquement page_code ci-dessous
toutes_pages = 1
page_code = "bmga"              # page à vérifier si toutes_pages = 0

date_du_jour = 1                # 1 = date d'aujourd'hui | 0 = utilise date_recherchee ci-dessous
date_recherchee = "19-12-2026"  # date exacte dans la colonne 'mois' (format JJ-MM-AAAA)
afficher_date_recente = 1       # 1 = si 0 résultat aujourd'hui, affiche la date la plus récente de la page | 0 = comportement normal

ancien = 2                      # 1 = artiste fidèle sérieux (ancien) | 0 = nouveaux | 2 = tous (anciens + nouveaux)

ouvrir_fichier = 1              # 1 = ouvre dans Bloc-notes Windows | 0 = console uniquement
ouvrir_si_vide = 0              # (avec toutes_pages > 0) 1 = ouvre aussi les pages avec 0 résultat | 0 = seulement si > 0
# ======================================================

if toutes_pages not in (0, 1, 2):
    raise SystemExit("❌ 'toutes_pages' doit valoir 0, 1 ou 2.")
if date_du_jour not in (0, 1):
    raise SystemExit("❌ 'date_du_jour' doit valoir 1 ou 0.")
if afficher_date_recente not in (0, 1):
    raise SystemExit("❌ 'afficher_date_recente' doit valoir 1 ou 0.")
if ancien not in (0, 1, 2):
    raise SystemExit("❌ 'ancien' doit valoir 1 (anciens), 0 (nouveaux) ou 2 (tous).")
if ouvrir_fichier not in (0, 1):
    raise SystemExit("❌ 'ouvrir_fichier' doit valoir 1 ou 0.")
if ouvrir_si_vide not in (0, 1):
    raise SystemExit("❌ 'ouvrir_si_vide' doit valoir 1 ou 0.")


def cle_tri_date(d):
    """Trie les dates JJ-MM-AAAA chronologiquement (et non alphabétiquement)."""
    s = (d or "").strip()
    m = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$", s)
    if m:
        return (1, int(m.group(3)), int(m.group(2)), int(m.group(1)), s)
    m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$", s)
    if m:
        return (1, int(m.group(1)), int(m.group(2)), int(m.group(3)), s)
    m = re.match(r"^(\d{1,2})[-/](\d{4})$", s)
    if m:
        return (1, int(m.group(2)), int(m.group(1)), 0, s)
    return (0, 0, 0, 0, s)


def lire_pages_actives(chemin):
    if not os.path.isfile(chemin):
        return None
    pages = []
    vues = set()
    with open(chemin, "r", encoding="utf-8-sig", errors="replace") as f:
        for raw in f:
            l = raw.strip()
            if not l or l.startswith("#"):
                continue
            m = re.match(r"^([a-z0-9_-]+)\s*=\s*([01])\s*$", l, re.IGNORECASE)
            if m:
                pg = m.group(1).strip()
                actif = int(m.group(2))
                if actif == 1 and pg.lower() not in vues:
                    vues.add(pg.lower())
                    pages.append(pg)
            else:
                pg = l.split()[0].strip()
                if pg and pg.lower() not in vues:
                    vues.add(pg.lower())
                    pages.append(pg)
    return pages


def ouvrir_bloc_notes(chemin):
    try:
        subprocess.Popen(["notepad.exe", chemin])
    except Exception:
        if hasattr(os, "startfile"):
            os.startfile(chemin)


os.makedirs(DOSSIER_SORTIES, exist_ok=True)

date_cible = datetime.now().strftime("%d-%m-%Y") if date_du_jour == 1 else date_recherchee.strip()

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

pages_bd = [r[0] for r in cur.execute("SELECT page_code FROM pages").fetchall()]
map_pages_bd = {p.lower(): p for p in pages_bd}

if toutes_pages == 1:
    pages_fichier = lire_pages_actives(FICHIER_PAGES_PARALLELE)
    if pages_fichier is None:
        print(f"⚠️ Fichier '{FICHIER_PAGES_PARALLELE}' introuvable -> utilisation de toutes les pages de {DB_PATH}.")
        pages_a_traiter = pages_bd
    else:
        if not pages_fichier:
            conn.close()
            raise SystemExit(f"ℹ️ Aucune page activée (= 1) dans '{FICHIER_PAGES_PARALLELE}'.")
        pages_a_traiter = []
        for p in pages_fichier:
            if p.lower() in map_pages_bd:
                pages_a_traiter.append(map_pages_bd[p.lower()])
            else:
                print(f"⚠️ Page '{p}' (dans {FICHIER_PAGES_PARALLELE}) absente de la table pages -> ignorée.")
        if not pages_a_traiter:
            conn.close()
            raise SystemExit(f"❌ Aucune page valide trouvée dans '{FICHIER_PAGES_PARALLELE}'.")
elif toutes_pages == 2:
    pages_a_traiter = pages_bd
    if not pages_a_traiter:
        conn.close()
        raise SystemExit("❌ Aucune page trouvée dans la table pages.")
else:
    if page_code.lower() not in map_pages_bd:
        conn.close()
        raise SystemExit(f"❌ La page '{page_code}' n'existe pas dans la table pages.")
    pages_a_traiter = [map_pages_bd[page_code.lower()]]

if ancien == 1:
    cond_ancien = "AND a.ancien = 1"
    label_filtre = "anciens (ancien=1)"
elif ancien == 0:
    cond_ancien = "AND a.ancien = 0"
    label_filtre = "nouveaux (ancien=0)"
else:
    cond_ancien = ""
    label_filtre = "tous (anciens + nouveaux)"

mode_date_lbl = "date du jour" if date_du_jour == 1 else "date choisie"
print(f"📅 Date : {date_cible} ({mode_date_lbl}) | Date récente auto : {afficher_date_recente} | Filtre : {label_filtre} | Pages : {', '.join(pages_a_traiter)}")
print(f"📁 Dossier de sortie : {DOSSIER_SORTIES}\n")

fichiers_a_ouvrir = []

for pg in pages_a_traiter:
    date_affichee = date_cible
    info_bascule = ""

    resultats = cur.execute(f"""
        SELECT a.id, a.nom, a.surnom, a.lien_fb, COALESCE(a.ancien, 0) AS est_ancien, COUNT(c.id) AS nb_contenus
        FROM artistes a
        LEFT JOIN contenus c ON c.artiste_id = a.id
        WHERE a.page_code = ?
          AND TRIM(COALESCE(a.mois, '')) = ?
          {cond_ancien}
        GROUP BY a.id, a.nom, a.surnom, a.lien_fb, a.ancien
        ORDER BY a.nom ASC
    """, (pg, date_affichee)).fetchall()

    if afficher_date_recente == 1 and date_du_jour == 1 and not resultats:
        dates_filtre = cur.execute(f"""
            SELECT DISTINCT TRIM(a.mois) AS d
            FROM artistes a
            WHERE a.page_code = ?
              AND TRIM(COALESCE(a.mois, '')) != ''
              {cond_ancien}
        """, (pg,)).fetchall()
        if dates_filtre:
            date_affichee = max((r[0] for r in dates_filtre), key=cle_tri_date)
            info_bascule = f" [date récente, 0 le {date_cible}]"
            resultats = cur.execute(f"""
                SELECT a.id, a.nom, a.surnom, a.lien_fb, COALESCE(a.ancien, 0) AS est_ancien, COUNT(c.id) AS nb_contenus
                FROM artistes a
                LEFT JOIN contenus c ON c.artiste_id = a.id
                WHERE a.page_code = ?
                  AND TRIM(COALESCE(a.mois, '')) = ?
                  {cond_ancien}
                GROUP BY a.id, a.nom, a.surnom, a.lien_fb, a.ancien
                ORDER BY a.nom ASC
            """, (pg, date_affichee)).fetchall()

    # 10 dernières dates récentes sur la page (TOUT : anciens + nouveaux)
    dates_brutes = cur.execute("""
        SELECT TRIM(a.mois) AS d,
               COUNT(*) AS nb_total,
               SUM(CASE WHEN COALESCE(a.ancien, 0) = 1 THEN 1 ELSE 0 END) AS nb_anciens,
               SUM(CASE WHEN COALESCE(a.ancien, 0) = 0 THEN 1 ELSE 0 END) AS nb_nouveaux
        FROM artistes a
        WHERE a.page_code = ?
          AND TRIM(COALESCE(a.mois, '')) != ''
        GROUP BY TRIM(a.mois)
    """, (pg,)).fetchall()
    dates_recentes = sorted(dates_brutes, key=lambda x: cle_tri_date(x[0]), reverse=True)[:10]

    print(f"=== Page : {pg} | {len(resultats)} artiste(s) le {date_affichee}{info_bascule} ===")
    for i, (art_id, nom, surnom, lien_fb, est_ancien, nb_contenus) in enumerate(resultats, start=1):
        statut = "ancien" if est_ancien == 1 else "nouveau"
        print(f"  {i}. {nom} ({art_id}, {statut}) — {nb_contenus} contenu(s)")

    if dates_recentes:
        print(f"  📆 10 dernières dates récentes sur '{pg}' (tout : anciens + nouveaux) :")
        for d, nb_tot, nb_anc, nb_nouv in dates_recentes:
            print(f"     - {d} : {nb_tot} artiste(s) ({nb_anc} ancien(s), {nb_nouv} nouveau(x))")
    else:
        print(f"  ℹ️ Aucune date enregistrée sur '{pg}'.")
    print()

    doit_generer = (toutes_pages == 0) or bool(resultats) or (ouvrir_si_vide == 1)
    if not doit_generer:
        continue

    nom_sortie = f"{pg}-{FICHIER_SORTIE}"
    chemin_sortie = os.path.join(DOSSIER_SORTIES, nom_sortie)

    lignes = [
        f"{len(resultats)} artiste(s) | {label_filtre} - page: {pg}  , {date_affichee}{info_bascule}\n"
    ]

    if resultats:
        for art_id, nom, surnom, lien_fb, est_ancien, nb_contenus in resultats:
            statut = "ancien" if est_ancien == 1 else "nouveau"
            lignes.append(f"[{nb_contenus} contenu(s)]  {nom} ({statut} | id: {art_id} | surnom: {surnom})")
            if lien_fb:
                lignes.append(f"                {lien_fb}")
            lignes.append("")
    else:
        lignes.append(f"(Aucun artiste trouvé le {date_affichee} avec le filtre {label_filtre})\n")

    lignes.append("=" * 55)
    lignes.append(f"📅 10 DERNIÈRES DATES RÉCENTES sur '{pg}' (tout : anciens + nouveaux) :\n")
    if dates_recentes:
        for d, nb_tot, nb_anc, nb_nouv in dates_recentes:
            lignes.append(f"  - {d} : {nb_tot} artiste(s) ({nb_anc} ancien(s), {nb_nouv} nouveau(x))")
    else:
        lignes.append("  (Aucune date disponible)")
    lignes.append("")

    with open(chemin_sortie, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes))

    print(f"✅ Enregistré dans '{chemin_sortie}'.")
    fichiers_a_ouvrir.append(chemin_sortie)

conn.close()

if ouvrir_fichier == 1:
    for chemin in fichiers_a_ouvrir:
        ouvrir_bloc_notes(chemin)