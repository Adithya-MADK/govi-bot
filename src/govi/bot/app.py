"""Telegram handlers. Long polling, so no server or webhook is needed."""

from __future__ import annotations

import asyncio
import logging
import re

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from govi.bot.messages import LANGUAGE_NAMES, LANGUAGES, Texts, format_answer
from govi.bot.names import SOUR_BANANA, Matcher, crop_of, default_matcher, load_yaml
from govi.bot.service import ForecastService
from govi.bot.storage import Storage

log = logging.getLogger("govi.bot")
REFRESH_SECONDS = 60    # the service itself decides whether anything needs recomputing


class RedactingFormatter(logging.Formatter):
    """Wraps a handler's formatter and blanks the bot token, in messages and tracebacks."""

    def __init__(self, inner: logging.Formatter | None, secret: str):
        super().__init__()
        self.inner = inner or logging.Formatter()
        self.secret = secret

    def format(self, record: logging.LogRecord) -> str:
        return self.inner.format(record).replace(self.secret, "<token>")


def protect_token(token: str) -> None:
    for h in logging.getLogger().handlers:
        h.setFormatter(RedactingFormatter(h.formatter, token))
    # their DEBUG output carries request URLs, which contain the token
    for name in ("httpx", "httpcore", "telegram"):
        logging.getLogger(name).setLevel(logging.WARNING)


def script_language(text: str) -> str:
    """Language to use before the user has chosen one."""
    if re.search(r"[඀-෿]", text):
        return "si"
    if re.search(r"[஀-௿]", text):
        return "ta"
    return "en"


def keyboard(buttons: list[tuple[str, str]], per_row: int = 2) -> InlineKeyboardMarkup:
    row = [InlineKeyboardButton(label, callback_data=data) for label, data in buttons]
    return InlineKeyboardMarkup([row[i:i + per_row] for i in range(0, len(row), per_row)])


LANGUAGE_KEYBOARD = keyboard([(LANGUAGE_NAMES[x], f"lang:{x}") for x in LANGUAGES], per_row=3)


class GoviBot:
    def __init__(self, service: ForecastService, storage: Storage, texts: Texts | None = None,
                 matcher: Matcher | None = None):
        self.service = service
        self.storage = storage
        self.texts = texts or Texts(load_yaml("bot_text.yaml"))
        self.matcher = matcher or default_matcher()

    def lang(self, update: Update, text: str = "") -> str:
        return self.storage.language(update.effective_user.id) or script_language(text)

    async def snapshot(self):
        return await asyncio.to_thread(self.service.snapshot)

    async def reply(self, update: Update, text: str, markup=None) -> None:
        await update.effective_chat.send_message(text, reply_markup=markup)

    # commands

    async def start(self, update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        prompt = "\n".join(self.texts.msg("choose_language", x) for x in LANGUAGES)
        await self.reply(update, f"Govi Bot 🌾\n\n{prompt}", LANGUAGE_KEYBOARD)

    async def help(self, update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        await self.reply(update, self.texts.msg("help", self.lang(update)))

    async def markets(self, update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        lang = self.lang(update)
        snap = await self.snapshot()
        await self.reply(update, self.texts.msg("choose_market_first", lang), keyboard(
            [(self.texts.market(m, lang), f"at:{m}") for m in snap.markets()]))

    # typed crop names

    async def text(self, update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        typed = update.effective_message.text
        lang = self.lang(update, typed)
        m = self.matcher.match(typed)
        if m.status == "found":
            snap = await self.snapshot()
            if m.kind in snap.kinds(m.crop):
                await self.ask_market(update, lang, m.kind)
            else:
                await self.ask_kind(update, lang, m.crop)
        elif m.status == "suggest":
            self.storage.log_usage(lang, "suggested", crop=m.suggestions[0])
            await self.reply(update, self.texts.msg("did_you_mean", lang), keyboard(
                [(self.texts.crop(c, lang), f"crop:{c}") for c in m.suggestions]))
        elif m.status == "other_banana":
            self.storage.log_usage(lang, "other_banana", crop="Banana (other kinds)")
            await self.reply(update, self.texts.msg("only_sour_banana", lang), keyboard(
                [(self.texts.crop(SOUR_BANANA, lang), f"crop:{SOUR_BANANA}")]))
        else:
            self.storage.log_usage(lang, m.status, crop=m.crop)
            key = "not_modelled" if m.status == "not_modelled" else "unknown_crop"
            await self.reply(update, self.texts.msg(key, lang))

    # buttons

    async def button(self, update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        await query.answer()
        action, _sep, value = query.data.partition(":")
        if action == "lang" and value in LANGUAGES:
            self.storage.set_language(update.effective_user.id, value)
            await self.reply(update, self.texts.msg("welcome", value))
            return
        lang = self.lang(update)
        if action == "crop":
            await self.ask_kind(update, lang, value)
        elif action == "kind":
            await self.ask_market(update, lang, value)
        elif action == "at":                       # /markets: market chosen, now a crop
            snap = await self.snapshot()
            await self.reply(
                update,
                self.texts.msg("choose_crop_at_market", lang,
                               market=self.texts.market(value, lang)),
                keyboard([(self.texts.crop(c, lang), f"in:{value}|{c}")
                          for c in snap.crops_at(value)], per_row=3))
        elif action == "in":                       # market and crop known
            market, _sep, crop = value.partition("|")
            snap = await self.snapshot()
            kinds = snap.kinds(crop, market)
            if len(kinds) == 1:
                await self.answer(update, lang, kinds[0], market)
            elif kinds:
                await self.reply(
                    update,
                    self.texts.msg("choose_type", lang, crop=self.texts.crop(crop, lang)),
                    keyboard([(self.texts.kind(k, lang), f"q:{k}|{market}") for k in kinds]))
        elif action == "q":
            kind, _sep, market = value.rpartition("|")
            await self.answer(update, lang, kind, market)

    # steps

    async def ask_kind(self, update: Update, lang: str, crop: str) -> None:
        """Ask which kind of the crop, unless there is only one."""
        snap = await self.snapshot()
        kinds = snap.kinds(crop)
        if len(kinds) == 1:
            await self.ask_market(update, lang, kinds[0])
        elif kinds:
            await self.reply(
                update, self.texts.msg("choose_type", lang, crop=self.texts.crop(crop, lang)),
                keyboard([(self.texts.kind(k, lang), f"kind:{k}") for k in kinds]))
        elif crop in snap.crops():                 # modelled, but no market has recent prices
            await self.reply(update, self.texts.msg("no_recent_price", lang))
        else:
            await self.reply(update, self.texts.msg("not_modelled", lang))

    async def ask_market(self, update: Update, lang: str, kind: str) -> None:
        snap = await self.snapshot()
        if not snap.markets(kind):
            await self.ask_kind(update, lang, crop_of(kind.split("|")[0]))
            return
        commodity, variety = kind.split("|")
        await self.reply(
            update,
            self.texts.msg("choose_market", lang,
                           crop=self.texts.label(commodity, variety, lang)),
            keyboard([(self.texts.market(m, lang), f"q:{kind}|{m}") for m in snap.markets(kind)]))

    async def answer(self, update: Update, lang: str, kind: str, market: str) -> None:
        commodity, variety = kind.split("|")
        a = (await self.snapshot()).answers.get((commodity, variety, market))
        if a is None:                              # a button from before a retrain
            await self.reply(update, self.texts.msg("not_modelled", lang))
            return
        self.storage.log_usage(lang, "answered" if a.outlooks else "no_recent_price",
                               crop=crop_of(commodity), kind=kind, market=market)
        await self.reply(update, format_answer(a, lang, self.texts))

    async def error(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        log.error("could not handle a message", exc_info=context.error)
        if isinstance(update, Update) and update.effective_chat and update.effective_user:
            await self.reply(update, self.texts.msg("error", self.lang(update)))


async def keep_fresh(bot: GoviBot) -> None:
    """Recompute forecasts after midnight or new data, so that no farmer has to wait for it."""
    while True:
        await asyncio.sleep(REFRESH_SECONDS)
        try:
            await bot.snapshot()
        except Exception:  # noqa: BLE001 - try again next time
            log.exception("could not refresh forecasts")


def build_application(token: str, bot: GoviBot) -> Application:
    tasks: list[asyncio.Task] = []

    async def warm_up(_: Application) -> None:
        log.info("preparing today's forecasts, about a minute")
        try:
            await bot.snapshot()
        except Exception:  # noqa: BLE001 - the bot still starts; questions retry
            log.exception("could not prepare forecasts; is the database running?")
        tasks.append(asyncio.create_task(keep_fresh(bot)))
        log.info("bot is running; press Ctrl+C to stop")

    async def stop(_: Application) -> None:
        for t in tasks:
            t.cancel()

    app = Application.builder().token(token).post_init(warm_up).post_shutdown(stop).build()
    app.add_handler(CommandHandler("start", bot.start))
    app.add_handler(CommandHandler("help", bot.help))
    app.add_handler(CommandHandler("markets", bot.markets))
    app.add_handler(CommandHandler("language", bot.start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, bot.text))
    app.add_handler(CallbackQueryHandler(bot.button))
    app.add_error_handler(bot.error)
    return app


def run(token: str) -> None:
    """Start polling until Ctrl+C. Errors are re-raised without the token in them."""
    protect_token(token)
    try:
        app = build_application(token, GoviBot(ForecastService(), Storage()))
        app.run_polling(allowed_updates=[Update.MESSAGE, Update.CALLBACK_QUERY])
    except Exception as e:  # noqa: BLE001 - Telegram's errors can quote the token
        message = f"{type(e).__name__}: {e}".replace(token, "<token>")
        raise RuntimeError(message) from None
