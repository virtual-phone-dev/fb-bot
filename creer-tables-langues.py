import sqlite3

DB_PATH = "bm.db"

PAGES_LANGUES = {
    "bmao": "p_pt",   # Angola (portugais)
    "bmmg": "p_mg",   # Madagascar (malgache)
}

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

# 1. Ajoute la colonne table_phrases dans 'pages' (défaut = 'phrases' pour le français)
cols_pages = [c[1] for c in cur.execute("PRAGMA table_info(pages)").fetchall()]
if "table_phrases" not in cols_pages:
    cur.execute("ALTER TABLE pages ADD COLUMN table_phrases TEXT NOT NULL DEFAULT 'phrases'")
    print("✅ Colonne 'table_phrases' ajoutée à la table 'pages' (défaut = 'phrases').")
else:
    print("ℹ️ La colonne 'table_phrases' existe déjà dans 'pages'.")

# 2. Crée uniquement p_pt et p_mg (même structure que 'phrases')
for table in PAGES_LANGUES.values():
    cur.execute(f"""
        CREATE TABLE IF NOT EXISTS "{table}" (
            id TEXT PRIMARY KEY,
            texte TEXT NOT NULL,
            nb_fois_utilisee INTEGER NOT NULL DEFAULT 0
        )
    """)
    print(f"✅ Table '{table}' prête.")

# 3. Associe bmao -> p_pt et bmmg -> p_mg
print()
for page_code, table in PAGES_LANGUES.items():
    existe = cur.execute("SELECT 1 FROM pages WHERE page_code = ?", (page_code,)).fetchone()
    if existe:
        cur.execute("UPDATE pages SET table_phrases = ? WHERE page_code = ?", (table, page_code))
        print(f"🔗 {page_code} -> {table}")
    else:
        print(f"⚠️ Page '{page_code}' absente de 'pages' pour l'instant (lance ajouter-page.py puis relance ce script).")

conn.commit()

# Résumé des pages
print("\n📋 Configuration actuelle de la table 'pages' :")
for p_code, nom, tbl in cur.execute("SELECT page_code, nom_page, table_phrases FROM pages ORDER BY page_code ASC"):
    print(f"   - {p_code:<8} ({nom}) -> {tbl}")

conn.close()