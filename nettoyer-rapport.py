import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import unicodedata

DB_PATH = "bm.db"

# ======================= CONFIG =======================
FICHIER_ENTREE = "rapport bmfr.txt"   # ou passe un fichier en argument : python nettoyer-rapport.py "rapport bmcg.txt"
FICHIER_SORTIE = "nettoyer-rapport.txt"
OUVRIR_BLOC_NOTES = True
# ======================================================

parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("fichier_pos", nargs="?")
parser.add_argument("--entree")
parser.add_argument("--sortie")
parser.add_argument("--no-open", action="store_true")
parser.add_argument("--non-trouves-out")
parser.add_argument("--exclus-out")
args, _ = parser.parse_known_args()

if args.entree:
    FICHIER_ENTREE = args.entree
elif args.fichier_pos:
    FICHIER_ENTREE = args.fichier_pos
if args.sortie:
    FICHIER_SORTIE = args.sortie
if args.no_open:
    OUVRIR_BLOC_NOTES = False


def normaliser(texte):
    """Normalise les polices stylisées (ex: 𝐃𝐢𝐬𝐚𝐬𝐭𝐞𝐫 -> disaster) pour comparer."""
    return unicodedata.normalize("NFKC", texte).lower().strip()


def cle_tri(texte):
    """Clé de tri alphabétique sans accents et sans polices spéciales."""
    nfkc = unicodedata.normalize("NFKC", texte).lower().strip()
    sans_acc = "".join(
        c for c in unicodedata.normalize("NFKD", nfkc)
        if not unicodedata.combining(c)
    )
    return sans_acc.replace("ø", "o")


try:
    with open(FICHIER_ENTREE, "r", encoding="utf-8-sig") as f:
        lignes = [l.strip() for l in f.readlines() if l.strip()]
except FileNotFoundError:
    raise SystemExit(f"❌ Fichier introuvable : '{FICHIER_ENTREE}'")

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
cur = conn.cursor()

cols = [c[1] for c in cur.execute("PRAGMA table_info(artistes)").fetchall()]
a_surnom = "surnom" in cols
a_ecriture = "ecriture" in cols
a_jamais = "jamais" in cols

pages_rows = cur.execute("SELECT page_code, nom_page FROM pages").fetchall()
index_pages = {}
codes_pages = set()
for p in pages_rows:
    codes_pages.add(p["page_code"].lower())
    if p["nom_page"]:
        index_pages[normaliser(p["nom_page"])] = p["nom_page"]

nom_rapport = os.path.splitext(os.path.basename(FICHIER_ENTREE))[0]
mots_fichier = [m.lower() for m in re.split(r"[\s_\-]+", nom_rapport) if m]
page_attendue = next((m for m in mots_fichier if m in codes_pages), None)

artistes_rows = cur.execute("SELECT * FROM artistes").fetchall()
index_ecriture = {}
index_nom = {}
index_surnom = {}
index_id = {}

for a in artistes_rows:
    for col_e in ("ecriture", "ecriture2", "ecriture3"):
        if col_e in cols and a[col_e] and a[col_e].strip() not in ("", "0"):
            index_ecriture.setdefault(normaliser(a[col_e]), []).append(a)
    if a["nom"]:
        index_nom.setdefault(normaliser(a["nom"]), []).append(a)
    if a_surnom and a["surnom"]:
        index_surnom.setdefault(normaliser(a["surnom"]), []).append(a)
    if a["id"]:
        index_id.setdefault(normaliser(a["id"]), []).append(a)

conn.close()

artistes_valides = {}
pages_ignorees = {}
non_trouves = {}
incoherences = []
exclus_revenus = []
occurrences_noms = {}

for ligne in lignes:
    cle = normaliser(ligne)

    if cle in index_pages:
        nom_p = index_pages[cle]
        pages_ignorees[nom_p] = pages_ignorees.get(nom_p, 0) + 1
        continue

    trouves = []
    par = None
    if cle in index_ecriture:
        trouves, par = index_ecriture[cle], "ecriture"
    elif cle in index_nom:
        trouves, par = index_nom[cle], "nom"
    elif cle in index_surnom:
        trouves, par = index_surnom[cle], "surnom"
    else:
        slug = re.sub(r"\s+", "-", cle)
        if slug in index_id:
            trouves, par = index_id[slug], "id"

    if not trouves:
        non_trouves[ligne] = non_trouves.get(ligne, 0) + 1
        continue

    if a_jamais and all(r["jamais"] == 1 for r in trouves):
        continue

    if len(trouves) > 1:
        details = ", ".join(f"{r['nom']} ({r['id']}, page={r['page_code']})" for r in trouves)
        incoherences.append(f"'{ligne}' correspond à {len(trouves)} fiches en BD : {details}")

    art = trouves[0]
    art_id = art["id"]

    if a_jamais and art["jamais"] == 1:
        continue

    ecriture_bd = art["ecriture"].strip() if (a_ecriture and art["ecriture"]) else ""
    nom_affiche = ecriture_bd if (ecriture_bd and ecriture_bd != "0") else ligne

    if art_id in artistes_valides:
        if artistes_valides[art_id] != nom_affiche and ligne not in occurrences_noms.get(art_id, set()):
            incoherences.append(
                f"Même artiste écrit sous 2 formes : '{artistes_valides[art_id]}' et '{ligne}' ({art_id})"
            )
    else:
        artistes_valides[art_id] = nom_affiche

        if par != "ecriture" and ecriture_bd and ecriture_bd != "0":
            incoherences.append(
                f"'{ligne}' trouvé via '{par}', mais son champ ecriture en BD est '{ecriture_bd}'."
            )
        if art["serieux"] == 0:
            exclus_revenus.append({
                "nom_affiche": nom_affiche,
                "nom_bd": art["nom"],
                "id": art_id,
                "page": art["page_code"],
            })
        if page_attendue and art["page_code"] != page_attendue:
            incoherences.append(
                f"'{nom_affiche}' ({art_id}) est sur la page '{art['page_code']}' en BD (pas sur '{page_attendue}')."
            )

    occurrences_noms.setdefault(art_id, set()).add(ligne)

liste_triee = sorted(artistes_valides.values(), key=cle_tri)
entete = f"{nom_rapport} , {len(liste_triee)} artiste{'s' if len(liste_triee) > 1 else ''}"

contenu_sortie = entete + "\n\n" + "\n".join(liste_triee) + "\n"
with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
    f.write(contenu_sortie)

if args.non_trouves_out:
    with open(args.non_trouves_out, "w", encoding="utf-8") as f:
        json.dump(non_trouves, f, ensure_ascii=False)

if args.exclus_out:
    exclus_tries = sorted(exclus_revenus, key=lambda x: cle_tri(x["nom_affiche"]))
    lignes_exclus = [
        f"{ex['nom_bd']} (id: {ex['id']} | surnom: {ex['nom_bd']})"
        for ex in exclus_tries
    ]
    with open(args.exclus_out, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes_exclus) + ("\n" if lignes_exclus else ""))

# ============================ RAPPORT CONSOLE ============================
print(f"✅ {entete}")
print(f"📄 Résultat enregistré dans : {FICHIER_SORTIE}\n")

if pages_ignorees:
    print(f"🏷️ Noms de tes pages ignorés ({sum(pages_ignorees.values())} ligne(s)) :")
    for nom_p, nb in sorted(pages_ignorees.items()):
        print(f"   - {nom_p} ({nb}x)")
    print()

if non_trouves:
    print(f"❌ NON TROUVÉS dans la BD ({len(non_trouves)} nom(s), exclus du résultat) :")
    for nom, nb in sorted(non_trouves.items(), key=lambda x: cle_tri(x[0])):
        suffixe = f" ({nb}x)" if nb > 1 else ""
        print(f"   - {nom}{suffixe}")
    print()

if incoherences:
    uniques = list(dict.fromkeys(incoherences))
    print(f"⚠️ INCOHÉRENCES ({len(uniques)}) :")
    for inc in uniques:
        print(f"   - {inc}")
    print()

if exclus_revenus:
    exclus_tries = sorted(exclus_revenus, key=lambda x: cle_tri(x["nom_affiche"]))
    print(f"🔄 EXCLUS QUI ONT LIKÉ ({len(exclus_tries)}) — prêts à remettre en nouveau (serieux=1, ancien=0) :")
    for ex in exclus_tries:
        print(f"   - {ex['nom_affiche']} (id: {ex['id']} | page: {ex['page']})")
    print("\n   📋 À copier-coller directement dans ajouter-artistes-revenue.txt :")
    for ex in exclus_tries:
        print(f"   {ex['nom_bd']}")
    print()

if not non_trouves and not incoherences and not exclus_revenus:
    print("✨ Aucune anomalie détectée.")

if OUVRIR_BLOC_NOTES:
    try:
        subprocess.Popen(["notepad.exe", FICHIER_SORTIE])
    except Exception:
        if hasattr(os, "startfile"):
            os.startfile(FICHIER_SORTIE)