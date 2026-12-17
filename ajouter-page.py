import os
import sqlite3

DB_PATH = "bm.db"
FICHIER_DONNEES = "ajouter-page.txt"

if not os.path.isfile(FICHIER_DONNEES):
    raise SystemExit(f"❌ Fichier introuvable : '{FICHIER_DONNEES}'. Lance d'abord extraire-tokens.py.")

with open(FICHIER_DONNEES, "r", encoding="utf-8-sig") as f:
    contenu_donnees = f.read()

espace_noms = {}
exec(compile(contenu_donnees, FICHIER_DONNEES, "exec"), espace_noms)
PAGES_A_AJOUTER = espace_noms.get("PAGES_A_AJOUTER", [])

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

# Vérifie/crée la colonne table_phrases si besoin (par sécurité)
cols_pages = [c[1] for c in cur.execute("PRAGMA table_info(pages)").fetchall()]
if "table_phrases" not in cols_pages:
    cur.execute("ALTER TABLE pages ADD COLUMN table_phrases TEXT DEFAULT 'phrases'")
    conn.commit()

ajoutees = 0
ignorees = 0

for p in PAGES_A_AJOUTER:
    code = p.get("page_code", "").strip().lower()
    nom_page = p.get("nom_page", "").strip()
    page_id = p.get("page_id", "").strip()
    token = p.get("access_token", "").strip()

    # Si le page_code n'est pas rempli, on ignore complètement
    if not code:
        print(f"⏭️ Page '{nom_page}' ignorée (aucun 'page_code' renseigné dans {FICHIER_DONNEES}).")
        ignorees += 1
        continue

    if not page_id or not token or "COLLE_ICI" in page_id or "COLLE_ICI" in token:
        print(f"⚠️ Page '{code}' ({nom_page}) : page_id ou access_token manquant/invalide — ignorée.")
        ignorees += 1
        continue

    cur.execute("""
        INSERT INTO pages (page_code, page_id, nom_page, access_token, table_phrases)
        VALUES (?, ?, ?, ?, COALESCE((SELECT table_phrases FROM pages WHERE page_code = ?), 'phrases'))
        ON CONFLICT(page_code) DO UPDATE SET
            page_id = excluded.page_id,
            nom_page = excluded.nom_page,
            access_token = excluded.access_token
    """, (code, page_id, nom_page, token, code))

    print(f"✅ {code} -> {nom_page} (ID: {page_id}) enregistré/mis à jour.")
    ajoutees += 1

conn.commit()

print(f"\n🎉 Bilan : {ajoutees} page(s) enregistrée(s) | {ignorees} page(s) en attente de code dans '{FICHIER_DONNEES}'.")
print("\n📋 Liste complète des pages actives dans bm.db :")
for p_code, p_nom, p_id in cur.execute("SELECT page_code, nom_page, page_id FROM pages ORDER BY page_code ASC").fetchall():
    print(f"  - {p_code} : {p_nom} (ID: {p_id})")

conn.close()