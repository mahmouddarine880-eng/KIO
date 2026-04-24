import os
import json
import re
import time
import pandas as pd
from groq import Groq
from dotenv import load_dotenv

# ============================================================
# KIO RECRUITMENT PLATFORM — AI Module
# FR-022: Role-Fit Score — TWO STAGE SYSTEM
#
# STAGE 1 — Before Project (Prediction):
#   Input  : CV data + GitHub analysis
#   Output : Predicted role-fit score
#   Used by: Recruiter to filter and shortlist candidates
#
# STAGE 2 — After Project (Grading):
#   Input  : Submitted repo + recruiter grading weights
#   Output : Final grading score based on actual code
#   Used by: Platform to give final result to candidate
# ============================================================

load_dotenv()
client = Groq(api_key=os.getenv("GROQ_API_KEY"))

# ============================================================
# TEST_MODE SWITCH
# True  = use saved sample data (no API calls, saves quota)
# False = use real data (for demo and real runs)
# ============================================================
TEST_MODE = False

DEFAULT_WEIGHTS = {
    "code_quality":   0.35,
    "performance":    0.25,
    "documentation":  0.20,
    "best_practices": 0.20
}

DEFAULT_PASSING_SCORE = 70


# ════════════════════════════════════════════════════════════
# SHARED HELPERS
# ════════════════════════════════════════════════════════════

def normalize_weights(weights: dict) -> dict:
    """Ensures weights always sum to exactly 1.0"""
    total = sum(weights.values())
    if total == 0:
        count = len(weights)
        return {k: 1.0 / count for k in weights}
    return {k: v / total for k, v in weights.items()}


def get_grading_weights(job_requirements: dict) -> dict:
    """Gets recruiter weights or falls back to defaults."""
    recruiter_weights = job_requirements.get("grading_weights", {})
    if not recruiter_weights:
        print("    No recruiter weights found — using defaults")
        return normalize_weights(DEFAULT_WEIGHTS)
    merged     = {**DEFAULT_WEIGHTS, **recruiter_weights}
    normalized = normalize_weights(merged)
    print(f"    Recruiter weights applied:")
    for metric, weight in normalized.items():
        print(f"      {metric:<20} : {weight:.0%}")
    return normalized


def extract_json(raw_text: str) -> dict:
    """Safely cleans and parses Groq JSON response."""
    cleaned = re.sub(r"```(?:json)?", "", raw_text)
    cleaned = cleaned.replace("`", "").strip()
    json_match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if json_match:
        cleaned = json_match.group()
    cleaned = re.sub(r",\s*([}\]])", r"\1", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as e:
        raise ValueError(f"Groq returned invalid JSON: {e}")


def call_groq_with_retry(prompt: str, retries: int = 3, delay: int = 5) -> str:
    """Calls Groq with retry logic."""
    for attempt in range(1, retries + 1):
        try:
            response = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[{"role": "user", "content": prompt}]
            )
            return response.choices[0].message.content
        except Exception as e:
            print(f"    Groq attempt {attempt} failed: {e}")
            if attempt < retries:
                print(f"    Retrying in {delay} seconds...")
                time.sleep(delay)
            else:
                raise RuntimeError(f"Groq failed after {retries} attempts: {e}")


# ════════════════════════════════════════════════════════════
# STAGE 1 — PREDICTION (Before Project)
# ════════════════════════════════════════════════════════════

def calculate_skill_match(candidate_skills: list, required_skills: list) -> float:
    if not required_skills:
        return 0.0
    candidate_lower = [s.lower() for s in candidate_skills]
    matched = [s for s in required_skills if s.lower() in candidate_lower]
    return (len(matched) / len(required_skills)) * 100


def calculate_experience_score(years: int, required_years: int) -> float:
    if required_years == 0:
        return 100.0
    return min((years / required_years) * 100, 100.0)


def calculate_education_score(candidate_level: str, required_level: str) -> float:
    levels = {
        "high school": 1,
        "diploma":     2,
        "bachelor":    3,
        "master":      4,
        "phd":         5
    }
    candidate = levels.get(candidate_level.lower(), 0)
    required  = levels.get(required_level.lower(), 0)
    if candidate >= required:
        return 100.0
    elif candidate == required - 1:
        return 60.0
    else:
        return 30.0


def predict_role_fit(
    candidate_profile: dict,
    github_analysis:   dict,
    job_requirements:  dict
) -> dict:
    """
    STAGE 1: Predicts how well a candidate fits a role.
    Called BEFORE the candidate does the project.

    Input:
        candidate_profile : parsed CV data from FR-019
        github_analysis   : analysis from FR-021
        job_requirements  : job details + passing score + required skills

    Output: predicted role-fit score and verdict
    """
    print("    Running Stage 1: Role-Fit Prediction...")

    # Extract candidate data
    candidate_skills   = candidate_profile.get("technical_skills", [])
    years_experience   = candidate_profile.get("years_of_experience", 0)
    education_level    = candidate_profile.get("education_level", "bachelor")

    # Extract job requirements — all dynamic, nothing hardcoded
    required_skills    = job_requirements.get("required_skills", [])
    preferred_skills   = job_requirements.get("preferred_skills", [])
    min_years          = job_requirements.get("min_years_experience", 0)
    required_education = job_requirements.get("education_level", "bachelor")
    passing_score      = job_requirements.get("passing_score", DEFAULT_PASSING_SCORE)

    # Calculate individual scores
    skill_match_score     = calculate_skill_match(candidate_skills, required_skills)
    preferred_match_score = calculate_skill_match(candidate_skills, preferred_skills)
    experience_score      = calculate_experience_score(years_experience, min_years)
    education_score       = calculate_education_score(education_level, required_education)
    github_score          = github_analysis.get("overall_github_score", 0)

    # Build Pandas DataFrame
    data = {
        "Metric": [
            "Skill Match",
            "Preferred Skills",
            "Experience",
            "Education",
            "GitHub Activity"
        ],
        "Score": [
            skill_match_score,
            preferred_match_score,
            experience_score,
            education_score,
            github_score
        ],
        "Weight": [0.30, 0.10, 0.20, 0.10, 0.30]
    }

    df                   = pd.DataFrame(data)
    df["Weighted Score"] = df["Score"] * df["Weight"]
    final_score          = round(df["Weighted Score"].sum(), 2)

    # Matched / missing skills
    candidate_lower = [s.lower() for s in candidate_skills]
    matched_skills  = [s for s in required_skills if s.lower() in candidate_lower]
    missing_skills  = [s for s in required_skills if s.lower() not in candidate_lower]

    # Verdict
    if final_score >= 80:
        recommendation = "Strong Match"
    elif final_score >= 60:
        recommendation = "Good Match"
    elif final_score >= 40:
        recommendation = "Partial Match"
    else:
        recommendation = "Weak Match"

    passed    = final_score >= passing_score
    pass_fail = "Pass" if passed else "Fail"

    return {
        "stage":          "1 - Prediction",
        "candidate_name": candidate_profile.get("name", "Unknown"),
        "job_title":      job_requirements.get("title", "Unknown"),
        "breakdown":      df.to_dict(orient="records"),
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "final_score":    final_score,
        "passing_score":  passing_score,
        "pass_fail":      pass_fail,
        "recommendation": recommendation
    }


# ════════════════════════════════════════════════════════════
# STAGE 2 — GRADING (After Project)
# ════════════════════════════════════════════════════════════

def read_repo_files(repo_path: str, max_files: int = 10) -> list:
    """
    Reads code files from the submitted repository.
    Supports any programming language.
    """
    try:
        import git
        from pygments.lexers import get_lexer_for_filename
    except ImportError:
        raise RuntimeError(
            "Required libraries not installed. "
            "Run: pip install gitpython pygments"
        )

    code_extensions = [
        ".py", ".js", ".ts", ".jsx", ".tsx",
        ".java", ".cpp", ".c", ".cs", ".go",
        ".rb", ".php", ".swift", ".kt", ".rs"
    ]

    try:
        repo = git.Repo(repo_path)
    except Exception as e:
        raise ValueError(f"Could not open repository at '{repo_path}': {e}")

    code_files = []
    count      = 0

    for item in repo.tree().traverse():
        if count >= max_files:
            break
        if hasattr(item, "path"):
            ext = os.path.splitext(item.path)[1].lower()
            if ext in code_extensions:
                try:
                    content = item.data_stream.read().decode("utf-8", errors="ignore")
                    try:
                        lexer    = get_lexer_for_filename(item.path)
                        language = lexer.name
                    except Exception:
                        language = ext.replace(".", "").upper()

                    code_files.append({
                        "file":     item.path,
                        "language": language,
                        "lines":    len(content.splitlines()),
                        "content":  content[:2000]
                    })
                    count += 1
                except Exception:
                    continue

    return code_files


def grade_code_with_groq(
    code_files:   list,
    weights:      dict,
    job_title:    str,
    project_type: str = "individual"
) -> dict:
    """
    Uses Groq to grade submitted code.
    Handles both individual and team project grading criteria.
    """
    code_summary = ""
    for f in code_files:
        code_summary += f"\n--- File: {f['file']} ({f['language']}, {f['lines']} lines) ---\n"
        code_summary += f['content'][:500]
        code_summary += "\n"

    # Build grading criteria based on project type
    if project_type == "team":
        grading_criteria = f"""
- Team Collaboration & Communication : {weights.get('team_collaboration', 0):.0%}
- Pull Request (PR) Quality          : {weights.get('pr_quality', 0):.0%}
- Code Review Participation          : {weights.get('code_review', 0):.0%}
- Workload Distribution Balance      : {weights.get('workload_distribution', 0):.0%}
"""
        json_structure = """
{
  "team_collaboration_score":    0-100,
  "pr_quality_score":            0-100,
  "code_review_score":           0-100,
  "workload_distribution_score": 0-100,
  "languages_detected":          ["lang1", "lang2"],
  "strengths":                   ["strength1", "strength2"],
  "weaknesses":                  ["weakness1", "weakness2"],
  "detailed_feedback":           "3-4 sentences of specific feedback",
  "overall_grade":               "A / B / C / D / F"
}"""
    else:
        grading_criteria = f"""
- Code Quality      : {weights.get('code_quality', 0):.0%}
- Performance       : {weights.get('performance', 0):.0%}
- Documentation     : {weights.get('documentation', 0):.0%}
- Best Practices    : {weights.get('best_practices', 0):.0%}
"""
        json_structure = """
{
  "code_quality_score":   0-100,
  "performance_score":    0-100,
  "documentation_score":  0-100,
  "best_practices_score": 0-100,
  "languages_detected":   ["lang1", "lang2"],
  "strengths":            ["strength1", "strength2"],
  "weaknesses":           ["weakness1", "weakness2"],
  "detailed_feedback":    "3-4 sentences of specific feedback",
  "overall_grade":        "A / B / C / D / F"
}"""

    prompt = f"""
You are a Technical Lead AI for the KIO recruitment platform.
Grade the following code submission for a {job_title} position.
Project type: {project_type.upper()}

Use these grading weights set by the recruiter:
{grading_criteria}

Code Submission:
{code_summary}

Return ONLY a valid JSON object — no explanation, no markdown:
{json_structure}
"""

    print("    Sending code to Groq for grading...")
    raw_response = call_groq_with_retry(prompt)
    return extract_json(raw_response)


def grade_project(
    repo_path:        str,
    job_requirements: dict,
    candidate_name:   str = "Unknown",
    project_type:     str = "individual"
) -> dict:
    """
    STAGE 2: Grades a candidate's submitted project.
    Called AFTER the candidate completes the project.

    Input:
        repo_path        : local path to cloned repo
        job_requirements : job details + recruiter grading weights
        candidate_name   : name of the candidate
        project_type     : "individual" or "team"

    Output: final grading score with detailed feedback
    """
    print(f"    Running Stage 2: Project Grading for {candidate_name}...")
    print(f"    Project type: {project_type}")

    passing_score = job_requirements.get("passing_score", DEFAULT_PASSING_SCORE)
    weights       = get_grading_weights(job_requirements)

    # Read code files
    print(f"    Reading code files from: {repo_path}")
    try:
        code_files = read_repo_files(repo_path)
        print(f"    Found {len(code_files)} code file(s)")
    except Exception as e:
        raise ValueError(f"Could not read repository: {e}")

    if not code_files:
        raise ValueError(f"No supported code files found in '{repo_path}'.")

    # Grade with Groq
    groq_grades = grade_code_with_groq(
        code_files,
        weights,
        job_requirements.get("title", "Developer"),
        project_type
    )

    # Build score breakdown based on project type
    if project_type == "team":
        metrics = ["Team Collaboration", "PR Quality", "Code Review", "Workload Balance"]
        scores  = [
            groq_grades.get("team_collaboration_score",    0),
            groq_grades.get("pr_quality_score",            0),
            groq_grades.get("code_review_score",           0),
            groq_grades.get("workload_distribution_score", 0)
        ]
        weight_values = [
            weights.get("team_collaboration",    0),
            weights.get("pr_quality",            0),
            weights.get("code_review",           0),
            weights.get("workload_distribution", 0)
        ]
    else:
        metrics = ["Code Quality", "Performance", "Documentation", "Best Practices"]
        scores  = [
            groq_grades.get("code_quality_score",   0),
            groq_grades.get("performance_score",    0),
            groq_grades.get("documentation_score",  0),
            groq_grades.get("best_practices_score", 0)
        ]
        weight_values = [
            weights.get("code_quality",   0),
            weights.get("performance",    0),
            weights.get("documentation",  0),
            weights.get("best_practices", 0)
        ]

    data = {
        "Metric": metrics,
        "Score":  scores,
        "Weight": weight_values
    }

    df                   = pd.DataFrame(data)
    df["Weighted Score"] = df["Score"] * df["Weight"]
    final_score          = round(df["Weighted Score"].sum(), 2)
    passed               = final_score >= passing_score
    pass_fail            = "Pass" if passed else "Fail"

    # Handle strengths/weaknesses — null if empty
    strengths  = groq_grades.get("strengths", [])
    weaknesses = groq_grades.get("weaknesses", [])

    return {
        "stage":              "2 - Project Grading",
        "candidate_name":     candidate_name,
        "job_title":          job_requirements.get("title", "Unknown"),
        "project_type":       project_type,
        "files_analyzed":     len(code_files),
        "languages_detected": groq_grades.get("languages_detected", []),
        "breakdown":          df.to_dict(orient="records"),
        "strengths":          strengths if strengths else None,
        "weaknesses":         weaknesses if weaknesses else None,
        "detailed_feedback":  groq_grades.get("detailed_feedback", ""),
        "overall_grade":      groq_grades.get("overall_grade", "N/A"),
        "final_score":        final_score,
        "passing_score":      passing_score,
        "pass_fail":          pass_fail,
        "grading_weights":    weights
    }


# ════════════════════════════════════════════════════════════
# MAIN RUNNER
# ════════════════════════════════════════════════════════════

def run_role_fit(
    stage:             int  = 1,
    candidate_profile: dict = None,
    github_analysis:   dict = None,
    job_requirements:  dict = None,
    repo_path:         str  = None,
    candidate_name:    str  = "Unknown",
    project_type:      str  = "individual"
) -> dict:
    """
    Main runner for FR-022.
    stage=1 for prediction, stage=2 for grading.

    In production Moshira calls Stage 1 like this:
        result = run_role_fit(
            stage=1,
            candidate_profile=cv_data,
            github_analysis=github_data,
            job_requirements=job_data
        )

    In production Moshira calls Stage 2 like this:
        result = run_role_fit(
            stage=2,
            repo_path=cloned_repo_path,
            job_requirements=job_data,
            candidate_name=candidate.name,
            project_type="individual" or "team"
        )
    """

    # ── Set default job requirements if not provided ──────────
    if not job_requirements:
        job_requirements = {
            "title":                "Backend Developer",
            "required_skills":      ["Python", "Django", "REST API", "PostgreSQL"],
            "preferred_skills":     ["Docker", "Redis", "AWS"],
            "min_years_experience": 2,
            "education_level":      "Bachelor",
            "passing_score":        70,
            "grading_weights": {
                "code_quality":   0.80,
                "performance":    0.50,
                "documentation":  0.30,
                "best_practices": 0.55
            }
        }

    # ── TEST MODE ─────────────────────────────────────────────
    if TEST_MODE:
        if stage == 1:
            cv_path     = "test_data/sample_cv_response.json"
            github_path = "test_data/sample_github_response.json"
            if not os.path.exists(cv_path):
                raise FileNotFoundError(
                    "CV test data not found. Run save_test_data.py first."
                )
            if not os.path.exists(github_path):
                raise FileNotFoundError(
                    "GitHub test data not found. Run save_test_data.py first."
                )
            print("    [TEST MODE] Loading saved CV and GitHub data")
            with open(cv_path, "r", encoding="utf-8") as f:
                candidate_profile = json.load(f)
            with open(github_path, "r", encoding="utf-8") as f:
                github_data     = json.load(f)
                github_analysis = github_data.get("analysis", {})

        elif stage == 2:
            sample_path = "test_data/sample_grading_response.json"
            if not os.path.exists(sample_path):
                raise FileNotFoundError(
                    "Grading test data not found. Run save_test_data.py first."
                )
            print("    [TEST MODE] Loading saved grading data")
            with open(sample_path, "r", encoding="utf-8") as f:
                return json.load(f)

    # ── Run correct stage ─────────────────────────────────────
    if stage == 1:
        return predict_role_fit(candidate_profile, github_analysis, job_requirements)
    elif stage == 2:
        if not repo_path:
            raise ValueError("repo_path is required for Stage 2 grading.")
        return grade_project(repo_path, job_requirements, candidate_name, project_type)
    else:
        raise ValueError(f"Invalid stage: {stage}. Must be 1 or 2.")


# ── Print formatted report ───────────────────────────────────
def print_role_fit_report(result: dict):
    stage        = result.get("stage", "")
    project_type = result.get("project_type", "individual")

    print("\n" + "="*50)
    print(f"  KIO PLATFORM - ROLE FIT REPORT ({stage})")
    print("="*50)

    print(f"\n  Candidate    : {result.get('candidate_name')}")
    print(f"  Job Title    : {result.get('job_title')}")
    print(f"  Project Type : {project_type.upper()}")

    if "breakdown" in result:
        print("\n--- SCORE BREAKDOWN ---")
        for row in result["breakdown"]:
            print(
                f"  {row['Metric']:<22} "
                f"Score: {row['Score']:>6.1f}   "
                f"Weight: {row['Weight']:.2f}   "
                f"Weighted: {row['Weighted Score']:.2f}"
            )

    if stage.startswith("1"):
        print("\n--- SKILLS ---")
        matched = result.get('matched_skills', [])
        missing = result.get('missing_skills', [])
        print(f"  Matched : {', '.join(matched) if matched else 'null'}")
        print(f"  Missing : {', '.join(missing) if missing else 'null'}")

    if stage.startswith("2"):
        print("\n--- CODE ANALYSIS ---")
        print(f"  Files Analyzed : {result.get('files_analyzed')}")
        print(f"  Languages      : {', '.join(result.get('languages_detected', []))}")
        print(f"  Overall Grade  : {result.get('overall_grade')}")

        print("\n  Strengths:")
        strengths = result.get("strengths")
        if strengths:
            for s in strengths:
                print(f"    - {s}")
        else:
            print(f"    null")

        print("\n  Weaknesses:")
        weaknesses = result.get("weaknesses")
        if weaknesses:
            for w in weaknesses:
                print(f"    - {w}")
        else:
            print(f"    null")

        feedback  = result.get("detailed_feedback", "")
        sentences = [s.strip() for s in feedback.split(".") if s.strip()]
        print("\n  Feedback:")
        for sentence in sentences:
            print(f"    - {sentence}.")

    print("\n" + "="*50)
    print(f"  FINAL SCORE   : {result.get('final_score')} / 100")
    print(f"  PASSING SCORE : {result.get('passing_score')} / 100")
    print(f"  RESULT        : {result.get('pass_fail')}")
    print(f"  VERDICT       : {result.get('recommendation', result.get('overall_grade', 'N/A'))}")
    print("="*50)


# ── Auto-run for local testing ───────────────────────────────
if __name__ == "__main__":
    print("\n" + "="*50)
    print("  KIO PLATFORM - ROLE FIT SCORE (FR-022)")
    print("="*50)

    print("\n  Testing Stage 1: Prediction...")
    try:
        result = run_role_fit(stage=1)
        print_role_fit_report(result)
    except Exception as e:
        print(f"\n  ERROR Stage 1: {e}")

    print("\n  Testing Stage 2: Grading...")
    try:
        result = run_role_fit(stage=2)
        print_role_fit_report(result)
    except FileNotFoundError as e:
        print(f"\n  ERROR - Test data missing: {e}")
        print("  Run save_test_data.py first.")
    except Exception as e:
        print(f"\n  ERROR Stage 2: {e}")
