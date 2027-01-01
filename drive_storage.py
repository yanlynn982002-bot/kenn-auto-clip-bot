
import os
import io
from pathlib import Path

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import (
    MediaFileUpload,
    MediaIoBaseDownload
)

SCOPES = ["https://www.googleapis.com/auth/drive.file"]
FOLDER_NAME = "KENN_AUTO_CLIP_BATCHES"
CHUNK_SIZE = 8 * 1024 * 1024


def get_service():
    credentials = Credentials(
        token=None,
        refresh_token=os.environ["GOOGLE_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["GOOGLE_CLIENT_ID"],
        client_secret=os.environ["GOOGLE_CLIENT_SECRET"],
        scopes=SCOPES
    )

    credentials.refresh(Request())

    return build(
        "drive",
        "v3",
        credentials=credentials,
        cache_discovery=False
    )


def get_or_create_folder(service):
    query = (
        "mimeType='application/vnd.google-apps.folder' "
        f"and name='{FOLDER_NAME}' and trashed=false"
    )

    result = service.files().list(
        q=query,
        spaces="drive",
        fields="files(id,name)",
        pageSize=100
    ).execute()

    folders = result.get("files", [])

    if folders:
        return folders[0]["id"]

    folder = service.files().create(
        body={
            "name": FOLDER_NAME,
            "mimeType": "application/vnd.google-apps.folder"
        },
        fields="id,name"
    ).execute()

    print("Drive folder created:", folder["name"])

    return folder["id"]


def upload_file(local_path, remote_name=None):
    local_path = Path(local_path)

    if not local_path.is_file():
        raise FileNotFoundError(local_path)

    service = get_service()
    folder_id = get_or_create_folder(service)

    filename = remote_name or local_path.name

    metadata = {
        "name": filename,
        "parents": [folder_id]
    }

    media = MediaFileUpload(
        str(local_path),
        mimetype="video/mp4",
        resumable=True,
        chunksize=CHUNK_SIZE
    )

    request = service.files().create(
        body=metadata,
        media_body=media,
        fields="id,name,size,mimeType"
    )

    response = None

    while response is None:
        status, response = request.next_chunk()

        if status:
            print(
                f"Upload progress: {int(status.progress() * 100)}%"
            )

    print("UPLOAD SUCCESS:", response["name"])
    print("Drive file ID:", response["id"])

    return response["id"]


def download_file(file_id, destination):
    service = get_service()

    request = service.files().get_media(
        fileId=file_id
    )

    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    with open(destination, "wb") as file:
        downloader = MediaIoBaseDownload(
            file,
            request,
            chunksize=CHUNK_SIZE
        )

        done = False

        while not done:
            status, done = downloader.next_chunk()

            if status:
                print(
                    f"Download progress: "
                    f"{int(status.progress() * 100)}%"
                )

    print("DOWNLOAD SUCCESS:", destination)

    return destination


def delete_file(file_id):
    service = get_service()

    service.files().delete(
        fileId=file_id
    ).execute()

    print("DRIVE FILE DELETED:", file_id)


if __name__ == "__main__":
    print("KENN Google Drive Storage Module")
    print("Functions: upload_file, download_file, delete_file")
