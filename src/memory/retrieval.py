"""Context retrieval: builds the memory context injected into agent prompts."""

from sqlalchemy.ext.asyncio import AsyncSession
from src.memory.manager import MemoryManager


async def build_user_context(db: AsyncSession, user_id: int) -> str:
    """Build a natural-language context block from user memory for the agent system prompt."""
    mm = MemoryManager(db, user_id)

    user = await mm.get_user()
    if not user:
        return "No user profile found."

    sections = []

    # Basic profile
    sections.append(f"**User**: {user.name} ({user.email})")
    sections.append(f"**Timezone**: {user.timezone}")

    # Rules / constraints
    rules = await mm.get_rules()
    if rules:
        rules_text = "\n".join(f"  - [{r.category}] {r.rule_text}" for r in rules)
        sections.append(f"**Scheduling Rules** (MUST be followed for every operation):\n{rules_text}")

    # Contacts
    contacts = await mm.get_contacts()
    if contacts:
        contacts_text = "\n".join(
            f"  - {c.name}: {c.email}" + (f" ({c.relationship_note})" if c.relationship_note else "")
            for c in contacts
        )
        sections.append(f"**Known Contacts**:\n{contacts_text}")

    # Preferences
    prefs = await mm.get_all_preferences()
    if prefs:
        prefs_text = "\n".join(f"  - {k}: {v}" for k, v in prefs.items())
        sections.append(f"**Preferences**:\n{prefs_text}")

    return "\n\n".join(sections)
