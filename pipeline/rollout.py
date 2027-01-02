"""Decides the next step of a release that is already with the stores.

beta -> 10% -> 50% -> 100%. Pure decision: `decide` touches nothing, so every rule is tested.
"""
from datetime import datetime, timedelta, timezone

STEPS = ('beta', '10', '50', '100')
WAIT_HOURS = {                      # shortest time at each step
    'fix': {'beta': 6, '10': 12, '50': 12},
    'update': {'beta': 48, '10': 48, '50': 48},
    'major': {'beta': 72, '10': 72, '50': 72},
}
MIN_CRASH_FREE = 0.99               # below this the rollout stops
MIN_SESSIONS = 100                  # fewer sessions than this say nothing as a percentage
MAX_CRASHES_FEW_USERS = 3           # so with few users, this many crashes stop it
BLIND_HOURS = 24                    # no crash data for this long after the wait: tell the owner


def unhealthy(health):
    if health is None:
        return None
    sessions, crashed = health['sessions'], health['crashed']
    if sessions >= MIN_SESSIONS:
        rate = 1 - crashed / sessions
        if rate < MIN_CRASH_FREE:
            return f'{rate:.1%} of sessions without a crash, the limit is {MIN_CRASH_FREE:.0%}'
    elif crashed >= MAX_CRASHES_FEW_USERS:
        return f'{crashed} crashes in only {sessions} sessions'
    return None


def decide(state, health, now, approved=False, approval='major', waits=None):
    """Returns (action, step, reason). action: wait | advance | halt | ask | alert | done

    approval 'major': only a major waits for the owner. 'always': every release does, and the owner's
    yes after testing on a real phone replaces the waiting time with testers.
    """
    step = state['step']
    if step in ('100', 'halted'):
        return 'done', step, 'nothing left to do'
    bad = unhealthy(health)
    if bad:
        return 'halt', 'halted', bad
    if step == 'beta' and approval == 'always':
        return ('advance', '10', 'approved') if approved else ('ask', step, 'it needs the approved label')
    waited = now - datetime.fromisoformat(state['since'])
    need = timedelta(hours={**WAIT_HOURS[state['type']], **(waits or {}).get(state['type'], {})}[step])
    if waited < need:
        return 'wait', step, f'{(need - waited).total_seconds() / 3600:.0f} hours left at this step'
    if health is None:
        if waited >= need + timedelta(hours=BLIND_HOURS):
            return 'alert', step, 'no crash data from Sentry, so the rollout is on hold'
        return 'wait', step, 'waiting for crash data'
    if step == 'beta' and not health['sessions']:
        late = waited >= need + timedelta(hours=BLIND_HOURS)
        return ('alert' if late else 'wait'), step, 'nobody has opened the test version yet'
    if step == 'beta' and state['type'] == 'major' and not approved:
        return 'ask', step, 'a major release needs the approved label'
    following = STEPS[STEPS.index(step) + 1]
    return 'advance', following, f"{health['sessions']} sessions, {health['crashed']} crashed"


def new_state(version, build, kind, now=None, straight=False):
    """straight: to everyone at once, for a release nobody uses yet."""
    return {'version': version, 'build': build, 'type': kind, 'step': '100' if straight else 'beta',
            'since': (now or datetime.now(timezone.utc)).isoformat(), 'stores': {}}


def lagging(state, configured):
    """Stores that have not reached the current step yet (review can take days). Held stores wait for the owner."""
    if state['step'] == 'beta':
        return []
    return [s for s in configured if state['stores'].get(s) != state['step'] and s not in state.get('held', [])]


def one_store_now(state, store, configured, health):
    """The owner sends one store to everyone; the others wait for the label. Returns why not, or None when done."""
    if store not in configured:
        return f'{store} is not a store of this app, or its key is missing'
    if state['step'] != 'beta':
        return f"this release is already past the testers ({state['step']})"
    bad = unhealthy(health)
    if bad:
        return bad
    state.update(step='100', held=[s for s in configured if s != store])
    return None
