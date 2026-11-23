import os
import cv2
import requests
from dotenv import load_dotenv

load_dotenv()

PAGE_ID = os.getenv("PAGE_ID")
ACCESS_TOKEN = os.getenv("ACCESS_TOKEN")
VIDEO_PATH = r"C:\autres logiciels\blue music\cherie.mp4"
VERSION = "v21.0"

if not PAGE_ID or not ACCESS_TOKEN:
    raise ValueError("PAGE_ID ou ACCESS_TOKEN manquant dans .env")

if not os.path.isfile(VIDEO_PATH):
    raise FileNotFoundError(f"Vidéo introuvable : {VIDEO_PATH}")

def verifier_duree_max_60s(chemin_video):
    cap = cv2.VideoCapture(chemin_video)
    if not cap.isOpened():
        raise ValueError(f"Impossible d'ouvrir la vidéo pour lire sa durée : {chemin_video}")
    fps = cap.get(cv2.CAP_PROP_FPS)
    frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
    cap.release()

    if fps <= 0:
        raise ValueError("Impossible de calculer les FPS de la vidéo.")

    duree = frames / fps
    print(f"⏱️ Durée détectée : {duree:.2f} secondes")

    if duree > 60:
        raise ValueError(f"❌ ERREUR : La vidéo dure {duree:.1f}s (maximum autorisé : 60s). Change la vidéo !")

    return duree

def check_response(response, etape):
    try:
        result = response.json()
    except ValueError:
        raise Exception(f"{etape} : réponse non JSON : {response.text[:1000]}")
    if not response.ok or "error" in result:
        raise Exception(f"{etape} : {result}")
    return result

session = requests.Session()

try:
    # 0. VÉRIFICATION LOCALE STRICTE (<= 60s)
    verifier_duree_max_60s(VIDEO_PATH)

    file_size = os.path.getsize(VIDEO_PATH)
    print(f"📦 Taille de la vidéo Story : {file_size / (1024 * 1024):.2f} Mo")

    URL_STORIES = f"https://graph.facebook.com/{VERSION}/{PAGE_ID}/video_stories"
    

    # 1. START
    print("\n[1/3] Initialisation de la Story...")
    start_res = session.post(
        URL_STORIES,
        data={"upload_phase": "start", "access_token": ACCESS_TOKEN},
        timeout=60
    )
    start_data = check_response(start_res, "START STORY")

    video_id = start_data["video_id"]
    upload_url = start_data["upload_url"]
    print("Video ID Story :", video_id)

    # 2. UPLOAD
    print("\n[2/3] Envoi de la vidéo vers ://facebook.com...")
    with open(VIDEO_PATH, "rb") as video_file:
        upload_res = session.post(
            upload_url,
            headers={
                "Authorization": f"OAuth {ACCESS_TOKEN}",
                "offset": "0",
                "file_size": str(file_size)
            },
            data=video_file,
            timeout=600
        )
    upload_data = check_response(upload_res, "UPLOAD STORY")
    print("Upload terminé :", upload_data)

    # 3. FINISH
    print("\n[3/3] Publication de la Story sur la page...")
    finish_res = session.post(
        URL_STORIES,
        data={
            "upload_phase": "finish",
            "video_id": video_id,
            "access_token": ACCESS_TOKEN
        },
        timeout=120
    )
    finish_data = check_response(finish_res, "FINISH STORY")

    if finish_data.get("success"):
        print("\n✅ STORY PUBLIÉE AVEC SUCCÈS ! Va vérifier sur ta page Facebook !")
        print("Story Video ID :", video_id)
    else:
        print("\nRéponse de Meta :", finish_data)

except Exception as e:
    print(f"\n{e}")

finally:
    session.close()
