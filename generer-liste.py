import os
import re
import json
import importlib.util

spec = importlib.util.spec_from_file_location("config_modele", "config-modele.py")
config_modele = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config_modele)
MODELE = config_modele.modele

DOSSIER_NOUVEAUX = r"C:\autres logiciels\blue music\nouveaux"
FICHIER_NOTES = "liste.txt"
FICHIER_SORTIE = "liste_artistes.py"
PAGE_CODE = "bm"
EXTENSIONS_OK = (".mp4", ".mov", ".avi", ".mkv", ".jpg", ".jpeg", ".png")

with open(FICHIER_NOTES, "r", encoding="utf-8") as f:
    texte_brut = f.read()

entrees_finales = []

if MODELE == 1:
    blocs = [b.strip() for b in texte_brut.strip().split("\n\n") if b.strip()]
    for idx, bloc in enumerate(blocs, start=1):
        lignes = [l.strip() for l in bloc.splitlines() if l.strip()]
        nom = re.sub(r"\s*--+\s*$", "", lignes[0]).strip()
        lien_fb = ""
        fichier = ""
        lignes_phrase = []

        for l in lignes[1:]:
            if l.startswith("http") and ("facebook.com" in l or "fb.watch" in l or "fb.com" in l):
                if not lien_fb:
                    lien_fb = l
            elif l.lower().endswith(EXTENSIONS_OK):
                fichier = os.path.join(DOSSIER_NOUVEAUX, l)
            else:
                lignes_phrase.append(l)

        phrase = "\n".join(lignes_phrase)
        if not fichier:
            raise ValueError(f"❌ ERREUR Modèle 1 (bloc #{idx} '{nom}') : fichier (.mp4/.jpg) manquant !")
        if not phrase:
            raise ValueError(f"❌ ERREUR Modèle 1 (bloc #{idx} '{nom}') : aucune phrase trouvée !")

        entrees_finales.append({
            "nom": nom,
            "lien_fb": lien_fb,
            "fichier": fichier,
            "phrases": [phrase]
        })

elif MODELE == 2:
    # Découper par ligne contenant uniquement "**"
    sections = re.split(r"(?m)^\s*\*\*\s*$", texte_brut)
    sections = [s.strip() for s in sections if s.strip()]

    if not sections:
        raise ValueError("❌ ERREUR Modèle 2 : aucun séparateur '**' trouvé dans liste.txt !")

    for idx, sec in enumerate(sections, start=1):
        lignes = [l.strip() for l in sec.splitlines() if l.strip()]
        if not lignes:
            continue

        # 1. Nom de l'artiste (en retirant "--" s'il est présent)
        nom_brut = lignes[0]
        if nom_brut.startswith("http") or nom_brut.startswith("-") or nom_brut.lower().endswith(EXTENSIONS_OK):
            raise ValueError(f"❌ ERREUR Modèle 2 (section #{idx}) : le nom de l'artiste manque juste après '**' (trouvé : '{nom_brut}') !")
        nom = re.sub(r"\s*--+\s*$", "", nom_brut).strip()

        lien_fb = ""
        contenu_courant = None
        contenus_artiste = []

        for l in lignes[1:]:
            # Lien Facebook (profil, reels, photos...) -> ignoré pour les phrases
            if l.startswith("http") and ("facebook.com" in l or "fb.watch" in l or "fb.com" in l):
                if not lien_fb:
                    lien_fb = l
            # Nouvelle vidéo/photo
            elif l.lower().endswith(EXTENSIONS_OK):
                if contenu_courant is not None:
                    contenus_artiste.append(contenu_courant)
                contenu_courant = {
                    "nom_fichier": l,
                    "fichier": os.path.join(DOSSIER_NOUVEAUX, l),
                    "phrases": []
                }
            # Phrase commençant par "-"
            elif l.startswith("-"):
                if contenu_courant is None:
                    raise ValueError(f"❌ ERREUR Modèle 2 sur '{nom}' : phrase '{l}' trouvée AVANT toute vidéo .mp4 !")
                texte_ph = l[1:].strip()
                if not texte_ph:
                    raise ValueError(f"❌ ERREUR Modèle 2 sur '{nom}' ({contenu_courant['nom_fichier']}) : phrase vide après '-' !")
                contenu_courant["phrases"].append(texte_ph)
            else:
                # Ligne suspecte (ni lien FB, ni .mp4, ni commençant par "-")
                raise ValueError(
                    f"❌ INCOHÉRENCE Modèle 2 sur '{nom}' : ligne non reconnue -> '{l}'\n"
                    f"   (Vérifie s'il manque '**' avant un nouvel artiste, '-' devant une phrase, ou '.mp4' sur une vidéo !)"
                )

        if contenu_courant is not None:
            contenus_artiste.append(contenu_courant)

        if not contenus_artiste:
            raise ValueError(f"❌ ERREUR Modèle 2 sur '{nom}' : aucune vidéo (.mp4/.jpg) trouvée !")

        for ct in contenus_artiste:
            if not ct["phrases"]:
                raise ValueError(f"❌ ERREUR Modèle 2 sur '{nom}' ({ct['nom_fichier']}) : cette vidéo n'a AUCUNE phrase commençant par '-' !")
            if not os.path.isfile(ct["fichier"]):
                print(f"⚠️ ATTENTION fichier absent sur le disque : {ct['fichier']}")

            entrees_finales.append({
                "nom": nom,
                "lien_fb": lien_fb,
                "fichier": ct["fichier"],
                "phrases": ct["phrases"]
            })
else:
    raise ValueError(f"❌ Valeur invalide dans config-modele.py : modele = {MODELE} (mets 1 ou 2).")

lignes_py = [
    f'PAGE_CODE = "{PAGE_CODE}"\n',
    "nouveaux_artistes = ["
]

for item in entrees_finales:
    lignes_py.append("    {")
    lignes_py.append(f'        "nom": {json.dumps(item["nom"], ensure_ascii=False)},')
    lignes_py.append(f'        "lien_fb": {json.dumps(item["lien_fb"], ensure_ascii=False)},')
    lignes_py.append(f'        "fichier": r"{item["fichier"]}",')
    lignes_py.append(f'        "phrases": {json.dumps(item["phrases"], ensure_ascii=False)}')
    lignes_py.append("    },")

lignes_py.append("]\n")

with open(FICHIER_SORTIE, "w", encoding="utf-8") as f:
    f.write("\n".join(lignes_py))

print(f"✅ Modèle {MODELE} : {len(entrees_finales)} contenu(s) validé(s) et généré(s) dans '{FICHIER_SORTIE}' !")
