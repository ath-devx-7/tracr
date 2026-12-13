"""Guard: only engine/evaluation may read data/answers/ (the planted-fraud ground truth)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCANNED_DIRS = ["engine", "app"]


def is_evaluation_code(path):
    """Return True if the file is engine/evaluation.py or inside engine/evaluation/."""
    first_two = path.relative_to(ROOT).parts[:2]
    return first_two in [("engine", "evaluation.py"), ("engine", "evaluation")]


def test_only_evaluation_mentions_answers():
    """Fail if any .py file in engine/ or app/, other than evaluation code, mentions "answers"."""
    offenders = []
    for folder in SCANNED_DIRS:
        for path in (ROOT / folder).rglob("*.py"):
            if is_evaluation_code(path):
                continue
            # Lowercase so ANSWERS_DIR or Answers also count
            if "answers" in path.read_text().lower():
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], f"Only engine/evaluation may use data/answers/: {offenders}"
