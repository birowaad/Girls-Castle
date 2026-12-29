"""Ask the site's AI to read the written samples again and show the level each one gets. Run it after changing the prompt,
the model or the scoring (needs CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_AI_TOKEN; nothing is saved):

    python -m tools.placement_check
"""
from app import create_app
from app.placement.analyse import ask_ai
from app.placement.scoring import score_test
from tests.placement_samples import SAMPLES, items_of


def main():
    with create_app().app_context():
        for s in SAMPLES:
            ai = ask_ai(items_of(s))
            r = score_test(items_of(s), ai)
            read = [ai[k] for k in ("vocabulary", "grammar", "coherence")] if ai else "no answer"
            print(f"{s['name']:34} expected {s['level']}  got {r['cefr']} ({r['total']})  AI: {read}")


if __name__ == "__main__":
    main()
