import os
import json
import re
import time
import requests
from groq import Groq
from dotenv import load_dotenv

# ============================================================
# KIO RECRUITMENT PLATFORM — AI Module
# FR-021: GitHub Activity Analysis (Improved)
#
# How it works in production:
# 1. Candidate connects GitHub on KIO website (OAuth by Moshira)
# 2. Moshira saves candidate's GitHub username + token in DB
# 3. Moshira calls: run_github_analysis(username, candidate_token)
# 4. Analyzes public + private repos using candidate's own token
# 5. Returns score JSON → used in FR-022 role-fit scoring
# ============================================================

load_dotenv()
client = Groq(api_key=os.getenv("GROQ_API_KEY"))

DEFAULT_GITHUB_TOKEN    = os.getenv("GITHUB_TOKEN")
DEFAULT_GITHUB_USERNAME = os.getenv("GITHUB_USERNAME")

# ============================================================
# TEST_MODE SWITCH
# True  = use saved sample data (no API calls, saves quota)
# False = use real GitHub API + Groq (for demo and real runs)
# ============================================================
TEST_MODE = False


# ── Build request headers ────────────────────────────────────
def get_headers(token: str) -> dict:
    return {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }


# ── Clean and parse JSON from Groq response ──────────────────
def extract_json(raw_text: str) -> dict:
    cleaned = re.sub(r"```(?:json)?", "", raw_text)
    cleaned = cleaned.replace("`", "").strip()
    json_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if json_match:
        cleaned = json_match.group()
    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as e:
        preview = raw_text[:400] if len(raw_text) > 400 else raw_text
        raise ValueError(
            f"Groq returned invalid JSON.\n"
            f"Error: {e}\nPreview:\n{preview}"
        )


# ── GitHub API call with retry ───────────────────────────────
def github_get(url: str, token: str, params: dict = None, retries: int = 3, delay: int = 5):
    headers = get_headers(token)
    for attempt in range(1, retries + 1):
        try:
            response = requests.get(url, headers=headers, params=params, timeout=10)
            if response.status_code == 403:
                reset_time = int(response.headers.get("X-RateLimit-Reset", time.time() + 60))
                wait = max(reset_time - int(time.time()), 5)
                print(f"    GitHub rate limit hit. Waiting {wait} seconds...")
                time.sleep(wait)
                continue
            if response.status_code == 404:
                raise ValueError(f"GitHub profile not found: {url}")
            if response.status_code == 401:
                raise ValueError(
                    "GitHub token is invalid or expired. "
                    "The candidate needs to reconnect their GitHub account."
                )
            if response.status_code != 200:
                raise ValueError(
                    f"GitHub API error {response.status_code}: {response.text[:200]}"
                )
            return response.json()
        except ValueError:
            raise
        except Exception as e:
            print(f"    GitHub request attempt {attempt} failed: {e}")
            if attempt < retries:
                print(f"    Retrying in {delay} seconds...")
                time.sleep(delay)
            else:
                raise RuntimeError(f"GitHub API failed after {retries} attempts: {e}")


# ── Fetch repositories ───────────────────────────────────────
def fetch_repos(username: str, token: str) -> list:
    print(f"    Fetching repositories for: {username}")
    url   = f"https://api.github.com/users/{username}/repos"
    repos = github_get(url, token, params={"per_page": 100, "sort": "updated"})
    if not isinstance(repos, list):
        raise ValueError(f"Unexpected response when fetching repos for '{username}'")
    print(f"    Found {len(repos)} repositories")
    return repos


# ── Fetch commits ────────────────────────────────────────────
def fetch_commits(username: str, repo_name: str, token: str) -> list:
    try:
        url     = f"https://api.github.com/repos/{username}/{repo_name}/commits"
        commits = github_get(
            url, token, params={"author": username, "per_page": 10}
        )
        if isinstance(commits, list):
            return commits
        return []
    except Exception:
        return []


# ── Build GitHub metrics ─────────────────────────────────────
def build_github_metrics(username: str, token: str) -> dict:
    repos = fetch_repos(username, token)

    if not repos:
        print(f"    No repositories found for: {username}")
        return {
            "username":       username,
            "total_repos":    0,
            "total_stars":    0,
            "top_languages":  [],
            "recent_repos":   [],
            "recent_commits": [],
            "has_activity":   False
        }

    languages   = {}
    total_stars = 0
    repo_data   = []

    for repo in repos[:10]:
        total_stars += repo.get("stargazers_count", 0)
        lang = repo.get("language")
        if lang:
            languages[lang] = languages.get(lang, 0) + 1
        repo_data.append({
            "name":       repo.get("name", ""),
            "language":   lang,
            "stars":      repo.get("stargazers_count", 0),
            "forks":      repo.get("forks_count", 0),
            "is_private": repo.get("private", False)
        })

    print(f"    Fetching commits from latest repository...")
    latest_repo = repos[0].get("name") if repos else None
    commits     = []
    if latest_repo:
        raw_commits = fetch_commits(username, latest_repo, token)
        for c in raw_commits:
            commit_info = c.get("commit", {})
            author_info = commit_info.get("author", {})
            commits.append({
                "message": commit_info.get("message", "")[:100],
                "date":    author_info.get("date", "")[:10]
            })

    return {
        "username":        username,
        "total_repos":     len(repos),
        "total_stars":     total_stars,
        "top_languages":   sorted(languages, key=languages.get, reverse=True)[:5],
        "recent_repos":    repo_data[:5],
        "recent_commits":  commits[:5],
        "has_activity":    len(commits) > 0
    }


# ── Groq analysis — Individual Project ───────────────────────
def analyze_individual_project(metrics: dict) -> dict:
    """
    Analyzes GitHub activity for Individual Project.
    Grading focus: Code Quality, Performance,
                   Documentation, Best Practices
    """
    prompt = f"""
You are an AI analyzer for the KIO recruitment platform.
Analyze the following GitHub activity metrics for an INDIVIDUAL PROJECT candidate.
Return ONLY a valid JSON object — no explanation, no markdown.

Required JSON structure:
{{
  "commit_quality_score":    0-100,
  "activity_level":          "High / Medium / Low",
  "consistency_score":       0-100,
  "code_quality_score":      0-100,
  "performance_score":       0-100,
  "documentation_score":     0-100,
  "best_practices_score":    0-100,
  "top_languages":           ["lang1", "lang2"],
  "strengths":               ["strength1", "strength2"],
  "weaknesses":              ["weakness1", "weakness2"],
  "overall_github_score":    0-100,
  "insights":                "Maximum 2 sentences about GitHub activity"
}}

Scoring guidelines:
- If total_repos is 0 or has_activity is false: all scores must be 0
- activity_level: High = active weekly, Medium = monthly, Low = rarely
- overall_github_score: weighted average of all scores
- insights: MAXIMUM 2 sentences, keep it short and specific
- strengths: empty list [] if no activity found
- weaknesses: empty list [] if no activity found

GitHub Metrics:
{json.dumps(metrics, indent=2)}
"""
    for attempt in range(1, 4):
        try:
            response = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}]
            )
            return extract_json(response.choices[0].message.content)
        except Exception as e:
            print(f"    Groq attempt {attempt} failed: {e}")
            if attempt < 3:
                time.sleep(5)
            else:
                raise RuntimeError(f"Groq API failed after 3 attempts: {e}")


# ── Groq analysis — Team Project ─────────────────────────────
def analyze_team_project(metrics: dict) -> dict:
    """
    Analyzes GitHub activity for Team Project.
    Grading focus: Team Collaboration, PR Quality,
                   Code Review, Workload Distribution
    """
    prompt = f"""
You are an AI analyzer for the KIO recruitment platform.
Analyze the following GitHub activity metrics for a TEAM PROJECT candidate.
Return ONLY a valid JSON object — no explanation, no markdown.

Required JSON structure:
{{
  "commit_quality_score":         0-100,
  "activity_level":               "High / Medium / Low",
  "consistency_score":            0-100,
  "team_collaboration_score":     0-100,
  "pr_quality_score":             0-100,
  "code_review_score":            0-100,
  "workload_distribution_score":  0-100,
  "top_languages":                ["lang1", "lang2"],
  "strengths":                    ["strength1", "strength2"],
  "weaknesses":                   ["weakness1", "weakness2"],
  "overall_github_score":         0-100,
  "insights":                     "Maximum 2 sentences about GitHub activity"
}}

Scoring guidelines:
- If total_repos is 0 or has_activity is false: all scores must be 0
- activity_level: High = active weekly, Medium = monthly, Low = rarely
- team_collaboration_score: based on commit frequency and collaboration patterns
- pr_quality_score: based on commit message quality and code organization
- code_review_score: based on consistency and feedback patterns
- workload_distribution_score: based on regular consistent contributions
- overall_github_score: weighted average of all scores
- insights: MAXIMUM 2 sentences, keep it short and specific
- strengths: empty list [] if no activity found
- weaknesses: empty list [] if no activity found

GitHub Metrics:
{json.dumps(metrics, indent=2)}
"""
    for attempt in range(1, 4):
        try:
            response = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}]
            )
            return extract_json(response.choices[0].message.content)
        except Exception as e:
            print(f"    Groq attempt {attempt} failed: {e}")
            if attempt < 3:
                time.sleep(5)
            else:
                raise RuntimeError(f"Groq API failed after 3 attempts: {e}")


# ── Validate GitHub analysis result ─────────────────────────
def validate_github_analysis(data: dict, project_type: str = "individual") -> dict:
    """
    Ensures all required fields exist with correct types.
    Handles both individual and team project fields.
    Strengths and weaknesses become null if empty.
    """
    # Common defaults for both project types
    common_defaults = {
        "commit_quality_score": 0,
        "activity_level":       "Low",
        "consistency_score":    0,
        "top_languages":        [],
        "strengths":            [],
        "weaknesses":           [],
        "overall_github_score": 0,
        "insights":             "No GitHub activity found."
    }

    # Individual project specific defaults
    individual_defaults = {
        "code_quality_score":   0,
        "performance_score":    0,
        "documentation_score":  0,
        "best_practices_score": 0
    }

    # Team project specific defaults
    team_defaults = {
        "team_collaboration_score":    0,
        "pr_quality_score":            0,
        "code_review_score":           0,
        "workload_distribution_score": 0
    }

    # Merge correct defaults based on project type
    if project_type == "team":
        defaults = {**common_defaults, **team_defaults}
    else:
        defaults = {**common_defaults, **individual_defaults}

    for key, default_value in defaults.items():
        if key not in data or data[key] is None:
            data[key] = default_value

    # Ensure all score fields are integers between 0 and 100
    score_fields = [
        "commit_quality_score", "consistency_score", "overall_github_score",
        "code_quality_score", "performance_score",
        "documentation_score", "best_practices_score",
        "team_collaboration_score", "pr_quality_score",
        "code_review_score", "workload_distribution_score"
    ]
    for field in score_fields:
        if field in data:
            try:
                data[field] = max(0, min(100, int(data[field])))
            except (ValueError, TypeError):
                data[field] = 0

    # top_languages stays as empty list if no data
    if not isinstance(data.get("top_languages"), list):
        data["top_languages"] = []

    # strengths and weaknesses become null if empty
    for field in ["strengths", "weaknesses"]:
        if not isinstance(data.get(field), list):
            data[field] = None
        elif len(data[field]) == 0:
            data[field] = None

    return data


# ── FR-021: Main GitHub Analyzer ────────────────────────────
def run_github_analysis(
    username:        str = None,
    candidate_token: str = None,
    project_type:    str = "individual"
) -> dict:
    """
    FR-021: Analyzes GitHub activity for a candidate.

    Called by: kio_main.py and Django backend.

    In production Moshira calls it like this:
        result = run_github_analysis(
            username=candidate.github_username,
            candidate_token=candidate.github_token,
            project_type="individual" or "team"
        )

    Input:
        username        : candidate's GitHub username
        candidate_token : candidate's own token from OAuth
                          (gives access to private repos)
        project_type    : "individual" or "team"
                          determines which grading criteria to use

    Output: dict with metrics and analysis
    """

    # ── TEST MODE ─────────────────────────────────────────────
    if TEST_MODE:
        sample_path = "test_data/sample_github_response.json"
        if not os.path.exists(sample_path):
            raise FileNotFoundError(
                "GitHub test data not found. "
                "Please run save_test_data.py first."
            )
        print(f"    [TEST MODE] Loading saved response from {sample_path}")
        with open(sample_path, "r", encoding="utf-8") as f:
            return json.load(f)

    # ── PRODUCTION MODE ───────────────────────────────────────
    token    = candidate_token or DEFAULT_GITHUB_TOKEN
    username = username or DEFAULT_GITHUB_USERNAME

    if not username:
        raise ValueError(
            "No GitHub username provided. "
            "The candidate must connect their GitHub account first."
        )

    if not token:
        raise ValueError(
            "No GitHub token available. "
            "Check your .env file for GITHUB_TOKEN."
        )

    if candidate_token:
        print(f"    Using candidate's own token — private repos accessible")
    else:
        print(f"    Using test token — public repos only")

    print(f"    Analyzing GitHub profile: {username}")
    print(f"    Project type: {project_type}")

    try:
        # Step 1: Fetch GitHub metrics
        metrics = build_github_metrics(username, token)

        # Step 2: Analyze based on project type
        print("    Sending metrics to Groq for analysis...")
        if project_type == "team":
            analysis = analyze_team_project(metrics)
        else:
            analysis = analyze_individual_project(metrics)

        # Step 3: Validate result
        validated = validate_github_analysis(analysis, project_type)

        print(f"    GitHub Score   : {validated.get('overall_github_score')} / 100")
        print(f"    Activity Level : {validated.get('activity_level')}")

        return {
            "metrics":      metrics,
            "analysis":     validated,
            "project_type": project_type
        }

    except ValueError as e:
        raise ValueError(f"GitHub analysis failed: {e}")
    except RuntimeError as e:
        raise RuntimeError(f"GitHub analysis failed: {e}")
    except Exception as e:
        raise Exception(f"Unexpected error in GitHub analysis: {e}")


# ── Print formatted report ───────────────────────────────────
def print_github_report(result: dict):
    metrics      = result.get("metrics", {})
    analysis     = result.get("analysis", {})
    project_type = result.get("project_type", "individual")

    print("\n" + "="*50)
    print("  KIO PLATFORM - GITHUB ANALYSIS REPORT")
    print("="*50)

    print("\n--- GITHUB METRICS ---")
    print(f"  Username       : {metrics.get('username')}")
    print(f"  Project Type   : {project_type.upper()}")
    print(f"  Total Repos    : {metrics.get('total_repos')}")
    print(f"  Total Stars    : {metrics.get('total_stars')}")
    print(f"  Top Languages  : {', '.join(metrics.get('top_languages', []))}")

    print("\n--- RECENT REPOSITORIES ---")
    repos = metrics.get("recent_repos", [])
    if repos:
        for repo in repos:
            private_tag = "[Private]" if repo.get("is_private") else "[Public]"
            print(f"  {private_tag} {repo['name']} | "
                  f"Language: {repo.get('language', 'N/A')} | "
                  f"Stars: {repo.get('stars', 0)}")
    else:
        print("  No repositories found")

    print("\n--- RECENT COMMITS ---")
    commits = metrics.get("recent_commits", [])
    if commits:
        for commit in commits:
            print(f"  {commit.get('date', 'N/A')} | {commit.get('message', 'N/A')}")
    else:
        print("  No commits found")

    print("\n--- AI ANALYSIS ---")
    print(f"  Activity Level    : {analysis.get('activity_level')}")
    print(f"  Commit Quality    : {analysis.get('commit_quality_score')} / 100")
    print(f"  Consistency Score : {analysis.get('consistency_score')} / 100")

    # Show project-type specific scores
    if project_type == "team":
        print(f"\n  Team Project Scores:")
        print(f"    Team Collaboration : {analysis.get('team_collaboration_score')} / 100")
        print(f"    PR Quality         : {analysis.get('pr_quality_score')} / 100")
        print(f"    Code Review        : {analysis.get('code_review_score')} / 100")
        print(f"    Workload Balance   : {analysis.get('workload_distribution_score')} / 100")
    else:
        print(f"\n  Individual Project Scores:")
        print(f"    Code Quality       : {analysis.get('code_quality_score')} / 100")
        print(f"    Performance        : {analysis.get('performance_score')} / 100")
        print(f"    Documentation      : {analysis.get('documentation_score')} / 100")
        print(f"    Best Practices     : {analysis.get('best_practices_score')} / 100")

    # Strengths — null if empty
    print(f"\n  Strengths:")
    strengths = analysis.get("strengths")
    if strengths:
        for s in strengths:
            print(f"    - {s}")
    else:
        print(f"    null")

    # Weaknesses — null if empty
    print(f"\n  Weaknesses:")
    weaknesses = analysis.get("weaknesses")
    if weaknesses:
        for w in weaknesses:
            print(f"    - {w}")
    else:
        print(f"    null")

    # Simplified insights — max 2 sentences
    insights  = analysis.get("insights", "")
    sentences = [s.strip() for s in insights.split(".") if s.strip()]
    print(f"\n  Insights:")
    for sentence in sentences[:2]:
        print(f"    - {sentence}.")

    print("\n" + "="*50)
    print(f"  FINAL GITHUB SCORE : {analysis.get('overall_github_score')} / 100")
    print(f"  ACTIVITY LEVEL     : {analysis.get('activity_level')}")
    print("="*50)


# ── Auto-run for local testing ───────────────────────────────
if __name__ == "__main__":
    print("\n" + "="*50)
    print("  KIO PLATFORM - GITHUB ANALYZER (FR-021)")
    print("="*50)

    try:
        result = run_github_analysis()
        print_github_report(result)
    except FileNotFoundError as e:
        print(f"\n  ERROR - Test data missing:\n  {e}")
        print("  Run save_test_data.py first to generate sample data.")
    except ValueError as e:
        print(f"\n  ERROR - Invalid input:\n  {e}")
    except RuntimeError as e:
        print(f"\n  ERROR - API issue:\n  {e}")
    except Exception as e:
        print(f"\n  ERROR - Unexpected:\n  {e}")
