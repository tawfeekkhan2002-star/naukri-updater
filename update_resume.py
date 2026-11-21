import os
import time
import random
import string
from datetime import datetime
from curl_cffi import requests, CurlMime

PROFILE_ID = os.environ.get("PROFILE_ID")
BEARER_TOKEN = os.environ.get("NAUKRI_BEARER")
COOKIE_STRING = os.environ.get("NAUKRI_COOKIE")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/157.0.0.0 Safari/537.36"
)

# Akamai cookies tied to your home/Colab IP that trigger 403 on GitHub Actions
AKAMAI_COOKIES = {"ak_bmsc", "bm_sv", "bm_sz", "_abck"}


def generate_file_key():
    """Generates a 14-character Naukri fileKey starting with 'U'."""
    chars = string.ascii_letters + string.digits
    return "U" + "".join(random.choices(chars, k=13))


def load_clean_cookies(session, cookie_string):
    """Loads Naukri cookies into the session while stripping IP-bound Akamai cookies."""
    for item in cookie_string.split(";"):
        if "=" in item:
            name, value = item.strip().split("=", 1)
            if name not in AKAMAI_COOKIES:
                session.cookies.set(name, value, domain=".naukri.com")


def main():
    if not all([PROFILE_ID, BEARER_TOKEN, COOKIE_STRING]):
        print("Missing credentials in GitHub Secrets.")
        exit(1)

    print("Starting Naukri Resume Update...")
    delay = random.randint(15, 45)
    print(f"Waiting {delay}s before request...")
    time.sleep(delay)

    session = requests.Session(impersonate="chrome")

    # Warm up session so Akamai issues fresh cookies for this runner's IP
    print("Warming up session with Naukri...")
    warm_res = session.get("https://www.naukri.com/", timeout=20)
    print(f"Warmup Status: {warm_res.status_code}")

    # Inject your Naukri auth cookies (without the old Akamai cookies)
    load_clean_cookies(session, COOKIE_STRING)

    today = datetime.now().strftime("%d-%m-%Y")
    upload_filename = f"Tawfeek_Java_Full_Stack_{today}.pdf"
    file_key = generate_file_key()

    # Step 1: Upload PDF to validation endpoint
    print(f"Uploading {upload_filename} (fileKey: {file_key})...")
    upload_headers = {
        "accept": "application/json, text/javascript, */*; q=0.01",
        "accept-language": "en-US,en;q=0.9",
        "appid": "105",
        "origin": "https://www.naukri.com",
        "referer": "https://www.naukri.com/",
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-site",
        "systemid": "fileupload",
        "user-agent": USER_AGENT,
    }

    with open("Resume.pdf", "rb") as f:
        pdf_bytes = f.read()

    mp = CurlMime()
    mp.addpart(name="formKey", data="F51f8e7e54e205")
    mp.addpart(name="file", content_type="application/pdf", filename=upload_filename, data=pdf_bytes)
    mp.addpart(name="fileName", data=upload_filename)
    mp.addpart(name="uploadCallback", data="true")
    mp.addpart(name="fileKey", data=file_key)

    upload_res = session.post(
        "https://filevalidation.naukri.com/file",
        headers=upload_headers,
        multipart=mp,
        timeout=30,
    )

    print(f"Upload Status: {upload_res.status_code}")
    if upload_res.status_code != 200 or file_key not in upload_res.text:
        print(f"Upload failed: {upload_res.text}")
        exit(1)

    # Step 2: Link uploaded file to your Naukri profile
    print("Linking resume to profile...")
    save_headers = {
        "accept": "application/json",
        "accept-language": "en-US,en;q=0.9",
        "appid": "105",
        "authorization": BEARER_TOKEN,
        "content-type": "application/json",
        "origin": "https://www.naukri.com",
        "referer": "https://www.naukri.com/mnjuser/profile",
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-origin",
        "systemid": "105",
        "user-agent": USER_AGENT,
        "x-http-method-override": "PUT",
        "x-requested-with": "XMLHttpRequest",
    }

    save_res = session.post(
        f"https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v0/users/self/profiles/{PROFILE_ID}/advResume",
        headers=save_headers,
        json={
            "textCV": {
                "formKey": "F51f8e7e54e205",
                "fileKey": file_key,
                "textCvContent": None,
            }
        },
        timeout=30,
    )

    print(f"Link Status: {save_res.status_code} | Response: {save_res.text}")
    if save_res.status_code in [200, 204]:
        print("✅ Successfully updated Naukri profile.")
    elif save_res.status_code == 401:
        print("TOKEN EXPIRED (401). Refresh NAUKRI_BEARER and NAUKRI_COOKIE.")
        exit(1)
    else:
        print(f"Failed to link (HTTP {save_res.status_code}).")
        exit(1)


if __name__ == "__main__":
    main()
