"""Новогодний бот «Кто меня знает лучше». Запуск: python bot.py"""
import asyncio
import hashlib
import html
import json
import logging
import os
import random
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

from questions import GIFTS, PREDICTIONS, QUESTIONS
from tree import BACKGROUNDS, BALLS, CAPACITY, SHAPES, TREES, clean, find_music, render_video

HERE = Path(__file__).parent
# на хостинге база должна лежать в постоянной папке, иначе сотрётся при перезапуске
DATA = Path(os.getenv("DATA_DIR") or ("/app/data" if Path("/app/data").is_dir() else HERE))
DATA.mkdir(parents=True, exist_ok=True)
MSK = timezone(timedelta(hours=3))
MIDNIGHT = datetime(2027, 1, 1, 0, 0, tzinfo=MSK)

db = sqlite3.connect(DATA / "elka.db")
db.row_factory = sqlite3.Row
db.executescript("""
CREATE TABLE IF NOT EXISTS trees(id TEXT PRIMARY KEY, owner INTEGER UNIQUE, name TEXT,
  answers TEXT, notified INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS plays(tree TEXT, user INTEGER, name TEXT, answers TEXT DEFAULT '[]',
  score INTEGER, gift TEXT, wish TEXT, prediction TEXT, notified INTEGER DEFAULT 0,
  PRIMARY KEY(tree, user));
CREATE TABLE IF NOT EXISTS state(user INTEGER PRIMARY KEY, mode TEXT, tree TEXT, answers TEXT);
""")
for table, column, default in [("trees", "bg", "night"), ("trees", "color", "green"),
                               ("plays", "ball", "red"), ("plays", "shape", "ball"), ("plays", "username", "")]:
    if column not in [r["name"] for r in db.execute(f"PRAGMA table_info({table})")]:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT DEFAULT '{default}'")
CACHE = DATA / "cache"
CACHE.mkdir(exist_ok=True)
RENDER_LOCK = asyncio.Lock()
dp = Dispatcher()
BOT_NAME = ""
E = html.escape


def q(sql, *args):
    with db:
        return db.execute(sql, args).fetchall()


def one(sql, *args):
    rows = q(sql, *args)
    return rows[0] if rows else None


def kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, **({"url": v} if v.startswith("https://") else {"callback_data": v}))
         for t, v in row] for row in rows])


def is_open():
    return datetime.now(MSK) >= MIDNIGHT


def link(tree_id):
    return f"https://t.me/{BOT_NAME}?start={tree_id}"


def owner_menu(tree_id):
    share = f"https://t.me/share/url?url={quote(link(tree_id))}&text={quote('Угадай, насколько хорошо ты меня знаешь 🎄')}"
    return kb([("📤 Отправить друзьям", share)],
              [("🎄 Моя ёлка", f"tree:{tree_id}")],
              [("👀 Кто что ответил", "who")],
              [("🖼 Фон", "bgmenu"), ("🌲 Цвет ёлки", "colmenu")],
              [("💌 Пожелания и подарки", "wishes")],
              [("🔁 Создать ёлку заново", "reset")])


async def send_tree(bot, chat, tree_id, viewer):
    t = one("SELECT * FROM trees WHERE id=?", tree_id)
    if not t:
        return await bot.send_message(chat, "Такой ёлки больше нет 😔")
    rows = q("SELECT * FROM plays WHERE tree=? AND score IS NOT NULL ORDER BY score DESC, rowid", tree_id)
    toys = [(p["name"], p["score"], len(QUESTIONS), p["ball"], p["shape"]) for p in rows]
    title = f"Ёлка: {t['name']}"
    music = find_music()
    key = json.dumps([title, toys[:CAPACITY], t["bg"], t["color"], music and music.stat().st_mtime])
    path = CACHE / f"{hashlib.sha1(key.encode()).hexdigest()}.mp4"
    players = rows
    if not path.exists():
        wait = await bot.send_message(chat, "✨ Наряжаю ёлку, подожди немного…")
        async with RENDER_LOCK:
            if not path.exists():
                await asyncio.to_thread(render_video, path, title, toys, t["bg"], t["color"])
        await wait.delete()
    top = "\n".join(f"{i}. {E(p['name'])} — {p['score']}/{len(QUESTIONS)}" for i, p in enumerate(players[:10], 1))
    caption = f"🎄 <b>Ёлка: {E(t['name'][:40])}</b>\n\n" + (top or "Пока ни одной игрушки. Будь первым!")
    if len(players) > CAPACITY:
        caption += f"\n\nНа ветках лучшие {CAPACITY}, всего друзей: {len(players)}"
    buttons = [[("🔄 Обновить", f"tree:{tree_id}")]]
    played = one("SELECT score FROM plays WHERE tree=? AND user=?", tree_id, viewer)
    if viewer != t["owner"] and (not played or played["score"] is None):
        buttons.insert(0, [("🎁 Угадать и повесить игрушку", f"play:{tree_id}")])
    if viewer != t["owner"] and played:
        buttons.append([("🔮 Моё предсказание", f"pred:{tree_id}")])
        buttons.append([("🎄 Сделать свою ёлку", "new")])
    await bot.send_video(chat, FSInputFile(path, "elka.mp4"), width=864, height=1080, caption=caption + "\n\n🔊 Нажми на видео, чтобы включить музыку",
                         parse_mode="HTML", supports_streaming=True, reply_markup=kb(*buttons))


async def ask(message, mode, i):
    text, options = QUESTIONS[i]
    head = "Отвечай честно про себя" if mode == "own" else "Угадай ответ"
    await message.answer(f"❄️ {head} ({i + 1}/{len(QUESTIONS)})\n\n<b>{E(text)}</b>", parse_mode="HTML",
                         reply_markup=kb(*[[(o, f"a:{i}:{n}")] for n, o in enumerate(options)]))


def set_state(user, mode, tree="", answers=()):
    q("REPLACE INTO state VALUES(?,?,?,?)", user, mode, tree, json.dumps(list(answers)))


@dp.message(CommandStart(), F.chat.type == "private")
async def start(message: Message, command: CommandObject, bot: Bot):
    user = message.from_user.id
    if command.args:
        t = one("SELECT * FROM trees WHERE id=?", command.args)
        if t and t["owner"] != user:
            return await send_tree(bot, message.chat.id, t["id"], user)
    mine = one("SELECT id FROM trees WHERE owner=?", user)
    if mine:
        return await message.answer(f"🎄 Твоя ёлка готова!\n\nСсылка для друзей:\n{link(mine['id'])}",
                                    reply_markup=owner_menu(mine["id"]))
    await message.answer("🎅 Привет! Давай узнаем, кто знает тебя лучше всех.\n\n"
                         "Ответь на вопросы о себе, отправь друзьям ссылку, и они украсят твою ёлку игрушками 🎄",
                         reply_markup=kb([("✨ Создать мою ёлку", "new")]))


@dp.callback_query()
async def click(call: CallbackQuery, bot: Bot):
    await call.answer()
    user, msg, data = call.from_user.id, call.message, call.data
    kind, _, arg = data.partition(":")
    mine = one("SELECT * FROM trees WHERE owner=?", user)

    if kind == "new":
        if mine:
            return await msg.answer(f"У тебя уже есть ёлка:\n{link(mine['id'])}", reply_markup=owner_menu(mine["id"]))
        set_state(user, "own")
        await ask(msg, "own", 0)

    elif kind == "reset":
        await msg.answer("Старая ёлка и все игрушки удалятся. Точно?",
                         reply_markup=kb([("Да, удалить", "reset_yes")]))

    elif kind == "reset_yes" and mine:
        q("DELETE FROM plays WHERE tree=?", mine["id"])
        q("DELETE FROM trees WHERE id=?", mine["id"])
        await msg.answer("Удалено.", reply_markup=kb([("✨ Создать новую", "new")]))

    elif kind == "tree":
        await send_tree(bot, msg.chat.id, arg, user)

    elif kind == "play":
        t = one("SELECT * FROM trees WHERE id=?", arg)
        if not t or t["owner"] == user:
            return
        if one("SELECT 1 FROM plays WHERE tree=? AND user=? AND score IS NOT NULL", arg, user):
            return await msg.answer("Твоя игрушка уже висит на этой ёлке 😉")
        set_state(user, "play", arg)
        await ask(msg, "play", 0)

    elif kind == "a":
        st = one("SELECT * FROM state WHERE user=?", user)
        if not st or st["mode"] not in ("own", "play"):
            return
        i, n = map(int, arg.split(":"))
        answers = json.loads(st["answers"])
        if i != len(answers):  # повторное нажатие на старый вопрос
            return
        answers.append(n)
        await msg.edit_text(f"❄️ {E(QUESTIONS[i][0])}\n✅ {E(QUESTIONS[i][1][n])}", parse_mode="HTML")
        set_state(user, st["mode"], st["tree"], answers)
        if len(answers) < len(QUESTIONS):
            return await ask(msg, st["mode"], len(answers))
        q("DELETE FROM state WHERE user=?", user)
        name = call.from_user.full_name
        if st["mode"] == "own":
            tree_id = secrets.token_urlsafe(8)
            q("INSERT OR IGNORE INTO trees(id, owner, name, answers) VALUES(?,?,?,?)",
              tree_id, user, name, json.dumps(answers))
            tree_id = one("SELECT id FROM trees WHERE owner=?", user)["id"]
            return await msg.answer("🖼 Выбери фон:", reply_markup=choices("newbg", names(BACKGROUNDS)))
        t = one("SELECT * FROM trees WHERE id=?", st["tree"])
        if not t:
            return
        score = sum(a == b for a, b in zip(answers, json.loads(t["answers"])))
        username = call.from_user.username or ""
        label = f"@{username}" if username else clean(name) or "Друг"
        q("REPLACE INTO plays(tree, user, name, username, answers, score, prediction) VALUES(?,?,?,?,?,?,?)",
          t["id"], user, label, username, json.dumps(answers), score, random.choice(PREDICTIONS))
        await msg.answer(f"🎯 Угадано {score} из {len(QUESTIONS)}!\n\nВыбери цвет своей игрушки:",
                         reply_markup=choices(f"ball:{t['id']}", names(BALLS)))
        try:
            who = f"{name} (@{username})" if username else name
            await bot.send_message(t["owner"], answers_text(t, who, answers, score), parse_mode="HTML")
        except Exception:
            logging.exception("не удалось уведомить владельца")

    elif kind == "newbg" and mine:
        q("UPDATE trees SET bg=? WHERE id=?", arg, mine["id"])
        await msg.answer("🌲 Теперь цвет ёлки:", reply_markup=choices("newcol", names(TREES)))

    elif kind == "newcol" and mine:
        q("UPDATE trees SET color=? WHERE id=?", arg, mine["id"])
        await msg.answer(f"🎉 Ёлка готова! Отправь друзьям ссылку:\n{link(mine['id'])}",
                         reply_markup=owner_menu(mine["id"]))
        await send_tree(bot, msg.chat.id, mine["id"], user)

    elif kind == "bgmenu":
        await msg.answer("🖼 Выбери фон:", reply_markup=choices("setbg", names(BACKGROUNDS)))

    elif kind == "colmenu":
        await msg.answer("🌲 Выбери цвет ёлки:", reply_markup=choices("setcol", names(TREES)))

    elif kind in ("setbg", "setcol") and mine:
        column = "bg" if kind == "setbg" else "color"
        q(f"UPDATE trees SET {column}=? WHERE id=?", arg, mine["id"])
        await send_tree(bot, msg.chat.id, mine["id"], user)

    elif kind == "ball":
        tree_id, code = arg.split(":")
        q("UPDATE plays SET ball=? WHERE tree=? AND user=?", code, tree_id, user)
        await msg.edit_text("Какая будет форма?", reply_markup=choices(f"shape:{tree_id}", SHAPES))

    elif kind == "shape":
        tree_id, code = arg.split(":")
        q("UPDATE plays SET shape=? WHERE tree=? AND user=?", code, tree_id, user)
        await msg.edit_text("Отличный выбор ✨")
        await ask_label(msg, call.from_user, tree_id)

    elif kind == "lab":
        tree_id, how = arg.split(":")
        if not one("SELECT 1 FROM plays WHERE tree=? AND user=?", tree_id, user):
            return
        if how == "w":
            set_state(user, "label", tree_id)
            return await msg.edit_text("✍️ Напиши подпись одним сообщением: имя или юз, до 33 символов.")
        username = call.from_user.username
        label = f"@{username}" if how == "u" and username else clean(call.from_user.full_name) or "Друг"
        q("UPDATE plays SET name=? WHERE tree=? AND user=?", label, tree_id, user)
        await msg.edit_text(f"Подпись: {label}")
        await ask_gift(msg, tree_id)

    elif kind == "gift":
        tree_id, n = arg.split(":")
        if not one("SELECT 1 FROM plays WHERE tree=? AND user=?", tree_id, user):
            return
        q("UPDATE plays SET gift=? WHERE tree=? AND user=?", GIFTS[int(n)], tree_id, user)
        set_state(user, "wish", tree_id)
        await msg.edit_text(f"🎁 Под ёлкой: {GIFTS[int(n)]}\n\n💌 Теперь напиши пожелание одним сообщением. "
                            "Оно под замком и откроется 1 января в 00:00 по Москве.")

    elif kind == "pred":
        p = one("SELECT prediction FROM plays WHERE tree=? AND user=?", arg, user)
        if p:
            await msg.answer(f"🔮 {p['prediction']}" if is_open() else locked())

    elif kind == "who" and mine:
        rows = q("SELECT * FROM plays WHERE tree=? AND score IS NOT NULL ORDER BY score DESC, rowid", mine["id"])
        if not rows:
            return await msg.answer("Пока никто не ответил 🕯")
        await msg.answer("Нажми на имя, чтобы увидеть ответы:", reply_markup=kb(
            *[[(f"{p['name'][:25]} — {p['score']}/{len(QUESTIONS)}", f"one:{p['user']}")] for p in rows[:90]]))

    elif kind == "one" and mine:
        p = one("SELECT * FROM plays WHERE tree=? AND user=?", mine["id"], int(arg))
        if p:
            await msg.answer(answers_text(mine, p["name"], json.loads(p["answers"]), p["score"]), parse_mode="HTML")

    elif kind == "wishes" and mine:
        await send_wishes(bot, mine)


def choices(prefix, items):
    """Кнопки в два столбца. items: {код: название}."""
    pairs = [(label, f"{prefix}:{code}") for code, label in items.items()]
    return kb(*[pairs[i:i + 2] for i in range(0, len(pairs), 2)])


def names(table):
    return {k: v[0] for k, v in table.items()}


async def ask_label(message, user, tree_id):
    rows = []
    if user.username:
        rows.append([(f"@{user.username}", f"lab:{tree_id}:u")])
    if clean(user.full_name):
        rows.append([(clean(user.full_name), f"lab:{tree_id}:n")])
    rows.append([("✍️ Написать самому", f"lab:{tree_id}:w")])
    await message.answer("✏️ Как подписать твою игрушку?", reply_markup=kb(*rows))


async def ask_gift(message, tree_id):
    await message.answer("🎁 Теперь выбери подарок под ёлку (бесплатный 😄):",
                         reply_markup=kb(*[[(g, f"gift:{tree_id}:{n}")] for n, g in enumerate(GIFTS)]))


def answers_text(t, name, answers, score):
    right = json.loads(t["answers"])
    lines = [f"🎄 <b>{E(name)}</b> — {score}/{len(QUESTIONS)}"]
    for (text, options), got, true in zip(QUESTIONS, answers, right):
        line = f"\n{'✅' if got == true else '❌'} {E(text)}\n     ответ: {E(options[got])}"
        if got != true:
            line += f"\n     верно: {E(options[true])}"
        lines.append(line)
    return "\n".join(lines)


def locked():
    left = MIDNIGHT - datetime.now(MSK)
    hours, minutes = left.seconds // 3600, left.seconds % 3600 // 60
    return f"🔒 Откроется 1 января в 00:00 по Москве.\nОсталось: {left.days} дн. {hours} ч. {minutes} мин."


async def send_wishes(bot, t):
    rows = q("SELECT name, gift, wish FROM plays WHERE tree=? AND (gift IS NOT NULL OR wish IS NOT NULL)", t["id"])
    if not rows:
        return await bot.send_message(t["owner"], "Под ёлкой пока пусто 🎁")
    if not is_open():
        return await bot.send_message(t["owner"], f"Под ёлкой подарков и писем: {len(rows)}\n\n{locked()}")
    await bot.send_message(t["owner"], "🎆 С Новым годом! Открываем подарки:")
    for r in rows:
        text = f"🎁 От {r['name']}: {r['gift'] or ''}"
        if r["wish"]:
            text += f"\n💌 {r['wish']}"
        await bot.send_message(t["owner"], text[:4000])
        await asyncio.sleep(0.1)


@dp.message(F.text, F.chat.type == "private")
async def text_message(message: Message, bot: Bot):
    user = message.from_user.id
    st = one("SELECT * FROM state WHERE user=? AND mode IN ('wish', 'label')", user)
    if st and st["mode"] == "label":
        label = clean(message.text)
        if not label:
            return await message.answer("Напиши буквами или цифрами, без одних смайликов 🙂")
        q("UPDATE plays SET name=? WHERE tree=? AND user=?", label, st["tree"], user)
        q("DELETE FROM state WHERE user=?", user)
        return await ask_gift(message, st["tree"])
    if not st:
        return await message.answer("Нажми /start 🎄")
    if len(message.text) > 1000:
        return await message.answer("Слишком длинно, уложись в 1000 символов 🙂")
    q("UPDATE plays SET wish=? WHERE tree=? AND user=?", message.text, st["tree"], user)
    q("DELETE FROM state WHERE user=?", user)
    await message.answer("🔒 Пожелание запечатано до полуночи!\nА в 00:00 тебе придёт твоё предсказание 🔮")
    await send_tree(bot, message.chat.id, st["tree"], user)


async def midnight(bot):
    """В полночь рассылает пожелания и предсказания. Если бот был выключен, разошлёт при запуске."""
    while True:
        if is_open():
            for t in q("SELECT * FROM trees WHERE notified=0"):
                try:
                    await send_wishes(bot, t)
                except Exception:
                    logging.exception("пожелания не отправлены")
                q("UPDATE trees SET notified=1 WHERE id=?", t["id"])
            for p in q("SELECT * FROM plays WHERE notified=0"):
                try:
                    await bot.send_message(p["user"], f"🎆 С Новым годом!\n\n🔮 {p['prediction']}")
                except Exception:
                    logging.exception("предсказание не отправлено")
                q("UPDATE plays SET notified=1 WHERE tree=? AND user=?", p["tree"], p["user"])
                await asyncio.sleep(0.1)
        await asyncio.sleep(1)


async def main():
    global BOT_NAME
    token_file = HERE / "token.txt"
    token = os.getenv("BOT_TOKEN") or (token_file.read_text(encoding="utf-8-sig").strip() if token_file.exists() else "")
    if not token:
        raise SystemExit("Нет токена: вставьте его в файл token.txt рядом с bot.py")
    bot = Bot(token)
    BOT_NAME = (await bot.get_me()).username
    task = asyncio.create_task(midnight(bot))
    print(f"Бот запущен: https://t.me/{BOT_NAME}")
    await dp.start_polling(bot)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
