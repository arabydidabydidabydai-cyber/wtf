"""
╔══════════════════════════════════════════════════════╗
║           VioletBot v2.0 — Полный бот               ║
║  Модерация · Музыка · Экономика · Конкурсы · Игры   ║
╚══════════════════════════════════════════════════════╝

Зависимости:
    pip install discord.py yt-dlp PyNaCl aiohttp

Запуск:
    export DISCORD_TOKEN=токен_здесь
    python bot.py
"""

import discord
from discord.ext import commands, tasks
import asyncio
import random
import json
import os
import time
import re
import aiohttp
from datetime import datetime, timedelta
from collections import defaultdict

# ════════════════════════════════════════════
#  КОНФИГ — настраивается через сайт/файл
# ════════════════════════════════════════════
CONFIG_FILE = "config.json"
DATA_FILE   = "data.json"
TOKEN       = os.getenv("DISCORD_TOKEN", "ВАШ_ТОКЕН_ЗДЕСЬ")

def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)

def get_prefix(bot, message):
    """Динамический префикс — берём из конфига сервера."""
    cfg = load_config()
    if message.guild:
        gid = str(message.guild.id)
        return cfg.get(gid, {}).get("prefix", "!")
    return "!"

# ════════════════════════════════════════════
#  INTENTS И BOT
# ════════════════════════════════════════════
intents = discord.Intents.all()
bot = commands.Bot(
    command_prefix=get_prefix,
    intents=intents,
    help_command=None,
    case_insensitive=True
)

# ════════════════════════════════════════════
#  БАЗА ДАННЫХ (JSON)
# ════════════════════════════════════════════
def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def get_user(guild_id, user_id):
    data = load_data()
    gid, uid = str(guild_id), str(user_id)
    data.setdefault(gid, {})
    if uid not in data[gid]:
        data[gid][uid] = {
            "balance": 100, "xp": 0, "level": 1,
            "last_daily": 0, "inventory": [],
            "warns": [], "muted_until": 0
        }
        save_data(data)
    return data[gid][uid]

def update_user(guild_id, user_id, updates):
    data = load_data()
    gid, uid = str(guild_id), str(user_id)
    data.setdefault(gid, {})
    if uid not in data[gid]:
        get_user(guild_id, user_id)
        data = load_data()
    data[gid][uid].update(updates)
    save_data(data)

# ════════════════════════════════════════════
#  ЦВЕТА И EMBED-ХЕЛПЕРЫ
# ════════════════════════════════════════════
C_PINK     = 0xFF69B4
C_PURPLE   = 0x9B59B6
C_ROSE     = 0xFF007F
C_LAVENDER = 0xB57BED
C_RED      = 0xE74C3C
C_GREEN    = 0x2ECC71
C_GOLD     = 0xF1C40F
C_BLUE     = 0x3498DB
C_CYAN     = 0x1ABC9C

def mk_embed(title, desc=None, color=C_PURPLE, fields=None, footer=None, thumb=None, image=None):
    e = discord.Embed(title=title, description=desc, color=color)
    e.timestamp = datetime.utcnow()
    if fields:
        for name, value, inline in fields:
            e.add_field(name=name, value=value, inline=inline)
    if footer: e.set_footer(text=footer)
    if thumb:  e.set_thumbnail(url=thumb)
    if image:  e.set_image(url=image)
    return e

def ok(title, desc=None):   return mk_embed(f"✅  {title}", desc, C_GREEN)
def err(title, desc=None):  return mk_embed(f"❌  {title}", desc, C_RED)
def info(title, desc=None): return mk_embed(f"💜  {title}", desc, C_LAVENDER)

def parse_time(time_str: str) -> int:
    """
    Парсит строку времени: 1д2ч30м10с → секунды.
    Принимает: 30с, 10м, 2ч, 1д, 1н (неделя), 1д12ч30м
    """
    units = {"с": 1, "сек": 1, "м": 60, "мин": 60, "ч": 3600, "час": 3600,
             "д": 86400, "дн": 86400, "день": 86400, "н": 604800, "нед": 604800}
    total = 0
    pattern = re.findall(r"(\d+)\s*([а-яёА-ЯЁ]+)", time_str.lower())
    if pattern:
        for amount, unit in pattern:
            for key in units:
                if unit.startswith(key):
                    total += int(amount) * units[key]
                    break
    else:
        # Попытка парсить просто цифру как минуты
        digits = re.findall(r"\d+", time_str)
        if digits: total = int(digits[0]) * 60
    return total

def format_time(seconds: int) -> str:
    """Форматирует секунды в читаемую строку."""
    if seconds <= 0: return "0 сек."
    parts = []
    for unit, val in [("нед.", 604800), ("дн.", 86400), ("ч.", 3600), ("мин.", 60), ("сек.", 1)]:
        if seconds >= val:
            parts.append(f"{seconds // val} {unit}")
            seconds %= val
    return " ".join(parts)

# ════════════════════════════════════════════
#  СОБЫТИЯ
# ════════════════════════════════════════════
@bot.event
async def on_ready():
    print(f"[VioletBot] Запущен как {bot.user} ({bot.user.id})")
    await bot.change_presence(
        activity=discord.Activity(type=discord.ActivityType.watching, name="!помощь | VioletBot")
    )
    check_timers.start()

@bot.event
async def on_member_join(member):
    cfg = load_config()
    gid = str(member.guild.id)
    gcfg = cfg.get(gid, {})

    # Авто-роль
    auto_role_id = gcfg.get("auto_role")
    if auto_role_id:
        role = member.guild.get_role(int(auto_role_id))
        if role:
            try: await member.add_roles(role)
            except: pass

    # Приветствие
    if not gcfg.get("welcome_enabled", True): return
    ch_id = gcfg.get("welcome_channel")
    channel = (
        member.guild.get_channel(int(ch_id)) if ch_id
        else discord.utils.get(member.guild.text_channels, name="general")
             or member.guild.system_channel
    )
    if channel:
        welcome_msg = gcfg.get("welcome_message",
            f"Привет, {{mention}}! Добро пожаловать на **{{server}}**! 🎉\nНас теперь **{{count}}** участников!")
        text = welcome_msg.replace("{mention}", member.mention)\
                          .replace("{server}", member.guild.name)\
                          .replace("{name}", member.display_name)\
                          .replace("{count}", str(member.guild.member_count))
        e = mk_embed("🌸 Добро пожаловать!", text, C_PINK, thumb=member.display_avatar.url)
        await channel.send(embed=e)

@bot.event
async def on_member_remove(member):
    cfg = load_config()
    gid = str(member.guild.id)
    gcfg = cfg.get(gid, {})
    if not gcfg.get("leave_enabled", False): return
    ch_id = gcfg.get("welcome_channel")
    channel = member.guild.get_channel(int(ch_id)) if ch_id else member.guild.system_channel
    if channel:
        await channel.send(embed=mk_embed("👋 Покинул сервер",
            f"**{member}** покинул нас. Осталось {member.guild.member_count} участников.", C_ROSE))

@bot.event
async def on_message(message):
    if message.author.bot or not message.guild: return

    cfg = load_config()
    gid = str(message.guild.id)
    gcfg = cfg.get(gid, {})

    # Фильтр слов
    if gcfg.get("word_filter_enabled"):
        bad_words = gcfg.get("bad_words", [])
        content_lower = message.content.lower()
        if any(w in content_lower for w in bad_words):
            await message.delete()
            warn_msg = await message.channel.send(
                embed=err("Запрещённое слово", f"{message.author.mention}, это слово запрещено на сервере!"))
            await asyncio.sleep(5); await warn_msg.delete()
            return

    # Анти-спам (упрощённо)
    if gcfg.get("antispam_enabled", True):
        pass  # Детальная реализация через cog

    # XP
    if gcfg.get("levels_enabled", True):
        user = get_user(message.guild.id, message.author.id)
        gain = random.randint(5, 15)
        new_xp = user["xp"] + gain
        new_level = 1 + new_xp // 100
        if new_level > user["level"] and gcfg.get("level_up_msg", True):
            update_user(message.guild.id, message.author.id, {"xp": new_xp, "level": new_level})
            await message.channel.send(
                embed=mk_embed("⬆️ Новый уровень!", f"{message.author.mention} достиг **{new_level}** уровня! 🎊", C_GOLD))
        else:
            update_user(message.guild.id, message.author.id, {"xp": new_xp})

    await bot.process_commands(message)

# ════════════════════════════════════════════
#  ПОМОЩЬ
# ════════════════════════════════════════════
@bot.command(name="помощь", aliases=["help", "команды"])
async def help_cmd(ctx, *, category: str = None):
    cats = {
        "мод": ("🛡️ Модерация", (
            "`!бан @user [время] [причина]` — Забанить\n"
            "`!кик @user [причина]` — Кикнуть\n"
            "`!мьют @user [время] [причина]` — Замутить\n"
            "`!размьют @user` — Снять мут\n"
            "`!пред @user [причина]` — Предупреждение\n"
            "`!предупреждения @user` — Просмотр предупреждений\n"
            "`!снятьпред @user [номер]` — Убрать предупреждение\n"
            "`!очистить [кол-во]` — Удалить сообщения\n"
            "`!блок / !разблок` — Блокировка канала\n"
            "`!медленный [сек]` — Slowmode\n"
            "`!история @user` — История наказаний"
        )),
        "муз": ("🎵 Музыка", (
            "`!играть [название/ссылка]` — Включить музыку\n"
            "`!пауза` — Пауза\n"
            "`!продолжить` — Снять с паузы\n"
            "`!стоп` — Остановить и выйти\n"
            "`!очередь` — Очередь треков\n"
            "`!пропустить` — Пропустить трек\n"
            "`!громкость [0-100]` — Громкость\n"
            "`!сейчас` — Текущий трек\n"
            "`!перемешать` — Перемешать очередь"
        )),
        "эко": ("💰 Экономика", (
            "`!баланс [@user]` — Баланс монет\n"
            "`!ежедневно` — Ежедневная награда\n"
            "`!перевести @user [сумма]` — Перевод монет\n"
            "`!магазин` — Магазин предметов\n"
            "`!купить [предмет]` — Купить предмет\n"
            "`!инвентарь` — Ваш инвентарь\n"
            "`!топ` — Топ богачей"
        )),
        "конкурс": ("🎉 Конкурсы", (
            "`!конкурс [время] [победителей] [приз]` — Создать конкурс\n"
            "`!рерол [ID сообщения]` — Перевыбрать победителя\n"
            "`!завершить [ID сообщения]` — Завершить конкурс досрочно\n"
            "`!конкурсы` — Список активных конкурсов"
        )),
        "игры": ("🎮 Мини-игры", (
            "`!монетка [орёл/решка] [ставка]` — Подбросить монету\n"
            "`!кубик [ставка]` — Бросить кубик\n"
            "`!слоты [ставка]` — Однорукий бандит\n"
            "`!кнб [камень/ножницы/бумага]` — КНБ против бота\n"
            "`!викторина` — Вопрос викторины\n"
            "`!угадай` — Угадай число 1-100\n"
            "`!шар [вопрос]` — Магический шар 🎱"
        )),
        "роли": ("🎭 Роли", (
            "`!роль @user @роль` — Выдать роль\n"
            "`!снятьроль @user @роль` — Забрать роль\n"
            "`!список_ролей` — Список ролей\n"
            "`!инфо_роль @роль` — Информация о роли"
        )),
        "инфо": ("ℹ️ Информация", (
            "`!профиль [@user]` — Профиль пользователя\n"
            "`!инфосервер` — Информация о сервере\n"
            "`!инфоюзер [@user]` — Информация о пользователе\n"
            "`!уровень [@user]` — Уровень и XP\n"
            "`!аватар [@user]` — Показать аватар\n"
            "`!пинг` — Задержка бота\n"
            "`!ботинфо` — Информация о боте"
        )),
    }
    if category:
        key = category.lower()
        if key in cats:
            title, desc = cats[key]
            await ctx.send(embed=mk_embed(title, desc, C_PURPLE))
            return
    p = await get_guild_prefix(ctx)
    fields = [(title, f"`{p}помощь {k}` — подробности", False) for k, (title, _) in cats.items()]
    e = mk_embed("🌸 VioletBot — Помощь",
        f"Используй `{p}помощь [категория]` для подробностей\nПрефикс сервера: `{p}`",
        C_PINK, fields=fields, footer="VioletBot v2.0")
    await ctx.send(embed=e)

async def get_guild_prefix(ctx):
    cfg = load_config()
    return cfg.get(str(ctx.guild.id), {}).get("prefix", "!") if ctx.guild else "!"

# ════════════════════════════════════════════
#  ⚔️ МОДЕРАЦИЯ
# ════════════════════════════════════════════

def log_action(guild_id, action, target, moderator, reason, duration=None):
    """Записывает действие в историю."""
    data = load_data()
    gid = str(guild_id)
    data.setdefault(gid, {}).setdefault("_modlog", [])
    data[gid]["_modlog"].append({
        "action": action,
        "target_id": str(target.id),
        "target": str(target),
        "moderator": str(moderator),
        "reason": reason,
        "duration": duration,
        "time": datetime.utcnow().isoformat()
    })
    save_data(data)

async def send_modlog(guild, embed):
    """Отправляет лог в канал модерации."""
    cfg = load_config()
    ch_id = cfg.get(str(guild.id), {}).get("modlog_channel")
    if ch_id:
        ch = guild.get_channel(int(ch_id))
        if ch:
            try: await ch.send(embed=embed)
            except: pass

@bot.command(name="бан", aliases=["ban"])
@commands.has_permissions(ban_members=True)
async def ban_cmd(ctx, member: discord.Member, duration: str = "навсегда", *, reason: str = "Причина не указана"):
    """!бан @user [время] [причина]"""
    secs = None
    if duration not in ("навсегда", "perm", "permanent", "∞"):
        secs = parse_time(duration)
        if not secs:
            reason = f"{duration} {reason}"
            duration = "навсегда"

    dur_str = format_time(secs) if secs else "Навсегда"

    try:
        try:
            await member.send(embed=mk_embed(
                f"🔨 Вас забанили на {ctx.guild.name}",
                f"**Причина:** {reason}\n**Срок:** {dur_str}\n**Модератор:** {ctx.author}",
                C_RED))
        except: pass
        await member.ban(reason=f"{reason} | Модератор: {ctx.author} | Срок: {dur_str}")
        log_action(ctx.guild.id, "БАН", member, ctx.author, reason, dur_str)

        e = mk_embed("🔨 Пользователь забанен",
            f"**Участник:** {member.mention} ({member})\n"
            f"**Причина:** {reason}\n"
            f"**Срок:** {dur_str}\n"
            f"**Модератор:** {ctx.author.mention}",
            C_RED, footer=f"ID: {member.id}")
        await ctx.send(embed=e)
        await send_modlog(ctx.guild, e)

        if secs:
            await asyncio.sleep(secs)
            try:
                await ctx.guild.unban(member, reason="Истёк срок бана")
                await ctx.send(embed=ok("Бан снят", f"{member} разбанен по истечении срока."))
            except: pass
    except discord.Forbidden:
        await ctx.send(embed=err("Ошибка", "Недостаточно прав для бана этого пользователя."))

@bot.command(name="разбан", aliases=["unban"])
@commands.has_permissions(ban_members=True)
async def unban_cmd(ctx, user_id: int, *, reason: str = "Причина не указана"):
    """!разбан [ID пользователя] [причина]"""
    try:
        user = await bot.fetch_user(user_id)
        await ctx.guild.unban(user, reason=reason)
        e = ok("Пользователь разбанен", f"**{user}** (ID: {user_id}) разбанен.\n**Причина:** {reason}")
        await ctx.send(embed=e)
        await send_modlog(ctx.guild, e)
    except discord.NotFound:
        await ctx.send(embed=err("Не найден", "Пользователь с таким ID не найден в бан-листе."))

@bot.command(name="кик", aliases=["kick"])
@commands.has_permissions(kick_members=True)
async def kick_cmd(ctx, member: discord.Member, *, reason: str = "Причина не указана"):
    """!кик @user [причина]"""
    try:
        try:
            await member.send(embed=mk_embed(
                f"👢 Вас кикнули с {ctx.guild.name}",
                f"**Причина:** {reason}\n**Модератор:** {ctx.author}", C_ROSE))
        except: pass
        await member.kick(reason=f"{reason} | Модератор: {ctx.author}")
        log_action(ctx.guild.id, "КИК", member, ctx.author, reason)
        e = mk_embed("👢 Пользователь кикнут",
            f"**Участник:** {member} ({member.id})\n**Причина:** {reason}\n**Модератор:** {ctx.author.mention}",
            C_ROSE)
        await ctx.send(embed=e)
        await send_modlog(ctx.guild, e)
    except discord.Forbidden:
        await ctx.send(embed=err("Ошибка", "Недостаточно прав."))

@bot.command(name="мьют", aliases=["mute", "мут"])
@commands.has_permissions(manage_roles=True)
async def mute_cmd(ctx, member: discord.Member, duration: str = "10м", *, reason: str = "Причина не указана"):
    """!мьют @user [время] [причина]"""
    secs = parse_time(duration)
    if not secs: secs = 600  # 10 минут по умолчанию
    dur_str = format_time(secs)

    mute_role = discord.utils.get(ctx.guild.roles, name="🔇 Muted")
    if not mute_role:
        mute_role = await ctx.guild.create_role(name="🔇 Muted", color=discord.Color.dark_grey())
        for ch in ctx.guild.channels:
            try:
                await ch.set_permissions(mute_role,
                    send_messages=False, speak=False, add_reactions=False)
            except: pass

    if mute_role in member.roles:
        await ctx.send(embed=err("Уже замучен", f"{member.mention} уже замучен.")); return

    await member.add_roles(mute_role)
    muted_until = int(time.time()) + secs
    update_user(ctx.guild.id, member.id, {"muted_until": muted_until})
    log_action(ctx.guild.id, "МЬЮ", member, ctx.author, reason, dur_str)

    try:
        await member.send(embed=mk_embed(
            f"🔇 Вас замутили на {ctx.guild.name}",
            f"**Причина:** {reason}\n**Срок:** {dur_str}", C_PURPLE))
    except: pass

    e = mk_embed("🔇 Пользователь замучен",
        f"**Участник:** {member.mention}\n**Причина:** {reason}\n"
        f"**Срок:** {dur_str}\n**Модератор:** {ctx.author.mention}",
        C_PURPLE, footer=f"Размьют: {datetime.utcfromtimestamp(muted_until).strftime('%d.%m.%Y %H:%M')} UTC")
    await ctx.send(embed=e)
    await send_modlog(ctx.guild, e)

    await asyncio.sleep(secs)
    if mute_role in member.roles:
        await member.remove_roles(mute_role)
        update_user(ctx.guild.id, member.id, {"muted_until": 0})
        await ctx.send(embed=ok("Мут снят", f"{member.mention} снова может говорить."))

@bot.command(name="размьют", aliases=["unmute", "размут"])
@commands.has_permissions(manage_roles=True)
async def unmute_cmd(ctx, member: discord.Member):
    """!размьют @user"""
    mute_role = discord.utils.get(ctx.guild.roles, name="🔇 Muted")
    if mute_role and mute_role in member.roles:
        await member.remove_roles(mute_role)
        update_user(ctx.guild.id, member.id, {"muted_until": 0})
        e = ok("Мут снят", f"{member.mention} может говорить.")
        await ctx.send(embed=e)
        await send_modlog(ctx.guild, e)
    else:
        await ctx.send(embed=err("Не замучен", f"{member.mention} не замучен."))

@bot.command(name="пред", aliases=["warn", "предупреждение"])
@commands.has_permissions(manage_messages=True)
async def warn_cmd(ctx, member: discord.Member, *, reason: str = "Причина не указана"):
    """!пред @user [причина]"""
    user = get_user(ctx.guild.id, member.id)
    warns = user.get("warns", [])
    warn_entry = {"reason": reason, "by": str(ctx.author), "by_id": str(ctx.author.id),
                  "time": datetime.utcnow().isoformat()}
    warns.append(warn_entry)
    update_user(ctx.guild.id, member.id, {"warns": warns})
    count = len(warns)

    try:
        await member.send(embed=mk_embed(
            f"⚠️ Предупреждение на {ctx.guild.name}",
            f"**Причина:** {reason}\n**Предупреждений:** {count}/3\n**Модератор:** {ctx.author}", C_GOLD))
    except: pass

    log_action(ctx.guild.id, "ПРЕДУПРЕЖДЕНИЕ", member, ctx.author, reason)
    e = mk_embed("⚠️ Предупреждение выдано",
        f"**Участник:** {member.mention}\n**Причина:** {reason}\n"
        f"**Предупреждений:** {count}/3\n**Модератор:** {ctx.author.mention}",
        C_GOLD)
    await ctx.send(embed=e)
    await send_modlog(ctx.guild, e)

    # Авто-наказания
    cfg = load_config()
    gcfg = cfg.get(str(ctx.guild.id), {})
    auto_punish = gcfg.get("auto_punish", {"2": "мут 30м", "3": "кик"})
    action = auto_punish.get(str(count))
    if action:
        if "мут" in action:
            dur = re.search(r"\d+[смчдн]", action)
            secs = parse_time(dur.group() if dur else "30м")
            await ctx.invoke(mute_cmd, member=member, duration=dur.group() if dur else "30м",
                             reason=f"Авто: {count} предупреждений")
        elif action == "кик":
            await ctx.invoke(kick_cmd, member=member, reason=f"Авто: {count} предупреждений")
        elif action == "бан":
            await ctx.invoke(ban_cmd, member=member, reason=f"Авто: {count} предупреждений")

@bot.command(name="предупреждения", aliases=["warns", "преды"])
async def warns_cmd(ctx, member: discord.Member = None):
    """!предупреждения [@user]"""
    member = member or ctx.author
    user = get_user(ctx.guild.id, member.id)
    warns = user.get("warns", [])
    if not warns:
        await ctx.send(embed=info("Предупреждения", f"У {member.mention} нет предупреждений 🎉")); return
    desc = "\n".join([
        f"**{i+1}.** {w['reason']} — *{w['by']}* ({w['time'][:10]})"
        for i, w in enumerate(warns)
    ])
    await ctx.send(embed=mk_embed(f"⚠️ Предупреждения {member.display_name}",
        f"{desc}\n\nВсего: **{len(warns)}/3**", C_GOLD))

@bot.command(name="снятьпред", aliases=["clearwarn"])
@commands.has_permissions(manage_messages=True)
async def clearwarn_cmd(ctx, member: discord.Member, index: int = 0):
    """!снятьпред @user [номер или 0 для всех]"""
    user = get_user(ctx.guild.id, member.id)
    warns = user.get("warns", [])
    if not warns:
        await ctx.send(embed=err("Нет предупреждений")); return
    if index == 0:
        update_user(ctx.guild.id, member.id, {"warns": []})
        await ctx.send(embed=ok("Предупреждения сняты", f"Все предупреждения {member.mention} сброшены."))
    elif 1 <= index <= len(warns):
        warns.pop(index - 1)
        update_user(ctx.guild.id, member.id, {"warns": warns})
        await ctx.send(embed=ok("Предупреждение снято", f"Предупреждение #{index} удалено у {member.mention}."))
    else:
        await ctx.send(embed=err("Неверный номер"))

@bot.command(name="история", aliases=["modhistory"])
@commands.has_permissions(manage_messages=True)
async def history_cmd(ctx, member: discord.Member):
    """!история @user — История наказаний"""
    data = load_data()
    modlog = data.get(str(ctx.guild.id), {}).get("_modlog", [])
    user_log = [e for e in modlog if e.get("target_id") == str(member.id)]
    if not user_log:
        await ctx.send(embed=info("История чиста", f"У {member.mention} нет истории наказаний.")); return
    entries = user_log[-10:]
    desc = "\n".join([
        f"**{e['action']}** — {e['reason']} *(от {e['moderator']}, {e['time'][:10]})*"
        for e in reversed(entries)
    ])
    await ctx.send(embed=mk_embed(f"📋 История наказаний {member.display_name}", desc, C_BLUE))

@bot.command(name="очистить", aliases=["clear", "прочистить"])
@commands.has_permissions(manage_messages=True)
async def clear_cmd(ctx, amount: int = 10):
    """!очистить [кол-во]"""
    await ctx.channel.purge(limit=amount + 1)
    msg = await ctx.send(embed=ok("Очищено", f"Удалено **{amount}** сообщений."))
    await asyncio.sleep(4); await msg.delete()

@bot.command(name="блок", aliases=["lock"])
@commands.has_permissions(manage_channels=True)
async def lock_cmd(ctx, channel: discord.TextChannel = None):
    channel = channel or ctx.channel
    await channel.set_permissions(ctx.guild.default_role, send_messages=False)
    await ctx.send(embed=mk_embed("🔒 Канал заблокирован",
        f"{channel.mention} закрыт для участников.", C_RED))

@bot.command(name="разблок", aliases=["unlock"])
@commands.has_permissions(manage_channels=True)
async def unlock_cmd(ctx, channel: discord.TextChannel = None):
    channel = channel or ctx.channel
    await channel.set_permissions(ctx.guild.default_role, send_messages=True)
    await ctx.send(embed=ok("Канал разблокирован", f"{channel.mention} снова открыт."))

@bot.command(name="медленный", aliases=["slowmode"])
@commands.has_permissions(manage_channels=True)
async def slowmode_cmd(ctx, seconds: str = "0"):
    secs = parse_time(seconds) if not seconds.isdigit() else int(seconds)
    await ctx.channel.edit(slowmode_delay=min(secs, 21600))
    if secs:
        await ctx.send(embed=mk_embed("🐢 Slowmode",
            f"Медленный режим: **{format_time(secs)}**", C_BLUE))
    else:
        await ctx.send(embed=ok("Slowmode отключён"))

@bot.command(name="ник", aliases=["nickname"])
@commands.has_permissions(manage_nicknames=True)
async def nick_cmd(ctx, member: discord.Member, *, nick: str = None):
    old = member.display_name
    await member.edit(nick=nick)
    if nick:
        await ctx.send(embed=ok("Ник изменён", f"`{old}` → `{nick}`"))
    else:
        await ctx.send(embed=ok("Ник сброшен", f"Ник {member.mention} сброшен."))

# ════════════════════════════════════════════
#  🎵 МУЗЫКА
# ════════════════════════════════════════════
try:
    import yt_dlp as youtube_dl
    YDL_AVAILABLE = True
except ImportError:
    YDL_AVAILABLE = False
    print("[WARN] yt-dlp не установлен. Команды музыки недоступны. pip install yt-dlp")

YDL_OPTS = {
    'format': 'bestaudio/best',
    'noplaylist': False,
    'quiet': True,
    'no_warnings': True,
    'default_search': 'ytsearch',
    'source_address': '0.0.0.0',
    'postprocessors': [{
        'key': 'FFmpegExtractAudio',
        'preferredcodec': 'opus',
    }],
}

FFMPEG_OPTS = {
    'before_options': '-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5',
    'options': '-vn'
}

class MusicQueue:
    def __init__(self):
        self.queue = []
        self.current = None
        self.volume = 0.5
        self.loop = False

music_queues: dict[int, MusicQueue] = {}

def get_music_queue(guild_id) -> MusicQueue:
    if guild_id not in music_queues:
        music_queues[guild_id] = MusicQueue()
    return music_queues[guild_id]

async def search_youtube(query: str) -> dict | None:
    """Ищет видео на YouTube и возвращает информацию."""
    if not YDL_AVAILABLE: return None
    try:
        opts = {**YDL_OPTS, 'noplaylist': True}
        search = query if query.startswith("http") else f"ytsearch:{query}"
        with youtube_dl.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(search, download=False)
            if 'entries' in info:
                info = info['entries'][0]
            return info
    except Exception as e:
        print(f"[YTSearch] Ошибка: {e}")
        return None

async def play_next(guild_id, voice_client):
    """Воспроизводит следующий трек в очереди."""
    mq = get_music_queue(guild_id)
    if not mq.queue and not mq.loop:
        mq.current = None
        return
    if mq.loop and mq.current:
        track = mq.current
    else:
        track = mq.queue.pop(0)
        mq.current = track

    try:
        source = discord.PCMVolumeTransformer(
            discord.FFmpegPCMAudio(track['url'], **FFMPEG_OPTS),
            volume=mq.volume
        )
        voice_client.play(
            source,
            after=lambda e: asyncio.run_coroutine_threadsafe(
                play_next(guild_id, voice_client), bot.loop
            )
        )
    except Exception as ex:
        print(f"[Music] Ошибка воспроизведения: {ex}")

@bot.command(name="играть", aliases=["play", "п", "музыка"])
async def play_cmd(ctx, *, query: str):
    """!играть [название/ссылка]"""
    if not YDL_AVAILABLE:
        await ctx.send(embed=err("yt-dlp не установлен", "Установите: `pip install yt-dlp PyNaCl`")); return

    if not ctx.author.voice:
        await ctx.send(embed=err("Вы не в голосовом канале!")); return

    vc = ctx.voice_client
    if not vc:
        vc = await ctx.author.voice.channel.connect()
    elif ctx.author.voice.channel != vc.channel:
        await vc.move_to(ctx.author.voice.channel)

    loading = await ctx.send(embed=mk_embed("🔍 Поиск...", f"Ищу: `{query}`", C_BLUE))

    info = await search_youtube(query)
    if not info:
        await loading.edit(embed=err("Не найдено", f"Ничего не нашлось по запросу `{query}`")); return

    track = {
        'url': info.get('url') or info.get('webpage_url'),
        'title': info.get('title', 'Неизвестно'),
        'duration': info.get('duration', 0),
        'uploader': info.get('uploader', '?'),
        'webpage_url': info.get('webpage_url', ''),
        'thumbnail': info.get('thumbnail', ''),
        'requested_by': str(ctx.author)
    }

    mq = get_music_queue(ctx.guild.id)
    if vc.is_playing() or vc.is_paused():
        mq.queue.append(track)
        pos = len(mq.queue)
        await loading.edit(embed=mk_embed("📥 Добавлено в очередь",
            f"**[{track['title']}]({track['webpage_url']})**\n"
            f"Позиция в очереди: **#{pos}** | Длина: **{format_time(track['duration'])}**\n"
            f"Запросил: {ctx.author.mention}",
            C_PURPLE, thumb=track['thumbnail']))
    else:
        mq.queue.append(track)
        await play_next(ctx.guild.id, vc)
        await loading.edit(embed=mk_embed("🎵 Сейчас играет",
            f"**[{track['title']}]({track['webpage_url']})**\n"
            f"Длина: **{format_time(track['duration'])}** | Загрузил: {track['uploader']}\n"
            f"Запросил: {ctx.author.mention}",
            C_PINK, thumb=track['thumbnail']))

@bot.command(name="пауза", aliases=["pause"])
async def pause_cmd(ctx):
    if ctx.voice_client and ctx.voice_client.is_playing():
        ctx.voice_client.pause()
        await ctx.send(embed=info("⏸️ Пауза", "Музыка приостановлена. `!продолжить` для продолжения."))
    else:
        await ctx.send(embed=err("Ничего не играет"))

@bot.command(name="продолжить", aliases=["resume", "resume_play"])
async def resume_cmd(ctx):
    if ctx.voice_client and ctx.voice_client.is_paused():
        ctx.voice_client.resume()
        await ctx.send(embed=ok("▶️ Продолжение", "Музыка продолжается!"))
    else:
        await ctx.send(embed=err("Музыка не на паузе"))

@bot.command(name="стоп", aliases=["stop", "выйти", "dc"])
async def stop_cmd(ctx):
    if ctx.voice_client:
        mq = get_music_queue(ctx.guild.id)
        mq.queue.clear(); mq.current = None
        await ctx.voice_client.disconnect()
        await ctx.send(embed=ok("⏹️ Остановлено", "Музыка остановлена, бот вышел из канала."))
    else:
        await ctx.send(embed=err("Бот не в голосовом канале"))

@bot.command(name="пропустить", aliases=["skip", "next"])
async def skip_cmd(ctx):
    if ctx.voice_client and ctx.voice_client.is_playing():
        ctx.voice_client.stop()
        await ctx.send(embed=ok("⏭️ Пропущено", "Трек пропущен."))
    else:
        await ctx.send(embed=err("Ничего не играет"))

@bot.command(name="очередь", aliases=["queue", "q"])
async def queue_cmd(ctx):
    mq = get_music_queue(ctx.guild.id)
    if not mq.current and not mq.queue:
        await ctx.send(embed=info("Очередь пуста", "Используй `!играть` для добавления музыки.")); return
    desc = ""
    if mq.current:
        desc += f"**🎵 Сейчас:** [{mq.current['title']}]({mq.current['webpage_url']})\n\n"
    if mq.queue:
        desc += "**Очередь:**\n"
        for i, t in enumerate(mq.queue[:10], 1):
            desc += f"**{i}.** [{t['title']}]({t['webpage_url']}) — *{format_time(t['duration'])}*\n"
        if len(mq.queue) > 10:
            desc += f"\n*...и ещё {len(mq.queue)-10} треков*"
    await ctx.send(embed=mk_embed("🎶 Очередь треков", desc, C_PURPLE))

@bot.command(name="громкость", aliases=["vol", "volume"])
async def volume_cmd(ctx, level: int):
    if not 0 <= level <= 100:
        await ctx.send(embed=err("Диапазон 0–100")); return
    mq = get_music_queue(ctx.guild.id)
    mq.volume = level / 100
    if ctx.voice_client and ctx.voice_client.source:
        ctx.voice_client.source.volume = mq.volume
    await ctx.send(embed=ok("🔊 Громкость", f"Установлена громкость **{level}%**"))

@bot.command(name="сейчас", aliases=["nowplaying", "np"])
async def nowplaying_cmd(ctx):
    mq = get_music_queue(ctx.guild.id)
    if not mq.current:
        await ctx.send(embed=info("Ничего не играет", "Используй `!играть`")); return
    t = mq.current
    await ctx.send(embed=mk_embed("🎵 Сейчас играет",
        f"**[{t['title']}]({t['webpage_url']})**\n"
        f"Длина: **{format_time(t['duration'])}** | Загрузил: {t['uploader']}\n"
        f"Запросил: {t['requested_by']}",
        C_PINK, thumb=t['thumbnail']))

@bot.command(name="перемешать", aliases=["shuffle"])
async def shuffle_cmd(ctx):
    mq = get_music_queue(ctx.guild.id)
    if not mq.queue:
        await ctx.send(embed=err("Очередь пуста")); return
    random.shuffle(mq.queue)
    await ctx.send(embed=ok("🔀 Перемешано", f"Очередь из {len(mq.queue)} треков перемешана!"))

@bot.command(name="петля", aliases=["loop"])
async def loop_cmd(ctx):
    mq = get_music_queue(ctx.guild.id)
    mq.loop = not mq.loop
    status = "включена 🔁" if mq.loop else "выключена"
    await ctx.send(embed=ok(f"Петля {status}"))

# ════════════════════════════════════════════
#  🎉 КОНКУРСЫ (GIVEAWAYS)
# ════════════════════════════════════════════
active_giveaways = {}  # msg_id -> giveaway data

GIVEAWAY_EMOJI = "🎉"

@bot.command(name="конкурс", aliases=["giveaway", "конкурс"])
@commands.has_permissions(manage_guild=True)
async def giveaway_cmd(ctx, duration: str, winners: str = "1", *, prize: str = "Приз"):
    """!конкурс [время] [кол-во победителей] [приз]"""
    secs = parse_time(duration)
    if not secs:
        await ctx.send(embed=err("Неверное время", "Пример: `!конкурс 1д 2 Нитро`")); return
    try:
        win_count = int(winners)
        if win_count < 1: win_count = 1
    except:
        prize = f"{winners} {prize}"
        win_count = 1

    end_time = datetime.utcnow() + timedelta(seconds=secs)
    end_ts = int(time.time()) + secs

    e = mk_embed(f"🎉 КОНКУРС — {prize}",
        f"Нажми {GIVEAWAY_EMOJI} чтобы участвовать!\n\n"
        f"**Приз:** {prize}\n"
        f"**Победителей:** {win_count}\n"
        f"**Заканчивается:** <t:{end_ts}:R> (<t:{end_ts}:F>)\n"
        f"**Организатор:** {ctx.author.mention}",
        C_GOLD,
        footer=f"Заканчивается: {end_time.strftime('%d.%m.%Y %H:%M')} UTC")
    msg = await ctx.send(embed=e)
    await msg.add_reaction(GIVEAWAY_EMOJI)

    active_giveaways[msg.id] = {
        "channel_id": ctx.channel.id,
        "guild_id": ctx.guild.id,
        "prize": prize,
        "winners": win_count,
        "end_time": end_ts,
        "host_id": ctx.author.id,
        "msg_id": msg.id,
        "active": True
    }

    await asyncio.sleep(secs)
    if msg.id in active_giveaways and active_giveaways[msg.id]["active"]:
        await end_giveaway(msg.id)

async def end_giveaway(msg_id: int, reroll: bool = False):
    """Завершает конкурс и выбирает победителей."""
    gw = active_giveaways.get(msg_id)
    if not gw: return

    channel = bot.get_channel(gw["channel_id"])
    if not channel: return

    try: msg = await channel.fetch_message(msg_id)
    except: return

    reaction = discord.utils.get(msg.reactions, emoji=GIVEAWAY_EMOJI)
    if not reaction:
        await channel.send(embed=err("Конкурс завершён", "Никто не участвовал 😢")); return

    users = [u async for u in reaction.users() if not u.bot]
    if not users:
        await channel.send(embed=err("Нет участников", "Никто не нажал на реакцию 😢")); return

    winners_count = min(gw["winners"], len(users))
    winners = random.sample(users, winners_count)
    mentions = " ".join(w.mention for w in winners)

    if not reroll:
        active_giveaways[msg_id]["active"] = False
        e = mk_embed("🎊 Конкурс завершён!",
            f"**Приз:** {gw['prize']}\n**Победители:** {mentions}\n\n🎉 Поздравляем!",
            C_GREEN)
        await msg.edit(embed=mk_embed(f"🎉 КОНКУРС ЗАВЕРШЁН — {gw['prize']}",
            f"**Приз:** {gw['prize']}\n**Победители:** {mentions}\n"
            f"**Завершён:** <t:{int(time.time())}:F>", C_GREEN))
    else:
        e = mk_embed("🔄 Рерол конкурса!",
            f"**Приз:** {gw['prize']}\n**Новые победители:** {mentions}\n🎉 Поздравляем!", C_BLUE)

    await channel.send(embed=e)
    for w in winners:
        try:
            await w.send(embed=mk_embed(
                f"🎉 Вы победили в конкурсе!",
                f"Вы выиграли **{gw['prize']}** на сервере **{bot.get_guild(gw['guild_id'])}**!\n"
                f"Свяжитесь с организатором.", C_GOLD))
        except: pass

@bot.command(name="рерол", aliases=["reroll"])
@commands.has_permissions(manage_guild=True)
async def reroll_cmd(ctx, message_id: int):
    """!рерол [ID сообщения конкурса]"""
    if message_id not in active_giveaways:
        await ctx.send(embed=err("Конкурс не найден", f"ID {message_id} не найден.")); return
    await end_giveaway(message_id, reroll=True)

@bot.command(name="завершить_конкурс", aliases=["endgw"])
@commands.has_permissions(manage_guild=True)
async def endgw_cmd(ctx, message_id: int):
    """!завершить_конкурс [ID сообщения]"""
    if message_id not in active_giveaways:
        await ctx.send(embed=err("Не найден")); return
    await end_giveaway(message_id)
    await ctx.send(embed=ok("Конкурс завершён досрочно"))

@bot.command(name="конкурсы", aliases=["giveaways"])
async def giveaways_cmd(ctx):
    """!конкурсы — активные конкурсы"""
    active = [gw for gw in active_giveaways.values()
              if gw["guild_id"] == ctx.guild.id and gw["active"]]
    if not active:
        await ctx.send(embed=info("Нет активных конкурсов")); return
    desc = "\n".join([
        f"**{gw['prize']}** — <t:{gw['end_time']}:R> | "
        f"[Перейти](https://discord.com/channels/{gw['guild_id']}/{gw['channel_id']}/{gw['msg_id']})"
        for gw in active
    ])
    await ctx.send(embed=mk_embed("🎉 Активные конкурсы", desc, C_GOLD))

# ════════════════════════════════════════════
#  💰 ЭКОНОМИКА
# ════════════════════════════════════════════
@bot.command(name="баланс", aliases=["balance", "бал", "монеты"])
async def balance_cmd(ctx, member: discord.Member = None):
    member = member or ctx.author
    user = get_user(ctx.guild.id, member.id)
    await ctx.send(embed=mk_embed(
        f"💜 Баланс — {member.display_name}",
        f"**{user['balance']:,}** 💜 монет",
        C_GOLD, thumb=member.display_avatar.url))

@bot.command(name="ежедневно", aliases=["daily", "день"])
async def daily_cmd(ctx):
    user = get_user(ctx.guild.id, ctx.author.id)
    now = time.time()
    if now - user["last_daily"] < 86400:
        rem = 86400 - (now - user["last_daily"])
        h, r = divmod(int(rem), 3600); m = r // 60
        await ctx.send(embed=err("Уже получено!", f"Следующая награда через **{h}ч {m}мин**")); return
    amount = random.randint(50, 200)
    streak_bonus = 0
    update_user(ctx.guild.id, ctx.author.id, {
        "balance": user["balance"] + amount + streak_bonus,
        "last_daily": now
    })
    await ctx.send(embed=mk_embed("🎁 Ежедневная награда!",
        f"Вы получили **{amount}** 💜 монет!\n"
        f"Ваш баланс: **{user['balance'] + amount:,}** монет",
        C_GOLD))

@bot.command(name="перевести", aliases=["pay", "дать"])
async def pay_cmd(ctx, member: discord.Member, amount: int):
    if amount <= 0:
        await ctx.send(embed=err("Сумма должна быть > 0")); return
    sender = get_user(ctx.guild.id, ctx.author.id)
    if sender["balance"] < amount:
        await ctx.send(embed=err("Недостаточно монет",
            f"У вас **{sender['balance']}**, нужно **{amount}**")); return
    receiver = get_user(ctx.guild.id, member.id)
    update_user(ctx.guild.id, ctx.author.id, {"balance": sender["balance"] - amount})
    update_user(ctx.guild.id, member.id, {"balance": receiver["balance"] + amount})
    await ctx.send(embed=ok("Перевод выполнен",
        f"{ctx.author.mention} → {member.mention}\nСумма: **{amount:,}** 💜 монет"))

SHOP_ITEMS = {
    "vip":    {"name": "VIP статус",    "price": 1000, "emoji": "👑", "desc": "Особый VIP статус на сервере"},
    "цвет":   {"name": "Цветной ник",   "price": 500,  "emoji": "🎨", "desc": "Получить роль с цветным ником"},
    "буст":   {"name": "XP Boost x2",   "price": 800,  "emoji": "⚡", "desc": "Двойной XP на 7 дней"},
    "казино": {"name": "Казино-пасс",   "price": 300,  "emoji": "🎰", "desc": "Особые бонусы в играх"},
    "музыка": {"name": "DJ-роль",       "price": 600,  "emoji": "🎵", "desc": "Право управлять музыкой"},
}

@bot.command(name="магазин", aliases=["shop"])
async def shop_cmd(ctx):
    desc = "\n".join([
        f"{v['emoji']} **{k}** — {v['name']}: **{v['price']:,}** 💜\n   _{v['desc']}_"
        for k, v in SHOP_ITEMS.items()
    ])
    await ctx.send(embed=mk_embed("🛒 Магазин VioletBot",
        f"{desc}\n\nКуплено через `!купить <название>`", C_PURPLE))

@bot.command(name="купить", aliases=["buy"])
async def buy_cmd(ctx, item: str):
    item = item.lower()
    if item not in SHOP_ITEMS:
        await ctx.send(embed=err("Не найдено", "Такого товара нет. `!магазин` — список.")); return
    user = get_user(ctx.guild.id, ctx.author.id)
    price = SHOP_ITEMS[item]["price"]
    if user["balance"] < price:
        await ctx.send(embed=err("Не хватает монет",
            f"Нужно **{price:,}**, у вас **{user['balance']:,}**")); return
    inv = user.get("inventory", [])
    inv.append(item)
    update_user(ctx.guild.id, ctx.author.id, {"balance": user["balance"] - price, "inventory": inv})
    await ctx.send(embed=ok(
        f"Куплено: {SHOP_ITEMS[item]['emoji']} {SHOP_ITEMS[item]['name']}",
        f"Потрачено **{price:,}** 💜 монет\nОстаток: **{user['balance'] - price:,}** монет"))

@bot.command(name="инвентарь", aliases=["inventory", "инв"])
async def inventory_cmd(ctx, member: discord.Member = None):
    member = member or ctx.author
    user = get_user(ctx.guild.id, member.id)
    inv = user.get("inventory", [])
    if not inv:
        await ctx.send(embed=info("Инвентарь пуст", "Купите что-нибудь в `!магазин`!")); return
    desc = "\n".join([
        f"• {SHOP_ITEMS[i]['emoji']} **{SHOP_ITEMS[i]['name']}**"
        for i in inv if i in SHOP_ITEMS
    ])
    await ctx.send(embed=mk_embed(f"🎒 Инвентарь — {member.display_name}",
        desc or "Пусто", C_LAVENDER, thumb=member.display_avatar.url))

@bot.command(name="топбогачей", aliases=["leaderboard", "топ_монеты", "lb"])
async def lb_cmd(ctx):
    data = load_data()
    gid = str(ctx.guild.id)
    if gid not in data:
        await ctx.send(embed=info("Топ пуст")); return
    users = [(uid, d) for uid, d in data[gid].items() if not uid.startswith("_")]
    sorted_u = sorted(users, key=lambda x: x[1].get("balance", 0), reverse=True)[:10]
    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for i, (uid, udata) in enumerate(sorted_u):
        m = ctx.guild.get_member(int(uid))
        name = m.display_name if m else f"User#{uid[-4:]}"
        prefix = medals[i] if i < 3 else f"**{i+1}.**"
        lines.append(f"{prefix} {name} — **{udata.get('balance', 0):,}** 💜")
    await ctx.send(embed=mk_embed("🏆 Топ богачей", "\n".join(lines), C_GOLD))

# ════════════════════════════════════════════
#  🎮 МИНИ-ИГРЫ
# ════════════════════════════════════════════
@bot.command(name="монетка", aliases=["coinflip", "монета"])
async def coinflip_cmd(ctx, choice: str = "орёл", bet: int = 0):
    choices_ru = {"орёл": "орёл", "решка": "решка", "heads": "орёл", "tails": "решка"}
    choice = choices_ru.get(choice.lower(), "орёл")
    result = random.choice(["орёл", "решка"])
    won = choice == result

    delta = 0
    if bet > 0:
        user = get_user(ctx.guild.id, ctx.author.id)
        if user["balance"] < bet:
            await ctx.send(embed=err("Мало монет")); return
        delta = bet if won else -bet
        update_user(ctx.guild.id, ctx.author.id, {"balance": user["balance"] + delta})
        extra = f"\n{'**+' if won else '**-'}{bet}** 💜 монет"
    else: extra = ""

    await ctx.send(embed=mk_embed(
        f"🪙 Монетка — {'Победа! 🎉' if won else 'Проигрыш 😢'}",
        f"Вы выбрали: **{choice}** | Выпало: **{result}**{extra}",
        C_GREEN if won else C_RED))

@bot.command(name="кубик", aliases=["dice", "дайс"])
async def dice_cmd(ctx, bet: int = 0):
    your = random.randint(1, 6)
    bot_roll = random.randint(1, 6)
    won = your > bot_roll
    tie = your == bot_roll
    delta = 0
    if bet > 0:
        user = get_user(ctx.guild.id, ctx.author.id)
        if user["balance"] < bet:
            await ctx.send(embed=err("Мало монет")); return
        delta = bet if won else (0 if tie else -bet)
        update_user(ctx.guild.id, ctx.author.id, {"balance": user["balance"] + delta})
    status = "Победа! 🎉" if won else ("Ничья 🤝" if tie else "Проигрыш 😢")
    result_str = "" if bet == 0 else (
        f"\n**Ничья** — монеты сохранены" if tie else
        f"\n**{'Выиграно' if won else 'Проиграно'}:** {abs(delta)} 💜"
    )
    await ctx.send(embed=mk_embed(f"🎲 Кубик — {status}",
        f"Вы: **{your}** 🎲 | Бот: **{bot_roll}** 🎲{result_str}",
        C_GREEN if won else (C_BLUE if tie else C_RED)))

SLOTS = ["🍒", "🍋", "🍊", "🍇", "💎", "⭐", "🔔", "🌸"]

@bot.command(name="слоты", aliases=["slots", "казино"])
async def slots_cmd(ctx, bet: int = 50):
    if bet < 10:
        await ctx.send(embed=err("Минимальная ставка 10 монет")); return
    user = get_user(ctx.guild.id, ctx.author.id)
    if user["balance"] < bet:
        await ctx.send(embed=err("Мало монет", f"Нужно {bet}, у вас {user['balance']}")); return

    r = [random.choice(SLOTS) for _ in range(3)]
    if r[0] == r[1] == r[2]:
        mult = 20 if r[0] == "💎" else (10 if r[0] == "⭐" else 5)
        win = bet * mult
        text = f"🎰 **ДЖЕКПОТ!** ×{mult} — **+{win:,}** 💜! 🤑"
        update_user(ctx.guild.id, ctx.author.id, {"balance": user["balance"] + win - bet})
        color = C_GOLD
    elif r[0] == r[1] or r[1] == r[2]:
        win = bet
        text = f"Два одинаковых! **+{win}** 💜 🎊"
        update_user(ctx.guild.id, ctx.author.id, {"balance": user["balance"]})
        color = C_GREEN
    else:
        text = f"Мимо 😢 **-{bet}** 💜"
        update_user(ctx.guild.id, ctx.author.id, {"balance": user["balance"] - bet})
        color = C_RED

    await ctx.send(embed=mk_embed("🎰 Слот-машина",
        f"┃ {r[0]} ┃ {r[1]} ┃ {r[2]} ┃\n\n{text}", color))

@bot.command(name="кнб", aliases=["rps"])
async def rps_cmd(ctx, choice: str):
    ru = {"камень": "🪨", "ножницы": "✂️", "бумага": "📄",
          "к": "🪨", "н": "✂️", "б": "📄",
          "rock": "🪨", "scissors": "✂️", "paper": "📄"}
    c_map = {"🪨": "камень", "✂️": "ножницы", "📄": "бумага"}
    emoji = ru.get(choice.lower())
    if not emoji:
        await ctx.send(embed=err("Выбери: камень, ножницы или бумага")); return
    choices_list = ["🪨", "✂️", "📄"]
    bot_e = random.choice(choices_list)
    wins = {"🪨": "✂️", "✂️": "📄", "📄": "🪨"}
    if emoji == bot_e: result, color = "Ничья 🤝", C_BLUE
    elif wins[emoji] == bot_e: result, color = "Победа! 🎉", C_GREEN
    else: result, color = "Проигрыш 😢", C_RED
    await ctx.send(embed=mk_embed(f"✊ КНБ — {result}",
        f"Вы: {emoji} | Бот: {bot_e}", color))

TRIVIA_Q = [
    {"q": "Какой язык программирования создан Гвидо ван Россумом?", "a": "python"},
    {"q": "Сколько бит в одном байте?", "a": "8"},
    {"q": "Какая планета ближайшая к Солнцу?", "a": "меркурий"},
    {"q": "В каком году основана компания Apple?", "a": "1976"},
    {"q": "Что означает HTML?", "a": "hypertext markup language"},
    {"q": "Сколько сторон у шестиугольника?", "a": "6"},
    {"q": "Столица Франции?", "a": "париж"},
    {"q": "Сколько цветов в радуге?", "a": "7"},
    {"q": "Самая большая планета Солнечной системы?", "a": "юпитер"},
    {"q": "Символ золота в таблице Менделеева?", "a": "au"},
]

active_games = {}

@bot.command(name="викторина", aliases=["trivia", "quiz"])
async def trivia_cmd(ctx):
    if ctx.channel.id in active_games:
        await ctx.send(embed=err("Игра уже идёт!")); return
    q = random.choice(TRIVIA_Q)
    active_games[ctx.channel.id] = q["a"]
    await ctx.send(embed=mk_embed("🧠 Викторина!",
        f"❓ {q['q']}\n\n*Напишите ответ в течение 30 секунд!*", C_PURPLE))
    try:
        msg = await bot.wait_for("message",
            check=lambda m: m.channel == ctx.channel and not m.author.bot, timeout=30)
        if msg.content.lower().strip() == q["a"]:
            reward = random.randint(20, 80)
            user = get_user(ctx.guild.id, msg.author.id)
            update_user(ctx.guild.id, msg.author.id, {"balance": user["balance"] + reward})
            await ctx.send(embed=ok("Правильно! 🎉",
                f"{msg.author.mention} ответил верно и получил **{reward}** 💜 монет!"))
        else:
            await ctx.send(embed=err("Неправильно!", f"Правильный ответ: **{q['a']}**"))
    except asyncio.TimeoutError:
        await ctx.send(embed=err("Время вышло!", f"Ответ: **{q['a']}**"))
    finally:
        active_games.pop(ctx.channel.id, None)

@bot.command(name="угадай", aliases=["guess", "число"])
async def guess_cmd(ctx):
    number = random.randint(1, 100)
    await ctx.send(embed=mk_embed("🔢 Угадай число!",
        "Я загадал число от **1** до **100**. 5 попыток!", C_LAVENDER))
    for attempt in range(5, 0, -1):
        try:
            msg = await bot.wait_for("message",
                check=lambda m: m.channel == ctx.channel and m.author == ctx.author and m.content.isdigit(),
                timeout=30)
            g = int(msg.content)
            if g == number:
                reward = attempt * 25
                user = get_user(ctx.guild.id, ctx.author.id)
                update_user(ctx.guild.id, ctx.author.id, {"balance": user["balance"] + reward})
                await ctx.send(embed=ok("🎉 Угадал!", f"Число **{number}**! +**{reward}** 💜 монет!")); return
            hint = "📈 Больше!" if g < number else "📉 Меньше!"
            if attempt > 1:
                await ctx.send(embed=info(f"{hint} Попыток осталось: {attempt-1}"))
        except asyncio.TimeoutError:
            await ctx.send(embed=err("Время вышло!", f"Число было **{number}**")); return
    await ctx.send(embed=err("Все попытки исчерпаны!", f"Число было **{number}**"))

BALL_ANSWERS = [
    ("Определённо да! ✅", C_GREEN), ("Бесспорно! ✅", C_GREEN),
    ("Без сомнений! ✅", C_GREEN), ("Да, конечно! ✅", C_GREEN),
    ("Скорее всего, да 🟡", C_GOLD), ("Пока непонятно 🟡", C_GOLD),
    ("Не уверен 🟡", C_GOLD), ("Лучше не спрашивай 🔵", C_BLUE),
    ("Мои источники говорят нет ❌", C_RED),
    ("Ответ — нет ❌", C_RED), ("Очень сомнительно ❌", C_RED),
    ("Абсолютно нет ❌", C_RED),
]

@bot.command(name="шар", aliases=["8ball", "магия"])
async def ball_cmd(ctx, *, question: str):
    answer, color = random.choice(BALL_ANSWERS)
    await ctx.send(embed=mk_embed("🎱 Магический шар",
        f"**Вопрос:** {question}\n\n**Ответ:** {answer}", color))

# ════════════════════════════════════════════
#  🎭 РОЛИ
# ════════════════════════════════════════════
@bot.command(name="роль", aliases=["giverole"])
@commands.has_permissions(manage_roles=True)
async def role_cmd(ctx, member: discord.Member, *, role: discord.Role):
    await member.add_roles(role)
    await ctx.send(embed=ok("Роль выдана", f"{member.mention} получил роль **{role.name}** {role.mention}"))

@bot.command(name="снятьроль", aliases=["removerole"])
@commands.has_permissions(manage_roles=True)
async def removerole_cmd(ctx, member: discord.Member, *, role: discord.Role):
    await member.remove_roles(role)
    await ctx.send(embed=ok("Роль снята", f"У {member.mention} забрана роль **{role.name}**"))

@bot.command(name="список_ролей", aliases=["roles", "роли"])
async def rolelist_cmd(ctx):
    roles = [r for r in ctx.guild.roles if r.name != "@everyone"][:25]
    desc = " ".join([r.mention for r in roles])
    await ctx.send(embed=mk_embed("🎭 Роли сервера", desc or "Ролей нет", C_PURPLE))

@bot.command(name="инфо_роль", aliases=["roleinfo"])
async def roleinfo_cmd(ctx, *, role: discord.Role):
    fields = [
        ("🆔 ID", str(role.id), True),
        ("🎨 Цвет", str(role.color), True),
        ("👥 Участников", str(len(role.members)), True),
        ("📅 Создана", role.created_at.strftime("%d.%m.%Y"), True),
        ("📌 Позиция", str(role.position), True),
        ("🔧 Управляема", "Да" if role.managed else "Нет", True),
    ]
    e = mk_embed(f"🎭 Роль: {role.name}", None, role.color.value or C_PURPLE, fields=fields)
    await ctx.send(embed=e)

# ════════════════════════════════════════════
#  ℹ️ ИНФОРМАЦИЯ
# ════════════════════════════════════════════
@bot.command(name="профиль", aliases=["profile", "проф", "карточка"])
async def profile_cmd(ctx, member: discord.Member = None):
    member = member or ctx.author
    user = get_user(ctx.guild.id, member.id)
    joined = member.joined_at.strftime("%d.%m.%Y") if member.joined_at else "?"
    muted = user.get("muted_until", 0)
    muted_str = f"до {datetime.utcfromtimestamp(muted).strftime('%d.%m %H:%M')}" if muted > time.time() else "Нет"
    warns_count = len(user.get("warns", []))
    fields = [
        ("💜 Монеты",   f"{user['balance']:,}", True),
        ("⬆️ Уровень",  str(user["level"]),     True),
        ("✨ XP",        str(user["xp"]),        True),
        ("📅 На сервере", joined,                True),
        ("⚠️ Предупреждений", f"{warns_count}/3", True),
        ("🔇 Мьют",     muted_str,               True),
        ("🎭 Ролей",    str(len(member.roles)-1), True),
        ("🎒 Предметов", str(len(user.get("inventory",[]))), True),
    ]
    e = mk_embed(f"👤 Профиль — {member.display_name}", None, C_LAVENDER, fields=fields,
                 thumb=member.display_avatar.url)
    await ctx.send(embed=e)

@bot.command(name="инфосервер", aliases=["serverinfo", "сервер"])
async def serverinfo_cmd(ctx):
    g = ctx.guild
    fields = [
        ("👑 Владелец", str(g.owner), False),
        ("👥 Участников", str(g.member_count), True),
        ("💬 Каналов",   str(len(g.channels)), True),
        ("🎭 Ролей",     str(len(g.roles)), True),
        ("🤖 Ботов",     str(sum(1 for m in g.members if m.bot)), True),
        ("📅 Создан",    g.created_at.strftime("%d.%m.%Y"), True),
        ("🆔 ID",        str(g.id), True),
        ("🌍 Регион",    str(g.preferred_locale), True),
    ]
    e = mk_embed(f"🌸 {g.name}", None, C_PINK, fields=fields,
                 thumb=g.icon.url if g.icon else None)
    await ctx.send(embed=e)

@bot.command(name="инфоюзер", aliases=["userinfo", "кто"])
async def userinfo_cmd(ctx, member: discord.Member = None):
    member = member or ctx.author
    fields = [
        ("🏷️ Тег",       str(member), True),
        ("🆔 ID",         str(member.id), True),
        ("🤖 Бот",        "Да" if member.bot else "Нет", True),
        ("📅 Аккаунт",   member.created_at.strftime("%d.%m.%Y"), True),
        ("📥 На сервере", member.joined_at.strftime("%d.%m.%Y") if member.joined_at else "?", True),
        ("🎭 Ролей",     str(len(member.roles)-1), True),
        ("💬 Статус",    str(member.status), True),
    ]
    e = mk_embed(f"👤 {member.display_name}", None, C_BLUE, fields=fields,
                 thumb=member.display_avatar.url)
    await ctx.send(embed=e)

@bot.command(name="уровень", aliases=["level", "xp", "ур"])
async def level_cmd(ctx, member: discord.Member = None):
    member = member or ctx.author
    user = get_user(ctx.guild.id, member.id)
    xp = user["xp"]; lvl = user["level"]
    progress = (xp % 100)
    bar = "█" * (progress // 5) + "░" * (20 - progress // 5)
    await ctx.send(embed=mk_embed(f"⬆️ Уровень — {member.display_name}",
        f"**Уровень {lvl}**\n`{bar}` {progress}/100 XP",
        C_PURPLE, thumb=member.display_avatar.url))

@bot.command(name="топуровень", aliases=["toplevel", "ranking"])
async def toplevel_cmd(ctx):
    data = load_data()
    gid = str(ctx.guild.id)
    if gid not in data: await ctx.send(embed=info("Пусто")); return
    users = [(uid, d) for uid, d in data[gid].items() if not uid.startswith("_")]
    sorted_u = sorted(users, key=lambda x: x[1].get("level", 1), reverse=True)[:10]
    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for i, (uid, ud) in enumerate(sorted_u):
        m = ctx.guild.get_member(int(uid))
        name = m.display_name if m else f"User"
        p = medals[i] if i < 3 else f"**{i+1}.**"
        lines.append(f"{p} {name} — Ур.**{ud.get('level',1)}** ({ud.get('xp',0)} XP)")
    await ctx.send(embed=mk_embed("🏆 Топ по уровню", "\n".join(lines), C_LAVENDER))

@bot.command(name="аватар", aliases=["avatar", "ава"])
async def avatar_cmd(ctx, member: discord.Member = None):
    member = member or ctx.author
    e = mk_embed(f"🖼️ Аватар — {member.display_name}", None, C_PURPLE,
                 image=member.display_avatar.with_size(1024).url)
    await ctx.send(embed=e)

@bot.command(name="пинг", aliases=["ping", "задержка"])
async def ping_cmd(ctx):
    await ctx.send(embed=info("🏓 Пинг",
        f"Задержка: **{round(bot.latency * 1000)}мс**"))

@bot.command(name="ботинфо", aliases=["botinfo", "обо мне"])
async def botinfo_cmd(ctx):
    guilds = len(bot.guilds)
    members = sum(g.member_count for g in bot.guilds)
    fields = [
        ("🤖 Версия", "VioletBot v2.0", True),
        ("📚 Библиотека", "discord.py 2.x", True),
        ("🌐 Серверов", str(guilds), True),
        ("👥 Пользователей", str(members), True),
        ("🏓 Пинг", f"{round(bot.latency*1000)}мс", True),
        ("🎨 Автор", "VioletBot Team", True),
    ]
    e = mk_embed("💜 VioletBot", "Мощный Discord бот на Python!", C_PURPLE, fields=fields,
                 thumb=bot.user.display_avatar.url)
    await ctx.send(embed=e)

# ════════════════════════════════════════════
#  ⚙️ НАСТРОЙКИ (для работы с сайтом)
# ════════════════════════════════════════════
@bot.command(name="префикс", aliases=["prefix", "setprefix"])
@commands.has_permissions(administrator=True)
async def prefix_cmd(ctx, new_prefix: str):
    if len(new_prefix) > 3:
        await ctx.send(embed=err("Слишком длинный префикс (макс. 3 символа)")); return
    cfg = load_config()
    cfg.setdefault(str(ctx.guild.id), {})["prefix"] = new_prefix
    save_config(cfg)
    await ctx.send(embed=ok("Префикс изменён", f"Новый префикс: `{new_prefix}`"))

@bot.command(name="установить_лог", aliases=["setmodlog"])
@commands.has_permissions(administrator=True)
async def setmodlog_cmd(ctx, channel: discord.TextChannel):
    cfg = load_config()
    cfg.setdefault(str(ctx.guild.id), {})["modlog_channel"] = str(channel.id)
    save_config(cfg)
    await ctx.send(embed=ok("Лог установлен", f"Канал модерации: {channel.mention}"))

@bot.command(name="установить_приветствие", aliases=["setwelcome"])
@commands.has_permissions(administrator=True)
async def setwelcome_cmd(ctx, channel: discord.TextChannel, *, message: str = None):
    cfg = load_config()
    gcfg = cfg.setdefault(str(ctx.guild.id), {})
    gcfg["welcome_channel"] = str(channel.id)
    gcfg["welcome_enabled"] = True
    if message: gcfg["welcome_message"] = message
    save_config(cfg)
    await ctx.send(embed=ok("Приветствие настроено",
        f"Канал: {channel.mention}\nПеременные: {{mention}} {{name}} {{server}} {{count}}"))

# ════════════════════════════════════════════
#  ⏰ ТАЙМЕРЫ (периодические задачи)
# ════════════════════════════════════════════
@tasks.loop(minutes=1)
async def check_timers():
    """Проверяет истёкшие мьюты."""
    data = load_data()
    now = int(time.time())
    for gid, users in data.items():
        if gid.startswith("_"): continue
        guild = bot.get_guild(int(gid))
        if not guild: continue
        mute_role = discord.utils.get(guild.roles, name="🔇 Muted")
        if not mute_role: continue
        for uid, udata in users.items():
            if uid.startswith("_"): continue
            if udata.get("muted_until", 0) and udata["muted_until"] <= now:
                member = guild.get_member(int(uid))
                if member and mute_role in member.roles:
                    try:
                        await member.remove_roles(mute_role)
                        udata["muted_until"] = 0
                    except: pass
    save_data(data)

# ════════════════════════════════════════════
#  ОБРАБОТКА ОШИБОК
# ════════════════════════════════════════════
@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound): return
    if isinstance(error, commands.MissingPermissions):
        await ctx.send(embed=err("Нет прав", "У вас нет прав для этой команды."))
    elif isinstance(error, commands.MemberNotFound):
        await ctx.send(embed=err("Пользователь не найден", str(error)))
    elif isinstance(error, commands.RoleNotFound):
        await ctx.send(embed=err("Роль не найдена", str(error)))
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(embed=err("Не хватает аргументов",
            f"Пропущен: `{error.param.name}`\nИспользуй `!помощь`"))
    elif isinstance(error, commands.BadArgument):
        await ctx.send(embed=err("Неверный аргумент", str(error)))
    elif isinstance(error, commands.BotMissingPermissions):
        await ctx.send(embed=err("Боту не хватает прав", str(error)))
    else:
        print(f"[ERROR] {type(error).__name__}: {error}")

# ════════════════════════════════════════════
#  ЗАПУСК
# ════════════════════════════════════════════
if __name__ == "__main__":
    print("Запуск VioletBot v2.0...")
    bot.run(TOKEN)
