import os
import json
import re
import glob
import time
import PyPDF2
import docx
from groq import Groq
from dotenv import load_dotenv

# ============================================================
# KIO RECRUITMENT PLATFORM — AI Module
# FR-019: CV Parser (Improved)
# Supports: PDF and Word (.docx) files
# ============================================================

load_dotenv()
client = Groq(api_key=os.getenv("GROQ_API_KEY"))

# ============================================================
# TEST_MODE SWITCH
# True  = use saved sample data (no API calls, saves quota)
# False = use real Groq (for final demo and real runs only)
# ============================================================
TEST_MODE = False


# ── Extract text from PDF ────────────────────────────────────
def get_pdf_text(file_path: str) -> str:
    text = ""
    try:
        with open(file_path, "rb") as f:
            reader = PyPDF2.PdfReader(f)
            for page in reader.pages:
                extracted = page.extract_text()
                if extracted:
                    text += extracted + "\n"
    except Exception as e:
        raise ValueError(f"Failed to read PDF '{file_path}': {e}")
    return text.strip()


# ── Extract text from Word document ─────────────────────────
def get_docx_text(file_path: str) -> str:
    text = ""
    try:
        doc = docx.Document(file_path)
        for paragraph in doc.paragraphs:
            if paragraph.text.strip():
                text += paragraph.text + "\n"
    except Exception as e:
        raise ValueError(f"Failed to read Word document '{file_path}': {e}")
    return text.strip()


# ── Auto-detect file type and extract text ───────────────────
def extract_text_from_file(file_path: str) -> str:
    extension = os.path.splitext(file_path)[1].lower()
    if extension == ".pdf":
        return get_pdf_text(file_path)
    elif extension in [".docx", ".doc"]:
        return get_docx_text(file_path)
    else:
        raise ValueError(
            f"Unsupported file type '{extension}'. "
            "Only PDF (.pdf) and Word (.docx) files are supported."
        )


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
            f"Groq returned text that could not be parsed as JSON.\n"
            f"JSON Error: {e}\n"
            f"Groq Response Preview:\n{preview}"
        )


# ── Validate the parsed CV data ──────────────────────────────
def validate_cv_data(data: dict) -> dict:
    defaults = {
        "name": "Unknown",
        "email": None,
        "phone": None,
        "location": None,
        "summary": "",
        "education": [],
        "experience": [],
        "technical_skills": [],
        "soft_skills": [],
        "languages": [],
        "years_of_experience": 0,
        "education_level": "Bachelor"
    }
    for key, default_value in defaults.items():
        if key not in data or data[key] is None:
            data[key] = default_value
    list_fields = ["education", "experience", "technical_skills", "soft_skills", "languages"]
    for field in list_fields:
        if not isinstance(data[field], list):
            data[field] = []
    try:
        data["years_of_experience"] = int(data["years_of_experience"])
    except (ValueError, TypeError):
        data["years_of_experience"] = 0
    return data


# ── Call Groq with retry logic ───────────────────────────────
def call_groq_with_retry(prompt: str, retries: int = 3, delay: int = 5) -> str:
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
                raise RuntimeError(
                    f"Groq API failed after {retries} attempts. "
                    f"Last error: {e}"
                )


# ── FR-019: Main CV Parser ───────────────────────────────────
def parse_cv(file_path: str) -> dict:
    """
    FR-019: Parses a CV (PDF or Word) and returns validated JSON.
    Called by: kio_main.py and Django backend.
    """

    # ── TEST MODE ─────────────────────────────────────────────
    if TEST_MODE:
        sample_path = "test_data/sample_cv_response.json"
        if not os.path.exists(sample_path):
            raise FileNotFoundError(
                "Test data not found. Please run save_test_data.py first."
            )
        print(f"    [TEST MODE] Loading saved response from {sample_path}")
        with open(sample_path, "r", encoding="utf-8") as f:
            return json.load(f)

    # ── PRODUCTION MODE ───────────────────────────────────────
    if not os.path.exists(file_path):
        raise FileNotFoundError(
            f"CV file not found: '{file_path}'. "
            "Make sure the file is in the correct folder."
        )

    print(f"    Reading file: {file_path}")
    cv_text = extract_text_from_file(file_path)

    if not cv_text or len(cv_text) < 50:
        raise ValueError(
            f"Could not extract readable text from '{file_path}'.\n"
            "The file may be scanned/image-based or empty."
        )

    prompt = f"""
You are an AI assistant for the KIO recruitment platform.
Analyze the CV below and return ONLY a valid JSON object.
No explanation, no markdown, no extra text — just the raw JSON.

Required JSON structure:
{{
  "name": "Full name of the candidate",
  "email": "Email address or null",
  "phone": "Phone number or null",
  "location": "City/Country or null",
  "summary": "One sentence professional summary",
  "education": [
    {{
      "degree": "Degree title",
      "institution": "University or School name",
      "year": "Graduation year or expected year"
    }}
  ],
  "experience": [
    {{
      "title": "Job title",
      "company": "Company name",
      "duration": "e.g. Jan 2022 - Mar 2024",
      "responsibilities": ["responsibility 1", "responsibility 2"]
    }}
  ],
  "technical_skills": ["skill1", "skill2"],
  "soft_skills": ["skill1", "skill2"],
  "languages": ["English", "Arabic"],
  "years_of_experience": 0,
  "education_level": "Bachelor / Master / PhD / High School / Other"
}}

CV Content:
{cv_text}
"""

    print("    Sending to Groq for analysis...")
    raw_response = call_groq_with_retry(prompt)

    try:
        parsed_data = extract_json(raw_response)
    except ValueError as e:
        raise ValueError(f"Parsing failed for '{file_path}':\n{e}")

    validated_data = validate_cv_data(parsed_data)
    print(f"    Done: {validated_data.get('name', 'Unknown')}")
    return validated_data


# ── Auto-process all CVs in folder ───────────────────────────
if __name__ == "__main__":
    print("\n" + "="*50)
    print("  KIO PLATFORM - CV PARSER (FR-019)")
    print("="*50)

    pdf_files  = glob.glob("*.pdf")
    docx_files = glob.glob("*.docx")
    all_files  = pdf_files + docx_files

    if not all_files:
        print("\n  No CV files found.")
        print("  Add PDF or Word (.docx) files to this folder and run again.")
    else:
        print(f"\n  Found {len(all_files)} CV file(s): {all_files}\n")
        for cv_file in all_files:
            print(f"\n  Processing: {cv_file}")
            print("  " + "-"*40)
            try:
                result = parse_cv(cv_file)
                print("\n  Extracted Profile:")
                print(json.dumps(result, indent=4, ensure_ascii=False))
            except FileNotFoundError as e:
                print(f"\n  ERROR - File not found:\n  {e}")
            except ValueError as e:
                print(f"\n  ERROR - Could not process CV:\n  {e}")
            except RuntimeError as e:
                print(f"\n  ERROR - Groq API issue:\n  {e}")
            except Exception as e:
                print(f"\n  ERROR - Unexpected error:\n  {e}")

        print("\n" + "="*50)
        print(f"  Finished. Processed {len(all_files)} file(s).")
        print("="*50)
