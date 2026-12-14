import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from zoneinfo import ZoneInfo

import discord
from discord.ext import commands
from dotenv import load_dotenv

from config import hello_variants, save_words
from database import add_voice_time, get_leaderboard, init_db
from light import light
from logger import logger


load_dotenv()


def get_str_env(name: str, required: bool = True) -> str | None:
    value = os.getenv(name)
    if not value:
        if required:
            raise RuntimeError(f"Не задана обязательная str переменная {name}")
        return None
    return value


def get_int_env(name: str, required: bool = True) -> int | None:
    value = os.getenv(name)
    if not value:
        if required:
            raise RuntimeError(f"Не задана обязательная int переменная {name}")
        return None
    try:
        return int(value)
    except ValueError:
        if required:
            raise ValueError(f"Не удалось конвертировать обязательную переменную {name} в целое число")
        logger.error(f"Не удалось конвертировать переменную {name} в целое число")
        return None


@dataclass(frozen=True)
class BotConfig:
    token: str
    prefix: str
    console_channel_id: int
    count_channel_1_id: int
    count_channel_2_id: int
    voice_log_channel_id: int
    ignored_voice_channel_id: int
    role_1_id: int
    role_2_id: int
    target_user_id: int


def load_config() -> BotConfig:
    is_tested = os.getenv("IS_TESTED", "false").lower() == "true"
    token = (
        get_str_env("DISCORD_TOKEN_TEST")
        if is_tested
        else get_str_env("DISCORD_TOKEN")
    )
    prefix = "atest!" if is_tested else "a6!"
    console_channel_id = get_int_env("CONSOLE_CHANNEL_ID", False)
    count_channel_1_id = get_int_env("COUNT_CHANNEL_1_ID", False)
    count_channel_2_id = get_int_env("COUNT_CHANNEL_2_ID", False)
    voice_log_channel_id = (
        get_int_env("CONSOLE_CHANNEL_ID", False)
        if is_tested
        else get_int_env("VOICE_LOG_CHANNEL_ID", False)
    )
    ignored_voice_channel_id = get_int_env("IGNORED_VOICE_CHANNEL_ID", False)
    role_1_id = get_int_env("ROLE_1_ID", False)
    role_2_id = get_int_env("ROLE_2_ID", False)
    target_user_id = get_int_env("TARGET_USER_ID", False)

    return BotConfig(
        token = token,
        prefix = prefix,
        console_channel_id = console_channel_id,
        count_channel_1_id = count_channel_1_id,
        count_channel_2_id = count_channel_2_id,
        voice_log_channel_id = voice_log_channel_id,
        ignored_voice_channel_id = ignored_voice_channel_id,
        role_1_id = role_1_id,
        role_2_id = role_2_id,
        target_user_id = target_user_id,
    )


config = load_config()


intents = discord.Intents.default()
intents.message_content = True
intents.members = True


activity = discord.Game(name="Играет Nebulabrasque")
client = commands.Bot(command_prefix=config.prefix, intents=intents, activity=activity, help_command=None)


GREEN_COLOR = 0x29ff00
RED_COLOR = 0xdb0000
ORANGE_COLOR = 0xdb7200
YELLOW_COLOR = None


voice_sessions = {}

is_paused = False


async def update_stats_channels() -> None:
    """Updates the member count for a role using private voice channels."""
    await client.wait_until_ready()

    while not client.is_closed():
        if is_paused:
            await asyncio.sleep(5)
            continue

        for guild in client.guilds:
            channel1 = guild.get_channel(config.count_channel_1_id)
            channel2 = guild.get_channel(config.count_channel_2_id)
            role1 = guild.get_role(config.role_1_id)
            role2 = guild.get_role(config.role_2_id)

            if channel1 and role1:
                count = len(role1.members)
                new_name = f"Потужных: {count}"

                if channel1.name != new_name:
                    try:
                        await channel1.edit(name=new_name)
                        logger.info("Имя канала 1 было обновлено")
                    except discord.HTTPException as e:
                        logger.warning(f"Имя канала 1 не было обновлено из-за лимита Дискорда ({e})")

            if channel2 and role2:
                count = len(role2.members)
                new_name = f"Гостей: {count}"

                if channel2.name != new_name:
                    try:
                        await channel2.edit(name=new_name)
                        logger.info("Имя канала 2 было обновлено")
                    except discord.HTTPException as e:
                        logger.warning(f"Имя канала 2 не было обновлено из-за лимита Дискорда ({e})")

        await asyncio.sleep(300)


def save_session(user_id: int) -> None:
    session_info = voice_sessions.pop(user_id, None)
    if session_info is None:
        return

    now = datetime.now(timezone.utc)
    if session_info > now:
        logger.error(f"Сессия пользователя {user_id} ({session_info}) не совпадает с настоящим временем ({now})")
        return

    difference = now - session_info
    seconds = int(difference.total_seconds())
    add_voice_time(user_id, seconds)


def format_time(seconds: int) -> str:
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    seconds = seconds % 60

    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"

    return f"{minutes}:{seconds:02d}"


@client.event
async def on_voice_state_update(
        member: discord.Member, before: discord.VoiceState, after: discord.VoiceState
) -> None:
    """Logs members joining and leaving voice channels, excluding the secret channel."""
    # if member.bot:
    #    return

    if is_paused:
        return

    log_channel = member.guild.get_channel(config.voice_log_channel_id)
    if not log_channel:
        return

    is_before_ignoring = before.channel and before.channel.id == config.ignored_voice_channel_id
    is_after_ignoring = after.channel and after.channel.id == config.ignored_voice_channel_id

    if is_before_ignoring and is_after_ignoring:
        return

    if is_before_ignoring and not is_after_ignoring:
        if after.channel:
            text = f":green_circle: **{member.display_name}** зашёл в голосовой канал **{after.channel.name}**"
            await log_channel.send(text)

    elif not is_before_ignoring and is_after_ignoring:
        if before.channel:
            text = f"🔴 **{member.display_name}** вышел из голосового канала **{before.channel.name}**"
            await log_channel.send(text)

    elif before.channel is None and after.channel is not None:
        text = f":green_circle: **{member.display_name}** зашёл в голосовой канал **{after.channel.name}**"
        await log_channel.send(text)
        if member.bot:
            return
        voice_sessions[member.id] = datetime.now(timezone.utc)

    elif before.channel is not None and after.channel is None:
        text = f"🔴 **{member.display_name}** вышел из голосового канала **{before.channel.name}**"
        await log_channel.send(text)
        save_session(member.id)

    elif before.channel != after.channel and before.channel and after.channel:
        text = f"🔁 **{member.display_name}** переместился из **{before.channel.name}** в **{after.channel.name}**"
        await log_channel.send(text)


@client.event
async def on_ready() -> None:
    """Prints a startup notification to the console and runs update_stats_channel() in the background."""
    logger.info(f'Я {client.user.name}, и я поздравляю тебя с победой!')

    await client.tree.sync()
    client.loop.create_task(update_stats_channels())

    channel = client.get_channel(config.console_channel_id)
    if channel:
        embed = discord.Embed(
            title="Бот запущен! (:white_check_mark:)",
            description="Щас буду побеждать, ведь я А6! :alhamdulilah::alhamdulilah::alhamdulilah:",
            color=GREEN_COLOR
        )
        await channel.send(embed=embed)
    else:
        logger.error("Не найден путь к консоли бота, проверьте console_channel_id")

    for guild in client.guilds:
        for channel in guild.voice_channels:
            for member in channel.members:
                if member.bot:
                    continue
                voice_sessions[member.id] = datetime.now(timezone.utc)


@client.event
async def on_message(message: discord.Message) -> None:
    """Starts processing text commands and displays a welcome message."""
    if message.author.bot:
        return

    await client.process_commands(message)

    content_lower = message.content.lower()

    if is_paused:
        return

    if "я прошёл" in content_lower or "я прошел" in content_lower:
        await congratulation(message)
        return

    sorted_variants: list[str] = sorted(hello_variants, key=len, reverse=True)
    matched_variant = None

    for variant in sorted_variants:
        if content_lower.startswith(variant.lower()):
            matched_variant = variant
            break

    if matched_variant:
        if matched_variant in ("ас-саляму алейкум", "السَّلَامُ عَلَيْكُمْ", "ассаляму алейкум"):
            await message.reply(f"Ваалейкум ассалям, {message.author.mention}!")
        else:
            await message.reply(f"{matched_variant.capitalize()}, {message.author.mention}!")


@client.hybrid_command(description="Останавливает бота")
async def stop(ctx: commands.Context) -> None:
    """Shuts down the bot with a console notification if the user has administrator permissions."""
    if not ctx.author.guild_permissions.administrator:
        embed = discord.Embed(
            title="!!! У вас нет права на использование данной команды !!!",
            color=RED_COLOR
        )
        await ctx.reply(embed=embed)
        return

    logger.info("Администратор вызвал экстренное завершение программы!")
    logger.info("Отключение бота...")

    console_channel = client.get_channel(config.console_channel_id)
    if console_channel:
        try:
            embed = discord.Embed(
                title="Бот отключается! (🏮)",
                color=RED_COLOR
            )
            await ctx.reply(embed=embed)
            await console_channel.send(embed=embed)
            logger.info("Доставлено сообщение о отключении!")
            await asyncio.sleep(0.5)
        except Exception as e:
            logger.warning(f"При отправке сообщения получена ошибка ({e})")

    await client.close()


@client.hybrid_command(name="help", aliases=["helps"], description="Показывает весь список команд")
async def send_help(ctx: commands.Context) -> None:
    target_nickname = ctx.guild.get_member(config.target_user_id).display_name
    embed1 = discord.Embed(
        title="Стандартные команды",
        description=(
            "`a6!addhello [слово]` - добавляет слово в список приветствий\n"
            "`a6!help` - выводит список команд\n"
            "`a6!removehello [слово]` - убирает слово из списка приветствий\n"
            "`a6!version` - показывает информацию о версии бота\n"
            f"`a6!light` - показывает график отключения света у {target_nickname}\n"
            "`a6!voicetop` - показывает топ участников по проведённым часам в голосовых каналах\n"
            "`a6!voicestats` - показывает количество проведённого вами времени в голосовых каналах\n"
            "`a6!idcheck [id]` - проверяет не занят ли указан айди\n"
            "`a6!idlist` - выводит список занятых айди\n"
        ),
        color=0x65b5ff
    )
    await ctx.reply(embed=embed1)

    if not ctx.author.guild_permissions.administrator:
        return

    embed2 = discord.Embed(
        title="Команды администратора",
        description=(
            "`a6!pause` - приостанавливает работу бота\n"
            "`a6!continue` - возобновляет работу бота\n"
            "`a6!stop` - экстренная остановка бота\n"
        ),
        color=0xe44b10
    )
    await ctx.channel.send(embed=embed2)


@client.hybrid_command(name="continue", description="Возобновляет работу бота")
async def get_continue(ctx: commands.Context) -> None:
    """Resumes the bot's operation if it is paused"""
    console_channel = client.get_channel(config.console_channel_id)

    global is_paused

    if not ctx.author.guild_permissions.administrator:
        embed = discord.Embed(
            title="!!! У вас нет права на использование данной команды !!!",
            color=RED_COLOR
        )
        await ctx.reply(embed=embed)
        return

    if not is_paused:
        embed = discord.Embed(
            title="**Бот уже работает!** :white_check_mark:",
            color=GREEN_COLOR
        )
        await ctx.reply(embed=embed)
        return

    is_paused = False

    await client.change_presence(status=discord.Status.online, activity=discord.Game(name="Играет Nebulabrasque"))

    if console_channel:
        embed = discord.Embed(
            title="✅ Бот возобновил работу! ✅",
            color=GREEN_COLOR
        )
        await console_channel.send(embed=embed)
    else:
        logger.error("Не найден путь к консоли бота, проверьте CONSOLE_CHANNEL_ID")
    logger.info(f"Бот возобновил работу!")


@client.hybrid_command(
    name="voicestats", description="Показывает статистику вашего времени, проведённого в голосовых каналах"
)
async def voice_stats(ctx: commands.Context) -> None:
    if is_paused:
        return

    user_id = ctx.author.id

    for voice in ctx.guild.voice_channels:
        for member in voice.members:
            save_session(member.id)
            voice_sessions[member.id] = datetime.now(timezone.utc)

    leaderboard = get_leaderboard()
    second = next((item[1] for item in leaderboard if item[0] == user_id), None)
    rank = next((item[2] for item in leaderboard if item[0] == user_id), None)

    if rank is not None and second is not None:
        time = format_time(second)
        embed = discord.Embed(
            title=(
                f":white_check_mark:  {ctx.guild.get_member(user_id).display_name}  :white_check_mark:"
            ),
            description=(
                f"Время проведённое в голосовых каналах: `{time}` **({rank}-е место)**"
            ),
            color=GREEN_COLOR
        )
        await ctx.reply(embed=embed)
    else:
        embed = discord.Embed(
            title=(
                f":red_circle: {ctx.guild.get_member(user_id).display_name}  :red_circle:"
            ),
            description=(
                "Записи **отсутствуют.**"
            ),
            color=RED_COLOR
        )
        await ctx.reply(embed=embed)


@client.hybrid_command(
    name="voicetop",
    aliases=["leaderboard", "leaderboards", "timetop"],
    description="Показывает топ участников по времени, проведённом в голосовых каналах"
)
async def voice_leaderboard(ctx: commands.Context) -> None:
    if is_paused:
        return

    now = datetime.now(timezone.utc)
    for voice in ctx.guild.voice_channels:
        for member in voice.members:
            save_session(member.id)
            voice_sessions[member.id] = now

    unsorted_leaderboard = get_leaderboard()
    leaderboard = [position for position in unsorted_leaderboard if ctx.guild.get_member(position[0]) is not None]
    leaderboard = [
        (user_id, total_seconds, index)
        for index, (user_id, total_seconds, _) in enumerate(leaderboard, start=1)
    ]

    if not leaderboard:
        embed = discord.Embed(
            title=":microphone2:  Топ участников голосовых каналов по часам  :microphone2:",
            description=(
                "Пока-что здесь пусто."
            ),
            color=0xff804f
        )
        await ctx.reply(embed=embed)
        return

    user = ctx.author.id
    top_users = leaderboard[:5]
    text = ""
    rank_str = ""
    for value in top_users:
        user_id = value[0]
        time = format_time(value[1])
        position = value[2]
        text += f"> {position} место - **{ctx.guild.get_member(user_id).display_name}** - `{time}`\n"

    rank = next((value[2] for value in leaderboard if value[0] == user), None)
    if rank is not None:
        rank_str = f"Вы на **{rank}-м** месте."

    embed = discord.Embed(
        title=":microphone2:  Топ участников голосовых каналов по часам  :microphone2:",
        description=(
            f"{text}\n{rank_str}"
        ),
        color=0xff804f
    )
    await ctx.reply(embed=embed)


@client.hybrid_command(
    name="idcheck", aliases=["checkid"], description="Проверяет свободен ли указанный айди"
)
async def check_id(ctx: commands.Context, *, value: str | None = None) -> None:
    if is_paused:
        return

    is_allowed = True
    id_member = None

    if value is not None and len(value.split()) == 1 and value.split()[0].isdigit():
        checked_id = value.split()[0]
    else:
        embed = discord.Embed(
            title="Ошибка",
            description="При выполнении команды **произошла ошибка**.\nНапишите её строго в формате `a6!idcheck [id]`",
            color=0xff0000
        )
        await ctx.reply(embed=embed)
        return

    for member in ctx.guild.members:
        nick = member.display_name
        custom_id = nick.split()[-1].replace("🔒", "")
        if custom_id == checked_id:
            is_allowed = False
            id_member = member
            break

    if is_allowed:
        embed = discord.Embed(
            title="🔒 Айди НЕ занят 🔒",
            description=f"Айди **{checked_id}** на данный момент свободен.",
            color=GREEN_COLOR
        )
        await ctx.reply(embed=embed)
    else:
        embed = discord.Embed(
            title="🔒 Айди ЗАНЯТ 🔒",
            description=f"Айди **{checked_id}** на данный занят участником **{id_member.display_name}**",
            color=RED_COLOR
        )
        await ctx.reply(embed=embed)


@client.hybrid_command(name="idlist", description="Показывает список всех занятых айди в порядке возрастания")
async def id_list(ctx: commands.Context) -> None:
    if is_paused:
        return

    list_id = []

    for member in ctx.guild.members:
        nick = member.display_name
        custom_id = nick.split()[-1].replace("🔒", "")
        if custom_id.isdigit() and custom_id not in list_id:
            list_id.append(custom_id)

    embed = discord.Embed(
        title=":asterisk:  Список занятых айди  :asterisk:",
        description=f"Занятые айди: `{', '.join(sorted(list_id, key=int))}`",
        color=0x6da5e2
    )
    await ctx.reply(embed=embed)


@client.hybrid_command(
    name="light", description=f"Показывает график отключений света на сегодня"
)
async def get_light(ctx: commands.Context) -> None:
    """Retrieves the user's power outage schedule."""
    target_nickname = ctx.guild.get_member(config.target_user_id).display_name
    logger.info("Вызвана команда а6!light")

    now = datetime.now(ZoneInfo("Europe/Kyiv"))
    datetime_str = now.strftime("%H:%M")

    connect, light_intervals_str, light_status = await asyncio.to_thread(light())
    if connect:
        if light_intervals_str is not None:
            if light_status is None:
                embed = discord.Embed(
                    title=f":warning:  График света для {target_nickname}  :warning:",
                    description=(
                        "**Ошибка!** Не удалось определить статус отключения!\n\n"
                        "**График отключений на сегодня:**\n"
                        f"{light_intervals_str}\n\n"
                        f"Сейчас: `{datetime_str}`"
                    ),
                    color=ORANGE_COLOR
                )
                await ctx.reply(embed=embed)

            elif light_status:
                embed = discord.Embed(
                    title=f":white_check_mark:  График света для {target_nickname}  :white_check_mark:",
                    description=(
                        "На данный момент свет **имеица.**\n\n"
                        "**График отключений на сегодня:**\n"
                        f"{light_intervals_str}\n\n"
                        f"Сейчас: `{datetime_str}`"
                    ),
                    color=GREEN_COLOR
                )
                await ctx.reply(embed=embed)
                logger.info("Передано сообщение: Свет имеица.")

            else:
                embed = discord.Embed(
                    title=f":red_circle:  График света для {target_nickname}  :red_circle:",
                    description=(
                        "На данный момент свет **не имеица.**\n\n"
                        "**График отключений на сегодня:**\n"
                        f"{light_intervals_str}\n\n"
                        f"Сейчас: `{datetime_str}`"
                    ),
                    color=RED_COLOR
                )
                await ctx.reply(embed=embed)
                logger.info("Передано сообщение: Свет не имеица.")

        else:
            embed = discord.Embed(
                title=f":white_check_mark:  График света для {target_nickname}  :white_check_mark:",
                description="График отключений на данный момент пуст!",
                color=GREEN_COLOR
            )
            await ctx.reply(embed=embed)

    else:
        embed = discord.Embed(
            title=f":warning:  График света для {target_nickname}  :warning:",
            description=(
                "Произошла непредвиденная ошибка, при попытке выполнения команды!\n"
                "Отчёт записан в лог!"
            ),
            color=ORANGE_COLOR
        )
        await ctx.reply(embed=embed)


@client.hybrid_command(name="addhello", description="Добавляет приветствие в список приветствий")
async def add_hello(ctx: commands.Context, *, hello: str | None = None) -> None:
    """Adds a new greeting to the list of greetings."""
    if is_paused:
        return

    if hello is None:
        embed = discord.Embed(
            title=":warning: Укажите слово, которое хотите вставить! :warning:",
            description="> *Например: a6!addhello ку*",
            color=ORANGE_COLOR
        )
        await ctx.reply(embed=embed)
        return
    new_word = hello.strip().lower()

    if new_word in hello_variants:
        embed = discord.Embed(
            title=f'⚠️ Слово "{new_word}" уже есть в списке приветствий ⚠️',
            color=ORANGE_COLOR
        )
        await ctx.reply(embed=embed)
        return

    hello_variants.append(new_word)
    save_words(hello_variants)

    embed = discord.Embed(
        title=f'ℹ️  Слово "{new_word}" добавлено в список приветствий  ℹ️',
        color=GREEN_COLOR
    )
    await ctx.reply(embed=embed)


@client.hybrid_command(
    name="removehello", aliases=["delhello", "deletehello"], description="Убирает приветствие из списка приветствий"
)
async def remove_hello(ctx: commands.Context, hello: str | None = None) -> None:
    """Removes a greeting from the list of greetings."""
    if is_paused:
        return

    if hello is None:
        embed = discord.Embed(
            title=":warning: Укажите слово, которое хотите убрать! :warning:",
            description="> *Например: a6!removehello йолоп*",
            color=ORANGE_COLOR
        )
        await ctx.reply(embed=embed)
        return
    word = hello.strip().lower()

    if word not in hello_variants:
        embed = discord.Embed(
            title=f'⚠️ Слово "{word}" не находится в списке приветствий ⚠️',
            color=ORANGE_COLOR
        )
        await ctx.reply(embed=embed)
        return

    hello_variants.remove(word)
    save_words(hello_variants)

    embed = discord.Embed(
        title=f'ℹ️  Слово "{word}" удалено из списка приветствий  ℹ️',
        color=RED_COLOR
    )
    await ctx.reply(embed=embed)


@client.hybrid_command(
    name="version", aliases=["versions"], description="Показывает информацию о текущей версии бота"
)
async def version(ctx: commands.Context) -> None:
    """Displays the bot's version and a list of new features added in the latest release in Russian."""
    if is_paused:
        return

    with open("version.json", "r", encoding="utf-8") as file:
        version_text = json.load(file)
    versions = version_text["version"]
    release_date = version_text["release_date"]
    changes = version_text["changes"]

    embed = discord.Embed(
        title="Я А6 и я поздравляю тебя с победой!",
        description=(
            f"Версия бота: {versions}\n"
            f"Выпущена: {release_date}\n\n"
            "Что нового:\n" +
            "\n".join(f"> - {change}" for change in changes)
        ),
        color=0xcae6c7
    )

    await ctx.reply(embed=embed)


async def congratulation(message) -> None:
    await message.reply(
        "Я **А6**, и я поздравляю **тебя** с победой!!! :checkered_flag: :checkered_flag: :checkered_flag: "
    )


@client.hybrid_command(description="Приостанавливает работу бота")
async def pause(ctx: commands.Context) -> None:
    """Pauses most bot interactions until it is resumed."""

    global is_paused

    if is_paused:
        return

    console_channel = client.get_channel(config.console_channel_id)

    if not ctx.author.guild_permissions.administrator:
        embed = discord.Embed(
            title="!!! У вас нет права на использование данной команды !!!",
            color=RED_COLOR
        )
        await ctx.reply(embed=embed)
        return

    if is_paused:
        return

    is_paused = True

    await client.change_presence(
        status=discord.Status.dnd, activity=discord.Game(name="Бот приостановлен")
    )

    if console_channel:
        embed = discord.Embed(
            title=":warning: **Бот был приостановлен** :warning:",
            color=0xdbb800
        )
        await console_channel.send(embed=embed)
    else:
        logger.error("Не найден путь к консоли бота, проверьте CONSOLE_CHANNEL_ID")
    logger.info(f"Бот приостановлен игроком {ctx.author}!")


async def main() -> None:
    async with client:
        try:
            init_db()
            await client.start(config.token)
        except (KeyboardInterrupt, asyncio.CancelledError):
            logger.info("Отключение бота...")

            for guild in client.guilds:
                for channel in guild.voice_channels:
                    for member in channel.members:
                        save_session(member.id)

            console_channel = client.get_channel(config.console_channel_id)
            if console_channel:
                try:
                    embed = discord.Embed(
                        title="Бот отключается! (🏮)",
                        color=RED_COLOR
                    )
                    await console_channel.send(embed=embed)
                    logger.info("Доставлено сообщение о отключении!")
                    await asyncio.sleep(0.5)
                except Exception as e:
                    logger.warning(f"При отправке сообщения получена ошибка ({e})")

            raise


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Бот отключен!")