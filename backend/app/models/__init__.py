"""Import every model here so Alembic and create_all see them."""

from app.models.interaction import Definition, Event, Feedback, Highlight, Message, Note, QuizItem, Reminder, SectionProgress, SummaryAttempt, Thread
from app.models.paper import Job, LlmCall, Paper, Reading, ReadingPlan, RenderSectionRow, RenderVersion
from app.models.user import User, UserPrefs

__all__ = ["Definition", "Reminder", "SummaryAttempt", "Event", "SectionProgress", "Feedback", "Highlight", "Message", "Note", "QuizItem", "Thread", "Job", "LlmCall", "Paper", "Reading", "ReadingPlan", "RenderSectionRow", "RenderVersion", "User", "UserPrefs"]
