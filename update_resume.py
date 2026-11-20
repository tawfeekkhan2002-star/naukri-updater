import os
import time
import random
import string
import requests
from datetime import datetime

PROFILE_ID = os.environ.get("PROFILE_ID")
BEARER_TOKEN = os.environ.get("NAUKRI_BEARER")
COOKIE_STRING = os.environ.get("NAUKRI_COOKIE")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/157.0.0.0 Safari/537.36"
)


def generate_file_key(length=14):
    chars = string.ascii_letters + string.digits
    return "".join(random.choices(chars, k=length))


def load_cookies_into_session(session, cookie_string):
    """Parses raw Cookie header string into a requests.Session."""
    for item in cookie_string.split(";"):
        if "=" in item:
            name, value = item.strip().split("=", 1)
            session.cookies.set(name, value, domain=".naukri.com")


def refresh_access_token(session, fallback_bearer):
    """Attempts to silently refresh the 1-hour nauk_at token using saved cookies."""
    print("Checking/refreshing session token...")
    try:
        res = session.get(
            "https://www.naukri.com/mnjuser/profile?id=&altresid",
            headers={
                "user-agent": USER_AGENT,
                "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "accept-language": "en-US,en;q=0.9",
            },
            timeout=20,
        )
        print(f"Session check HTTP status: {res.status_code}")
    except Exception as e:
        print(f"Session check warning: {e}")

    # Grab updated nauk_at from session cookies if Naukri refreshed it
    fresh_token = session.cookies.get("nauk_at")
    if fresh_token:
        return f"Bearer {fresh_token}"
    return fallback_bearer


def main():
    if not all([PROFILE_ID, BEARER_TOKEN, COOKIE_STRING]):
        print("Missing credentials in GitHub Secrets.")
        exit(1)

    print("Starting Naukri Resume Update...")
    # Random delay (15–90 seconds) so requests never hit at the exact same second
    delay = random.randint(15, 90)
    print(f"Waiting {delay}s before request...")
    time.sleep(delay)

    session = requests.Session()
    load_cookies_into_session(session, COOKIE_STRING)

    active_bearer = refresh_access_token(session, BEARER_TOKEN)
    today = datetime.now().strftime("%d-%m-%Y")
    upload_filename = f"Tawfeek_Java_Full_Stack_{today}.pdf"
    file_key = generate_file_key()

    base_headers = {
        "accept": "application/json",
        "accept-language": "en-US,en;q=0.9",
        "appid": "105",
        "authorization": active_bearer,
        "origin": "https://www.naukri.com",
        "referer": "https://www.naukri.com/mnjuser/profile?id=&altresid",
        "user-agent": USER_AGENT,
    }

    # Step 1: Upload PDF to file validation endpoint
    print(f"Uploading {upload_filename} (fileKey: {file_key})...")
    with open("Resume.pdf", "rb") as f:
        upload_res = session.post(
            "https://filevalidation.naukri.com/file",
            headers={**base_headers, "systemid": "fileupload"},
            files={"file": (upload_filename, f, "application/pdf")},
            data={
                "formKey": "F51f8e7e54e205",
                "fileName": upload_filename,
                "uploadCallback": "true",
                "fileKey": file_key,
            },
            timeout=30,
        )

    print(f"Upload Status: {upload_res.status_code}")
    if upload_res.status_code in [401, 403]:
        print("SESSION EXPIRED OR BLOCKED. Refresh NAUKRI_COOKIE in GitHub Secrets.")
        exit(1)
    elif upload_res.status_code != 200:
        print(f"Upload failed: {upload_res.text}")
        exit(1)

    # Step 2: Link uploaded file to your Naukri profile
    print("Linking resume to profile...")
    save_headers = {
        **base_headers,
        "content-type": "application/json",
        "systemid": "105",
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

    print(f"Link Status: {save_res.status_code}")
    if save_res.status_code in [200, 204]:
        print("✅ Successfully updated Naukri profile.")
    else:
        print(f"Failed to link (HTTP {save_res.status_code}): {save_res.text}")
        exit(1)


if __name__ == "__main__":
    main()
