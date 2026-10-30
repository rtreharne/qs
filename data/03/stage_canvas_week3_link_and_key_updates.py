"""Update Week 3 Canvas question links and four verified calibration keys.

The script is deliberately dry-run by default.  Use ``--apply`` only after
reviewing the generated plan; every PUT is read back and verified.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import requests


QUIZ_ID = 175981
DIRECTORY = Path(__file__).resolve().parent
PLAN_FILE = DIRECTORY / "staged_canvas_week3_link_and_key_updates.json"
LABEL = "Download Data (right click, save as)"
KEY_UPDATES = {215: 1.15, 218: 1.38, 233: 1.34, 242: 1.41}

# The question contains one dead Canvas Wizards link followed by its GitHub
# backup link.  Keep the GitHub URL, but replace the whole pair with it.
LINK_PAIR = re.compile(
    r"\[?\s*<a\b(?=[^>]*href=[\"']https://canvaswizards\.org\.uk/dataspell/"
    r"(?:calibration|sunflowers)/(\d{3})[\"'])[^>]*>.*?</a>\s*\]?\s*\|\s*"
    r"<a\b(?=[^>]*href=[\"'](https://raw\.githubusercontent\.com/rtreharne/qs/main/"
    r"data/03/part_(?:1/data|2/sunflowers)_(\d{3})\.csv)[\"'])[^>]*>.*?</a>",
    flags=re.IGNORECASE | re.DOTALL,
)


def load_settings() -> dict[str, str]:
    for directory in (DIRECTORY, *DIRECTORY.parents):
        env_file = directory / ".env"
        if env_file.is_file():
            break
    else:
        raise FileNotFoundError("No parent .env file found")
    values: dict[str, str] = {}
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("\"").strip("'")
    required = {"CANVAS_API_URL", "CANVAS_API_TOKEN", "COURSE_ID"}
    missing = required - values.keys()
    if missing:
        raise ValueError(f"Missing .env values: {', '.join(sorted(missing))}")
    return values


class Canvas:
    def __init__(self, settings: dict[str, str]) -> None:
        root = settings["CANVAS_API_URL"].rstrip("/")
        self.root = root if root.endswith("/api/v1") else f"{root}/api/v1"
        self.course_id = settings["COURSE_ID"]
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {settings['CANVAS_API_TOKEN']}"})

    def questions(self) -> list[dict]:
        url: str | None = f"{self.root}/courses/{self.course_id}/quizzes/{QUIZ_ID}/questions?per_page=100"
        all_questions: list[dict] = []
        while url:
            response = self.session.get(url, timeout=30)
            response.raise_for_status()
            all_questions.extend(response.json())
            url = response.links.get("next", {}).get("url")
        return all_questions

    def question(self, question_id: int) -> dict:
        response = self.session.get(
            f"{self.root}/courses/{self.course_id}/quizzes/{QUIZ_ID}/questions/{question_id}", timeout=30
        )
        response.raise_for_status()
        return response.json()

    def update(self, question: dict, new_text: str, new_exact: float | None) -> None:
        answer = question["answers"][0]
        fields: dict[str, object] = {
            "question[question_name]": question["question_name"],
            "question[question_type]": question["question_type"],
            "question[question_text]": new_text,
            "question[points_possible]": question["points_possible"],
            "question[answers][0][id]": answer["id"],
            "question[answers][0][answer_text]": answer["text"],
            "question[answers][0][answer_weight]": answer["weight"],
            "question[answers][0][numerical_answer_type]": answer["numerical_answer_type"],
            "question[answers][0][answer_exact]": answer["exact"] if new_exact is None else new_exact,
            "question[answers][0][answer_error_margin]": answer["margin"],
        }
        if question.get("quiz_group_id") is not None:
            fields["question[quiz_group_id]"] = question["quiz_group_id"]
        for key in ("correct_comments", "incorrect_comments", "neutral_comments", "text_after_answers"):
            if question.get(key) is not None:
                fields[f"question[{key}]"] = question[key]
        response = self.session.put(
            f"{self.root}/courses/{self.course_id}/quizzes/{QUIZ_ID}/questions/{question['id']}",
            data=fields,
            timeout=30,
        )
        response.raise_for_status()


def dataset_number(question: dict) -> int:
    match = re.search(r"Question #(\d+)$", str(question["question_name"]))
    if not match:
        raise ValueError(f"Unexpected question name: {question['question_name']!r}")
    return int(match.group(1))


def revised_text(text: str) -> str:
    matches = list(LINK_PAIR.finditer(text))
    if len(matches) != 1:
        raise ValueError(f"Expected exactly one data-link pair, found {len(matches)}")
    match = matches[0]
    dead_id, backup_url, backup_id = match.groups()
    if dead_id != backup_id:
        raise ValueError(f"Mismatched dataset IDs: {dead_id} and {backup_id}")
    # Square brackets remain visible, as requested, while the URL is the
    # original backup link.
    return text[: match.start()] + f'[<a target="_blank" href="{backup_url}">{LABEL}</a>]' + text[match.end() :]


def verify_text(text: str, number: int) -> bool:
    if "canvaswizards.org.uk" in text or text.count(LABEL) != 1:
        return False
    # The ID and desired label must be present in the sole remaining GitHub link.
    urls = re.findall(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', text, re.I | re.S)
    matching = [label for url, label in urls if url.endswith(f"_{number}.csv")]
    return len(matching) == 1 and re.sub(r"<[^>]+>", "", matching[0]).strip() == LABEL


def build_plan(questions: list[dict]) -> tuple[list[dict], dict[int, tuple[str, float | None]]]:
    if len(questions) != 200:
        raise ValueError(f"Expected 200 Week 3 question variants; found {len(questions)}")
    plan: list[dict] = []
    changes: dict[int, tuple[str, float | None]] = {}
    variants: dict[int, set[str]] = {}
    for question in questions:
        number = dataset_number(question)
        text = str(question["question_text"])
        is_calibration = "/part_1/" in text
        kind = "calibration" if is_calibration else "sunflowers"
        variants.setdefault(number, set()).add(kind)
        try:
            updated_text = revised_text(text)
        except ValueError:
            # A previous run may have been interrupted after Canvas accepted
            # this question.  Treat an already-confirmed replacement as done.
            if verify_text(text, number):
                updated_text = text
            else:
                raise
        answer = question["answers"][0]
        updated_exact = KEY_UPDATES.get(number) if is_calibration else None
        if not verify_text(updated_text, number):
            raise ValueError(f"Link validation failed for Question #{number} ({kind})")
        if updated_exact is not None and float(answer["exact"]) == updated_exact:
            updated_exact = None
        if updated_text == text and updated_exact is None:
            continue
        changes[int(question["id"])] = (updated_text, updated_exact)
        plan.append({
            "canvas_question_id": question["id"], "question_name": question["question_name"],
            "dataset_id": number, "kind": kind, "old_html_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "new_html_sha256": hashlib.sha256(updated_text.encode()).hexdigest(),
            "old_exact": answer["exact"], "new_exact": updated_exact,
        })
    if set(variants) != set(range(200, 300)) or any(v != {"calibration", "sunflowers"} for v in variants.values()):
        raise ValueError("Expected one calibration and one sunflower question for every dataset 200–299")
    return plan, changes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="perform and verify the Canvas updates")
    parser.add_argument("--limit", type=int, help="apply at most this many staged changes (for resumable batches)")
    args = parser.parse_args()
    canvas = Canvas(load_settings())
    questions = canvas.questions()
    plan, changes = build_plan(questions)
    if args.limit is not None:
        if args.limit < 1:
            raise ValueError("--limit must be positive")
        plan = plan[:args.limit]
        changes = {int(item["canvas_question_id"]): changes[int(item["canvas_question_id"])] for item in plan}
    PLAN_FILE.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    keys = [item for item in plan if item["new_exact"] is not None]
    print(f"Staged {len(plan)} link updates and {len(keys)} answer-key updates in {PLAN_FILE}")
    if not args.apply:
        print("Dry run only: no Canvas changes made.")
        return
    audit_path = DIRECTORY / f"canvas_week3_update_audit_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    audit: dict[str, object] = {"status": "in_progress", "quiz_id": QUIZ_ID, "updates": plan}
    audit_path.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    try:
        for item in plan:
            question = next(q for q in questions if q["id"] == item["canvas_question_id"])
            text, exact = changes[int(question["id"])]
            canvas.update(question, text, exact)
            confirmed = canvas.question(int(question["id"]))
            if not verify_text(str(confirmed["question_text"]), int(item["dataset_id"])):
                raise RuntimeError(f"Canvas did not retain the intended link for Question #{item['dataset_id']}")
            expected_exact = item["new_exact"] if item["new_exact"] is not None else item["old_exact"]
            if float(confirmed["answers"][0]["exact"]) != float(expected_exact):
                raise RuntimeError(f"Canvas did not retain the intended answer for Question #{item['dataset_id']}")
            item["verified"] = True
            audit_path.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    except Exception:
        audit["status"] = "incomplete"
        audit_path.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
        raise
    audit["status"] = "complete"
    audit_path.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    print(f"Applied and verified {len(plan)} link updates and {len(keys)} answer-key updates.")
    print(f"Audit log: {audit_path}")


if __name__ == "__main__":
    main()
