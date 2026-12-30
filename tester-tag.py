import sqlite3
import requests

DB_PATH = "bm.db"
VERSION = "v27.0"
PAGE_CODE = "hfr"
ID_ARTISTE = "108432521641389"      # BIG GUY 237
NOM_ARTISTE = "BIG GUY 237"

conn = sqlite3.connect(DB_PATH)
page_id, token = conn.execute(
    "SELECT page_id, access_token FROM pages WHERE page_code = ?", (PAGE_CODE,)
).fetchone()
autre_code, autre_nom, autre_id = conn.execute(
    "SELECT page_code, nom_page, page_id FROM pages WHERE page_code = 'bm' LIMIT 1"
).fetchone()
conn.close()

tests = [
    ("B. Artiste @[ID:2048:Nom]", f"Test tag B @[{ID_ARTISTE}:2048:{NOM_ARTISTE}]"),
    ("C. Artiste @[ID:0:Nom]", f"Test tag C @[{ID_ARTISTE}:0:{NOM_ARTISTE}]"),
    (f"F. Ta page '{autre_code}' @[ID:2048:Nom]", f"Test tag F @[{autre_id}:2048:{autre_nom}]"),
]

crees = []
for titre, message in tests:
    res = requests.post(
        f"https://graph.facebook.com/{VERSION}/{page_id}/feed",
        data={"message": message, "published": "true", "access_token": token},
        timeout=30,
    ).json()
    print(f"\n=== {titre} ===")
    print("  Création :", res)
    if "id" in res:
        pid = res["id"]
        crees.append(pid)
        verif = requests.get(
            f"https://graph.facebook.com/{VERSION}/{pid}",
            params={"fields": "message,message_tags,story_tags,permalink_url", "access_token": token},
            timeout=20,
        ).json()
        print("  API :", verif)
        print("  👉 Ouvre :", verif.get("permalink_url", f"https://www.facebook.com/{pid}"))

input("\nRegarde les posts dans Chrome (le nom est-il BLEU et CLIQUABLE ?), puis appuie sur Entrée pour les supprimer...")

for pid in crees:
    r = requests.delete(f"https://graph.facebook.com/{VERSION}/{pid}", params={"access_token": token}, timeout=20).json()
    print(f"  Supprimé {pid} :", r)