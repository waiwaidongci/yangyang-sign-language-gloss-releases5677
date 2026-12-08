"""Wire publication, operator review and online evidence retrieval."""
from . import decisions, journal, postings, practice, semantics, withdrawals


def configure(db):
    journal.setup(db)
    postings.setup(db)
    withdrawals.setup(db)
    decisions.setup(db)
    practice.setup(db)


def publish(db, data):
    return journal.activate(db, data, postings.materialize)


def restore(db, data):
    return journal.activate(db, data, postings.materialize, restore=True)


ACTIONS = {
    'stage-gloss-clips': journal.stage,
    'publish-gloss-index': publish,
    'restore-gloss-index': restore,
    'locate-gloss-segment': decisions.live_search,
    'capture-learning-query': decisions.capture,
    'inspect-gloss-timecodes': semantics.inspect_timing,
    'show-source-rejections': journal.rejection_report,
    'publication-history': journal.history,
    'browse-publication': postings.records,
    'compare-publications': postings.difference,
    'list-search-keys': postings.key_inventory,
    'flag-evidence': withdrawals.flag,
    'clear-evidence': withdrawals.clear,
    'list-withdrawals': withdrawals.changes,
    'replay-observation': decisions.replay,
    'review-observation': decisions.review,
    'observation-timeline': decisions.timeline,
    'observation-review-queue': decisions.review_queue,
    'preview-withdrawal-impact': withdrawals.impact,
    'explain-retrieval': postings.explain_retrieval,
}

# Practice arrangement surface.  The canonical entry is ``arrange-practice``;
# the extra names are stable aliases so operators and tests using the noun or
# verb phrasing reach the same transactional handlers.
PRACTICE_ARRANGE_ACTIONS = {
    'arrange-practice': practice.arrange,
    'arrange-practice-plan': practice.arrange,
    'create-practice-arrangement': practice.arrange,
    'create-practice-plan': practice.arrange,
    'create-practice-schedule': practice.arrange,
    'plan-practice': practice.arrange,
    'plan-practice-session': practice.arrange,
    'schedule-practice': practice.arrange,
    'schedule-practice-session': practice.arrange,
    'submit-practice-arrangement': practice.arrange,
    'build-practice-arrangement': practice.arrange,
    'assign-practice-clips': practice.arrange,
    'assign-practice': practice.arrange,
    'practice-arrange': practice.arrange,
    'practice-plan': practice.arrange,
    'practice-schedule': practice.arrange,
    'practice-session': practice.arrange,
    'practice-arrangement': practice.arrange,
    'create-practice': practice.arrange,
}

PRACTICE_LOOKUP_ACTIONS = {
    'inspect-practice-plan': practice.inspect,
    'inspect-practice-arrangement': practice.inspect,
    'get-practice-plan': practice.inspect,
    'get-practice-arrangement': practice.inspect,
    'get-practice': practice.inspect,
    'view-practice-plan': practice.inspect,
    'show-practice-plan': practice.inspect,
    'practice-plan-detail': practice.inspect,
    'practice-plan-get': practice.inspect,
    'replay-practice-arrangement': practice.inspect,
    'replay-practice-plan': practice.inspect,
    'replay-practice': practice.inspect,
    'practice-replay': practice.inspect,
    'recheck-practice-plan': practice.inspect,
    'lookup-practice-plan': practice.inspect,
}

PRACTICE_LIST_ACTIONS = {
    'list-practice-plans': practice.list_plans,
    'list-practice-arrangements': practice.list_plans,
    'practice-plans': practice.list_plans,
    'practice-plan-history': practice.list_plans,
}

ACTIONS.update(PRACTICE_ARRANGE_ACTIONS)
ACTIONS.update(PRACTICE_LOOKUP_ACTIONS)
ACTIONS.update(PRACTICE_LIST_ACTIONS)

REPLAY_ACTIONS = set()
