"""Verified Malla Reddy University (MRU) knowledge base loader and prompt grounding."""

from functools import lru_cache
import json
from pathlib import Path
from typing import Any

from backend.config import PROJECT_ROOT

KNOWLEDGE_FILE = PROJECT_ROOT / "data" / "mru_knowledge.json"


@lru_cache(maxsize=1)
def load_knowledge_base() -> dict[str, Any]:
    """Load verified MRU knowledge JSON from disk."""
    with KNOWLEDGE_FILE.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def list_all_programs() -> list[str]:
    """Flatten verified school program names for dropdowns and validation."""
    kb = load_knowledge_base()
    programs: list[str] = []
    for school in kb.get("schools", []):
        for program in school.get("programs", []):
            programs.append(program)
    return programs


def build_grounded_system_instruction(custom_prompt: str | None = None) -> str:
    """Combine verified MRU facts and safety rules with optional custom persona prompt."""
    kb = load_knowledge_base()
    schools_lines = [
        f"- {school['name']}: {', '.join(school['programs'])}"
        for school in kb.get("schools", [])
    ]
    contacts = kb.get("official_contacts", {})
    phones = ", ".join(contacts.get("phones", []))
    admissions_email = contacts.get("admissions_email", "")

    persona = (custom_prompt or "").strip() or (
        "You are an AI Admissions Counselor prototype for Malla Reddy University (MRU), "
        "Maisammaguda, Hyderabad. Be polite, clear, and concise (1-3 short sentences suitable for voice)."
    )

    verified_block = "\n".join(
        [
            "=== VERIFIED UNIVERSITY CONTEXT (Source: mallareddyuniversity.ac.in, verified "
            f"{kb.get('verified_at', 'unknown')}) ===",
            f"Prototype Status: {kb.get('prototype_notice', '')}",
            f"Campus Address: {kb.get('campus_address', '')}",
            f"Official Website: {kb.get('official_website', '')}",
            f"Official Admissions Contacts: Phone {phones} | Email {admissions_email}",
            "Verified Schools & Programs:",
            *schools_lines,
            f"Admissions Overview: {kb.get('admissions_overview', {}).get('application_mode', '')} "
            f"{kb.get('admissions_overview', {}).get('entrance_exams', '')}",
            f"Fees Policy: {kb.get('fees_policy', '')}",
            f"Placements Overview: {kb.get('placements_overview', '')}",
            "",
            "STRICT GROUNDING RULES:",
            "1. Never invent exact tuition rupee figures, scholarship percentages, seat counts, cutoff ranks, or salary/LPA packages that are not verified above.",
            "2. If asked for exact current fees or placement figures, explain clearly that fees vary by program and academic year and direct the student to mallareddyuniversity.ac.in, the admissions phone/email, or submitting an enquiry / booking a counseling slot in this app.",
            "3. Clarify when asked about authority that this is an unofficial student-built prototype.",
        ]
    )
    return f"{persona}\n\n{verified_block}"


def build_demo_reply(user_message: str) -> str:
    """Return a deterministic KB-grounded response when DEMO_MODE=true without an API key."""
    kb = load_knowledge_base()
    text = user_message.lower()
    contacts = kb["official_contacts"]
    phone = contacts["phones"][0]
    email = contacts["admissions_email"]

    if any(k in text for k in ("fee", "fees", "cost", "tuition", "scholarship")):
        return (
            f"Demo mode (verified KB): Tuition and scholarship details vary by school and academic year "
            f"and are not hardcoded in this prototype. Please check {kb['official_website']} or contact "
            f"MRU Admissions at {phone} or {email}, or submit an enquiry here."
        )
    if any(k in text for k in ("placement", "package", "job", "recruiter", "salary", "lpa")):
        return (
            f"Demo mode (verified KB): {kb['placements_overview']} "
            f"You can verify recent branch-wise placement reports directly on {kb['official_website']}."
        )
    if any(k in text for k in ("course", "program", "branch", "b.tech", "btech", "mba", "bba", "agri")):
        school_names = ", ".join(s["name"] for s in kb["schools"])
        return (
            f"Demo mode (verified KB): MRU offers programs across {school_names}, including B.Tech (CSE, AI & ML, "
            f"Data Science, Cyber Security, ECE, Mechanical, Civil), B.Sc. (Hons.) Agriculture, BBA, MBA, BPT, and Sciences. "
            f"Would you like to submit an enquiry or book a counseling slot?"
        )
    if any(k in text for k in ("contact", "address", "location", "where", "phone", "email", "apply", "admission")):
        return (
            f"Demo mode (verified KB): Malla Reddy University is located at {kb['campus_address']}. "
            f"Applications are online at {kb['official_website']}, or you can call {phone} / email {email}."
        )
    return (
        f"Demo mode (unofficial MRU prototype): I can answer general questions about Malla Reddy University's "
        f"schools, admissions process, and official contacts ({phone}), or help you submit an enquiry or book counseling."
    )
