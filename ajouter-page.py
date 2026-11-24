import sqlite3

DB_PATH = "bm.db"

nouvelle_page = {
    "page_code": "bmcg",               # Mets un code UNIQUE différent pour chaque page (ex: hfr, bm, bmcg, bmfr...)
    "nom_page": "Blue Music Congo",
    "page_id": "COLLE_LE_PAGE_ID_ICI",
    "access_token": "COLLE_LE_TOKEN_PERMANENT_ICI"
}

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cur.execute("""
    INSERT OR IGNORE INTO pages (page_code, nom_page, page_id, access_token)
    VALUES (?, ?, ?, ?)
""", (
    nouvelle_page["page_code"],
    nouvelle_page["nom_page"],
    nouvelle_page["page_id"],
    nouvelle_page["access_token"]
))

if cur.rowcount == 0:
    print(f"⚠️ ERREUR : Le code '{nouvelle_page['page_code']}' existe déjà ! Choisis un autre page_code (aucune page écrasée).")
else:
    print(f"✅ Page '{nouvelle_page['nom_page']}' ({nouvelle_page['page_code']}) ajoutée avec succès !")

conn.commit()
conn.close()
