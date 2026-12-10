import os
import sqlite3

DB_PATH = "bm.db"
FICHIER_SORTIE = "afficher-par-date.txt"

# ======================= CONFIG =======================
page_code = "bmbj"              # page à vérifier
date_recherchee = "09-12-2026"  # date exacte dans la colonne 'mois' (format JJ-MM-AAAA)

# FILTRE_ANCIEN :
#   0 = nouveaux uniquement (ancien = 0)
#   1 = anciens uniquement  (ancien = 1)
#   2 = tous                (anciens + nouveaux)
FILTRE_ANCIEN = 0

# FILTRE_SERIEUX :
#   1 = sérieux uniquement     (serieux = 1)
#   0 = pas sérieux uniquement (serieux = 0)
#   2 = tous                   (serieux = 0 et 1)
FILTRE_SERIEUX = 1

ouvrir_fichier = 1              # 1 = ouvre afficher-par-date.txt | 0 = console uniquement
# ======================================================

if FILTRE_ANCIEN not in (0, 1, 2):
    raise SystemExit("❌ 'FILTRE_ANCIEN' doit valoir 0 (nouveaux), 1 (anciens) ou 2 (tous).")
if FILTRE_SERIEUX not in (0, 1, 2):
    raise SystemExit("❌ 'FILTRE_SERIEUX' doit valoir 0 (pas sérieux), 1 (sérieux) ou 2 (tous).")
if ouvrir_fichier not in (0, 1):
    raise SystemExit("❌ 'ouvrir_fichier' doit valoir 1 ou 0.")

date_recherchee = date_recherchee.strip()

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

if not cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (page_code,)).fetchone():
    conn.close()
    raise SystemExit(f"❌ La page '{page_code}' n'existe pas dans la table pages.")

if FILTRE_SERIEUX == 1:
    cond_serieux = "AND a.serieux = 1"
    lbl_serieux = "serieux=1"
elif FILTRE_SERIEUX == 0:
    cond_serieux = "AND a.serieux = 0"
    lbl_serieux = "serieux=0"
else:
    cond_serieux = ""
    lbl_serieux = "serieux=tous"

if FILTRE_ANCIEN == 1:
    cond_ancien = "AND a.ancien = 1"
    lbl_ancien = "ancien=1"
elif FILTRE_ANCIEN == 0:
    cond_ancien = "AND a.ancien = 0"
    lbl_ancien = "ancien=0"
else:
    cond_ancien = ""
    lbl_ancien = "ancien=tous"

label_filtre = f"{lbl_serieux}, {lbl_ancien}"

resultats = cur.execute(f"""
    SELECT a.id, a.nom, a.surnom, a.lien_fb, COALESCE(a.ancien, 0) AS est_ancien, COUNT(c.id) AS nb_contenus
    FROM artistes a
    LEFT JOIN contenus c ON c.artiste_id = a.id
    WHERE a.page_code = ?
      AND TRIM(COALESCE(a.mois, '')) = ?
      {cond_serieux}
      {cond_ancien}
    GROUP BY a.id, a.nom, a.surnom, a.lien_fb, a.ancien
    ORDER BY a.nom ASC
""", (page_code, date_recherchee)).fetchall()

print(f"📅 Page : {page_code} | Date : {date_recherchee} | Filtre : {label_filtre}")
print(f"👥 Trouvés : {len(resultats)} artiste(s)\n")

if not resultats:
    dates_dispo = cur.execute(f"""
        SELECT COALESCE(NULLIF(TRIM(a.mois), ''), '(vide)') AS d, COUNT(*)
        FROM artistes a
        WHERE a.page_code = ?
          {cond_serieux}
          {cond_ancien}
        GROUP BY d
        ORDER BY d DESC
    """, (page_code,)).fetchall()
    if dates_dispo:
        print(f"ℹ️ Aucun artiste pour '{date_recherchee}'. Dates disponibles sur '{page_code}' ({label_filtre}) :")
        for d, nb in dates_dispo:
            print(f"   - {d} : {nb} artiste(s)")
    conn.close()
    raise SystemExit()

lignes = [
    f"📊 Artistes de '{page_code}' publiés le {date_recherchee} ({len(resultats)} artistes | {label_filtre})\n"
]

for i, (art_id, nom, surnom, lien_fb, est_ancien, nb_contenus) in enumerate(resultats, start=1):
    statut = "ancien" if est_ancien == 1 else "nouveau"
    print(f"  {i}. {nom} ({art_id}, {statut}) — {nb_contenus} contenu(s)")
    lignes.append(f"[{nb_contenus} contenu(s)]  {nom} ({statut} | id: {art_id} | surnom: {surnom})")
    if lien_fb:
        lignes.append(f"                {lien_fb}")
    lignes.append("")

with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
    f.write("\n".join(lignes))

conn.close()
print(f"\n✅ Enregistré dans '{FICHIER_SORTIE}'.")

if ouvrir_fichier == 1 and hasattr(os, "startfile"):
    os.startfile(FICHIER_SORTIE)