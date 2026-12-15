"""Evaluation code. The only engine module allowed to touch data/answers/."""
from pathlib import Path

from engine.schema import LABEL_COLUMNS

ANSWERS_DIR = Path(__file__).resolve().parent.parent / "data" / "answers"

# Which file each data source's labels go to
ANSWER_FILES = {"generated": "answers.csv", "ibm": "ibm_answers.csv"}


def save_labels(labels, source):
    """Write ground-truth label rows (a DataFrame) for 'generated' or 'ibm' data into data/answers/."""
    ANSWERS_DIR.mkdir(parents=True, exist_ok=True)
    labels[LABEL_COLUMNS].to_csv(ANSWERS_DIR / ANSWER_FILES[source], index=False)
