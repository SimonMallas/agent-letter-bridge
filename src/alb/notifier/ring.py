"""Notifier: rings a uniquely identified surface after a letter exists.

The ring is an accelerator, never the message. It carries no letter content and
no letter identifier - only the fact that mail is waiting. The recipient reads
the letter from disk, which is the authoritative copy.

Injected text arrives at an agent as authoritative user input, so the payload is
a fixed, innocuous, operator-authored line. Anything richer is keyboard
prompt-injection.
"""
from alb.doorbell_line import is_permitted_doorbell
from alb.letter import store

# Fixed and content-free. Never interpolate anything into this.
# Says what to do and names nothing the operator may not have. The earlier
# wording told a standalone user to check a "letterbox" - a different product
# ALB does not depend on and they may never have installed.
# Names the STORE, not a product. If the operator also runs an inter-agent
# letterbox they have two stores, and "check your letterbox" would send them to
# the wrong one. In integrated mode there is only one store and the ambiguity
# dissolves - but the payload is written for the ambiguous case, which is the
# one that confuses.
DOORBELL_LINE = "you have new mail: check the bridge inbox"


# The one refusal the bridge rings again for: the agent was waiting at a
# question. Herdr and Rex both report it before typing anything.
AGENT_BLOCKED = "agent_blocked"


def held_for_the_agent(exc):
    """True when a ring was refused only because the agent was at a question,
    so nothing was typed and the same ring can safely be tried again."""
    return isinstance(exc, RingRefused) and str(exc) == AGENT_BLOCKED


class RingRefused(Exception):
    """The transport refused BEFORE typing anything, and can prove it.

    Only this kind of failure may be rung again later: a ring that typed the
    line and then failed (or timed out) may already be in front of the agent,
    and replaying it could submit it twice. Every letter needs a bell, so a
    ring refused because the agent was at a question is held and tried again
    once the question is gone.
    """


class NoTargetSurface(Exception):
    """Identity uncertainty fails closed: no surface, no ring.

    Never guess at which pane looks right - that is how the wrong surface gets
    a ring, and it is the failure the identity work exists to prevent.
    """


def notify(transport, surface, inbox, letter_id):
    """Ring `surface` once a unique letter is confirmed on disk."""
    if not surface:
        raise NoTargetSurface("no registered surface; refusing to guess")

    # Confirm the letter exists BEFORE ringing. Rings accelerate; they never
    # announce something that does not exist. resolve() also refuses
    # path-shaped identifiers and inexact matches.
    store.resolve(inbox, letter_id)

    # Self-exclusion: the Bridge must not inject an inter-agent doorbell line.
    # That grammar belongs to the letterbox helper. A loop-riding canary that
    # looked like one would be accepted as a ring.
    if is_permitted_doorbell(DOORBELL_LINE):
        raise ValueError("standalone ring must not look like an inter-agent doorbell")

    transport.deliver(surface, DOORBELL_LINE)
