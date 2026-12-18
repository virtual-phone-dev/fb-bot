import sqlite3
import requests

DB_PATH = "bm.db"
VERSION = "v27.0"
PAGE_CODE = "tmcg"
ID_ARTISTE = "108432521641389"   # BIG GUY 237

conn = sqlite3.connect(DB_PATH)
row = conn.execute("SELECT page_id, access_token FROM pages WHERE page_code = ?", (PAGE_CODE,)).fetchone()
autre = conn.execute("SELECT page_code, page_id FROM pages WHERE page_code != ? LIMIT 1", (PAGE_CODE,)).fetchone()
conn.close()

page_id, token = row

# 1. Permissions du token
perms = requests.get(
    f"https://graph.facebook.com/{VERSION}/me/permissions",
    params={"access_token": token},
    timeout=20,
).json()
print("1. Permissions :", [p["permission"] for p in perms.get("data", []) if p.get("status") == "granted"])

# 2. Test en publication réelle (published=true) sur une page artiste externe
res = requests.post(
    f"https://graph.facebook.com/{VERSION}/{page_id}/feed",
    data={"message": f"Test tag reel @[{ID_ARTISTE}]", "published": "true", "access_token": token},
    timeout=30,
).json()
print("\n2. Création published=true (artiste) :", res)
if "id" in res:
    pid = res["id"]
    verif = requests.get(
        f"https://graph.facebook.com/{VERSION}/{pid}",
        params={"fields": "message,message_tags", "access_token": token},
        timeout=20,
    ).json()
    print("   Enregistré par FB :", verif)
    # Supprime le post test
    requests.delete(f"https://graph.facebook.com/{VERSION}/{pid}", params={"access_token": token}, timeout=20)
    print("   (Post test supprimé)")

# 3. Test sur une autre de TES propres pages
if autre:
    autre_code, autre_id = autre
    res2 = requests.post(
        f"https://graph.facebook.com/{VERSION}/{page_id}/feed",
        data={"message": f"Test ma page @[{autre_id}]", "published": "true", "access_token": token},
        timeout=30,
    ).json()
    print(f"\n3. Création published=true (ta page '{autre_code}') :", res2)
    if "id" in res2:
        pid2 = res2["id"]
        verif2 = requests.get(
            f"https://graph.facebook.com/{VERSION}/{pid2}",
            params={"fields": "message,message_tags", "access_token": token},
            timeout=20,
        ).json()
        print("   Enregistré par FB :", verif2)
        requests.delete(f"https://graph.facebook.com/{VERSION}/{pid2}", params={"access_token": token}, timeout=20)
        print("   (Post test supprimé)")