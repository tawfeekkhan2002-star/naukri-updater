import os
import time
import random
import requests

PROFILE_ID = os.environ.get("PROFILE_ID")
BEARER_TOKEN = os.environ.get("NAUKRI_BEARER")
COOKIE_STRING = os.environ.get("NAUKRI_COOKIE")

def main():
    if not all([PROFILE_ID, BEARER_TOKEN, COOKIE_STRING]):
        print("Missing credentials in GitHub Secrets.")
        exit(1)

    print("Starting Naukri Update...")
    time.sleep(random.randint(10, 60)) # Anti-bot delay

    headers = {
        "accept-language": "en-US,en;q=0.9",
        "appid": "105",
        "authorization": BEARER_TOKEN,
        "cookie": COOKIE_STRING,
        "origin": "https://www.naukri.com",
        "referer": "https://www.naukri.com/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36",
    }

    print("Uploading file to validation endpoint...")
    with open("Resume.pdf", "rb") as f:
        upload_res = requests.post(
            "https://filevalidation.naukri.com/file",
            headers={**headers, "systemid": "fileupload"},
            files={"file": ("Resume.pdf", f, "application/pdf")},
            data={"formKey": "F51f8e7e54e205", "fileName": "Resume.pdf", "uploadCallback": "true", "fileKey": "Uw1essIhUP1yza"}
        )

    if upload_res.status_code == 401:
        print("TOKEN EXPIRED. Workflow failing. Please run Colab script.")
        exit(1)
    elif upload_res.status_code != 200:
        print(f"Upload failed: {upload_res.text}")
        exit(1)

    print("Linking resume to profile...")
    save_res = requests.post(
        f"https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v0/users/self/profiles/{PROFILE_ID}/advResume",
        headers={**headers, "content-type": "application/json", "x-http-method-override": "PUT"},
        json={"textCV": {"formKey": "F51f8e7e54e205", "fileKey": "Uw1essIhUP1yza", "textCvContent": None}}
    )

    if save_res.status_code == 200:
        print("Successfully updated Naukri profile.")
    else:
        print(f"Failed to link: {save_res.text}")
        exit(1)

if __name__ == "__main__":
    main()
