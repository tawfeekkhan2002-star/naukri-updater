import os
import json
import time
import random
import string
from datetime import datetime, timezone, timedelta
from curl_cffi import requests, CurlMime

PROFILE_ID = os.environ.get("PROFILE_ID")
BEARER_TOKEN = os.environ.get("NAUKRI_BEARER")
COOKIE_STRING = os.environ.get("NAUKRI_COOKIE")
ALERT_WEBHOOK_URL = os.environ.get("ALERT_WEBHOOK_URL", "").strip()
PROFILE_LABEL = os.environ.get("PROFILE_LABEL", "Profile 1").strip()
PROFILE_DATA_FILE = os.environ.get("PROFILE_DATA_FILE", "profile_data.json").strip()
RESUME_FILE = os.environ.get("RESUME_FILE", "Resume.pdf").strip()
RESUME_PREFIX = os.environ.get("RESUME_PREFIX", "Tawfeek_Java_Full_Stack").strip()
WEEK_BUCKET_OFFSET = int(os.environ.get("WEEK_BUCKET_OFFSET", "0"))

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/157.0.0.0 Safari/537.36"
)

# Strip IP-bound Akamai cookies and the expired 1-hour nauk_at token
# SKIP_COOKIES = {"ak_bmsc", "bm_sv", "bm_sz", "_abck", "nauk_at"}
SKIP_COOKIES = {"ak_bmsc", "bm_sv", "bm_sz", "bm_mi", "bm_so", "bm_lso", "_abck", "nauk_at"}

IST = timezone(timedelta(hours=5, minutes=30))

def handle_401(stage):
    """Logs a GitHub Actions error, flags the workflow for Issue creation, sends an optional push alert, and exits."""
    timestamp_ist = datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
    print(f"::error::[{PROFILE_LABEL}] TOKEN EXPIRED (401) during {stage}. Refresh cookie in GitHub Secrets.")

    # Flag GitHub Actions step so the workflow opens/updates a 401 Issue
    gh_env = os.environ.get("GITHUB_ENV")
    if gh_env:
        try:
            with open(gh_env, "a", encoding="utf-8") as f:
                f.write("NAUKRI_AUTH_EXPIRED=true\n")
                f.write(f"NAUKRI_AUTH_STAGE={stage}\n")
        except Exception as e:
            print(f"⚠️ Could not write GITHUB_ENV: {e}")

    # Optional instant push notification (supports ntfy.sh, Discord, Slack, or generic JSON webhook)
    if ALERT_WEBHOOK_URL:
        server = os.environ.get("GITHUB_SERVER_URL", "")
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        run_id = os.environ.get("GITHUB_RUN_ID", "")
        run_url = f"{server}/{repo}/actions/runs/{run_id}" if all([server, repo, run_id]) else ""

        msg = (
            f"🚨 Naukri Updater 401 [{PROFILE_LABEL}] — Cookie Expired\n"
            f"Stage: {stage}\n"
            f"Time: {timestamp_ist}\n"
            f"Action: Refresh NAUKRI_COOKIE in GitHub Secrets."
        )
        if run_url:
            msg += f"\nRun: {run_url}"

        try:
            if "ntfy.sh" in ALERT_WEBHOOK_URL:
                requests.post(
                    ALERT_WEBHOOK_URL,
                    data=msg.encode("utf-8"),
                    headers={
                        "Title": "Naukri 401 - Refresh Cookie",
                        "Priority": "high",
                        "Tags": "rotating_light",
                    },
                    timeout=15,
                )
            elif "discord.com/api/webhooks" in ALERT_WEBHOOK_URL or "discordapp.com/api/webhooks" in ALERT_WEBHOOK_URL:
                requests.post(ALERT_WEBHOOK_URL, json={"content": msg}, timeout=15)
            else:
                requests.post(ALERT_WEBHOOK_URL, json={"text": msg}, timeout=15)
            print("📣 Sent 401 webhook alert.")
        except Exception as e:
            print(f"⚠️ Failed to send 401 webhook alert: {e}")

    exit(1)


def _normalize_key_skills(raw_skills):
    """Trims whitespace, deduplicates case-insensitively, and returns a clean comma-separated string."""
    if isinstance(raw_skills, list):
        items = raw_skills
    elif isinstance(raw_skills, str):
        items = raw_skills.split(",")
    else:
        return ""

    seen = set()
    cleaned = []
    for item in items:
        skill = str(item).strip()
        if skill and skill.lower() not in seen:
            seen.add(skill.lower())
            cleaned.append(skill)
    return ",".join(cleaned)
    
MORNING_CRONS = {"0 3 * * 1-5", "30 3 * * 1-5", "0 4 * * 1-5"}

WEEKLY_CRON_BUCKETS = {
    0: {"0 3 * * 1-5", "15 5 * * 1-5", "15 8 * * 1-5"},   # Week A: 8:30 AM / 10:45 AM / 1:45 PM IST
    1: {"30 3 * * 1-5", "30 5 * * 1-5", "30 8 * * 1-5"},  # Week B: 9:00 AM / 11:00 AM / 2:00 PM IST
    2: {"0 4 * * 1-5", "45 5 * * 1-5", "45 8 * * 1-5"},   # Week C: 9:30 AM / 11:15 AM / 2:15 PM IST
}


def get_run_mode():
    """Determines whether this scheduled slot should run and which sections to sync."""
    event_name = os.getenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    trigger_cron = os.getenv("TRIGGER_CRON", "").strip()
    now_ist = datetime.now(IST)
    is_morning = trigger_cron in MORNING_CRONS
    is_sunday = now_ist.weekday() == 6

    # Manual trigger: always run everything immediately
    if event_name == "workflow_dispatch" or not trigger_cron:
        print("🛠️ Manual run detected -> Full Sync (all sections + PDF upload).")
        return {
            "should_run": True,
            "is_morning": is_morning,
            "upload_resume": True,
            "sync_key_skills": True,
            "full_sync": True,
            "now_ist": now_ist,
        }

    # Sunday: run once as a full sync
    if trigger_cron == "0 4 * * 0" or is_sunday:
        print("☀️ Sunday run -> Full Sync (all sections + PDF upload).")
        return {
            "should_run": True,
            "is_morning": True,
            "upload_resume": True,
            "sync_key_skills": True,
            "full_sync": True,
            "now_ist": now_ist,
        }

    # Mon–Sat: only execute the cron matching the active weekly window (0, 1, or 2)
    week_bucket = (now_ist.isocalendar().week + WEEK_BUCKET_OFFSET) % 3
    if trigger_cron not in WEEKLY_CRON_BUCKETS[week_bucket]:
        print(f"⏭️ Skipping cron '{trigger_cron}' (active week bucket is {week_bucket}).")
        return {"should_run": False}

    # Full sync on the 1st (skill startDates) and 25th (careerStartDate) in the morning
    full_sync = is_morning and now_ist.day in (1, 25)
    # Key Skills every 2–3 days (Mon=0, Wed=2, Fri=4 mornings) or on full sync days
    sync_key_skills = full_sync or (is_morning and now_ist.weekday() in (0, 2, 4))
    # Resume PDF upload once daily in the morning
    upload_resume = is_morning

    label = "Full Sync" if full_sync else ("Morning Sync" if is_morning else "Afternoon Light Sync")
    print(
        f"📅 Active Week Bucket: {week_bucket} | Mode: {label} "
        f"(PDF={upload_resume}, KeySkills={sync_key_skills}, Full={full_sync})"
    )
    return {
        "should_run": True,
        "is_morning": is_morning,
        "upload_resume": upload_resume,
        "sync_key_skills": sync_key_skills,
        "full_sync": full_sync,
        "now_ist": now_ist,
    }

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
        handle_401(f"{field_name} update")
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


def _extract_skill_name(item):
    """Extracts the skill name string from a Naukri IT skill object (handles string or dict values)."""
    for key in ("name", "skill", "skillName"):
        val = item.get(key)
        if isinstance(val, dict):
            val = val.get("value") or val.get("name")
        if val:
            return str(val).strip()
    return ""

def update_it_skills(session, active_bearer, profile_id, it_skills, current_profile, default_start_date="2023-09-25"):
    """Full-override IT Skills sync: deduplicates profile_data.json, pushes clean list, then deletes all old skillIds."""
    if not isinstance(it_skills, list) or not it_skills:
        return

    # 1. Collect all existing Naukri IT skillIds to clean up after a successful push
    existing_raw = (current_profile or {}).get("itskills") or []
    old_skill_ids = [
        str(item.get("skillId") or item.get("id"))
        for item in existing_raw
        if isinstance(item, dict) and (item.get("skillId") or item.get("id"))
    ]
    print(f"Found {len(old_skill_ids)} existing IT skill(s) on Naukri to replace.")

    # 2. Pre-calculate current year and default experience
    current_year = datetime.now(timezone.utc).year
    auto_years, auto_months = calculate_experience(default_start_date)

    # 3. Deduplicate profile_data.json skills and build payload
    seen_local = set()
    payload_skills = []

    for raw in it_skills:
        if not isinstance(raw, dict):
            continue

        skill_name = str(raw.get("skill") or raw.get("name") or "").strip()
        if not skill_name:
            continue

        key = skill_name.lower()
        if key in seen_local:
            print(f"⚠️ Skipping duplicate skill in profile_data.json: '{skill_name}'")
            continue
        seen_local.add(key)

        entry = {
            "skill": skill_name,
            "version": str(raw.get("version") or "").strip(),
            "lastUsed": {"id": current_year, "value": current_year},
        }

        # Determine experience priority:
        # 1. Skill-specific startDate (auto-increments every month)
        # 2. Explicit experienceTime / experience (e.g., 0y 0m for "-")
        # 3. Default careerStartDate (2023-09-25)
        skill_start = str(raw.get("startDate") or "").strip()
        exp_obj = raw.get("experienceTime") or raw.get("experience")

        if skill_start:
            exp_y, exp_m = calculate_experience(skill_start)
        elif isinstance(exp_obj, dict):
            exp_y = int(exp_obj.get("year") or 0)
            exp_m = int(exp_obj.get("month") or 0)
        elif "expYear" in raw or "expMonth" in raw:
            exp_y = int(raw.get("expYear") or 0)
            exp_m = int(raw.get("expMonth") or 0)
        else:
            exp_y, exp_m = auto_years, auto_months

        # Pass empty strings for year/month if 0 year and 0 month
        if exp_y == 0 and exp_m == 0:
            entry["experienceTime"] = {"year": "", "month": ""}
        else:
            entry["experienceTime"] = {"year": exp_y, "month": exp_m}

        payload_skills.append(entry)

    if not payload_skills:
        print("No valid IT skills to sync.")
        return

    # 4. Push the clean, deduplicated list first (safe: old skills aren't deleted if this fails)
    print(f"Syncing {len(payload_skills)} unique IT skill(s) to Naukri...")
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
        print("✅ Successfully pushed fresh IT Skills.")
    elif res.status_code == 401:
        handle_401("itskills update")
    else:
        print(f"Failed to update IT Skills (HTTP {res.status_code}).")
        exit(1)

    # 5. Delete all old IT skill IDs so only the fresh list remains
    deleted_count = 0
    for old_id in old_skill_ids:
        try:
            del_res = session.post(
                f"https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v0/users/self/profiles/{profile_id}/itskills/{old_id}",
                headers=get_fullprofile_headers(active_bearer, "DELETE"),
                timeout=20,
            )
            if del_res.status_code in [200, 204]:
                deleted_count += 1
            else:
                print(f"⚠️ Failed to delete old IT skill {old_id} (Status: {del_res.status_code})")
            time.sleep(0.2)
        except Exception as e:
            print(f"⚠️ Error deleting old IT skill {old_id}: {e}")

    print(f"🧹 Cleaned up {deleted_count}/{len(old_skill_ids)} old IT skill(s).")

            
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

    for ex in existing_projects:
        ex_id = ex.get("projectId")
        if ex_id and ex_id not in used_existing_ids:
            time.sleep(random.randint(2, 5))
            delete_project(session, active_bearer, profile_id, ex_id, ex.get("projectTitle", ""))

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
        handle_401("projects update")
    else:
        print(f"Failed to sync Projects (HTTP {res.status_code}).")
        exit(1)


def delete_employment(session, active_bearer, profile_id, employment_id, org=""):
    """Deletes a single employment entry from Naukri by employmentId."""
    print(f"🗑️ Deleting extra/removed employment '{org}' (ID: {employment_id})...")
    res = session.post(
        f"https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v0/users/self/profiles/{profile_id}/employments/{employment_id}",
        headers=get_fullprofile_headers(active_bearer, "DELETE"),
        timeout=30,
    )
    print(f"Delete Employment Status: {res.status_code}")
    if res.status_code == 401:
        print("TOKEN EXPIRED (401) during employment deletion.")
        exit(1)
    elif res.status_code not in [200, 204]:
        print(f"⚠️ Warning: Failed to delete employment {employment_id} (HTTP {res.status_code}): {res.text}")


def update_employments(session, active_bearer, profile_id, employments_list, emp_profile, current_profile):
    """Strictly syncs Employments so Naukri matches profile_data.json (one PUT per role)."""
    if current_profile is None:
        print("⚠️ Skipping Employments sync because current profile could not be fetched.")
        return

    existing_employments = current_profile.get("employments", [])
    print(f"Found {len(existing_employments)} existing employment(s) on Naukri.")

    used_existing_ids = set()
    payload_employments = []
    seen_keys = set()

    for emp in employments_list:
        org = str(emp.get("organization", "")).strip()
        desig = str(emp.get("designation", "")).strip()
        start_date = str(emp.get("startDate", "")).strip()
        if not org or not desig:
            continue

        emp_key = (org.lower(), desig.lower(), start_date)
        if emp_key in seen_keys:
            print(f"⏭️ Skipping duplicate employment '{org} - {desig}' in profile_data.json.")
            continue
        seen_keys.add(emp_key)

        matched = None
        for ex in existing_employments:
            ex_id = ex.get("employmentId") or ex.get("id")
            ex_org = (ex.get("organization") or "").strip().lower()
            ex_desig = (ex.get("designation") or "").strip().lower()
            ex_start = str(ex.get("startDate") or "").strip()
            if (ex_org, ex_desig) == (org.lower(), desig.lower()) and ex_id and ex_id not in used_existing_ids:
                if not start_date or not ex_start or ex_start == start_date:
                    matched = ex
                    used_existing_ids.add(ex_id)
                    break

        raw_skills = emp.get("keySkills", "")
        skills_str = ",".join(s.strip() for s in raw_skills if s.strip()) if isinstance(raw_skills, list) else str(raw_skills).strip()

        entry = {
            "employmentType": str(emp.get("employmentType", "previous")).strip(),
            "jobDescription": str(emp.get("jobDescription", "")).strip(),
            "organization": org,
            "startDate": start_date,
            "endDate": str(emp.get("endDate", "")).strip(),
            "experienceType": str(emp.get("experienceType", "F")).strip(),
            "keySkills": skills_str,
            "designation": desig,
        }

        org_id = emp.get("organizationId") or (matched.get("organizationId") if matched else None)
        if org_id:
            entry["organizationId"] = str(org_id)

        desig_id = emp.get("designationId") or (matched.get("designationId") if matched else None)
        if desig_id:
            entry["designationId"] = str(desig_id)

        emp_id = emp.get("employmentId") or (matched.get("employmentId") or matched.get("id") if matched else None)
        if emp_id:
            entry["employmentId"] = str(emp_id)

        payload_employments.append(entry)

    # 1. Delete any existing employments on Naukri that are not in profile_data.json
    for ex in existing_employments:
        ex_id = ex.get("employmentId") or ex.get("id")
        if ex_id and ex_id not in used_existing_ids:
            time.sleep(random.randint(2, 5))
            delete_employment(session, active_bearer, profile_id, ex_id, ex.get("organization", ""))

    if not payload_employments:
        print("✅ Employments section cleared to match profile_data.json.")
        return

    # 2. Push each employment individually (Naukri handles 1 employment per PUT reliably)
    for idx, entry in enumerate(payload_employments, start=1):
        body = {
            "employments": [entry],
            "profileId": profile_id,
        }

        # Attach CTC / notice period / total experience only on the current employment
        if entry["employmentType"].lower() == "current" and isinstance(emp_profile, dict) and emp_profile:
            fixed_ctc = str(emp_profile.get("fixedCtc", "")).strip()
            variable_ctc = str(emp_profile.get("variableCtc", "")).strip()
            abs_ctc = str(emp_profile.get("absoluteCtc", fixed_ctc)).strip()

            profile_meta = {}
            if "noticePeriodId" in emp_profile:
                profile_meta["noticePeriod"] = {"id": int(emp_profile["noticePeriodId"])}
            if emp_profile.get("currency"):
                profile_meta["currency"] = str(emp_profile["currency"]).strip()
            if abs_ctc:
                profile_meta["absoluteCtc"] = abs_ctc
            if "experienceYears" in emp_profile or "experienceMonths" in emp_profile:
                profile_meta["experience"] = {
                    "year": int(emp_profile.get("experienceYears", 0)),
                    "month": int(emp_profile.get("experienceMonths", 0)),
                }
            if profile_meta:
                body["profile"] = profile_meta

            if fixed_ctc:
                body["profileAdditional"] = {
                    "fixedCtc": fixed_ctc,
                    "variableCtc": variable_ctc,
                    "stocks": emp_profile.get("stocks", []),
                    "salaryDDId": int(emp_profile.get("salaryDDId", 1)),
                    "profileId": profile_id,
                }

        print(f"Syncing employment {idx}/{len(payload_employments)}: {entry['organization']} ({entry['designation']})...")
        res = session.post(
            "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v1/users/self/fullprofiles",
            headers=get_fullprofile_headers(active_bearer, "PUT"),
            json=body,
            timeout=30,
        )

        print(f"employment {idx} Status: {res.status_code} | Response: {res.text}")
        if res.status_code in [200, 204]:
            print(f"✅ Successfully synced '{entry['organization']} - {entry['designation']}'.")
        elif res.status_code == 401:
            handle_401("employement update")
        else:
            print(f"Failed to sync employment {idx} (HTTP {res.status_code}).")
            exit(1)

        if idx < len(payload_employments):
            time.sleep(random.randint(2, 5))

def update_career_profile(session, active_bearer, profile_id, career_profile):
    """Overrides Career Profile on Naukri and rotates desiredRoleSets (and optional locationSets)."""
    if not isinstance(career_profile, dict) or not career_profile:
        return

    payload = dict(career_profile)
    
    # Slot 0: Morning run (before 12:00 PM IST) | Slot 1: Afternoon/Evening run
    slot_index = 0 if datetime.now(IST).hour < 12 else 1

    role_sets = payload.pop("desiredRoleSets", None)
    if isinstance(role_sets, list) and role_sets:
        chosen_roles = role_sets[slot_index % len(role_sets)]
        payload["desiredRoleTypeId"] = chosen_roles
        print(f"🔄 Selected Role Set {(slot_index % len(role_sets)) + 1}: {[r['value'] for r in chosen_roles]}")

    location_sets = payload.pop("locationSets", None)
    if isinstance(location_sets, list) and location_sets:
        chosen_locs = location_sets[slot_index % len(location_sets)]
        payload["newLocationPrefId"] = chosen_locs
        print(f"🔄 Selected Location Set {(slot_index % len(location_sets)) + 1}: {[l['value'] for l in chosen_locs]}")

    print("Updating Career Profile from profile_data.json...")
    res = session.post(
        "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v1/users/self/fullprofiles",
        headers=get_fullprofile_headers(active_bearer, "PUT"),
        json={
            "profile": payload,
            "profileId": profile_id,
        },
        timeout=30,
    )

    print(f"careerProfile Status: {res.status_code} | Response: {res.text}")
    if res.status_code in [200, 204]:
        print("✅ Successfully updated Career Profile.")
    elif res.status_code == 401:
        handle_401("career_profile update")
    else:
        print(f"Failed to update Career Profile (HTTP {res.status_code}).")
        exit(1)

def calculate_experience(start_date_str):
    """Calculates exact (years, months) of experience from YYYY-MM-DD to today (IST)."""
    start = datetime.strptime(start_date_str.strip(), "%Y-%m-%d").date()
    today = datetime.now(IST).date()

    years = today.year - start.year
    months = today.month - start.month

    if today.day < start.day:
        months -= 1
    if months < 0:
        years -= 1
        months += 12

    return max(0, years), max(0, months)


def update_basic_details(session, active_bearer, profile_id, basic_details):
    """Updates Basic Details on Naukri and auto-calculates total experience from careerStartDate."""
    if not isinstance(basic_details, dict) or not basic_details:
        return

    profile_part = dict(basic_details.get("profile", {}))
    user_part = dict(basic_details.get("user", {}))
    additional_part = dict(basic_details.get("profileAdditional", {}))

    # Auto-calculate experience from careerStartDate (YYYY-MM-DD)
    start_date_str = str(basic_details.get("careerStartDate", "")).strip()
    if start_date_str:
        exp_years, exp_months = calculate_experience(start_date_str)
        profile_part["experience"] = {"year": exp_years, "month": exp_months}
        print(f"📅 Auto-calculated experience from {start_date_str}: {exp_years} yr(s) {exp_months} mo(s)")

    # Inject profileId into profileAdditional automatically
    if additional_part:
        additional_part["profileId"] = profile_id

    body = {
        "profile": profile_part,
        "profileId": profile_id,
    }
    if user_part:
        body["user"] = user_part
    if additional_part:
        body["profileAdditional"] = additional_part

    print("Updating Basic Details from profile_data.json...")
    res = session.post(
        "https://www.naukri.com/cloudgateway-mynaukri/resman-aggregator-services/v1/users/self/fullprofiles",
        headers=get_fullprofile_headers(active_bearer, "PUT"),
        json=body,
        timeout=30,
    )

    print(f"basicDetails Status: {res.status_code} | Response: {res.text}")
    if res.status_code in [200, 204]:
        print("✅ Successfully updated Basic Details.")
    elif res.status_code == 401:
        handle_401("basic details update")
    else:
        print(f"Failed to update Basic Details (HTTP {res.status_code}).")
        exit(1)


def sync_profile_data(session, active_bearer, profile_id, mode):
    """Syncs profile sections from profile_data.json according to the active run mode."""
    if not os.path.exists(PROFILE_DATA_FILE):
        print(f"{PROFILE_DATA_FILE} not found; skipping profile sync.")
        return

    with open(PROFILE_DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    # 1. Resume Headline (Daily — Morning & Afternoon)
    headline = str(data.get("resumeHeadline") or "").strip()
    if headline:
        time.sleep(random.randint(3, 7))
        update_fullprofile_field(session, active_bearer, profile_id, "resumeHeadline", headline)

    # 2. Key Skills (Every 2–3 days: Mon/Wed/Fri/Sun + 1st/25th + Manual, with set rotation & cleanup)
    if mode["sync_key_skills"]:
        key_skill_sets = data.get("keySkillSets")
        if isinstance(key_skill_sets, list) and key_skill_sets:
            day_slot = (mode["now_ist"].timetuple().tm_yday // 2) % len(key_skill_sets)
            chosen_skills = _normalize_key_skills(key_skill_sets[day_slot])
            if chosen_skills:
                print(f"🔄 Selected Key Skills Set {day_slot + 1}/{len(key_skill_sets)}")
                time.sleep(random.randint(3, 7))
                update_fullprofile_field(session, active_bearer, profile_id, "keySkills", chosen_skills)
        elif data.get("keySkills"):
            cleaned_skills = _normalize_key_skills(data["keySkills"])
            if cleaned_skills:
                time.sleep(random.randint(3, 7))
                update_fullprofile_field(session, active_bearer, profile_id, "keySkills", cleaned_skills)
    else:
        print("⏭️ Skipping Key Skills (runs Mon/Wed/Fri/Sun).")

    # 3. Profile Summary (Daily — Morning & Afternoon)
    summary = str(data.get("summary") or "").strip()
    if summary:
        time.sleep(random.randint(3, 7))
        update_fullprofile_field(session, active_bearer, profile_id, "summary", summary)

    # 4. Career Profile (Daily — Morning & Afternoon, rotates desiredRoleSets)
    career_profile = data.get("careerProfile")
    if isinstance(career_profile, dict) and career_profile:
        time.sleep(random.randint(3, 7))
        update_career_profile(session, active_bearer, profile_id, career_profile)

    # 5. Heavy / Monthly-Increment Sections (Sunday + 1st & 25th + Manual only)
    if not mode["full_sync"]:
        print("⏭️ Skipping IT Skills, Projects, Employments & Basic Details (runs Sun / 1st / 25th).")
        return

    current_profile = fetch_self_profile(session, active_bearer)

    # IT Skills (full override + dynamic startDate experience)
    start_date = (data.get("basicDetails") or {}).get("careerStartDate", "2023-09-25")
    if "itSkills" in data and isinstance(data["itSkills"], list):
        time.sleep(random.randint(3, 7))
        update_it_skills(session, active_bearer, profile_id, data["itSkills"], current_profile, start_date)

    # Projects (full override)
    if "projects" in data and isinstance(data["projects"], list):
        time.sleep(random.randint(3, 7))
        update_projects(session, active_bearer, profile_id, data["projects"], current_profile)

    # Employments (full override)
    if "employments" in data and isinstance(data["employments"], list):
        time.sleep(random.randint(3, 7))
        update_employments(
            session,
            active_bearer,
            profile_id,
            data["employments"],
            data.get("employmentProfile"),
            current_profile,
        )

    # Basic Details (auto-calculates total experience from careerStartDate)
    basic_details = data.get("basicDetails")
    if isinstance(basic_details, dict) and basic_details:
        time.sleep(random.randint(3, 7))
        update_basic_details(session, active_bearer, profile_id, basic_details)


def main():
    print(f"Starting Naukri Resume Update [{PROFILE_LABEL}] (data={PROFILE_DATA_FILE}, pdf={RESUME_FILE})...")
    mode = get_run_mode()
    if not mode["should_run"]:
        return # Use 'return' if this code is inside a def main(): function
    
    if os.getenv("GITHUB_EVENT_NAME") == "schedule":
        wait_sec = random.randint(120, 480)
    else:
        wait_sec = random.randint(15, 30)
    print(f"Waiting {wait_sec}s before request...")
    time.sleep(wait_sec)
    
    if not all([PROFILE_ID, BEARER_TOKEN, COOKIE_STRING]):
        print("Missing credentials in GitHub Secrets.")
        exit(1)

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
    upload_filename = f"{RESUME_PREFIX}_{today}.pdf"

    if mode["upload_resume"]:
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

        if not os.path.exists(RESUME_FILE):
            print(f"❌ Resume file '{RESUME_FILE}' not found.")
            exit(1)
        with open(RESUME_FILE, "rb") as f:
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
            handle_401("advResume link")
        else:
            print(f"Failed to link (HTTP {save_res.status_code}).")
            exit(1)
    else:
        print("⏭️ Skipping PDF resume upload (afternoon light sync).")

    # Step 3: Sync all profile sections from profile_data.json
    sync_profile_data(session, active_bearer, PROFILE_ID, mode)


if __name__ == "__main__":
    main()
