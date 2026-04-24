import os
import json
import re
import time
from datetime import datetime
from groq import Groq
from dotenv import load_dotenv

# ============================================================
# KIO RECRUITMENT PLATFORM — AI Module
# FR-023: Cheating Detection
#
# How it works in production:
# 1. Recruiter enables "Anti-Cheat Detection" toggle on KIO
# 2. Candidate submits their project repo link
# 3. Moshira clones the repo to a local folder on the server
# 4. Moshira calls: detect_cheating(
#        repo_path=cloned_folder_path,
#        original_score=grading_result["final_score"],
#        anti_cheat_enabled=project.anti_cheat_enabled,
#        project_type="individual" or "team"
#    )
# 5. Returns cheating flags + adjusted score if cheating found
#
# Detects:
# - Bulk commits (all code submitted at once)
# - Irregular timing (entire project done too fast)
# - Code style inconsistency (different authors)
# ============================================================

load_dotenv()
client = Groq(api_key=os.getenv("GROQ_API_KEY"))

# ============================================================
# TEST_MODE SWITCH
# True  = use saved sample data (no API calls, saves quota)
# False = use real data (for demo and real runs)
# ============================================================
TEST_MODE = False

# Score penalty applied when cheating is detected
CHEATING_PENALTY = 20


# ── Read commits from submitted repo ─────────────────────────
def read_repo_commits(repo_path: str) -> list:
    """
    Reads commit history from the submitted project repo.
    Uses GitPython to access the repo locally.

    Returns list of commits with message, date, and files changed.
    """
    try:
        import git
    except ImportError:
        raise RuntimeError(
            "GitPython not installed. Run: pip install gitpython"
        )

    try:
        repo = git.Repo(repo_path)
    except Exception as e:
        raise ValueError(f"Could not open repository at '{repo_path}': {e}")

    commits = []
    try:
        for commit in repo.iter_commits():
            commits.append({
                "message":       commit.message.strip()[:200],
                "date":          commit.committed_datetime.strftime("%Y-%m-%d"),
                "timestamp":     commit.committed_datetime.timestamp(),
                "files_changed": len(commit.stats.files),
                "lines_added":   commit.stats.total.get("insertions", 0),
                "lines_deleted": commit.stats.total.get("deletions", 0),
                "author":        str(commit.author.name)
            })
    except Exception as e:
        raise ValueError(f"Could not read commits from repo: {e}")

    return commits


# ── Analyze bulk commits ─────────────────────────────────────
def analyze_bulk_commits(commits: list) -> dict:
    """
    Detects if the candidate submitted all code at once.
    A legitimate project should have many small commits over time.
    A bulk submission usually means copy-paste from another source.
    """
    if not commits:
        return {
            "flag":   False,
            "reason": "No commits found in repository"
        }

    if len(commits) == 1:
        return {
            "flag":   True,
            "reason": "Only 1 commit found — entire project submitted at once"
        }

    # Check if most commits have unusually high lines added
    lines_per_commit = [c.get("lines_added", 0) for c in commits]
    avg_lines        = sum(lines_per_commit) / len(lines_per_commit) if lines_per_commit else 0
    bulk_commits     = [c for c in commits if c.get("lines_added", 0) > avg_lines * 3]

    if len(bulk_commits) > 0 and len(bulk_commits) / len(commits) > 0.5:
        return {
            "flag":   True,
            "reason": f"{len(bulk_commits)} out of {len(commits)} commits are abnormally large — suggests bulk code submission"
        }

    return {
        "flag":   False,
        "reason": "Commit sizes look natural"
    }


# ── Analyze project timeline ─────────────────────────────────
def analyze_project_timeline(commits: list) -> dict:
    """
    Checks if the project was completed suspiciously fast.
    Also detects if all commits happened at the deadline.
    """
    if len(commits) < 2:
        return {
            "flag":   False,
            "reason": "Not enough commits to analyze timeline"
        }

    # Sort by timestamp
    sorted_commits  = sorted(commits, key=lambda c: c.get("timestamp", 0))
    first_commit    = sorted_commits[0]
    last_commit     = sorted_commits[-1]

    first_ts = first_commit.get("timestamp", 0)
    last_ts  = last_commit.get("timestamp", 0)

    total_hours = (last_ts - first_ts) / 3600

    # All commits within 1 hour — suspiciously fast
    if total_hours < 1 and len(commits) > 3:
        return {
            "flag":   True,
            "reason": f"All {len(commits)} commits happened within 1 hour — project completed suspiciously fast"
        }

    # All commits on the same day
    unique_days = len(set(c.get("date", "") for c in commits))
    if unique_days == 1 and len(commits) > 2:
        return {
            "flag":   True,
            "reason": "All commits on the same day — suggests last-minute bulk submission"
        }

    # 80% of commits in the last 20% of the timeline
    if total_hours > 0:
        last_20_start = first_ts + (0.8 * (last_ts - first_ts))
        late_commits  = sum(1 for c in commits if c.get("timestamp", 0) > last_20_start)
        late_ratio    = late_commits / len(commits)

        if late_ratio >= 0.8:
            return {
                "flag":   True,
                "reason": f"{int(late_ratio*100)}% of commits happened right at the end — irregular pattern"
            }

    return {
        "flag":   False,
        "reason": "Project timeline looks natural"
    }


# ── Analyze code style consistency ───────────────────────────
def analyze_code_style(commits: list) -> dict:
    """
    Uses Groq to detect sudden style inconsistencies in commit messages.
    Sudden changes in writing style can indicate different authors
    or copied code from external sources.
    """
    if len(commits) < 3:
        return {
            "flag":            False,
            "suspicion_level": "None",
            "reasons":         [],
            "insights":        "Not enough commits to analyze style."
        }

    commit_messages = "\n".join([
        f"- [{c.get('date', 'N/A')}] {c.get('message', '')[:100]}"
        for c in commits[:15]  # Analyze up to 15 commits
    ])

    prompt = f"""
You are a cheating detection AI for the KIO recruitment platform.
Analyze these Git commit messages for style inconsistencies that might indicate cheating.

Look for:
1. Sudden changes in writing style (formal vs casual)
2. Different languages used suddenly
3. Generic messages like "final commit", "done", "upload" after detailed ones
4. Signs that code was copied from another project

Commit Messages:
{commit_messages}

Return ONLY a valid JSON object — no explanation, no markdown:
{{
  "style_consistent": true or false,
  "suspicion_level": "None / Low / Medium / High",
  "reasons": ["reason1", "reason2"],
  "insights": "One short sentence summary"
}}
"""

    for attempt in range(1, 4):
        try:
            response = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}]
            )
            cleaned    = re.sub(r"```(?:json)?", "", response.choices[0].message.content)
            cleaned    = cleaned.replace("`", "").strip()
            json_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
            if json_match:
                cleaned = json_match.group()
            cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
            return json.loads(cleaned)
        except Exception as e:
            if attempt < 3:
                time.sleep(5)
            else:
                return {
                    "flag":            False,
                    "suspicion_level": "None",
                    "reasons":         [],
                    "insights":        f"Style analysis unavailable: {e}"
                }


# ── Analyze multiple authors ─────────────────────────────────
def analyze_authors(commits: list) -> dict:
    """
    Checks if commits came from multiple different authors.
    For individual projects — multiple authors is suspicious.
    For team projects — expected to have multiple authors.
    """
    if not commits:
        return {
            "flag":    False,
            "authors": [],
            "reason":  "No commits to analyze"
        }

    authors = list(set(c.get("author", "Unknown") for c in commits))

    return {
        "flag":    len(authors) > 1,
        "authors": authors,
        "reason":  f"Found {len(authors)} different author(s): {', '.join(authors)}"
    }


# ── Calculate overall risk level ─────────────────────────────
def calculate_risk_level(flag_count: int) -> str:
    if flag_count == 0:
        return "None"
    elif flag_count == 1:
        return "Low"
    elif flag_count == 2:
        return "Medium"
    else:
        return "High"


# ── FR-023: Main Cheating Detector ───────────────────────────
def detect_cheating(
    repo_path:          str,
    original_score:     float,
    anti_cheat_enabled: bool = False,
    project_type:       str  = "individual"
) -> dict:
    """
    FR-023: Detects cheating in a candidate's submitted project.

    Called by: kio_main.py and Django backend.

    In production Moshira calls it like this:
        result = detect_cheating(
            repo_path=cloned_repo_path,
            original_score=grading_result["final_score"],
            anti_cheat_enabled=project.anti_cheat_enabled,
            project_type="individual" or "team"
        )

    Input:
        repo_path          : local path to cloned submitted repo
        original_score     : final score from FR-022 Stage 2
        anti_cheat_enabled : True if recruiter enabled anti-cheat toggle
        project_type       : "individual" or "team"

    Output: dict with cheating flags, risk level, and adjusted score
    """

    # ── TEST MODE ─────────────────────────────────────────────
    if TEST_MODE:
        sample_path = "test_data/sample_cheating_response.json"
        if not os.path.exists(sample_path):
            raise FileNotFoundError(
                "Cheating detection test data not found. "
                "Run save_test_data.py first."
            )
        print(f"    [TEST MODE] Loading saved response from {sample_path}")
        with open(sample_path, "r", encoding="utf-8") as f:
            return json.load(f)

    # ── Anti-cheat disabled ───────────────────────────────────
    if not anti_cheat_enabled:
        print("    Anti-cheat detection is disabled for this project")
        return {
            "anti_cheat_enabled": False,
            "cheating_detected":  False,
            "risk_level":         "None",
            "flags":              [],
            "score_penalty":      0,
            "original_score":     original_score,
            "adjusted_score":     original_score,
            "message":            "Anti-cheat detection was not enabled for this project"
        }

    print(f"    Running cheating detection ({project_type} project)...")

    # ── Step 1: Read commits from repo ────────────────────────
    print(f"    Reading commits from: {repo_path}")
    try:
        commits = read_repo_commits(repo_path)
        print(f"    Found {len(commits)} commit(s)")
    except Exception as e:
        raise ValueError(f"Could not read repository commits: {e}")

    if not commits:
        return {
            "anti_cheat_enabled": True,
            "cheating_detected":  False,
            "risk_level":         "None",
            "flags":              [],
            "score_penalty":      0,
            "original_score":     original_score,
            "adjusted_score":     original_score,
            "message":            "No commits found in repository"
        }

    # ── Step 2: Run all detection checks ─────────────────────
    print("    Checking for bulk commits...")
    bulk_analysis = analyze_bulk_commits(commits)

    print("    Analyzing project timeline...")
    timeline_analysis = analyze_project_timeline(commits)

    print("    Analyzing code style consistency...")
    style_analysis = analyze_code_style(commits)

    print("    Checking commit authors...")
    author_analysis = analyze_authors(commits)

    # ── Step 3: Build flags list ──────────────────────────────
    flags = []

    if bulk_analysis.get("flag"):
        flags.append({
            "type":   "Bulk Submission",
            "reason": bulk_analysis.get("reason"),
            "detail": []
        })

    if timeline_analysis.get("flag"):
        flags.append({
            "type":   "Suspicious Timeline",
            "reason": timeline_analysis.get("reason"),
            "detail": []
        })

    style_suspicion = style_analysis.get("suspicion_level", "None")
    if style_suspicion in ["Medium", "High"]:
        flags.append({
            "type":   "Style Inconsistency",
            "reason": style_analysis.get("insights", ""),
            "detail": style_analysis.get("reasons", [])
        })

    # Multiple authors only flagged for individual projects
    if project_type == "individual" and author_analysis.get("flag"):
        flags.append({
            "type":   "Multiple Authors",
            "reason": author_analysis.get("reason"),
            "detail": author_analysis.get("authors", [])
        })

    # ── Step 4: Calculate risk and adjust score ───────────────
    cheating_detected = len(flags) > 0
    risk_level        = calculate_risk_level(len(flags))

    if cheating_detected:
        penalty        = CHEATING_PENALTY
        adjusted_score = max(0, round(original_score - penalty, 2))
        message        = f"Suspicious activity detected — {penalty} point penalty applied"
    else:
        penalty        = 0
        adjusted_score = original_score
        message        = "No suspicious activity detected"

    return {
        "anti_cheat_enabled": True,
        "cheating_detected":  cheating_detected,
        "risk_level":         risk_level,
        "project_type":       project_type,
        "total_commits":      len(commits),
        "flags":              flags,
        "score_penalty":      penalty,
        "original_score":     original_score,
        "adjusted_score":     adjusted_score,
        "style_analysis":     style_analysis,
        "author_analysis":    author_analysis,
        "message":            message
    }


# ── Print formatted report ───────────────────────────────────
def print_cheating_report(result: dict):
    print("\n" + "="*50)
    print("  KIO PLATFORM - CHEATING DETECTION REPORT")
    print("="*50)

    if not result.get("anti_cheat_enabled"):
        print("\n  Anti-cheat detection was not enabled for this project.")
        return

    print(f"\n  Project Type      : {result.get('project_type', 'individual').upper()}")
    print(f"  Total Commits     : {result.get('total_commits', 0)}")
    print(f"  Cheating Detected : {result.get('cheating_detected')}")
    print(f"  Risk Level        : {result.get('risk_level')}")

    flags = result.get("flags", [])
    if flags:
        print("\n--- SUSPICIOUS PATTERNS ---")
        for flag in flags:
            print(f"\n  Type   : {flag['type']}")
            print(f"  Reason : {flag['reason']}")
            details = flag.get("detail", [])
            if details:
                for d in details:
                    print(f"    - {d}")
    else:
        print("\n  No suspicious patterns detected.")

    style = result.get("style_analysis", {})
    print("\n--- STYLE ANALYSIS ---")
    print(f"  Style Consistent : {style.get('style_consistent')}")
    print(f"  Suspicion Level  : {style.get('suspicion_level')}")
    print(f"  Insights         : {style.get('insights')}")

    authors = result.get("author_analysis", {})
    print("\n--- AUTHOR ANALYSIS ---")
    print(f"  Authors Found    : {', '.join(authors.get('authors', []))}")
    print(f"  Multiple Authors : {authors.get('flag')}")

    print("\n" + "="*50)
    print(f"  ORIGINAL SCORE   : {result.get('original_score')} / 100")
    print(f"  PENALTY APPLIED  : -{result.get('score_penalty')} points")
    print(f"  ADJUSTED SCORE   : {result.get('adjusted_score')} / 100")
    print(f"  MESSAGE          : {result.get('message')}")
    print("="*50)


# ── Auto-run for local testing ────────────────────────────────
if __name__ == "__main__":
    print("\n" + "="*50)
    print("  KIO PLATFORM - CHEATING DETECTOR (FR-023)")
    print("="*50)

    try:
        result = detect_cheating(
            repo_path="",
            original_score=0,
            anti_cheat_enabled=True
        )
        print_cheating_report(result)
    except FileNotFoundError as e:
        print(f"\n  ERROR - Test data missing:\n  {e}")
        print("  Run save_test_data.py first.")
    except Exception as e:
        print(f"\n  ERROR - Unexpected:\n  {e}")
