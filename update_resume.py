import os
import time
import random
import string
import requests
from datetime import datetime

PROFILE_ID = os.environ.get("PROFILE_ID")
BEARER_TOKEN = os.environ.get("NAUKRI_BEARER")
COOKIE_STRING = os.environ.get("NAUKRI_COOKIE")

def generate_file_key(length=14):
    chars = string.ascii_letters + string.digits
    return ''.join(random.choices(chars, k=length))

def main():
    if not all([PROFILE_ID, BEARER_TOKEN, COOKIE_STRING]):
        print("Missing credentials in GitHub Secrets.")
        exit(1)

    print("Starting Naukri Update...")
    time.sleep(random.randint(10, 60))

    today = datetime.now().strftime("%d-%m-%Y")
    upload_filename = f"Tawfeek_Java_Full_Stack_{today}.pdf"
    file_key = generate_file_key()

    base_headers = {
        "accept": "application/json",
        "accept-language": "en-US,en;q=0.9",
        "appid": "105",
        "authorization": BEARER_TOKEN,
        "cookie": COOKIE_STRING,
        "origin": "https://www.naukri.com",
        "referer": "https://www.naukri.com/mnjuser/profile?id=&altresid",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36",
    }

    print(f"Uploading {upload_filename} (fileKey: {file_key})...")
    with open("Resume.pdf", "rb") as f:
        upload_res = requests.post(
            "https://filevalidation.naukri.com/file",
            headers={**base_headers, "systemid": "fileupload"},
            files={"file": (upload_filename, f, "application/pdf")},
            data={
                "formKey": "F51f8e7e54e205",
                "fileName": upload_filename,
                "uploadCallback": "true",
                "fileKey": file_key,
            },
        )

    print(f"Upload Status: {upload_res.status_code}")
    if upload_res.status_code == 401:
        print("TOKEN EXPIRED. Please run the Colab script.")
        exit(1)
    elif upload_res.status_code != 200:
        print(f"Upload failed: {upload_res.text}")
        exit(1)

    print("Linking resume to profile...")
    save_headers = {
        **base_headers,
        "content-type": "application/json",
        "systemid": "105",
        "x-http-method-override": "PUT",
        "x-requested-with": "XMLHttpRequest",
    }

    save_res = requests.post(
        f"https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v0/users/self/profiles/{PROFILE_ID}/advResume",
        headers=save_headers,
        json={
            "textCV": {
                "formKey": "F51f8e7e54e205",
                "fileKey": file_key,
                "textCvContent": None,
            }
        },
    )

    print(f"Link Status: {save_res.status_code}")
    if save_res.status_code in [200, 204]:
        print("✅ Successfully updated Naukri profile.")
    else:
        print(f"Failed to link (HTTP {save_res.status_code}): {save_res.text}")
        exit(1)

if __name__ == "__main__":
    main()
