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


def get_fullprofile_headers(active_bearer):
    """Common headers for Naukri's fullprofiles and self endpoints."""
    return {
        "accept": "application/json",
        "accept-language": "en-US,en;q=0.9",
        "appid": "105",
        "authorization": active_bearer,
        "clientid": "d3skt0p",
        "content-type": "application/json",
        "origin": "https://www.naukri.com",
        "referer": "https://www.naukri.com/mnjuser/profile?id=&altresid=&action=modalOpen",
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-origin",
        "systemid": "Naukri",
        "user-agent": USER_AGENT,
        "x-http-method-override": "PUT",
        "x-requested-with": "XMLHttpRequest",
    }


def update_fullprofile_field(session, active_bearer, profile_id, field_name, field_value):
    """Updates a single field (resumeHeadline, keySkills, or summary) on Naukri."""
    print(f"Updating {field_name} from profile_data.json...")
    res = session.post(
        "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v1/users/self/fullprofiles",
        headers=get_fullprofile_headers(active_bearer),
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


def fetch_existing_itskills(session, active_bearer):
    """Fetches existing IT skill names (lowercase) from Naukri. Returns None on failure."""
    headers = get_fullprofile_headers(active_bearer)
    headers.pop("x-http-method-override", None)
    try:
        res = session.get(
            "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v2/users/self?expand_level=4",
            headers=headers,
            timeout=20,
        )
        if res.status_code != 200:
            print(f"⚠️ Could not fetch existing IT skills (HTTP {res.status_code}). Skipping to avoid duplicates.")
            return None

        existing_names = set()
        for item in res.json().get("itskills", []):
            skill_name = (
                item.get("entitySkill")
                or item.get("skill")
                or item.get("name")
                or ""
            ).strip().lower()
            if skill_name:
                existing_names.add(skill_name)

        print(f"Found {len(existing_names)} existing IT skill(s) on Naukri.")
        return existing_names
    except Exception as e:
        print(f"⚠️ Error fetching existing IT skills ({e}). Skipping to avoid duplicates.")
        return None


def update_itskills(session, active_bearer, profile_id, itskills_list):
    """Adds IT skills from profile_data.json ONLY if not already on Naukri and deduplicated within the file."""
    if not itskills_list:
        return

    existing_names = fetch_existing_itskills(session, active_bearer)
    if existing_names is None:
        return  # Abort safely so we never create duplicates

    new_skills_payload = []
    seen_in_file = set()

    for skill in itskills_list:
        name = str(skill.get("name", "")).strip()
        if not name:
            continue

        name_lower = name.lower()

        if name_lower in existing_names:
            print(f"⏭️ Skipping IT skill '{name}' (already exists on Naukri).")
            continue

        if name_lower in seen_in_file:
            print(f"⏭️ Skipping IT skill '{name}' (duplicate in profile_data.json).")
            continue

        seen_in_file.add(name_lower)

        last_used = str(skill.get("lastUsed", datetime.now().year)).strip()
        entry = {
            "entitySkill": name,
            "version": str(skill.get("version", "")).strip(),
            "lastUsed": {
                "id": last_used,
                "value": f" {last_used}  ",
            },
            "experienceTime": {
                "year": str(skill.get("years", "0")).strip(),
                "month": str(skill.get("months", "0")).strip(),
            },
            "sid": -1,
        }

        if skill.get("entitySkillId"):
            entry["entitySkillId"] = str(skill["entitySkillId"])

        new_skills_payload.append(entry)

    if not new_skills_payload:
        print("✅ All IT skills from profile_data.json already exist. Nothing to add.")
        return

    print(f"Adding {len(new_skills_payload)} new IT skill(s) to Naukri...")
    res = session.post(
        "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v1/users/self/fullprofiles",
        headers=get_fullprofile_headers(active_bearer),
        json={
            "itskills": new_skills_payload,
            "profileId": profile_id,
        },
        timeout=30,
    )

    print(f"itskills Status: {res.status_code} | Response: {res.text}")
    if res.status_code in [200, 204]:
        print("✅ Successfully added new IT Skills.")
    elif res.status_code == 401:
        print("TOKEN EXPIRED (401) during itskills update.")
        exit(1)
    else:
        print(f"Failed to add IT Skills (HTTP {res.status_code}).")
        exit(1)
def fetch_existing_projects(session, active_bearer):
    """Fetches existing projects from Naukri mapped by lowercase title. Returns None on failure."""
    headers = get_fullprofile_headers(active_bearer)
    headers.pop("x-http-method-override", None)
    try:
        res = session.get(
            "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v2/users/self?expand_level=4",
            headers=headers,
            timeout=20,
        )
        if res.status_code != 200:
            print(f"⚠️ Could not fetch existing projects (HTTP {res.status_code}). Skipping to avoid duplicates.")
            return None

        existing_map = {}
        for item in res.json().get("projects", []):
            title = (item.get("projectTitle") or "").strip().lower()
            if title:
                existing_map[title] = item

        print(f"Found {len(existing_map)} existing project(s) on Naukri.")
        return existing_map
    except Exception as e:
        print(f"⚠️ Error fetching existing projects ({e}). Skipping to avoid duplicates.")
        return None


def update_projects(session, active_bearer, profile_id, projects_list):
    """Overrides/updates projects from profile_data.json without creating duplicates."""
    if not projects_list:
        return

    existing_map = fetch_existing_projects(session, active_bearer)
    if existing_map is None:
        return  # Abort safely so we never create duplicates

    payload_projects = []
    seen_titles = set()

    for proj in projects_list:
        title = str(proj.get("projectTitle", "")).strip()
        if not title:
            continue

        title_lower = title.lower()
        if title_lower in seen_titles:
            print(f"⏭️ Skipping duplicate project '{title}' in profile_data.json.")
            continue
        seen_titles.add(title_lower)

        existing = existing_map.get(title_lower, {})

        # Support teamSize as either an integer (e.g. 1) or a dict ({"id": 1, "value": 1})
        raw_team = proj.get("teamSize", 1)
        team_size = raw_team if isinstance(raw_team, dict) else {"id": int(raw_team), "value": int(raw_team)}

        # Support skills as either a comma-separated string or a list
        raw_skills = proj.get("skills", "")
        skills_str = ", ".join(s.strip() for s in raw_skills if s.strip()) if isinstance(raw_skills, list) else str(raw_skills).strip()

        entry = {
            "clientName": str(proj.get("clientName", "Personal Project")).strip(),
            "startDate": str(proj.get("startDate", "")).strip(),
            "employmentType": str(proj.get("employmentType", "Full Time")).strip(),
            "isOnSiteProject": bool(proj.get("isOnSiteProject", False)),
            "projectDetails": str(proj.get("projectDetails", "")).strip(),
            "projectLocation": proj.get("projectLocation", None),
            "projectTitle": title,
            "skills": skills_str,
            "teamSize": team_size,
            "designation": proj.get("designation", {"id": 10, "value": "Programmer"}),
            "role": str(proj.get("role", "")).strip(),
            "eduExpFlag": proj.get("eduExpFlag", 0),
            "eduExpId": str(proj.get("eduExpId", "0")),
        }

        if proj.get("endDate"):
            entry["endDate"] = str(proj["endDate"]).strip()

        # Reuse existing IDs so Naukri overrides the project in place instead of duplicating it
        project_id = proj.get("projectId") or existing.get("projectId")
        if project_id:
            entry["projectId"] = str(project_id)

        client_id = proj.get("projectClientId") or existing.get("projectClientId")
        if client_id:
            entry["projectClientId"] = str(client_id)

        payload_projects.append(entry)

    if not payload_projects:
        return

    print(f"Syncing {len(payload_projects)} project(s) to Naukri...")
    res = session.post(
        "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v1/users/self/fullprofiles",
        headers=get_fullprofile_headers(active_bearer),
        json={
            "profileId": profile_id,
            "projects": payload_projects,
        },
        timeout=30,
    )

    print(f"projects Status: {res.status_code} | Response: {res.text}")
    if res.status_code in [200, 204]:
        print("✅ Successfully synced Projects.")
    elif res.status_code == 401:
        print("TOKEN EXPIRED (401) during projects update.")
        exit(1)
    else:
        print(f"Failed to sync Projects (HTTP {res.status_code}).")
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

    # 2. Key Skills (deduplicated case-insensitively, accepts string or JSON list)
    raw_skills = data.get("keySkills")
    items = (
        raw_skills
        if isinstance(raw_skills, list)
        else raw_skills.split(",") if isinstance(raw_skills, str) else []
    )
    seen_keys = set()
    unique_skills = []
    for s in items:
        clean = str(s).strip()
        if clean and clean.lower() not in seen_keys:
            seen_keys.add(clean.lower())
            unique_skills.append(clean)

    if unique_skills:
        time.sleep(random.randint(3, 7))
        update_fullprofile_field(session, active_bearer, profile_id, "keySkills", ",".join(unique_skills))

    # 3. Profile Summary
    summary = data.get("summary", "").strip()
    if summary:
        time.sleep(random.randint(3, 7))
        update_fullprofile_field(session, active_bearer, profile_id, "summary", summary)

    # 4. IT Skills (add-only & deduplicated)
    itskills = data.get("itskills", [])
    if isinstance(itskills, list) and itskills:
        time.sleep(random.randint(3, 7))
        update_itskills(session, active_bearer, profile_id, itskills)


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

    # Step 3: Update Resume Headline, Key Skills, Summary, and IT Skills from profile_data.json
    sync_profile_data(session, active_bearer, PROFILE_ID)

    # 5. Projects (override in place & deduplicated)
    projects = data.get("projects", [])
    if isinstance(projects, list) and projects:
        time.sleep(random.randint(3, 7))
        update_projects(session, active_bearer, profile_id, projects)


if __name__ == "__main__":
    main()
