import sqlite3

DB_PATH = "bm.db"


# Ajoute ou modifie ici autant de pages que tu veux d'un seul coup :
PAGES_A_AJOUTER = [
    {
        "page_code": "bmcg",
        "nom_page": "Blue Music Congo",
        "page_id": "1160465127154099",
        "access_token": "EAA1ZAbzKE9x8BTMFVEifM4tBPbVVGePCgtIP5PipmpqIkxRdyKXXrqaRP0gtmCFGeAa2xbifcGvzxVyDlEwKvYtPAP4dfbyBDCgWaQzxrbvRZBAa2whERU83koODcMU8TLNhZAgF4ZCZCgulFIupjrXQAX59ZBbAC0mVuQbRQ5pWq1QZAI031xAIfVdGGQuRuffUf82ZBqfw7ZBzNMQCP3mz7",
    },
    {
        "page_code": "bmbj",
        "nom_page": "Blue Music Bénin",
        "page_id": "1260817910442229",
        "access_token": "EAA1ZAbzKE9x8BTJOtq41ykWODpUlZALTsNZAMGNKUPxy1ropduJo5WeRZCZCrk4O1NW6GOj8JtZCRp0U4BxYQ3I35SjZB7VXwsZA2gO0HymAg1VykeP4H0aew5NognMNccTlNfSaIFPdiZABxS6ZBCkb2irQBujmpCpdEFbBfw2o6NBgGh1RcgW5uLidcgCRdJ7mwcMFeHDGuCRkAHrBOVM0fG",
    },
    {
        "page_code": "bmmg",
        "nom_page": "Blue Music Madagascar",
        "page_id": "1272060269314038",
        "access_token": "EAA1ZAbzKE9x8BTFAxk5AiZArXbfAFPaCRsQukSxhQiZBT6qb52Pd8mHrjGU37pK8pKPWfrawfyb4LanKiK9yvSGGRhVOOMZCj6wLWhJZCm2QFIhsWB75YvQvpJPcCSibPryGIo94ey6ZBbJjRzWyG65Mlg0nKJ2nPM4frVHxfiAuhrp5oHjC3GBeudDc1WMneHQclRDZBDZBnpEHDA2ZBzEbQ",
    },
    {
        "page_code": "bmao",
        "nom_page": "Blue Music Angola",
        "page_id": "1327425700443447",
        "access_token": "EAA1ZAbzKE9x8BTIV8WX3y9OJXPMoY8C5aKTUquvikfujl6GbBTzOCE2sDNA9b05jgEcmLFFS6tqzJw5e9e0phWmGqu1kKXK7jhNZAxsEc9cctibPZB48BzBHXUPy6D2PxgMH97rlZAQ2BiMD9sGuoZCzHEJNd25tKgQYFDVnyhLLgvsUU3Ivu6f2OlO0WK0ZAY75o6ECaBoyX7LPJr7O0S",
    },
]

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

ajoutees = 0
for p in PAGES_A_AJOUTER:
    code = p["page_code"].strip().lower()
    nom_page = p["nom_page"].strip()
    page_id = p["page_id"].strip()
    token = p["access_token"].strip()

    if not code or not page_id or not token or "COLLE_ICI" in page_id or "COLLE_ICI" in token:
        print(f"⏭️ Page '{code}' ignorée (page_id ou access_token non renseigné).")
        continue

    cur.execute("""
        INSERT INTO pages (page_code, page_id, nom_page, access_token)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(page_code) DO UPDATE SET
            page_id = excluded.page_id,
            nom_page = excluded.nom_page,
            access_token = excluded.access_token
    """, (code, page_id, nom_page, token))
    print(f"✅ {code} -> {nom_page} (ID: {page_id}) enregistré/mis à jour.")
    ajoutees += 1

conn.commit()

print(f"\n🎉 {ajoutees} page(s) enregistrée(s) dans '{DB_PATH}'.")
print("\n📋 Liste complète des pages actives dans bm.db :")
for p_code, p_nom, p_id in cur.execute("SELECT page_code, nom_page, page_id FROM pages ORDER BY page_code ASC").fetchall():
    print(f"  - {p_code} : {p_nom} (ID: {p_id})")

conn.close()
