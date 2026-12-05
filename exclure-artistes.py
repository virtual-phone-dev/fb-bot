import re
import sqlite3
import unicodedata

DB_PATH = "bm.db"
FICHIER_EXCLUS = "pas_serieux.txt"
PAGE_CODE = "bm"  # Mets None si tu veux chercher sur toutes les pages à la fois


# ---------------- CONFIG DU FORMAT ----------------
format_auto = 0          # détecte tout seul, ligne par ligne (recommandé)
format_normal = 1        # noms ou liens, un par ligne
format_id_surnom = 2     # - nom (id: xxx | surnom: yyy) + lien en dessous

FORMAT = format_auto     # mets format_normal ou format_id_surnom pour forcer
# --------------------------------------------------

MOTIF_ID_SURNOM = re.compile(
    r"^-?\s*(.+?)\s*\(\s*id\s*:\s*(.+?)\s*\|\s*surnom\s*:\s*(.+?)\s*\)\s*$",
    re.IGNORECASE,
)


def nettoyer_texte(texte):
    # Convertit les polices stylisées (ex: 𝐇𝐄𝐑𝐌𝐀𝐍𝐃𝐎 -> hermando) en texte normal
    return unicodedata.normalize("NFKC", texte).lower().strip()


def lire_entrees(lignes):
    """Transforme les lignes du fichier en entrées {nom, id, surnom, lien}."""
    entrees = []
    dernier = None  # dernier artiste lu, qui reçoit les liens en dessous

    for ligne in lignes:
        m = MOTIF_ID_SURNOM.match(ligne) if FORMAT != format_normal else None

        if m:
            dernier = {"nom": m.group(1), "id": m.group(2), "surnom": m.group(3), "lien": ""}
            entrees.append(dernier)
        elif ligne.startswith("http"):
            if dernier is None:
                entrees.append({"nom": "", "id": "", "surnom": "", "lien": ligne})
            elif not dernier["lien"]:
                dernier["lien"] = ligne   # le 1er lien suffit, les suivants sont ignorés
        else:
            dernier = {"nom": ligne, "id": "", "surnom": "", "lien": ""}
            entrees.append(dernier)

    return entrees


def chercher(cur, e, a_surnom):
    """Essaie plusieurs critères, du plus sûr au moins sûr, et s'arrête au premier qui trouve."""
    base = "SELECT id, nom, serieux FROM artistes WHERE "
    if PAGE_CODE:
        base += "page_code = ? AND "
        pre = (PAGE_CODE,)
    else:
        pre = ()

    essais = []

    if e["id"]:  # format 2 : id exact d'abord
        essais.append(("LOWER(id) = ?", (e["id"].lower(),)))
    if e["surnom"] and a_surnom:
        essais.append(("LOWER(surnom) = ?", (nettoyer_texte(e["surnom"]),)))
    if e["nom"]:
        propre = nettoyer_texte(e["nom"])
        slug = propre.replace(" ", "-")
        if e["id"]:
            essais.append(("LOWER(nom) = ?", (propre,)))
        else:
            essais.append(("(LOWER(id) = ? OR LOWER(nom) = ? OR LOWER(id) LIKE ?)",
                           (slug, propre, f"{slug}%")))
    if e["lien"]:
        essais.append(("lien_fb = ?", (e["lien"],)))

    for condition, params in essais:
        cur.execute(base + condition, pre + params)
        resultats = cur.fetchall()
        if resultats:
            return resultats
    return []


with open(FICHIER_EXCLUS, "r", encoding="utf-8-sig") as f:
    lignes = [l.strip() for l in f.readlines() if l.strip()]

entrees = lire_entrees(lignes)

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_surnom = "surnom" in cols

total_exclus = 0
deja_faits = set()

for e in entrees:
    etiquette = e["nom"] or e["lien"]
    resultats = chercher(cur, e, a_surnom)

    if not resultats:
        if e["nom"]:
            print(f"⚠️ Introuvable dans la base : '{etiquette}'")
        continue

    for art_id, art_nom, statut_actuel in resultats:
        if art_id in deja_faits:
            continue
        deja_faits.add(art_id)

        if statut_actuel == 0:
            print(f"ℹ️ {art_nom} ({art_id}) était déjà à serieux = 0.")
        else:
            cur.execute("UPDATE artistes SET serieux = 0 WHERE id = ?", (art_id,))
            total_exclus += 1
            print(f"🚫 Exclu : {art_nom} ({art_id}) -> serieux = 0")

conn.commit()
conn.close()
print(f"\n🎉 Terminé : {total_exclus} artiste(s) passé(s) à serieux = 0 dans bm.db !")