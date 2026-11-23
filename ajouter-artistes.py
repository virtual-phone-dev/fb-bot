import sqlite3

DB_PATH = "bm.db"

# 1. Infos de ta page (si déjà enregistrée dans bm.db, ça ne l'écrase pas)
PAGE_CODE = "page_001"
NOM_PAGE = "Blue Music Congo"
PAGE_ID = "1368933976309772"
TOKEN_PERMANENT = "COLLE_TON_TOKEN_PERMANENT_ICI"

# 2. Infos de la nouvelle artiste Sarah
NOM_ARTISTE = "Sarah"
FICHIER_CONTENU = "C:/videos/sarah_1.mp4"   # Mets le vrai chemin de sa vidéo ou photo
PHRASE_1 = "Découvrez le talent de Sarah 🔥 Force à elle !"

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

# Enregistrer la page si elle n'existe pas encore
cur.execute("""
    INSERT OR IGNORE INTO pages (page_code, nom_page, page_id, access_token)
    VALUES (?, ?, ?, ?)
""", (PAGE_CODE, NOM_PAGE, PAGE_ID, TOKEN_PERMANENT))

# Ajouter Sarah dans artistes (serieux = 1)
cur.execute("""
    INSERT INTO artistes (page_code, nom, serieux, dernier_post)
    VALUES (?, ?, 1, '2000-01-01')
""", (PAGE_CODE, NOM_ARTISTE))
sarah_id = cur.lastrowid

# Ajouter son 1er contenu
cur.execute("""
    INSERT INTO contenus (artiste_id, fichier, nb_fois_publie)
    VALUES (?, ?, 0)
""", (sarah_id, FICHIER_CONTENU))
contenu_id = cur.lastrowid

# Ajouter sa 1re phrase
cur.execute("""
    INSERT INTO phrases (contenu_id, texte, nb_fois_utilisee)
    VALUES (?, ?, 0)
""", (contenu_id, PHRASE_1))

conn.commit()
conn.close()
print(f"✅ Sarah ajoutée avec succès (ID artiste : {sarah_id}, ID contenu : {contenu_id}) !")
