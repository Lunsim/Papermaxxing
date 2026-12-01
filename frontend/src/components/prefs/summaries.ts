import type { Preferences } from '../../api/client'
import { EXPLAIN_OPTIONS, GOAL_OPTIONS, LENGTH_OPTIONS, PRESENTATION_OPTIONS, ROLE_OPTIONS, labelOf } from '../../lib/prefs'

// One-line summaries shown on collapsed cards.
export const summaries = {
  about: (p: Preferences) =>
    [labelOf(ROLE_OPTIONS, p.about.role), p.about.field, p.about.known_topics.length ? `${p.about.known_topics.length} topics` : '']
      .filter(Boolean)
      .join(' · ') || 'Not set',
  goals: (p: Preferences) => labelOf(GOAL_OPTIONS, p.goals.default_goal) + (p.goals.learn_topics.length ? ` · ${p.goals.learn_topics.length} learning topics` : ''),
  presentation: (p: Preferences) => labelOf(PRESENTATION_OPTIONS, p.presentation.mode) + (p.presentation.mark_hard_words ? ' · hard words marked' : ''),
  ai: (p: Preferences) =>
    [labelOf(LENGTH_OPTIONS, p.ai.answer_length) + ' answers', p.ai.explain_with.map((x) => labelOf(EXPLAIN_OPTIONS, x)).join(', ')].join(' · '),
  after: (p: Preferences) => [p.after_reading.quiz && 'Quiz', p.after_reading.reminders && 'Reminders'].filter(Boolean).join(' · ') || 'Off',
  display: (p: Preferences) => `${p.display.theme} theme · ${p.display.show_progress ? `progress: ${p.display.progress_measure}` : 'progress hidden'}`,
}
