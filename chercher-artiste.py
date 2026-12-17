import os
import glob
import re

# ======================= CONFIG =======================
ARTISTE_RECHERCHE = "Sony"   # Mets ici le nom de l'artiste que tu cherches
# ======================================================

def chercher_artiste():
    # Cherche tous les fichiers commençant par "r" et finissant par ".txt" dans le dossier courant
    fichiers_rafales = glob.glob("r *.txt")
    
    if not fichiers_rafales:
        print("⚠️ Aucun fichier de rafale (commençant par 'r ') trouvé dans ce dossier.")
        return

    print(f"🔍 Recherche de l'artiste '{ARTISTE_RECHERCHE}' dans {len(fichiers_rafales)} fichier(s) de rafale...\n")
    
    trouve_quelque_part = False
    nom_recherche_low = ARTISTE_RECHERCHE.lower()

    for fichier in fichiers_rafales:
        try:
            with open(fichier, "r", encoding="utf-8-sig") as f:
                lignes = f.readlines()
        except Exception as e:
            print(f"⚠️ Erreur de lecture sur '{fichier}' : {e}")
            continue

        lignes_trouvees = []
        for i, ligne in enumerate(lignes, start=1):
            # Cherche si le nom apparaît dans la ligne (insensible à la casse)
            if nom_recherche_low in ligne.lower():
                lignes_trouvees.append((i, ligne.strip()))

        if lignes_trouvees:
            trouve_quelque_part = True
            print(f"📁 Trouvé dans le fichier : 📂 {fichier}")
            for num_ligne, texte_ligne in lignes_trouvees:
                print(f"   Ligne {num_ligne}: {texte_ligne}")
            print("-" * 40)

    if not trouve_quelque_part:
        print(f"❌ L'artiste '{ARTISTE_RECHERCHE}' est introuvable dans tous les fichiers de rafales.")
    else:
        print("\n✅ Recherche terminée !")

if __name__ == "__main__":
    chercher_artiste()