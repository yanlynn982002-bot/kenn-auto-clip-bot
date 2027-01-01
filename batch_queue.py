
import os
from pathlib import Path

from drive_storage import (
    get_service,
    get_or_create_folder,
    upload_file,
    download_file,
    delete_file,
)

PREFIX = "kenn-batch-"
PENDING = "-pending.mp4"
PROCESSING = "-processing.mp4"


def enqueue(local_path):
    """Upload a completed recording batch into the Drive queue."""

    local_path = Path(local_path)

    if not local_path.is_file():
        raise FileNotFoundError(local_path)

    batch_name = f"{PREFIX}{local_path.stem}{PENDING}"

    file_id = upload_file(
        local_path,
        remote_name=batch_name
    )

    print("QUEUE ENQUEUED:", batch_name)
    print("QUEUE ID:", file_id)

    return file_id


def list_pending():
    """Return pending batches in oldest-first order."""

    service = get_service()
    folder_id = get_or_create_folder(service)

    query = (
        f"'{folder_id}' in parents "
        f"and name contains '{PREFIX}' "
        "and trashed=false"
    )

    result = service.files().list(
        q=query,
        spaces="drive",
        orderBy="createdTime",
        pageSize=1000,
        fields="files(id,name,size,createdTime)"
    ).execute()

    files = result.get("files", [])

    return [
        item for item in files
        if item["name"].endswith(PENDING)
    ]


def claim_batch(file_id):
    """Mark a pending batch as being processed."""

    service = get_service()

    item = service.files().get(
        fileId=file_id,
        fields="id,name"
    ).execute()

    name = item["name"]

    if not name.endswith(PENDING):
        raise RuntimeError("Batch is not pending")

    new_name = name[:-len(PENDING)] + PROCESSING

    service.files().update(
        fileId=file_id,
        body={"name": new_name}
    ).execute()

    print("QUEUE CLAIMED:", new_name)

    return new_name


def release_batch(file_id):
    """Return an unsuccessful batch to pending status."""

    service = get_service()

    item = service.files().get(
        fileId=file_id,
        fields="id,name"
    ).execute()

    name = item["name"]

    if name.endswith(PROCESSING):
        new_name = name[:-len(PROCESSING)] + PENDING

        service.files().update(
            fileId=file_id,
            body={"name": new_name}
        ).execute()

        print("QUEUE RELEASED:", new_name)


def fetch_batch(file_id, destination):
    """Download a batch from Drive for processing."""

    destination = Path(destination)

    download_file(file_id, destination)

    if not destination.is_file() or destination.stat().st_size == 0:
        raise RuntimeError("Downloaded batch is missing or empty")

    print("QUEUE DOWNLOAD COMPLETE:", destination)

    return destination


def acknowledge_batch(file_id):
    """
    Permanently remove a batch from Drive.
    Call ONLY after successful Telegram delivery.
    """

    delete_file(file_id)

    print("QUEUE ACKNOWLEDGED:", file_id)


def recover_processing_batches():
    """
    Return interrupted processing batches to pending.
    Run only when no other processor is active.
    """

    service = get_service()
    folder_id = get_or_create_folder(service)

    query = (
        f"'{folder_id}' in parents "
        f"and name contains '{PREFIX}' "
        "and trashed=false"
    )

    result = service.files().list(
        q=query,
        spaces="drive",
        orderBy="createdTime",
        pageSize=1000,
        fields="files(id,name)"
    ).execute()

    recovered = 0

    for item in result.get("files", []):
        if item["name"].endswith(PROCESSING):
            release_batch(item["id"])
            recovered += 1

    print("RECOVERED BATCHES:", recovered)

    return recovered


if __name__ == "__main__":
    print("KENN AUTO CLIP BATCH QUEUE")
    print("Pending batches:", len(list_pending()))

    for batch in list_pending():
        print(
            batch["id"],
            batch["name"],
            batch.get("size", "unknown"),
            batch.get("createdTime", "")
        )
