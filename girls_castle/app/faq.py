"""The common questions at the foot of the member's home page (wording approved by Abeer, 2027-01-02: everyday Sudanese).

Each answer says something the platform really does. When a rule below changes, change its answer (faq.a.* in
translations/) and Dalila's article (companion/articles.py):
  free   free_month.py (numbers and last day come from the live settings)      rooms, camera  practice rooms
  late   courses/week_plan.py LATE_GRACE, points.py points_task_late            voice          courses/recording.py KEEP_DAYS
  pay    contact.py                                                           certificate    courses/completion.py
"""
from . import free_month

KEYS = ("free", "course", "camera", "who", "level", "net", "extra", "late", "fluent", "pay", "certificate", "voice")


def questions():
    """[(key, values for the answer)]. The free month's question shows only while the offer is as the answer describes:
    new accounts get the month and it renews by itself. «Try it in your free month» goes with it."""
    rule = free_month.settings()
    offer = free_month.is_open() and rule["renew"]
    values = {"free": {"until": rule["until"], **free_month.rule_words(rule)}, "net": {"try": offer}}
    return [(k, values.get(k, {})) for k in KEYS if k != "free" or offer]
