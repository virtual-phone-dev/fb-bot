import sqlite3

conn = sqlite3.connect("bm.db")
cur = conn.cursor()

# 1. Table des Pages
cur.execute("""
CREATE TABLE IF NOT EXISTS pages (
    page_code TEXT PRIMARY KEY,
    nom_page TEXT NOT NULL,
    page_id TEXT NOT NULL,
    access_token TEXT NOT NULL
)
""")

# 2. Table des Artistes
cur.execute("""
CREATE TABLE IF NOT EXISTS artistes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    page_code TEXT NOT NULL,
    nom TEXT NOT NULL,
    actif INTEGER DEFAULT 1,
    dernier_post TEXT DEFAULT '2000-01-01',
    FOREIGN KEY (page_code) REFERENCES pages(page_code)
)
""")

# 3. Table des Contenus (3 par artiste : vidéo ou photo)
cur.execute("""
CREATE TABLE IF NOT EXISTS contenus (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artiste_id INTEGER NOT NULL,
    fichier TEXT NOT NULL,
    nb_fois_publie INTEGER DEFAULT 0,
    FOREIGN KEY (artiste_id) REFERENCES artistes(id)
)
""")

# 4. Table des Phrases (illimitée par contenu)
cur.execute("""
CREATE TABLE IF NOT EXISTS phrases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    contenu_id INTEGER NOT NULL,
    texte TEXT NOT NULL,
    nb_fois_utilisee INTEGER DEFAULT 0,
    FOREIGN KEY (contenu_id) REFERENCES contenus(id)
)
""")

# 5. Vue automatique pour voir les statistiques par page et le total
cur.execute("""
CREATE VIEW IF NOT EXISTS statistiques_pages AS
SELECT 
    p.page_code AS Page,
    p.nom_page AS Nom,
    COUNT(CASE WHEN a.actif = 1 THEN 1 END) AS Artistes_Actifs,
    COUNT(CASE WHEN a.actif = 1 AND a.dernier_post < DATE('now', 'localtime') THEN 1 END) AS Reste_A_Publier_Aujourdhui,
    COUNT(a.id) AS Total_Base
FROM pages p
LEFT JOIN artistes a ON p.page_code = a.page_code
GROUP BY p.page_code, p.nom_page

UNION ALL

SELECT 
    'TOTAL' AS Page,
    'TOUTES LES PAGES' AS Nom,
    COUNT(CASE WHEN actif = 1 THEN 1 END),
    COUNT(CASE WHEN actif = 1 AND dernier_post < DATE('now', 'localtime') THEN 1 END),
    COUNT(id)
FROM artistes
""")

conn.commit()
conn.close()
print("✅ Base bm.db et vue statistiques_pages créées avec succès !")
