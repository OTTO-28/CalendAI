"""Memory Manager: CRUD operations for user rules, contacts, and preferences."""

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import User, UserRule, UserContact, UserPreference


class MemoryManager:
    """Manages persistent user memory: rules, contacts, preferences."""

    def __init__(self, db: AsyncSession, user_id: int):
        self.db = db
        self.user_id = user_id

    # ── Rules ──────────────────────────────────────────────────────────

    async def add_rule(self, rule_text: str, category: str = "scheduling",
                       structured_type: str | None = None,
                       structured_params: dict | None = None) -> UserRule:
        rule = UserRule(
            user_id=self.user_id, rule_text=rule_text, category=category,
            structured_type=structured_type, structured_params=structured_params,
        )
        self.db.add(rule)
        await self.db.commit()
        await self.db.refresh(rule)
        return rule

    async def get_rules(self, category: str | None = None) -> list[UserRule]:
        stmt = select(UserRule).where(UserRule.user_id == self.user_id)
        if category:
            stmt = stmt.where(UserRule.category == category)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def delete_rule(self, rule_id: int) -> bool:
        stmt = delete(UserRule).where(
            UserRule.id == rule_id, UserRule.user_id == self.user_id
        )
        result = await self.db.execute(stmt)
        await self.db.commit()
        return result.rowcount > 0

    # ── Contacts ───────────────────────────────────────────────────────

    async def add_contact(self, name: str, email: str, relationship_note: str = "") -> UserContact:
        contact = UserContact(
            user_id=self.user_id, name=name, email=email, relationship_note=relationship_note
        )
        self.db.add(contact)
        await self.db.commit()
        await self.db.refresh(contact)
        return contact

    async def get_contacts(self) -> list[UserContact]:
        stmt = select(UserContact).where(UserContact.user_id == self.user_id)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def find_contact_by_name(self, name: str) -> UserContact | None:
        """Fuzzy name lookup — case-insensitive partial match."""
        stmt = select(UserContact).where(
            UserContact.user_id == self.user_id,
            UserContact.name.ilike(f"%{name}%"),
        )
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def delete_contact(self, contact_id: int) -> bool:
        stmt = delete(UserContact).where(
            UserContact.id == contact_id, UserContact.user_id == self.user_id
        )
        result = await self.db.execute(stmt)
        await self.db.commit()
        return result.rowcount > 0

    # ── Preferences ────────────────────────────────────────────────────

    async def set_preference(self, key: str, value: str) -> UserPreference:
        """Upsert a user preference."""
        stmt = select(UserPreference).where(
            UserPreference.user_id == self.user_id,
            UserPreference.key == key,
        )
        result = await self.db.execute(stmt)
        pref = result.scalars().first()

        if pref:
            pref.value = value
        else:
            pref = UserPreference(user_id=self.user_id, key=key, value=value)
            self.db.add(pref)

        await self.db.commit()
        await self.db.refresh(pref)
        return pref

    async def get_preference(self, key: str) -> str | None:
        stmt = select(UserPreference).where(
            UserPreference.user_id == self.user_id,
            UserPreference.key == key,
        )
        result = await self.db.execute(stmt)
        pref = result.scalars().first()
        return pref.value if pref else None

    async def get_all_preferences(self) -> dict[str, str]:
        stmt = select(UserPreference).where(UserPreference.user_id == self.user_id)
        result = await self.db.execute(stmt)
        return {p.key: p.value for p in result.scalars().all()}

    # ── User Profile ───────────────────────────────────────────────────

    async def get_user(self) -> User | None:
        stmt = select(User).where(User.id == self.user_id)
        result = await self.db.execute(stmt)
        return result.scalars().first()

    async def update_timezone(self, timezone: str) -> None:
        user = await self.get_user()
        if user:
            user.timezone = timezone
            await self.db.commit()
