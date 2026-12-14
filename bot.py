import os, re, sqlite3, asyncio
from datetime import datetime
from aiohttp import web
from telegram import Update, InlineKeyboardButton as B, InlineKeyboardMarkup as M, WebAppInfo
from telegram.ext import (Application, CommandHandler, MessageHandler,
                          CallbackQueryHandler, ContextTypes, filters)

TOKEN = os.environ["BOT_TOKEN"]
ADMIN = int(os.environ["ADMIN_ID"])           # ваш числовой Telegram ID
URL = os.environ.get("WEBAPP_URL", "")        # адрес, где лежит сайт (этот же сервер)
PORT = int(os.environ.get("PORT", 8080))
DB = os.environ.get("DB_PATH", "zipok.db")

ST = {"ok": "Работает", "upd": "Обновляется", "off": "Отключён"}
MON = "янв фев мар апр мая июн июл авг сен окт ноя дек".split()


def today():
    n = datetime.now()
    return f"{n.day} {MON[n.month - 1]}"


db = sqlite3.connect(DB, check_same_thread=False)
db.row_factory = sqlite3.Row
db.executescript("""
create table if not exists cheats(name text primary key, status text, date text);
create table if not exists news(id integer primary key autoincrement, d text, t text, b text, warn int default 0);
create table if not exists reviews(id integer primary key autoincrement, uid int, name text, rating int, text text, d text);
""")
if not db.execute("select 1 from cheats").fetchone():
    for n, s in [("Focus", "ok"), ("Hidden", "off"), ("RootCheat", "ok"), ("Zone", "ok")]:
        db.execute("insert into cheats values(?,?,?)", (n, s, today()))
    db.execute("insert into news(d,t,b,warn) values(?,?,?,0)", (today(), "Открытие Zipok bot", "Выберите нужный чит во вкладке «Читы» и нажмите «Скачать»."))
    db.execute("insert into news(d,t,b,warn) values(?,?,?,0)", (today(), "Hidden временно не работает", "Как только заработает, статус изменится во вкладке «Статус»."))
    db.execute("insert into news(d,t,b,warn) values(?,?,?,1)", (today(), "Важно", "Во всех читах не используйте фаст лут, иначе бан."))
    db.commit()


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


async def start(u: Update, c: ContextTypes.DEFAULT_TYPE):
    arg = c.args[0] if c.args else ""
    if arg == "help":
        return await ask_help(u.message, c)
    if arg == "review":
        return await ask_review(u.message, c)
    await u.message.reply_text("Привет! Это Zipok bot.", reply_markup=menu())


async def my_id(u: Update, c: ContextTypes.DEFAULT_TYPE):
    await u.message.reply_text(f"Ваш ID: {u.effective_user.id}")


async def buttons(u: Update, c: ContextTypes.DEFAULT_TYPE):
    q = u.callback_query
    await q.answer()
    if q.data == "help":
        await ask_help(q.message, c)
    elif q.data == "review":
        await ask_review(q.message, c)
    elif q.data.startswith("rate:"):
        c.user_data["rating"] = int(q.data[5:])
        c.user_data["mode"] = "review"
        await q.message.reply_text("Теперь напишите текст отзыва одним сообщением.")


async def text(u: Update, c: ContextTypes.DEFAULT_TYPE):
    m, user = u.message, u.effective_user
    # админ отвечает реплаем на заявку -> ответ уходит пользователю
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
        db.execute("insert into reviews(uid,name,rating,text,d) values(?,?,?,?,?)",
                   (user.id, user.first_name, rating, m.text[:500], today()))
        db.commit()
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
async def status(u, c):
    if len(c.args) != 2 or c.args[1] not in ST:
        return await u.message.reply_text("Формат: /status имя ok|upd|off\nПример: /status hidden ok")
    row = db.execute("select name from cheats where lower(name)=?", (c.args[0].lower(),)).fetchone()
    if not row:
        names = ", ".join(r["name"] for r in db.execute("select name from cheats"))
        return await u.message.reply_text("Нет такого чита. Есть: " + names)
    db.execute("update cheats set status=?, date=? where name=?", (c.args[1], today(), row["name"]))
    db.commit()
    await u.message.reply_text(f"{row['name']}: {ST[c.args[1]]} ✅")


async def add_news(u, c, warn):
    t = " ".join(c.args).strip()
    if not t:
        return await u.message.reply_text("Напишите текст после команды.")
    db.execute("insert into news(d,t,b,warn) values(?,?,?,?)", (today(), "Важно" if warn else "Новость", t, warn))
    db.commit()
    await u.message.reply_text("Добавлено ✅")


@admin
async def news(u, c):
    if c.args:
        return await add_news(u, c, 0)
    rows = db.execute("select id,t,b from news order by id desc limit 15").fetchall()
    await u.message.reply_text("\n".join(f"{r['id']}. {r['t']}: {r['b'][:60]}" for r in rows) + "\n\nУдалить: /delnews номер")


@admin
async def important(u, c):
    await add_news(u, c, 1)


@admin
async def delnews(u, c):
    if c.args and c.args[0].isdigit():
        db.execute("delete from news where id=?", (int(c.args[0]),))
        db.commit()
        await u.message.reply_text("Удалено ✅")


@admin
async def reviews_list(u, c):
    rows = db.execute("select id,name,rating,text from reviews order by id desc limit 15").fetchall()
    msg = "\n".join(f"{r['id']}. {r['rating']}⭐ {r['name']}: {r['text'][:60]}" for r in rows) or "Отзывов пока нет."
    await u.message.reply_text(msg + "\n\nУдалить: /delreview номер")


@admin
async def delreview(u, c):
    if c.args and c.args[0].isdigit():
        db.execute("delete from reviews where id=?", (int(c.args[0]),))
        db.commit()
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
        "Заявки: отвечайте реплаем на сообщение с заявкой.")


# ---------- API и сайт для мини-приложения ----------
async def api(request):
    data = {
        "cheats": [dict(r) for r in db.execute("select name,status,date from cheats")],
        "news": [dict(r) for r in db.execute("select d,t,b,warn from news order by id desc limit 20")],
        "reviews": [dict(r) for r in db.execute("select name,rating,text,d from reviews order by id desc limit 50")],
    }
    return web.json_response(data, headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"})


async def index(request):
    path = os.path.join(os.path.dirname(__file__), "index.html")
    with open(path, encoding="utf-8") as f:
        html = f.read()
    return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})


async def main():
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
