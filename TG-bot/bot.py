import os
import asyncio
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command

from dotenv import load_dotenv


from telethon import TelegramClient
from google import genai
# ===== ORM =====
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.orm import declarative_base, Mapped, mapped_column
from sqlalchemy import String, Integer, select


# ================== CONFIG ==================
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
USER_API_ID = os.getenv("USER_API_ID")
USER_API_HASH = os.getenv("USER_API_HASH")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

if not BOT_TOKEN or not USER_API_ID or not USER_API_HASH:
    raise ValueError("Проверьте переменные окружения!")

TOPICS = ["ai", "стартап", "технолог", "бизнес"]

# ================== DB ==================
DATABASE_URL = "sqlite+aiosqlite:///bot.db"

engine = create_async_engine(DATABASE_URL, echo=False)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)
Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(unique=True)
    username: Mapped[str | None] = mapped_column(String, nullable=True)


class Channel(Base):
    __tablename__ = "channels"

    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String, unique=True)


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_or_create_user(tg_id, username):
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


async def add_channel_db(url):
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


# ================== INIT ==================
bot = Bot(token=BOT_TOKEN, request_timeout=60)
dp = Dispatcher()

tg_client = TelegramClient("user_session", USER_API_ID, USER_API_HASH)

if GEMINI_API_KEY:
    client = genai.Client(api_key=GEMINI_API_KEY)
else:
    client = None


# ================== HELPERS ==================
def is_relevant(text):
    text = text.lower()
    return any(topic in text for topic in TOPICS)


def rank_posts(posts):
    return sorted(posts, key=lambda x: x["views"], reverse=True)


def summarize(text):
    if not client:
        return text[:200] + "..."
    try:
        prompt = f"Кратко суммаризируй:\n\n{text[:2500]}"
        response = client.models.generate_content(
            model="gemini-3-flash-preview",
            contents=prompt
        )
        return response.text.strip()
    except:
        return text[:200] + "..."


async def fetch_channel_posts(channel, hours=6):
    posts = []
    username = urlparse(channel).path.strip("/") if channel.startswith("https://t.me/") else channel
    since = datetime.now(timezone.utc) - timedelta(hours=hours)

    try:
        entity = await tg_client.get_entity(username)
        channel_title = getattr(entity, 'title', username)
    except:
        return []

    async for message in tg_client.iter_messages(entity, limit=100):
        if message.date and message.date < since:
            break

        if message.text and is_relevant(message.text):
            posts.append({
                "text": message.text,
                "date": message.date,
                "views": getattr(message, 'views', 0) or 0,
                "channel_name": channel_title,
                "link": f"https://t.me/{username}/{message.id}"
            })

    return posts


async def fetch_posts(hours=24):
    if not tg_client.is_connected():
        await tg_client.connect()

    if not await tg_client.is_user_authorized():
        print("⚠️ Нужна авторизация Telethon")
        return []

    channels = await get_channels()
    tasks = [fetch_channel_posts(ch, hours) for ch in channels]

    results = await asyncio.gather(*tasks, return_exceptions=True)

    posts = []
    for r in results:
        if isinstance(r, list):
            posts.extend(r)

    return posts


async def build_digest():
    posts = await fetch_posts()
    ranked = rank_posts(posts)

    if not ranked:
        return "Ничего не найдено 😢"

    digest = []
    for post in ranked[:5]:
        summary = summarize(post["text"])

        digest.append(
            f"📢 **{post['channel_name']}**\n"
            f"📰 {summary}\n"
            f"👁 {post['views']}\n"
            f"[Читать]({post['link']})"
        )

    return "\n\n".join(digest)


# ================== HANDLERS ==================
@dp.message(Command("start"))
async def start(message: types.Message):
    await get_or_create_user(
        message.from_user.id,
        message.from_user.username
    )

    await message.answer(
        "🤖 Дайджест-бот\n"
        "/info — новости\n"
        "/addchannel ссылка"
    )


@dp.message(Command("info"))
async def digest(message: types.Message):
    msg = await message.answer("⏳ Собираю...")
    text = await build_digest()

    await msg.edit_text(
        text,
        parse_mode="Markdown",
        disable_web_page_preview=True
    )


@dp.message(Command("addchannel"))
async def add_channel(message: types.Message):
    args = message.text.split(maxsplit=1)

    if len(args) < 2:
        await message.answer("Использование: addchannel канал")
        return

    url = args[1].strip()

    if not url.startswith("https://t.me/"):
        await message.answer("Неверная ссылка")
        return

    success = await add_channel_db(url)

    if success:
        await message.answer("Канал добавлен ✅")
    else:
        await message.answer("Уже существует")


# ================== MAIN ==================
async def main():
    print("🚀 Bot started")

    await init_db()
    await tg_client.start()

    try:
        await dp.start_polling(bot)
    finally:
        await tg_client.disconnect()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())