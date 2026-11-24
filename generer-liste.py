import os
import json

DOSSIER_NOUVEAUX = r"C:\autres logiciels\blue music\nouveaux"
FICHIER_NOTES = "liste.txt"
FICHIER_SORTIE = "liste_artistes.py"
PAGE_CODE = "bm"

with open(FICHIER_NOTES, "r", encoding="utf-8") as f:
    texte_brut = f.read()

blocs = [b.strip() for b in texte_brut.strip().split("\n\n") if b.strip()]

lignes_py = [
    f'PAGE_CODE = "{PAGE_CODE}"\n',
    "nouveaux_artistes = ["
]

for bloc in blocs:
    lignes = [l.strip() for l in bloc.splitlines() if l.strip()]
    nom = lignes[0]
    lien_fb = ""
    fichier = ""
    phrase = ""

    for l in lignes[1:]:
        if l.startswith("http"):
            if not lien_fb:  # Garde le 1er lien et ignore les suivants
                lien_fb = l
        elif l.lower().endswith((".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png")):
            fichier = os.path.join(DOSSIER_NOUVEAUX, l)
        else:
            phrase = l

    lignes_py.append("    {")
    lignes_py.append(f'        "nom": {json.dumps(nom, ensure_ascii=False)},')
    lignes_py.append(f'        "lien_fb": {json.dumps(lien_fb, ensure_ascii=False)},')
    lignes_py.append(f'        "fichier": r"{fichier}",')
    lignes_py.append(f'        "phrase": {json.dumps(phrase, ensure_ascii=False)}')
    lignes_py.append("    },")

lignes_py.append("]\n")

with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
    f.write("\n".join(lignes_py))

print(f"✅ {len(blocs)} artiste(s) converti(s) depuis '{FICHIER_NOTES}' vers '{FICHIER_SORTIE}' !")
