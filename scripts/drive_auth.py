"""Connect Google Drive, where DotPost keeps videos and images until they are posted.

DotPost only sees files it created itself (the drive.file scope), never the rest
of your Drive. This saves the sign-in, encrypted, in your Supabase project and
makes a "DotPost" folder. Put the folder id it prints in .env as DRIVE_FOLDER_ID.

Run on your own computer:  python -m scripts.drive_auth
"""

import httpx

from scripts._common import dotpost_store, google_sign_in
from dotpost.connections import save_connection
from dotpost.drive import SCOPES


def main():
    store, cipher = dotpost_store()
    creds = google_sign_in(SCOPES)
    folder = httpx.post("https://www.googleapis.com/drive/v3/files", params={"fields": "id,name"},
                        headers={"Authorization": f"Bearer {creds['access_token']}"},
                        json={"name": "DotPost", "mimeType": "application/vnd.google-apps.folder"})
    folder.raise_for_status()
    save_connection(store, cipher, "google_drive", creds)
    print("Google Drive connected.")
    print(f"Add this line to .env (and as a GitHub Actions variable): DRIVE_FOLDER_ID={folder.json()['id']}")


if __name__ == "__main__":
    main()
