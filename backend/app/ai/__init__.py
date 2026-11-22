"""Runtime language model for owner questions (SCRUM-65 part 2, ADR-0004).

Only the AI routes import this package. Ordering, kitchen, payments and sign-in never
import it or wait for it, so they keep working when the model is unavailable.
"""
