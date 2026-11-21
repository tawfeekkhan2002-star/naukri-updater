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


def get_fullprofile_headers(active_bearer, method_override="PUT"):
    """Common headers for Naukri's profile endpoints."""
    headers = {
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
        "x-requested-with": "XMLHttpRequest",
    }
    if method_override:
        headers["x-http-method-override"] = method_override
    return headers


def update_fullprofile_field(session, active_bearer, profile_id, field_name, field_value):
    """Updates a single field (resumeHeadline, keySkills, or summary) on Naukri."""
    print(f"Updating {field_name} from profile_data.json...")
    res = session.post(
        "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v1/users/self/fullprofiles",
        headers=get_fullprofile_headers(active_bearer, "PUT"),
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


def fetch_self_profile(session, active_bearer):
    """Fetches the full current profile from Naukri. Returns None on failure."""
    try:
        res = session.get(
            "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v2/users/self?expand_level=4",
            headers=get_fullprofile_headers(active_bearer, method_override=None),
            timeout=20,
        )
        if res.status_code != 200:
            print(f"⚠️ Could not fetch current profile (HTTP {res.status_code}).")
            return None
        return res.json()
    except Exception as e:
        print(f"⚠️ Error fetching current profile ({e}).")
        return None


def delete_itskill(session, active_bearer, profile_id, skill_id, name=""):
    """Deletes a single IT skill from Naukri by its ID."""
    print(f"🗑️ Deleting extra/removed IT skill '{name}' (ID: {skill_id})...")
    res = session.post(
        f"https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v0/users/self/profiles/{profile_id}/itskills/{skill_id}",
        headers=get_fullprofile_headers(active_bearer, "DELETE"),
        timeout=30,
    )
    print(f"Delete IT Skill Status: {res.status_code}")
    if res.status_code == 401:
        print("TOKEN EXPIRED (401) during IT skill deletion.")
        exit(1)
    elif res.status_code not in [200, 204]:
        print(f"⚠️ Warning: Failed to delete IT skill {skill_id} (HTTP {res.status_code}): {res.text}")


def update_itskills(session, active_bearer, profile_id, itskills_list, current_profile):
    """Strictly syncs IT Skills so Naukri matches profile_data.json (updates existing, adds new, deletes extras)."""
    if current_profile is None:
        print("⚠️ Skipping IT skills sync because current profile could not be fetched.")
        return

    existing_itskills = current_profile.get("itskills", [])
    print(f"Found {len(existing_itskills)} existing IT skill(s) on Naukri.")

    used_existing_ids = set()
    payload_skills = []
    seen_in_file = set()

    for skill in itskills_list:
        name = str(skill.get("name", "")).strip()
        if not name:
            continue

        name_lower = name.lower()
        if name_lower in seen_in_file:
            print(f"⏭️ Skipping duplicate IT skill '{name}' in profile_data.json.")
            continue
        seen_in_file.add(name_lower)

        # Match against an unused existing IT skill on Naukri by name
        matched = None
        for ex in existing_itskills:
            ex_id = ex.get("id") or ex.get("sid")
            ex_name = (
                ex.get("entitySkill")
                or ex.get("skill")
                or ex.get("name")
                or ""
            ).strip().lower()
            if ex_name == name_lower and ex_id and ex_id not in used_existing_ids:
                matched = ex
                used_existing_ids.add(ex_id)
                break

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
            "sid": matched.get("sid", -1) if matched else -1,
        }

        if matched and matched.get("id"):
            entry["id"] = matched["id"]

        skill_entity_id = skill.get("entitySkillId") or (matched.get("entitySkillId") if matched else None)
        if skill_entity_id:
            entry["entitySkillId"] = str(skill_entity_id)

        payload_skills.append(entry)

    # 1. Delete any existing IT skills on Naukri that are not in profile_data.json (including old duplicates)
    for ex in existing_itskills:
        ex_id = ex.get("id") or ex.get("sid")
        ex_name = (ex.get("entitySkill") or ex.get("skill") or ex.get("name") or "").strip()
        if ex_id and ex_id not in used_existing_ids:
            time.sleep(random.randint(2, 5))
            delete_itskill(session, active_bearer, profile_id, ex_id, ex_name)

    # 2. Push the IT skills from profile_data.json
    if not payload_skills:
        print("✅ IT Skills section cleared to match profile_data.json.")
        return

    print(f"Syncing {len(payload_skills)} IT skill(s) to Naukri...")
    res = session.post(
        "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v1/users/self/fullprofiles",
        headers=get_fullprofile_headers(active_bearer, "PUT"),
        json={
            "itskills": payload_skills,
            "profileId": profile_id,
        },
        timeout=30,
    )

    print(f"itskills Status: {res.status_code} | Response: {res.text}")
    if res.status_code in [200, 204]:
        print("✅ Successfully synced IT Skills.")
    elif res.status_code == 401:
        print("TOKEN EXPIRED (401) during itskills update.")
        exit(1)
    else:
        print(f"Failed to sync IT Skills (HTTP {res.status_code}).")
        exit(1)


def delete_project(session, active_bearer, profile_id, project_id, title=""):
    """Deletes a single project from Naukri by projectId."""
    print(f"🗑️ Deleting extra/removed project '{title}' (ID: {project_id})...")
    res = session.post(
        f"https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v0/users/self/profiles/{profile_id}/projects/{project_id}",
        headers=get_fullprofile_headers(active_bearer, "DELETE"),
        timeout=30,
    )
    print(f"Delete Project Status: {res.status_code}")
    if res.status_code == 401:
        print("TOKEN EXPIRED (401) during project deletion.")
        exit(1)
    elif res.status_code not in [200, 204]:
        print(f"⚠️ Warning: Failed to delete project {project_id} (HTTP {res.status_code}): {res.text}")


def update_projects(session, active_bearer, profile_id, projects_list, current_profile):
    """Strictly syncs Projects so Naukri matches profile_data.json (updates existing, adds new, deletes extras)."""
    if current_profile is None:
        print("⚠️ Skipping Projects sync because current profile could not be fetched.")
        return

    existing_projects = current_profile.get("projects", [])
    print(f"Found {len(existing_projects)} existing project(s) on Naukri.")

    used_existing_ids = set()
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

        # Match against an unused existing project on Naukri by title
        matched = None
        for ex in existing_projects:
            ex_id = ex.get("projectId")
            ex_title = (ex.get("projectTitle") or "").strip().lower()
            if ex_title == title_lower and ex_id and ex_id not in used_existing_ids:
                matched = ex
                used_existing_ids.add(ex_id)
                break

        raw_team = proj.get("teamSize", 1)
        team_size = raw_team if isinstance(raw_team, dict) else {"id": int(raw_team), "value": int(raw_team)}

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

        project_id = proj.get("projectId") or (matched.get("projectId") if matched else None)
        if project_id:
            entry["projectId"] = str(project_id)

        client_id = proj.get("projectClientId") or (matched.get("projectClientId") if matched else None)
        if client_id:
            entry["projectClientId"] = str(client_id)

        payload_projects.append(entry)

    # 1. Delete any existing projects on Naukri that are not in profile_data.json (including old duplicates)
    for ex in existing_projects:
        ex_id = ex.get("projectId")
        if ex_id and ex_id not in used_existing_ids:
            time.sleep(random.randint(2, 5))
            delete_project(session, active_bearer, profile_id, ex_id, ex.get("projectTitle", ""))

    # 2. Push the projects from profile_data.json
    if not payload_projects:
        print("✅ Projects section cleared to match profile_data.json.")
        return

    print(f"Syncing {len(payload_projects)} project(s) to Naukri...")
    res = session.post(
        "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v1/users/self/fullprofiles",
        headers=get_fullprofile_headers(active_bearer, "PUT"),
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
    """Reads profile_data.json and syncs all supported sections to Naukri."""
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

    # Fetch live profile once for IT Skills & Projects comparison
    current_profile = fetch_self_profile(session, active_bearer)

    # 4. IT Skills (full override: updates existing, adds new, deletes extras)
    if "itskills" in data and isinstance(data["itskills"], list):
        time.sleep(random.randint(3, 7))
        update_itskills(session, active_bearer, profile_id, data["itskills"], current_profile)

    # 5. Projects (full override: updates existing, adds new, deletes extras)
    if "projects" in data and isinstance(data["projects"], list):
        time.sleep(random.randint(3, 7))
        update_projects(session, active_bearer, profile_id, data["projects"], current_profile)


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

    # Step 3: Sync all profile sections from profile_data.json
    sync_profile_data(session, active_bearer, PROFILE_ID)


if __name__ == "__main__":
    main()
