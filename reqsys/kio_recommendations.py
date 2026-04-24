import os
import json
import pandas as pd
from dotenv import load_dotenv

# ============================================================
# KIO RECRUITMENT PLATFORM — AI Module
# FR-020: Candidate Shortlist (Recruiter View)
#
# How it works in production:
# 1. Multiple candidates apply for a job
# 2. Each candidate goes through FR-019, FR-021, FR-022
# 3. Moshira sends ALL candidates' scores to this function
# 4. This function filters, ranks, and returns a shortlist
# 5. Recruiter sees the ranked shortlist on their dashboard
#
# Moshira calls it like this:
#   result = generate_shortlist(
#       job_id="job_123",
#       candidates=[
#           {
#               "candidate_id":   "cand_001",
#               "name":           "Ahmed Mohamed",
#               "email":          "ahmed@gmail.com",
#               "final_score":    85.0,
#               "pass_fail":      "Pass",
#               "recommendation": "Strong Match",
#               "matched_skills": ["Python", "Django"],
#               "missing_skills": ["AWS"]
#           },
#           ...
#       ],
#       passing_score=70.0
#   )
# ============================================================

load_dotenv()

# ============================================================
# TEST_MODE SWITCH
# True  = use saved sample data (no API calls, saves quota)
# False = use real data (for demo and real runs)
# ============================================================
TEST_MODE = True


# ── FR-020: Generate Candidate Shortlist ─────────────────────
def generate_shortlist(
    job_id:        str,
    candidates:    list,
    passing_score: float = 70.0
) -> dict:
    """
    FR-020: Filters and ranks candidates for a recruiter shortlist.

    Called by: kio_main.py and Django backend.

    Input:
        job_id        : ID of the job posting
        candidates    : list of candidate score dicts from FR-022
        passing_score : minimum score to be included in shortlist
                        comes from recruiter's settings (not hardcoded)

    Output: dict with ranked shortlist and summary stats
    """

    # ── TEST MODE ─────────────────────────────────────────────
    if TEST_MODE:
        sample_path = "test_data/sample_shortlist_response.json"
        if not os.path.exists(sample_path):
            raise FileNotFoundError(
                "Shortlist test data not found. "
                "Run save_test_data.py first."
            )
        print(f"    [TEST MODE] Loading saved response from {sample_path}")
        with open(sample_path, "r", encoding="utf-8") as f:
            return json.load(f)

    # ── PRODUCTION MODE ───────────────────────────────────────
    if not candidates:
        raise ValueError("No candidates provided.")

    print(f"\n    Ranking {len(candidates)} candidates for job: {job_id}")
    print(f"    Passing score threshold: {passing_score}")

    # ── Step 1: Build Pandas DataFrame ───────────────────────
    df = pd.DataFrame(candidates)

    # Ensure required columns exist
    required_columns = {
        "final_score":    0.0,
        "name":           "Unknown",
        "email":          "",
        "recommendation": "Unknown",
        "matched_skills": [],
        "missing_skills": []
    }
    for col, default in required_columns.items():
        if col not in df.columns:
            df[col] = default

    # ── Step 2: Filter above passing score ───────────────────
    passed_df = df[df["final_score"] >= passing_score].copy()
    failed_df = df[df["final_score"] <  passing_score].copy()

    print(f"    Passed : {len(passed_df)} candidates")
    print(f"    Failed : {len(failed_df)} candidates")

    # ── Step 3: Sort by score highest first ──────────────────
    passed_df = passed_df.sort_values("final_score", ascending=False)
    passed_df["rank"] = range(1, len(passed_df) + 1)
    failed_df = failed_df.sort_values("final_score", ascending=False)

    # ── Step 4: Build shortlist ───────────────────────────────
    shortlist = []
    for _, row in passed_df.iterrows():
        shortlist.append({
            "rank":           int(row.get("rank", 0)),
            "candidate_id":   row.get("candidate_id", ""),
            "name":           row.get("name", "Unknown"),
            "email":          row.get("email", ""),
            "final_score":    float(row.get("final_score", 0)),
            "recommendation": row.get("recommendation", ""),
            "matched_skills": row.get("matched_skills", []),
            "missing_skills": row.get("missing_skills", []),
            "status":         "Shortlisted"
        })

    # ── Step 5: Build rejected list ───────────────────────────
    rejected = []
    for _, row in failed_df.iterrows():
        rejected.append({
            "candidate_id":   row.get("candidate_id", ""),
            "name":           row.get("name", "Unknown"),
            "email":          row.get("email", ""),
            "final_score":    float(row.get("final_score", 0)),
            "recommendation": row.get("recommendation", ""),
            "status":         "Below Threshold"
        })

    # ── Step 6: Summary statistics ────────────────────────────
    all_scores    = df["final_score"].tolist()
    average_score = round(sum(all_scores) / len(all_scores), 2) if all_scores else 0
    top_candidate = shortlist[0] if shortlist else None

    summary = {
        "job_id":              job_id,
        "total_applicants":    len(candidates),
        "shortlisted_count":   len(shortlist),
        "rejected_count":      len(rejected),
        "passing_score":       passing_score,
        "average_score":       average_score,
        "highest_score":       max(all_scores) if all_scores else 0,
        "lowest_score":        min(all_scores) if all_scores else 0,
        "top_candidate_name":  top_candidate.get("name") if top_candidate else "None",
        "top_candidate_score": top_candidate.get("final_score") if top_candidate else 0
    }

    return {
        "summary":   summary,
        "shortlist": shortlist,
        "rejected":  rejected
    }


# ── Print formatted report ───────────────────────────────────
def print_shortlist_report(result: dict):
    summary   = result.get("summary", {})
    shortlist = result.get("shortlist", [])
    rejected  = result.get("rejected", [])

    print("\n" + "="*50)
    print("  KIO PLATFORM - CANDIDATE SHORTLIST REPORT")
    print("="*50)

    print(f"\n--- JOB SUMMARY ---")
    print(f"  Job ID           : {summary.get('job_id')}")
    print(f"  Total Applicants : {summary.get('total_applicants')}")
    print(f"  Passing Score    : {summary.get('passing_score')} / 100")
    print(f"  Shortlisted      : {summary.get('shortlisted_count')}")
    print(f"  Rejected         : {summary.get('rejected_count')}")
    print(f"  Average Score    : {summary.get('average_score')} / 100")
    print(f"  Top Candidate    : {summary.get('top_candidate_name')} "
          f"({summary.get('top_candidate_score')} / 100)")

    print(f"\n--- SHORTLISTED CANDIDATES ---")
    if shortlist:
        for candidate in shortlist:
            print(f"\n  Rank {candidate['rank']}: {candidate['name']}")
            print(f"    Score          : {candidate['final_score']} / 100")
            print(f"    Verdict        : {candidate['recommendation']}")
            matched = candidate.get('matched_skills', [])
            missing = candidate.get('missing_skills', [])
            print(f"    Matched Skills : {', '.join(matched) if matched else 'null'}")
            print(f"    Missing Skills : {', '.join(missing) if missing else 'null'}")
            print(f"    Status         : {candidate['status']}")
    else:
        print("  No candidates passed the threshold.")

    print(f"\n--- REJECTED CANDIDATES ---")
    if rejected:
        for candidate in rejected:
            print(f"  {candidate['name']:<20} "
                  f"Score: {candidate['final_score']} / 100  "
                  f"Status: {candidate['status']}")
    else:
        print("  No candidates were rejected.")

    print("\n" + "="*50)


# ── Auto-run for local testing ────────────────────────────────
if __name__ == "__main__":
    print("\n" + "="*50)
    print("  KIO PLATFORM - CANDIDATE SHORTLIST (FR-020)")
    print("="*50)

    try:
        result = generate_shortlist(
            job_id="test_job",
            candidates=[],
            passing_score=70
        )
        print_shortlist_report(result)
    except FileNotFoundError as e:
        print(f"\n  ERROR - Test data missing:\n  {e}")
        print("  Run save_test_data.py first.")
    except ValueError as e:
        print(f"\n  ERROR - Invalid input:\n  {e}")
    except Exception as e:
        print(f"\n  ERROR - Unexpected:\n  {e}")