"""Settings resolution (PLAN.md §4.3, §6.7).

resolve()  : user defaults + per-paper settings -> EffectiveSettings (pure)
diff()     : which kinds of things a settings change affects (render / plan / interaction)
"""

from app.schemas.prefs import Preferences
from app.schemas.reading import EffectiveSettings, ReadingSettings

GOAL_TEXT = {
    "main_idea": "Get the main idea",
    "how_it_works": "Learn how it works (methods, details)",
    "ideas_for_my_work": "Find ideas for my own work",
    "worth_reading": "Check if it's worth reading",
    "full_paper": "Read the full paper",
}

PLAN_FIELDS = ("goal", "goal_custom", "familiarity", "time_budget", "find_out")
RENDER_FIELDS = ("goal", "goal_custom", "familiarity", "presentation", "mark_hard_words", "explain_with", "explain_with_custom")
INTERACTION_FIELDS = ("answer_length", "explain_with", "explain_with_custom")


def defaults_from_prefs(prefs: Preferences) -> ReadingSettings:
    """Prefill for a new paper (Add-paper step 2)."""
    return ReadingSettings(goal=prefs.goals.default_goal, progress_measure=prefs.display.progress_measure if prefs.display.show_progress else "hidden")


def goal_text(s: ReadingSettings) -> str:
    if s.goal == "custom":
        return s.goal_custom.strip() or "My own goal"
    return GOAL_TEXT[s.goal]


def resolve(prefs: Preferences, s: ReadingSettings) -> EffectiveSettings:
    o = s.overrides if not s.use_my_preferences else None

    def pick(override, default):
        return default if override is None else override

    return EffectiveSettings(
        goal=s.goal,
        goal_text=goal_text(s),
        familiarity=s.familiarity,
        time_budget=s.time_budget,
        find_out=s.find_out.strip(),
        presentation=pick(o and o.presentation, prefs.presentation.mode),
        mark_hard_words=pick(o and o.mark_hard_words, prefs.presentation.mark_hard_words),
        ai_mode=prefs.ai.mode,
        answer_length=pick(o and o.answer_length, prefs.ai.answer_length),
        technical_depth=prefs.ai.technical_depth,
        explain_with=list(pick(o and o.explain_with, prefs.ai.explain_with)),
        explain_with_custom=pick(o and o.explain_with_custom, prefs.ai.explain_with_custom),
        progress_measure=s.progress_measure,
    )


def diff(prefs: Preferences, old: ReadingSettings, new: ReadingSettings) -> dict[str, bool]:
    a, b = resolve(prefs, old).model_dump(), resolve(prefs, new).model_dump()
    oa, ob = old.model_dump(), new.model_dump()
    changed = {k for k in set(a) | set(oa) if a.get(k, oa.get(k)) != b.get(k, ob.get(k))}
    return {
        "plan": any(f in changed for f in PLAN_FIELDS),
        "render": any(f in changed for f in RENDER_FIELDS),
        "interaction": any(f in changed for f in INTERACTION_FIELDS),
    }


def profile_text(prefs: Preferences) -> str:
    """Compact description of the reader for prompts (ContextBuilder layer 4 in M3)."""
    a, g = prefs.about, prefs.goals
    role = {"undergrad": "undergraduate", "masters": "Master's student", "phd": "PhD student", "researcher": "researcher", "other": None}.get(a.role or "", None)
    parts = []
    if role or a.field:
        parts.append(f"{role or 'Reader'}{' in ' + a.field if a.field else ''}.")
    if a.known_topics:
        parts.append("Knows: " + ", ".join(f"{t.topic} ({t.level})" for t in a.known_topics) + ".")
    if g.learn_topics:
        parts.append("Wants to learn: " + ", ".join(g.learn_topics) + ".")
    parts.append("Reading style: " + g.reading_style.replace("_", " ") + ".")
    return " ".join(parts)
