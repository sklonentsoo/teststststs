import asyncio
import logging
import os
import re
from dataclasses import dataclass, field

from aiogram import Bot, Dispatcher, F
from aiogram.types import ChatJoinRequest, Message
from aiogram.filters import Command

# ─── Переменные окружения (задаются в панели BotHost) ────────────────────────
BOT_TOKEN      = os.environ["BOT_TOKEN"]           # Токен от @BotFather
ADMIN_ID       = int(os.environ["ADMIN_ID"])        # Твой Telegram ID
CHANNEL_ID     = os.environ["CHANNEL_ID"]           # @username или -100xxxxx
MIN_SUBS       = int(os.environ.get("MIN_CHANNEL_SUBS", "150"))
# ─────────────────────────────────────────────────────────────────────────────

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN)
dp  = Dispatcher()

URL_RE = re.compile(
    r"(https?://\S+|t\.me/\S+|@\w{4,}|\w+\.\w{2,}(/\S*)?)",
    re.IGNORECASE,
)


@dataclass
class CheckResult:
    user_id:   int
    username:  str
    full_name: str
    hits: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return len(self.hits) > 0


async def check_user(user_id: int) -> CheckResult:
    try:
        chat = await bot.get_chat(user_id)
    except Exception as e:
        log.warning(f"getChat({user_id}) failed: {e}")
        return CheckResult(user_id=user_id, username="unknown", full_name="unknown")

    username  = f"@{chat.username}" if chat.username else f"id{chat.id}"
    full_name = chat.full_name or ""
    result    = CheckResult(user_id=user_id, username=username, full_name=full_name)
    bio       = chat.bio or ""

    # Условие 1: прикреплённый канал в профиле >= MIN_SUBS подписчиков
    if hasattr(chat, "personal_chat") and chat.personal_chat:
        try:
            pc_full = await bot.get_chat(chat.personal_chat.id)
            subs    = pc_full.member_count or 0
            if subs >= MIN_SUBS:
                title = pc_full.title or pc_full.username or str(pc_full.id)
                result.hits.append(f"📢 Канал в профиле: <b>{title}</b> — {subs} подписчиков")
        except Exception as e:
            log.debug(f"personal_chat check failed: {e}")

    # Условие 2: ссылка в bio
    if bio:
        urls = URL_RE.findall(bio)
        if urls:
            found = [u[0] if isinstance(u, tuple) else u for u in urls]
            result.hits.append(f"🔗 Ссылка в bio: <code>{', '.join(found[:3])}</code>")

    # Условие 3: привязанный чат/канал
    if getattr(chat, "linked_chat_id", None):
        try:
            linked = await bot.get_chat(chat.linked_chat_id)
            subs   = linked.member_count or 0
            title  = linked.title or str(chat.linked_chat_id)
            result.hits.append(f"🔗 Привязанный чат: <b>{title}</b> ({subs} уч.)")
        except Exception as e:
            log.debug(f"linked_chat check failed: {e}")

    return result


def format_report(r: CheckResult) -> str:
    lines = [
        "✅ <b>Подходит!</b>",
        f"👤 {r.full_name} | {r.username} | <code>{r.user_id}</code>",
        "",
    ]
    lines += r.hits
    return "\n".join(lines)


# Фильтр: реагируем только на заявки в наш канал
def _channel_filter():
    cid = CHANNEL_ID.lstrip("-")
    if cid.lstrip("0123456789").startswith("") and cid.isdigit() or CHANNEL_ID.startswith("-"):
        return F.chat.id == int(CHANNEL_ID)
    return F.chat.username == CHANNEL_ID.lstrip("@")


@dp.chat_join_request(_channel_filter())
async def on_join_request(event: ChatJoinRequest):
    user = event.from_user
    log.info(f"Join request from {user.id} (@{user.username})")

    result = await check_user(user.id)

    if result.passed:
        await bot.send_message(ADMIN_ID, format_report(result), parse_mode="HTML")
        log.info(f"✅ Reported {user.id} to admin")
    else:
        log.info(f"⏭️  Skipped {user.id} — no qualifying signals")


@dp.message(Command("start"))
async def cmd_start(msg: Message):
    if msg.from_user.id != ADMIN_ID:
        return
    await msg.answer(
        f"✅ Бот запущен\n"
        f"📌 Канал: <code>{CHANNEL_ID}</code>\n"
        f"👥 Мин. подписчиков: <b>{MIN_SUBS}</b>",
        parse_mode="HTML",
    )


@dp.message(Command("check"))
async def cmd_check(msg: Message):
    if msg.from_user.id != ADMIN_ID:
        return
    args = msg.text.split(maxsplit=1)
    if len(args) < 2:
        await msg.answer("Укажи юзернейм или ID: /check @username")
        return
    target = args[1].strip()
    try:
        uid = (await bot.get_chat(target)).id if target.startswith("@") else int(target)
    except Exception as e:
        await msg.answer(f"❌ Не удалось найти: {e}")
        return
    result = await check_user(uid)
    if result.passed:
        await msg.answer(format_report(result), parse_mode="HTML")
    else:
        await msg.answer(f"❌ {result.username} не прошёл фильтр.")


async def main():
    log.info(f"Bot started | channel={CHANNEL_ID} | min_subs={MIN_SUBS}")
    await dp.start_polling(bot, allowed_updates=["chat_join_request", "message"])


if __name__ == "__main__":
    asyncio.run(main())
