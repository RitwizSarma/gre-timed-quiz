"""Build the offline quiz from the local pilot and expansion exports."""
import json

from import_pilot import ROOT, write_preview
from import_topics import CHAPTERS

SET_NAMES = {
    "ets-mixed-1": "ETS Mixed Practice Set 1",
    "ets-mixed-2": "ETS Mixed Practice Set 2",
    "ets-mixed-3": "ETS Mixed Practice Set 3",
    "ets-arithmetic": "ETS Arithmetic",
    "ets-algebra": "ETS Algebra",
    "ets-geometry": "ETS Geometry",
    "manhattan-exponents-roots": "Manhattan Exponents and Roots",
    "ets-data-interpretation": "ETS Data Analysis chart set",
    "ets-data-analysis": "ETS Data Analysis",
}
SET_NAMES.update({f"manhattan-{chapter[0]}": f"Manhattan {chapter[1]}" for chapter in CHAPTERS})


def main():
    items, shared, sets, asset_sources = {}, {}, {}, {}
    for export in ("pilot", "expansion", "topics"):
        directory = ROOT / export
        bank = json.loads((directory / "questions.json").read_text())
        items.update((question["id"], question) for question in bank["questions"])
        shared.update(bank["shared_material"])
        sets.update(bank["sets"])
        for asset in bank["assets"]:
            path = directory / asset
            if asset in asset_sources and asset_sources[asset].read_bytes() != path.read_bytes():
                raise ValueError("Conflicting asset paths across exports.")
            asset_sources[asset] = path

    questions = list(items.values())
    assets = {asset for question in questions for asset in question.get("images", [question["image"]])}
    assets.update(group["image"] for group in shared.values())
    # Keep attempts created by the original fixed-section export resumable.
    legacy_ids = [f"ets-mixed-1-{number:02d}" for number in (1, 7, 10, 13, 18, 20, 21)]
    legacy_ids.append("ets-mixed-2-20")
    legacy_ids.extend(f"ets-mixed-1-{number:02d}" for number in range(22, 26))
    quiz = {
        "questions": questions,
        "shared_material": shared,
        "assets": sorted(assets),
        "quiz": {
            "id": "quant-section-1-v1",
            "seconds": 21 * 60,
            "random_count": 12,
            "legacy_ids": legacy_ids,
            "book_sets": [
                {"id": key, "label": SET_NAMES[key], "question_ids": ids,
                 "seconds": round(len(ids) * 21 / 12) * 60}
                for key, ids in sets.items()
            ],
        },
        "answer_key": {question["id"]: question["answer"] for question in questions},
    }
    write_preview(quiz, ROOT, ROOT / "quiz.html", asset_sources=asset_sources)
    print(f"Built quiz.html with {len(questions)} unique questions and {len(sets)} book sets.")


if __name__ == "__main__":
    main()
