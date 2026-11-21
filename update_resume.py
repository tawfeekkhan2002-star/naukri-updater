import os
import json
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

# Strip IP-bound Akamai cookies and the expired 1-hour nauk_at token
SKIP_COOKIES = {"ak_bmsc", "bm_sv", "bm_sz", "_abck", "nauk_at"}


def generate_file_key():
    """Generates a 14-character Naukri fileKey starting with 'U'."""
    chars = string.ascii_letters + string.digits
    return "U" + "".join(random.choices(chars, k=13))


def load_clean_cookies(session, cookie_string):
    """Loads Naukri cookies into the session while stripping Akamai & expired nauk_at cookies."""
    for item in cookie_string.split(";"):
        if "=" in item:
            name, value = item.strip().split("=", 1)
            if name not in SKIP_COOKIES:
                session.cookies.set(name, value, domain=".naukri.com")


def refresh_access_token(session, fallback_bearer):
    """Calls Naukri's login-status endpoint to mint a fresh 1-hour nauk_at token using nauk_rt."""
    print("Refreshing 1-hour access token via login-status...")
    try:
        res = session.get(
            "https://www.naukri.com/central-login-services/v0/credentials/login-status",
            headers={
                "accept": "application/json",
                "accept-language": "en-US,en;q=0.9",
                "appid": "105",
                "content-type": "application/json",
                "referer": "https://www.naukri.com/mnjuser/profile?id=&altresid=",
                "sec-fetch-dest": "empty",
                "sec-fetch-mode": "cors",
                "sec-fetch-site": "same-origin",
                "systemid": "jobseeker",
                "user-agent": USER_AGENT,
                "x-requested-with": "XMLHttpRequest",
            },
            timeout=20,
        )
        print(f"Login-Status HTTP: {res.status_code}")
    except Exception as e:
        print(f"Token refresh warning: {e}")

    fresh_token = session.cookies.get("nauk_at")
    if fresh_token:
        print("✅ Fresh nauk_at token minted.")
        return f"Bearer {fresh_token}"

    print("⚠️ No new nauk_at cookie returned; falling back to saved NAUKRI_BEARER.")
    return fallback_bearer


def update_fullprofile_field(session, active_bearer, profile_id, field_name, field_value):
    """Updates a single field (resumeHeadline, keySkills, or summary) on Naukri."""
    print(f"Updating {field_name} from profile_data.json...")
    headers = {
        "accept": "application/json",
        "accept-language": "en-US,en;q=0.9",
        "appid": "105",
        "authorization": active_bearer,
        "clientid": "d3skt0p",
        "content-type": "application/json",
        "origin": "https://www.naukri.com",
        "referer": "https://www.naukri.com/mnjuser/profile?action=modalOpen",
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-origin",
        "systemid": "Naukri",
        "user-agent": USER_AGENT,
        "x-http-method-override": "PUT",
        "x-requested-with": "XMLHttpRequest",
    }

    res = session.post(
        "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v1/users/self/fullprofiles",
        headers=headers,
        json={
            "profile": {
                field_name: field_value
            },
            "profileId": profile_id,
        },
        timeout=30,
    )

    print(f"{field_name} Status: {res.status_code} | Response: {res.text}")
    if res.status_code in [200, 204]:
        print(f"✅ Successfully updated {field_name}.")
    elif res.status_code == 401:
        print(f"TOKEN EXPIRED (401) during {field_name} update.")
        exit(1)
    else:
        print(f"Failed to update {field_name} (HTTP {res.status_code}).")
        exit(1)


def sync_profile_data(session, active_bearer, profile_id):
    """Reads profile_data.json and syncs supported sections to Naukri."""
    if not os.path.exists("profile_data.json"):
        print("profile_data.json not found. Skipping profile field updates.")
        return

    with open("profile_data.json", "r", encoding="utf-8") as f:
        data = json.load(f)

    # 1. Resume Headline
    headline = data.get("resumeHeadline", "").strip()
    if headline:
        time.sleep(random.randint(3, 7))
        update_fullprofile_field(session, active_bearer, profile_id, "resumeHeadline", headline)

    # 2. Key Skills (accepts either a comma-separated string or a JSON list)
    raw_skills = data.get("keySkills")
    if isinstance(raw_skills, list):
        skills = ",".join(s.strip() for s in raw_skills if s.strip())
    elif isinstance(raw_skills, str):
        skills = ",".join(s.strip() for s in raw_skills.split(",") if s.strip())
    else:
        skills = ""

    if skills:
        time.sleep(random.randint(3, 7))
        update_fullprofile_field(session, active_bearer, profile_id, "keySkills", skills)

    # 3. Profile Summary
    summary = data.get("summary", "").strip()
    if summary:
        time.sleep(random.randint(3, 7))
        update_fullprofile_field(session, active_bearer, profile_id, "summary", summary)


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

    # Inject your Naukri auth cookies (without Akamai or expired nauk_at cookies)
    load_clean_cookies(session, COOKIE_STRING)

    # Mint a fresh 1-hour Bearer token using your long-lived nauk_rt cookie
    active_bearer = refresh_access_token(session, BEARER_TOKEN)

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
        "authorization": active_bearer,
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
        print("✅ Successfully updated Naukri resume.")
    elif save_res.status_code == 401:
        print("TOKEN EXPIRED (401). Refresh NAUKRI_COOKIE in GitHub Secrets.")
        exit(1)
    else:
        print(f"Failed to link (HTTP {save_res.status_code}).")
        exit(1)

    # Step 3: Update Resume Headline, Key Skills, and Summary from profile_data.json
    sync_profile_data(session, active_bearer, PROFILE_ID)


if __name__ == "__main__":
    main()
