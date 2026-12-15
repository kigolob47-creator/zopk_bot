import os, re, asyncio
from datetime import datetime
import psycopg
from psycopg.rows import dict_row
from aiohttp import web
from telegram import Update, InlineKeyboardButton as B, InlineKeyboardMarkup as M, WebAppInfo
from telegram.ext import (Application, CommandHandler, MessageHandler,
                          CallbackQueryHandler, ContextTypes, filters)

TOKEN = os.environ["BOT_TOKEN"]
ADMIN = int(os.environ["ADMIN_ID"])             # ваш числовой Telegram ID
DATABASE_URL = os.environ["DATABASE_URL"]       # строка подключения из Neon
URL = os.environ.get("WEBAPP_URL", "")
PORT = int(os.environ.get("PORT", 8080))

ST = {"ok": "Работает", "upd": "Обновляется", "off": "Отключён"}
MON = "янв фев мар апр мая июн июл авг сен окт ноя дек".split()


def today():
    n = datetime.now()
    return f"{n.day} {MON[n.month - 1]}"


# ---------- база (Postgres) ----------
def q(sql, args=(), mode=None):
    with psycopg.connect(DATABASE_URL, autocommit=True, row_factory=dict_row, connect_timeout=30) as con:
        cur = con.execute(sql, args)
        if mode == "one":
            return cur.fetchone()
        if mode == "all":
            return cur.fetchall()


async def aq(sql, args=(), mode=None):
    return await asyncio.to_thread(q, sql, args, mode)


def load_all():
    with psycopg.connect(DATABASE_URL, autocommit=True, row_factory=dict_row, connect_timeout=30) as con:
        return {
            "cheats": con.execute("select name,status,date from cheats").fetchall(),
            "news": con.execute("select d,t,b,warn from news order by id desc limit 20").fetchall(),
            "reviews": con.execute("select name,rating,text,d from reviews order by id desc limit 50").fetchall(),
        }


def setup():
    q("create table if not exists cheats(name text primary key, status text, date text)")
    q("alter table cheats add column if not exists file_id text")
    q("create table if not exists news(id serial primary key, d text, t text, b text, warn integer default 0)")
    q("create table if not exists reviews(id serial primary key, uid bigint, name text, rating integer, text text, d text)")
    if not q("select 1 as x from cheats", mode="one"):
        for n, s in [("Focus", "ok"), ("Hidden", "off"), ("RootCheat", "ok"), ("Zone", "ok")]:
            q("insert into cheats values(%s,%s,%s)", (n, s, today()))
        q("insert into news(d,t,b,warn) values(%s,%s,%s,0)", (today(), "Открытие Zipok bot", "Выберите нужный чит во вкладке «Читы» и нажмите «Скачать»."))
        q("insert into news(d,t,b,warn) values(%s,%s,%s,0)", (today(), "Hidden временно не работает", "Как только заработает, статус изменится во вкладке «Статус»."))
        q("insert into news(d,t,b,warn) values(%s,%s,%s,1)", (today(), "Важно", "Во всех читах не используйте фаст лут, иначе бан."))
    q("insert into cheats(name,status,date) values('Spoofer','ok',%s) on conflict (name) do nothing", (today(),))


# ---------- меню и пользовательские сценарии ----------
def menu():
    rows = []
    if URL:
        rows.append([B("🎮 Открыть магазин", web_app=WebAppInfo(URL))])
    rows.append([B("💬 Помощь", callback_data="help"), B("⭐ Оставить отзыв", callback_data="review")])
    return M(rows)


async def ask_help(m, c):
    c.user_data["mode"] = "help"
    await m.reply_text("Опишите вопрос одним сообщением. Ответ придёт сюда.")


async def ask_review(m, c):
    c.user_data["mode"] = "rate"
    kb = M([[B(f"{i}⭐", callback_data=f"rate:{i}") for i in range(1, 6)]])
    await m.reply_text("Оцените от 1 до 5:", reply_markup=kb)


async def send_cheat(m, key):
    row = await aq("select name,status,file_id from cheats where lower(name)=%s", (key.lower(),), "one")
    if not row:
        return await m.reply_text("Такого чита нет.")
    if row["status"] == "off":
        return await m.reply_text(f"{row['name']} сейчас отключён. Следите за вкладкой «Статус».")
    if not row["file_id"]:
        return await m.reply_text("Файл пока не загружен. Напишите в «Помощь».")
    await m.reply_document(row["file_id"], caption=f"{row['name']} ✅")


async def start(u: Update, c: ContextTypes.DEFAULT_TYPE):
    arg = c.args[0] if c.args else ""
    if arg.startswith("get_"):
        return await send_cheat(u.message, arg[4:])
    if arg == "help":
        return await ask_help(u.message, c)
    if arg == "review":
        return await ask_review(u.message, c)
    await u.message.reply_text("Привет! Это Zipok bot.", reply_markup=menu())


async def my_id(u: Update, c: ContextTypes.DEFAULT_TYPE):
    await u.message.reply_text(f"Ваш ID: {u.effective_user.id}")


async def buttons(u: Update, c: ContextTypes.DEFAULT_TYPE):
    qy = u.callback_query
    await qy.answer()
    if qy.data == "help":
        await ask_help(qy.message, c)
    elif qy.data == "review":
        await ask_review(qy.message, c)
    elif qy.data.startswith("rate:"):
        c.user_data["rating"] = int(qy.data[5:])
        c.user_data["mode"] = "review"
        await qy.message.reply_text("Теперь напишите текст отзыва одним сообщением.")


async def text(u: Update, c: ContextTypes.DEFAULT_TYPE):
    m, user = u.message, u.effective_user
    if user.id == ADMIN and m.reply_to_message:
        t = re.search(r"\(#(\d+)\)", m.reply_to_message.text or "")
        if t:
            await c.bot.send_message(int(t.group(1)), "Ответ: " + m.text)
            return await m.reply_text("Отправлено ✅")
    mode = c.user_data.get("mode")
    if mode == "help":
        c.user_data.pop("mode")
        await c.bot.send_message(ADMIN, f"Заявка от {user.full_name} (#{user.id}):\n\n{m.text}\n\nОтветьте реплаем на это сообщение.")
        await m.reply_text("Заявка отправлена, ответим здесь ✅")
    elif mode == "review":
        rating = c.user_data.pop("rating", 5)
        c.user_data.pop("mode")
        await aq("insert into reviews(uid,name,rating,text,d) values(%s,%s,%s,%s,%s)",
                 (user.id, user.first_name, rating, m.text[:500], today()))
        await m.reply_text("Спасибо за отзыв! Он появится во вкладке «Отзывы» ✅")
        await c.bot.send_message(ADMIN, f"Новый отзыв {rating}⭐ от {user.first_name}:\n{m.text}")
    else:
        await m.reply_text("Выберите действие:", reply_markup=menu())


# ---------- админ-команды ----------
def admin(f):
    async def w(u: Update, c: ContextTypes.DEFAULT_TYPE):
        if u.effective_user.id == ADMIN:
            return await f(u, c)
    return w


@admin
async def upload(u, c):
    m = u.message
    name = (m.caption or "").strip().lower()
    row = await aq("select name from cheats where lower(name)=%s", (name,), "one")
    if not row:
        names = ", ".join(r["name"] for r in await aq("select name from cheats", mode="all"))
        return await m.reply_text("Отправьте файл с подписью — названием чита. Есть: " + names)
    await aq("update cheats set file_id=%s where name=%s", (m.document.file_id, row["name"]))
    await m.reply_text(f"Файл для {row['name']} сохранён ✅")


@admin
async def files(u, c):
    rows = await aq("select name, file_id is not null as has from cheats order by name", mode="all")
    await u.message.reply_text("\n".join(f"{r['name']}: {'файл есть' if r['has'] else 'файла нет'}" for r in rows))


@admin
async def status(u, c):
    if len(c.args) != 2 or c.args[1] not in ST:
        return await u.message.reply_text("Формат: /status имя ok|upd|off\nПример: /status hidden ok")
    row = await aq("select name from cheats where lower(name)=%s", (c.args[0].lower(),), "one")
    if not row:
        names = ", ".join(r["name"] for r in await aq("select name from cheats", mode="all"))
        return await u.message.reply_text("Нет такого чита. Есть: " + names)
    await aq("update cheats set status=%s, date=%s where name=%s", (c.args[1], today(), row["name"]))
    await u.message.reply_text(f"{row['name']}: {ST[c.args[1]]} ✅")


async def add_news(u, c, warn):
    t = " ".join(c.args).strip()
    if not t:
        return await u.message.reply_text("Напишите текст после команды.")
    await aq("insert into news(d,t,b,warn) values(%s,%s,%s,%s)", (today(), "Важно" if warn else "Новость", t, warn))
    await u.message.reply_text("Добавлено ✅")


@admin
async def news(u, c):
    if c.args:
        return await add_news(u, c, 0)
    rows = await aq("select id,t,b from news order by id desc limit 15", mode="all")
    await u.message.reply_text("\n".join(f"{r['id']}. {r['t']}: {r['b'][:60]}" for r in rows) + "\n\nУдалить: /delnews номер")


@admin
async def important(u, c):
    await add_news(u, c, 1)


@admin
async def delnews(u, c):
    if c.args and c.args[0].isdigit():
        await aq("delete from news where id=%s", (int(c.args[0]),))
        await u.message.reply_text("Удалено ✅")


@admin
async def reviews_list(u, c):
    rows = await aq("select id,name,rating,text from reviews order by id desc limit 15", mode="all")
    msg = "\n".join(f"{r['id']}. {r['rating']}⭐ {r['name']}: {r['text'][:60]}" for r in rows) or "Отзывов пока нет."
    await u.message.reply_text(msg + "\n\nУдалить: /delreview номер")


@admin
async def delreview(u, c):
    if c.args and c.args[0].isdigit():
        await aq("delete from reviews where id=%s", (int(c.args[0]),))
        await u.message.reply_text("Удалено ✅")


@admin
async def admin_help(u, c):
    await u.message.reply_text(
        "/status имя ok|upd|off — статус чита\n"
        "/news текст — новость (без текста: список)\n"
        "/important текст — красная запись «Важно»\n"
        "/delnews номер — удалить новость\n"
        "/reviews — список отзывов\n"
        "/delreview номер — удалить отзыв\n"
        "/files — у каких читов загружен файл\n"
        "Загрузка чита: отправьте файл боту с подписью — названием чита.\n"
        "Заявки: отвечайте реплаем на сообщение с заявкой.")


# ---------- API и сайт ----------
async def api(request):
    try:
        data = await asyncio.to_thread(load_all)
    except Exception as e:
        print("DB error:", e)
        return web.json_response({"error": "db"}, status=503, headers={"Access-Control-Allow-Origin": "*"})
    return web.json_response(data, headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"})


async def index(request):
    path = os.path.join(os.path.dirname(__file__), "index.html")
    with open(path, encoding="utf-8") as f:
        html = f.read()
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})


async def main():
    await asyncio.to_thread(setup)
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("id", my_id))
    app.add_handler(CommandHandler("admin", admin_help))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("news", news))
    app.add_handler(CommandHandler("important", important))
    app.add_handler(CommandHandler("delnews", delnews))
    app.add_handler(CommandHandler("reviews", reviews_list))
    app.add_handler(CommandHandler("delreview", delreview))
    app.add_handler(CommandHandler("files", files))
    app.add_handler(MessageHandler(filters.Document.ALL, upload))
    app.add_handler(CallbackQueryHandler(buttons))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text))

    site = web.Application()
    site.router.add_get("/", index)
    site.router.add_get("/api/data", api)
    runner = web.AppRunner(site)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()

    async with app:
        await app.start()
        await app.updater.start_polling()
        print("Бот запущен")
        await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
