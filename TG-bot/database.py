from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.orm import declarative_base, Mapped, mapped_column
from sqlalchemy import String, Integer, ForeignKey, select
from datetime import datetime

DATABASE_URL = "sqlite+aiosqlite:///bot.db"

engine = create_async_engine(DATABASE_URL, echo=False)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

Base = declarative_base()


# ===== МОДЕЛИ =====
class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(unique=True)
    username: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)


class Channel(Base):
    __tablename__ = "channels"

    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String, unique=True)


# ===== INIT =====
async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


# ===== HELPERS =====
async def get_or_create_user(tg_id: int, username: str | None):
    async with SessionLocal() as session:
        result = await session.execute(
            select(User).where(User.telegram_id == tg_id)
        )
        user = result.scalar_one_or_none()

        if not user:
            user = User(telegram_id=tg_id, username=username)
            session.add(user)
            await session.commit()

        return user


async def add_channel(url: str):
    async with SessionLocal() as session:
        result = await session.execute(
            select(Channel).where(Channel.url == url)
        )
        if result.scalar_one_or_none():
            return False

        session.add(Channel(url=url))
        await session.commit()
        return True


async def get_channels():
    async with SessionLocal() as session:
        result = await session.execute(select(Channel))
        return [c.url for c in result.scalars().all()]