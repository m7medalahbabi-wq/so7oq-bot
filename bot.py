"""
[context: Discord Bot, Python 3.10+, discord.py 2.x, Windows/Linux]
# lang: Python | file: bot.py | runtime: discord.py 2.x | target: Discord API v10
# ULTRA Server Manager v3 — Full Build, Tickets, Levels, Stats, Protection, Logs
"""

import discord
from discord.ext import commands, tasks
from discord import app_commands
import json, os, asyncio, random, math, re
from datetime import datetime, timedelta, timezone

# ══════════════════════════════════════════════
#  CONFIG
# ══════════════════════════════════════════════
TOKEN  = os.environ.get("DISCORD_TOKEN", "YOUR_BOT_TOKEN_HERE")
PREFIX = "!"

intents = discord.Intents.all()
bot     = commands.Bot(command_prefix=PREFIX, intents=intents)
tree    = bot.tree

# ══════════════════════════════════════════════
#  DATABASE
# ══════════════════════════════════════════════
def load(p): return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
def save(p, d): json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

warns_db    = load("warns.json")
logs_db     = load("logs.json")
settings_db = load("settings.json")
levels_db   = load("levels.json")
tickets_db  = load("tickets.json")

# ══════════════════════════════════════════════
#  XP / LEVELS
# ══════════════════════════════════════════════
XP_PER_MSG  = (15, 40)
XP_COOLDOWN = 60
xp_cd       = {}

def xp_for_level(lvl):  return math.floor(100 * (lvl ** 1.5))
def get_level(xp):
    lvl = 0
    while xp >= xp_for_level(lvl + 1):
        xp -= xp_for_level(lvl + 1); lvl += 1
    return lvl, xp

LEVEL_ROLES = {
    1:"🌱 مبتدئ", 3:"🐣 طالع", 5:"⭐ نشيط", 8:"💪 مجتهد",
    10:"🔥 متحمس", 13:"🎯 ملتزم", 15:"💫 متقدم", 18:"🧠 ذكي",
    20:"🏅 محترف", 25:"🦅 شامخ", 30:"💎 خبير", 35:"⚡ قوي",
    40:"🌟 نجم", 45:"🔱 سيد", 50:"👑 أسطورة",
    60:"🌌 خارق", 75:"🏆 بطل الأبطال", 100:"☄️ إله السيرفر",
}

async def check_levelup(guild, member, old_xp, new_xp):
    old_lvl, _ = get_level(old_xp)
    new_lvl, _ = get_level(new_xp)
    if new_lvl <= old_lvl: return
    rname = None
    for t in sorted(LEVEL_ROLES.keys(), reverse=True):
        if new_lvl >= t: rname = LEVEL_ROLES[t]; break
    if rname:
        nr = discord.utils.get(guild.roles, name=rname)
        if nr and nr not in member.roles:
            old_rs = [discord.utils.get(guild.roles, name=n) for n in LEVEL_ROLES.values()]
            await member.remove_roles(*[r for r in old_rs if r and r in member.roles])
            await member.add_roles(nr, reason=f"مستوى {new_lvl}")
    gid = str(guild.id)
    lvl_ch_id = settings_db.get(gid, {}).get("level_channel")
    if lvl_ch_id:
        ch = guild.get_channel(int(lvl_ch_id))
        if ch:
            e = discord.Embed(title="🎉 ترقية مستوى!",
                description=f"{member.mention} وصل للمستوى **{new_lvl}** {rname or ''}",
                color=discord.Color.gold())
            e.set_thumbnail(url=member.display_avatar.url)
            await ch.send(embed=e)

# ══════════════════════════════════════════════
#  LOG
# ══════════════════════════════════════════════
async def log_action(guild, action, moderator, target, reason="—"):
    gid = str(guild.id)
    if gid not in logs_db: logs_db[gid] = []
    logs_db[gid].append({
        "action": action, "moderator": str(moderator),
        "mod_id": str(getattr(moderator,"id","sys")),
        "target": str(target), "target_id": str(getattr(target,"id","?")),
        "reason": reason, "ts": datetime.now(timezone.utc).isoformat()
    })
    save("logs.json", logs_db)
    lid = settings_db.get(gid, {}).get("log_channel")
    ch  = None
    if lid:
        ch = guild.get_channel(int(lid))
    # لو ما لقى الشانيل بالـ ID، يبحث بالاسم
    if not ch:
        for kw in ["سجل-الأكشنات", "سجل", "log"]:
            ch = discord.utils.find(lambda c: kw in c.name.lower(), guild.text_channels)
            if ch:
                settings_db.setdefault(gid,{})["log_channel"] = str(ch.id)
                save("settings.json", settings_db)
                break
    if ch:
            e = discord.Embed(title=f"📋 {action}", color=0xFFA500,
                              timestamp=datetime.now(timezone.utc))
            e.add_field(name="👮 المشرف", value=str(moderator), inline=True)
            e.add_field(name="🎯 الهدف",  value=str(target),    inline=True)
            e.add_field(name="📝 السبب",  value=reason,          inline=False)
            await ch.send(embed=e)

# ══════════════════════════════════════════════
#  PROTECTION — 25+ نظام حماية
# ══════════════════════════════════════════════

# ─── Trackers ───────────────────────────────
msg_tracker       = {}   # spam
join_tracker      = {}   # raid
mention_tracker   = {}   # mention spam
emoji_tracker     = {}   # emoji flood
caps_tracker      = {}   # caps lock spam
dup_tracker       = {}   # duplicate messages
attach_tracker    = {}   # attachment flood
reaction_tracker  = {}   # fast reactions
embed_tracker     = {}   # embed flood
pin_tracker       = {}   # pin flood
thread_tracker    = {}   # thread flood
nick_tracker      = {}   # nickname spam
voice_tracker     = {}   # voice join flood
ban_tracker       = {}   # mass ban detection
kick_tracker      = {}   # mass kick detection
role_del_tracker  = {}   # role nuke
ch_del_tracker    = {}   # channel nuke
role_give_tracker = {}   # permission escalation
anon_join_tracker = {}   # anonymous coordinated joins
lockdown_mode     = {}   # guild lockdown state
trusted_ids: set  = set()  # owner + co-owners immune

# ─── OWNER IDS — أحط IDك هنا عشان ما تنلقطك الحماية ─
OWNER_IDS: set = {
    899031240252989460,   # الأونر الأول
    1091152675019698318,  # الأونر الثاني
}

# رتب محصّنة من الحماية تلقائياً
IMMUNE_ROLE_NAMES = [
    "مؤسس", "founder",
    "مالك", "owner",
    "إدارة عليا", "الادارة العليا", "اداره عليا",
    "co-owner", "coowner", "co owner",
    "head admin", "chief",
]

def is_immune(member: discord.Member) -> bool:
    """هل العضو محصّن؟ (أونر السيرفر، أو عنده رتبة عليا، أو في OWNER_IDS)"""
    if member.id in OWNER_IDS: return True
    if member.guild.owner_id == member.id: return True
    for role in member.roles:
        rname = role.name.lower().strip()
        if any(immune in rname for immune in IMMUNE_ROLE_NAMES):
            return True
    return False

def is_admin_authorized(member: discord.Member) -> bool:
    """هل مسموح له يستخدم أوامر الإدارة؟ فقط المالك والإدارة العليا والمؤسس"""
    return is_immune(member)

async def admin_check(interaction: discord.Interaction) -> bool:
    """تشيك سريع للأوامر الإدارية — يرفض أي أحد ما عنده صلاحية"""
    if is_admin_authorized(interaction.user):
        return True
    await interaction.response.send_message(
        "🚫 هذا الأمر للإدارة العليا والمالك والمؤسس فقط!", ephemeral=True)
    return False

# ─── Bad Words ───────────────────────────────
BAD_WORDS = [
    "nigger","nigga","faggot","كسم","كس امك","أمك","شرموطة",
    "منيوك","زبي","طيزك","عاهرة","كلب","حيوان","خنزير"
]

# ─── Token Grabber / Phishing Domains ────────
GRABBER_DOMAINS = [
    # IP loggers
    "grabify","iplogger","blasze","leakedinformation","ipgrabber",
    "yip.su","2no.co","iplis.ru","ps3cfw.com",
    # fake Discord
    "dlscord","disсord","discørd","disсоrd","dіscord",
    "discord-gift","discord-nitro","free-nitro","nitro-gift",
    "steamcommunity.ru","steaIcommunity","disboard.org.ru",
    # webhook abuse
    "webhook.site","canarytokens","ngrok.io","serveo.net",
    # common phishing patterns
    "free-robux","free-vbucks","claimnitro","getnitro",
    "discordapp.gift","discordapp.com","discordnitro.com",
]

# ─── Dangerous Extensions ────────────────────
DANGER_EXT = [
    ".exe",".bat",".cmd",".ps1",".vbs",".scr",
    ".pif",".com",".jar",".msi",".dll",".sh",
    ".hta",".reg",".lnk",".iso",".img",".apk"
]

# ─── Anonymous / Hacktivist Signatures ───────
ANON_PATTERNS = [
    r"anonymous", r"we are legion", r"we do not forgive", r"we do not forget",
    r"expect us", r"opleak", r"ophack", r"opsec", r"anon\s?ops",
    r"#op[a-z]+", r"pastebin\.com", r"raidforums", r"breachforums",
    r"nulled\.to", r"cracked\.io", r"leakbase",
    r"dox(x)?ing", r"dox(x)?ed", r"your ip", r"your location",
    r"swat(t)?ing", r"swat(t)?ed", r"calling the cops on",
    r"gonna raid", r"raid incoming", r"raid started",
]


# ─── Helper: punish ──────────────────────────
async def punish(guild, member, action="timeout", duration=10, reason="حماية تلقائية"):
    if member and is_immune(member): return   # محصّن — مالك/مؤسس/إدارة عليا
    try:
        if action == "timeout":
            await member.timeout(timedelta(minutes=duration), reason=reason)
        elif action == "kick":
            await member.kick(reason=reason)
        elif action == "ban":
            await member.ban(reason=reason, delete_message_days=1)
    except: pass
    await log_action(guild, f"🛡️ {action.upper()}", bot.user, member, reason)


# ─── Helper: lockdown guild ──────────────────
async def lockdown_guild(guild, reason="تهديد أمني"):
    """يقفّل كل الشانيلات العامة ويرسل تنبيه"""
    gid = str(guild.id)
    if lockdown_mode.get(gid): return   # مقفّل بالفعل
    lockdown_mode[gid] = True
    locked = 0
    for ch in guild.text_channels:
        try:
            overwrite = ch.overwrites_for(guild.default_role)
            overwrite.send_messages = False
            await ch.set_permissions(guild.default_role, overwrite=overwrite, reason=f"🔒 لوك داون — {reason}")
            locked += 1
        except: pass
    log_ch = discord.utils.find(lambda c: "سجل" in c.name or "log" in c.name.lower(), guild.text_channels)
    if log_ch:
        e = discord.Embed(
            title="🔒 LOCKDOWN — السيرفر مقفّل",
            description=f"**السبب:** {reason}\n**شانيلات مقفّلة:** {locked}\nاستخدم `/unlock_server` لفتح القفل.",
            color=0xFF0000, timestamp=datetime.now(timezone.utc))
        await log_ch.send(embed=e)
    await log_action(guild, "🔒 LOCKDOWN", bot.user, None, reason)


# ─── Helper: unlock guild ────────────────────
async def unlock_guild(guild):
    gid = str(guild.id)
    lockdown_mode[gid] = False
    for ch in guild.text_channels:
        try:
            overwrite = ch.overwrites_for(guild.default_role)
            overwrite.send_messages = None   # reset to default
            await ch.set_permissions(guild.default_role, overwrite=overwrite, reason="🔓 رُفع اللوك داون")
        except: pass
    log_ch = discord.utils.find(lambda c: "سجل" in c.name or "log" in c.name.lower(), guild.text_channels)
    if log_ch:
        e = discord.Embed(title="🔓 Lockdown رُفع", description="السيرفر عاد للعمل الطبيعي ✅",
            color=0x00FF00, timestamp=datetime.now(timezone.utc))
        await log_ch.send(embed=e)

@bot.event
async def on_message(message):
    if message.author.bot or not message.guild: return
    gid, uid  = str(message.guild.id), str(message.author.id)
    s         = settings_db.get(gid, {})
    now       = datetime.now(timezone.utc).timestamp()
    content   = message.content or ""
    member    = message.author
    is_mod    = member.guild_permissions.manage_messages

    # ════════════════════════════════════
    # 1. WEBHOOK SPAM — احذف كل ويبهوك
    # ════════════════════════════════════
    if message.webhook_id and s.get("anti_webhook", True):
        try: await message.delete()
        except: pass
        await log_action(message.guild, "🚫 ويبهوك محذوف", bot.user, message.channel)
        return

    # ════════════════════════════════════
    # 2. MESSAGE SPAM — 5 رسائل / 5 ثواني
    # ════════════════════════════════════
    if s.get("anti_spam", True):
        msg_tracker.setdefault(gid,{}).setdefault(uid,[])
        msg_tracker[gid][uid] = [t for t in msg_tracker[gid][uid] if now-t < 5]
        msg_tracker[gid][uid].append(now)
        if len(msg_tracker[gid][uid]) > s.get("spam_limit", 5):
            try: await message.delete()
            except: pass
            await punish(message.guild, member, "timeout", 10, "سبام رسائل")
            try: await message.channel.send(f"⚠️ {member.mention} تايم اوت 10د (سبام)", delete_after=5)
            except: pass

    # ════════════════════════════════════
    # 3. MENTION SPAM — 4+ منشنات برسالة
    # ════════════════════════════════════
    if len(message.mentions) >= 4 and not is_mod:
        try: await message.delete()
        except: pass
        await punish(message.guild, member, "timeout", 30, "منشن سبام")
        try: await message.channel.send(f"🔕 {member.mention} تايم اوت 30د (منشن سبام)", delete_after=5)
        except: pass
        return

    # ════════════════════════════════════
    # 4. @EVERYONE / @HERE SPAM
    # ════════════════════════════════════
    if (message.mention_everyone) and not member.guild_permissions.mention_everyone:
        try: await message.delete()
        except: pass
        await punish(message.guild, member, "timeout", 60, "everyone mention غير مصرّح")
        try: await message.channel.send(f"🚫 {member.mention} ما عندك صلاحية @everyone", delete_after=5)
        except: pass
        return

    # ════════════════════════════════════
    # 5. EMOJI FLOOD — 15+ إيموجي
    # ════════════════════════════════════
    emoji_count = len(re.findall(r'<a?:\w+:\d+>|[\U00010000-\U0010ffff]', content))
    if emoji_count > 15 and not is_mod:
        try: await message.delete()
        except: pass
        emoji_tracker.setdefault(gid,{}).setdefault(uid,0)
        emoji_tracker[gid][uid] += 1
        if emoji_tracker[gid][uid] >= 3:
            await punish(message.guild, member, "timeout", 15, "إيموجي فلود")
            emoji_tracker[gid][uid] = 0
        return

    # ════════════════════════════════════
    # 6. CAPS LOCK SPAM — 70%+ كابس
    # ════════════════════════════════════
    letters = [c for c in content if c.isalpha()]
    if len(letters) > 15 and sum(1 for c in letters if c.isupper()) / len(letters) > 0.7 and not is_mod:
        try: await message.delete()
        except: pass
        caps_tracker.setdefault(gid,{}).setdefault(uid,0)
        caps_tracker[gid][uid] += 1
        if caps_tracker[gid][uid] >= 4:
            await punish(message.guild, member, "timeout", 5, "كابس لوك سبام")
            caps_tracker[gid][uid] = 0
        try: await message.channel.send(f"🔡 {member.mention} لا تكتب بالكابس!", delete_after=3)
        except: pass
        return

    # ════════════════════════════════════
    # 7. REPEATED CHARS — aaaaaaaa 20+
    # ════════════════════════════════════
    if re.search(r'(.)\1{19,}', content) and not is_mod:
        try: await message.delete()
        except: pass
        return

    # ════════════════════════════════════
    # 8. DUPLICATE MESSAGES — نفس الرسالة 3×
    # ════════════════════════════════════
    if content and not is_mod:
        dup_tracker.setdefault(gid,{}).setdefault(uid,[])
        dup_tracker[gid][uid] = [m for m in dup_tracker[gid][uid] if now - m[1] < 30]
        dup_tracker[gid][uid].append((content.strip().lower(), now))
        same = sum(1 for m in dup_tracker[gid][uid] if m[0] == content.strip().lower())
        if same >= 3:
            try: await message.delete()
            except: pass
            await punish(message.guild, member, "timeout", 10, "رسائل مكررة")
            dup_tracker[gid][uid] = []
            return

    # ════════════════════════════════════
    # 9. ANTI LINKS — روابط عامة
    # ════════════════════════════════════
    if s.get("anti_links", False) and not is_mod:
        if re.search(r'https?://\S+', content, re.I):
            try: await message.delete()
            except: pass
            try: await message.channel.send(f"🔗 {member.mention} الروابط ممنوعة!", delete_after=3)
            except: pass
            return

    # ════════════════════════════════════
    # 10. DISCORD INVITE LINKS
    # ════════════════════════════════════
    if s.get("anti_invites", True) and not is_mod:
        if re.search(r'discord\.(gg|com/invite)/\S+', content, re.I):
            try: await message.delete()
            except: pass
            await punish(message.guild, member, "timeout", 20, "إعلان سيرفر")
            try: await message.channel.send(f"📨 {member.mention} ممنوع مشاركة دعوات سيرفرات!", delete_after=5)
            except: pass
            return

    # ════════════════════════════════════
    # 11. TOKEN GRABBER / IP LOGGER LINKS
    # ════════════════════════════════════
    for domain in GRABBER_DOMAINS:
        if domain.lower() in content.lower():
            try: await message.delete()
            except: pass
            await punish(message.guild, member, "ban", reason=f"رابط token grabber: {domain}")
            try: await message.channel.send(f"🚨 {member.mention} باند فوري — رابط مشبوه/token grabber!", delete_after=10)
            except: pass
            await log_action(message.guild, "☠️ TOKEN GRABBER", bot.user, member, f"domain: {domain}")
            return

    # ════════════════════════════════════
    # 12. DANGEROUS FILE ATTACHMENTS
    # ════════════════════════════════════
    for att in message.attachments:
        if any(att.filename.lower().endswith(ext) for ext in DANGER_EXT):
            try: await message.delete()
            except: pass
            await punish(message.guild, member, "timeout", 60, f"ملف خطير: {att.filename}")
            try: await message.channel.send(f"☣️ {member.mention} ملف خطير محذوف! ({att.filename})", delete_after=10)
            except: pass
            await log_action(message.guild, "☣️ ملف خطير", bot.user, member, att.filename)
            return

    # ════════════════════════════════════
    # 13. ATTACHMENT FLOOD — 5 ملفات/30ث
    # ════════════════════════════════════
    if message.attachments and not is_mod:
        attach_tracker.setdefault(gid,{}).setdefault(uid,[])
        attach_tracker[gid][uid] = [t for t in attach_tracker[gid][uid] if now-t < 30]
        attach_tracker[gid][uid].append(now)
        if len(attach_tracker[gid][uid]) > 5:
            try: await message.delete()
            except: pass
            await punish(message.guild, member, "timeout", 15, "فلود ملفات")
            return

    # ════════════════════════════════════
    # 14. BAD WORDS FILTER
    # ════════════════════════════════════
    if s.get("anti_badwords", True) and not is_mod:
        content_lower = content.lower()
        for word in BAD_WORDS:
            if word in content_lower:
                try: await message.delete()
                except: pass
                await punish(message.guild, member, "timeout", 10, f"كلمة محظورة: {word}")
                try: await message.channel.send(f"🤐 {member.mention} تايم اوت — كلام غير لائق!", delete_after=5)
                except: pass
                await log_action(message.guild, "🤐 كلمة محظورة", bot.user, member, word)
                return

    # ════════════════════════════════════
    # 15. ZALGO TEXT (تشويش نص)
    # ════════════════════════════════════
    if re.search(r'[̀-ͯ҉]{3,}', content) and not is_mod:
        try: await message.delete()
        except: pass
        return

    # ════════════════════════════════════
    # 16. MASS LINE BREAKS / FORMATTING SPAM
    # ════════════════════════════════════
    if content.count('\n') > 20 and not is_mod:
        try: await message.delete()
        except: pass
        return

    # ════════════════════════════════════
    # 26. ANONYMOUS / HACKTIVIST DETECTION
    # ════════════════════════════════════
    if not is_immune(member):
        content_low = content.lower()
        for pattern in ANON_PATTERNS:
            if re.search(pattern, content_low, re.I):
                try: await message.delete()
                except: pass
                await punish(message.guild, member, "ban", reason=f"🎭 Anonymous/Hacktivist pattern: {pattern}")
                await log_action(message.guild, "🎭 ANON DETECTED", bot.user, member,
                                 f"pattern: {pattern}\nرسالة: {content[:100]}")
                log_ch = discord.utils.find(lambda c: "سجل" in c.name or "log" in c.name.lower(),
                                            message.guild.text_channels)
                if log_ch:
                    e = discord.Embed(
                        title="🎭 تحذير — نشاط Anonymous!",
                        description=f"{member.mention} أُبعد بسبب نشاط مشبوه يشبه Anonymous/Hacktivists\n"
                                    f"**Pattern:** `{pattern}`",
                        color=0xFF0000, timestamp=datetime.now(timezone.utc))
                    await log_ch.send(embed=e)
                return

    # ════════════════════════════════════
    # 27. COORDINATED RAID DETECTION (نفس الرسالة من عدة أشخاص)
    # ════════════════════════════════════
    if content and len(content) > 10 and not is_mod:
        gid_msgs = msg_tracker.setdefault("raid_content", {}).setdefault(gid, {})
        gid_msgs[content.strip().lower()] = gid_msgs.get(content.strip().lower(), 0) + 1
        if gid_msgs[content.strip().lower()] >= 5:
            # 5 أشخاص مختلفين نفس الرسالة = coordinated raid
            gid_msgs[content.strip().lower()] = 0
            await lockdown_guild(message.guild, "Coordinated Raid — نفس الرسالة من 5+ أشخاص")

    # ════════════════════════════════════
    # 28. LEET SPEAK / UNICODE SPOOF (𝓭𝓲𝓼𝓬𝓸𝓻𝓭)
    # ════════════════════════════════════
    unicode_confusables = sum(1 for c in content if ord(c) > 0x2000 and ord(c) < 0x2BFF)
    if unicode_confusables > 10 and not is_mod:
        try: await message.delete()
        except: pass
        await punish(message.guild, member, "timeout", 10, "Unicode Spoof / Leet Speak")
        return

    # ════════════════════════════════════
    # 29. MASS EMBED / BOT COMMAND SPAM
    # ════════════════════════════════════
    if content.startswith(('!','?','.','$','%','/')) and not is_mod:
        embed_tracker.setdefault(gid,{}).setdefault(uid,[])
        embed_tracker[gid][uid] = [t for t in embed_tracker[gid][uid] if now-t < 10]
        embed_tracker[gid][uid].append(now)
        if len(embed_tracker[gid][uid]) > 8:
            await punish(message.guild, member, "timeout", 5, "command spam")
            embed_tracker[gid][uid] = []

    # ════════════════════════════════════
    # XP SYSTEM (بعد الفحوصات)
    # ════════════════════════════════════
    if s.get("levels_enabled", True):
        cd = xp_cd.setdefault(gid, {})
        if now - cd.get(uid, 0) >= XP_COOLDOWN:
            cd[uid] = now
            if gid not in levels_db: levels_db[gid] = {}
            if uid not in levels_db[gid]: levels_db[gid][uid] = 0
            old = levels_db[gid][uid]
            levels_db[gid][uid] += random.randint(*XP_PER_MSG)
            save("levels.json", levels_db)
            await check_levelup(message.guild, message.author, old, levels_db[gid][uid])

    await bot.process_commands(message)

@bot.event
async def on_member_join(member):
    gid = str(member.guild.id)
    s   = settings_db.get(gid, {})
    now = datetime.now(timezone.utc).timestamp()

    join_tracker.setdefault(gid, [])
    join_tracker[gid] = [t for t in join_tracker[gid] if now-t < 10]
    join_tracker[gid].append(now)
    if len(join_tracker[gid]) > s.get("raid_limit", 5) and s.get("anti_raid", True):
        try: await member.kick(reason="حماية ريد")
        except: pass
        await log_action(member.guild,"🛡️ كيك ريد",bot.user,member,"انضمام جماعي")
        # لو الريد كبير → لوك داون تلقائي
        if len(join_tracker[gid]) > 15:
            await lockdown_guild(member.guild, f"Raid Attack — {len(join_tracker[gid])} join في 10 ثواني")
        return

    age = (datetime.now(timezone.utc) - member.created_at).days
    if age < 7 and s.get("anti_new_accounts", True) and member.id not in OWNER_IDS:
        # أعطيه رتبة زائر بدل الكيك — يقدر يشوف بس ما يتكلم
        visitor_r = discord.utils.find(
            lambda ro: any(kw in ro.name.lower() for kw in ["زائر","visitor","guest","زوار"]),
            member.guild.roles
        )
        if visitor_r:
            try: await member.add_roles(visitor_r, reason=f"حساب جديد ({age}d) — رتبة زائر مؤقتة")
            except: pass
        await log_action(member.guild,"⚠️ حساب جديد",bot.user,member,f"{age} أيام — أُعطي رتبة زائر")
        return

    # ════════════════════════════════════
    # 30. ANONYMOUS NAME PATTERNS ON JOIN
    # ════════════════════════════════════
    anon_name_patterns = ["anon","anonymous","legion","expectus","we_are","hack","0day","pwner","r00t","xploit"]
    name_lower = member.name.lower()
    if any(p in name_lower for p in anon_name_patterns):
        log_ch = discord.utils.find(lambda c: "سجل" in c.name or "log" in c.name.lower(), member.guild.text_channels)
        if log_ch:
            e = discord.Embed(title="🎭 تحذير — اسم مشبوه!",
                description=f"{member.mention} (`{member.name}`) دخل — اسمه يشبه Anonymous/Hacker\nID: `{member.id}`",
                color=0xFF8C00, timestamp=datetime.now(timezone.utc))
            await log_ch.send(embed=e)
        await log_action(member.guild, "🎭 SUSPICIOUS JOIN", bot.user, member, f"اسم مشبوه: {member.name}")

    wc = s.get("welcome_channel")
    wch = None
    if wc:
        wch = member.guild.get_channel(int(wc))
    if not wch:
        for kw in ["ترحيب", "welcome"]:
            wch = discord.utils.find(lambda c: kw in c.name.lower(), member.guild.text_channels)
            if wch:
                s["welcome_channel"] = str(wch.id); save("settings.json", settings_db)
                break
    if wch:
        e = discord.Embed(
            title=f"👋 أهلاً {member.display_name}!",
            description=f"مرحباً في **{member.guild.name}** 🎉\nأنت العضو رقم **{member.guild.member_count}**\nاقرأ القوانين وتمتع! 🌟",
            color=discord.Color.green(), timestamp=datetime.now(timezone.utc))
        e.set_thumbnail(url=member.display_avatar.url)
        await wch.send(embed=e)

    ar = s.get("auto_role")
    if ar:
        r = member.guild.get_role(int(ar))
        if r:
            try: await member.add_roles(r, reason="رتبة تلقائية")
            except: pass
    else:
        # لو ما في auto_role محدد → دور رتبة زائر تلقائياً
        visitor_r = discord.utils.find(
            lambda ro: any(kw in ro.name.lower() for kw in ["زائر", "visitor", "guest", "زوار"]),
            member.guild.roles
        )
        if visitor_r:
            try: await member.add_roles(visitor_r, reason="رتبة زائر تلقائية")
            except: pass

    await log_action(member.guild,"✅ انضمام",bot.user,member,f"عمر الحساب: {age}d")

@bot.event
async def on_member_remove(member):
    await log_action(member.guild,"❌ مغادرة",bot.user,member,"غادر")

# ════════════════════════════════════
# 17. MASS BAN DETECTION
# ════════════════════════════════════
@bot.event
async def on_member_ban(guild, user):
    await log_action(guild,"🔨 باند",bot.user,user,"محظور")
    gid = str(guild.id)
    now = datetime.now(timezone.utc).timestamp()
    ban_tracker.setdefault(gid, [])
    ban_tracker[gid] = [t for t in ban_tracker[gid] if now - t < 10]
    ban_tracker[gid].append(now)
    if len(ban_tracker[gid]) >= 5:
        # 5+ بان في 10 ثواني = نيوكر محتمل → قفّل السيرفر
        ban_tracker[gid] = []
        await log_action(guild, "🚨 MASS BAN DETECTED", bot.user, None, f"{len(ban_tracker.get(gid,[]))+5} بان خلال ثواني!")
        log_ch = discord.utils.find(lambda c: "سجل" in c.name or "log" in c.name.lower(), guild.text_channels)
        if log_ch:
            e = discord.Embed(title="🚨 تحذير — Mass Ban!", description="تم رصد حظر جماعي مشبوه!\nتحقق من صلاحيات الأدمنات!", color=0xFF0000, timestamp=datetime.now(timezone.utc))
            await log_ch.send(embed=e)

@bot.event
async def on_member_unban(guild, user):
    await log_action(guild,"✅ رفع باند",bot.user,user,"رُفع")

# ════════════════════════════════════
# 18. CHANNEL NUKE DETECTION
# ════════════════════════════════════
@bot.event
async def on_guild_channel_delete(ch):
    await log_action(ch.guild,"🗑️ حذف شانيل",bot.user,ch,ch.name)
    gid = str(ch.guild.id)
    now = datetime.now(timezone.utc).timestamp()
    ch_del_tracker.setdefault(gid, [])
    ch_del_tracker[gid] = [t for t in ch_del_tracker[gid] if now - t < 10]
    ch_del_tracker[gid].append(now)
    if len(ch_del_tracker[gid]) >= 3:
        ch_del_tracker[gid] = []
        log_ch = discord.utils.find(lambda c: "سجل" in c.name or "log" in c.name.lower(), ch.guild.text_channels)
        if log_ch:
            e = discord.Embed(title="🚨 تحذير — Channel Nuke!", description="يتم حذف شانيلات بسرعة مشبوهة!\nتحقق من صلاحيات الأدمنات فوراً!", color=0xFF0000, timestamp=datetime.now(timezone.utc))
            await log_ch.send(embed=e)

# ════════════════════════════════════
# 19. ROLE NUKE DETECTION
# ════════════════════════════════════
@bot.event
async def on_guild_role_delete(r):
    await log_action(r.guild,"🗑️ حذف رتبة",bot.user,r,r.name)
    gid = str(r.guild.id)
    now = datetime.now(timezone.utc).timestamp()
    role_del_tracker.setdefault(gid, [])
    role_del_tracker[gid] = [t for t in role_del_tracker[gid] if now - t < 10]
    role_del_tracker[gid].append(now)
    if len(role_del_tracker[gid]) >= 3:
        role_del_tracker[gid] = []
        log_ch = discord.utils.find(lambda c: "سجل" in c.name or "log" in c.name.lower(), r.guild.text_channels)
        if log_ch:
            e = discord.Embed(title="🚨 تحذير — Role Nuke!", description="يتم حذف رتب بسرعة مشبوهة!\nأحد يحاول نيوك السيرفر؟", color=0xFF0000, timestamp=datetime.now(timezone.utc))
            await log_ch.send(embed=e)
@bot.event
async def on_message_delete(m):
    if m.author.bot or not m.guild: return
    await log_action(m.guild,"🗑️ رسالة محذوفة",m.author,m.channel, m.content[:200] if m.content else "مرفق")
@bot.event
async def on_message_edit(b, a):
    if b.author.bot or not b.guild or b.content==a.content: return
    await log_action(b.guild,"✏️ رسالة معدّلة",b.author,b.channel,f"قبل: {b.content[:100]}\nبعد: {a.content[:100]}")
@bot.event
async def on_guild_role_create(r):
    await log_action(r.guild,"✨ رتبة جديدة",bot.user,r,r.name)
@bot.event
async def on_guild_channel_create(ch):
    await log_action(ch.guild,"✨ شانيل جديد",bot.user,ch,ch.name)
@bot.event
async def on_member_update(before, after):
    if before.roles != after.roles:
        added   = [r for r in after.roles  if r not in before.roles]
        removed = [r for r in before.roles if r not in after.roles]
        if added:   await log_action(after.guild,"➕ رتبة أضيفت",  bot.user, after, ", ".join(r.name for r in added))
        if removed: await log_action(after.guild,"➖ رتبة سُحبت", bot.user, after, ", ".join(r.name for r in removed))

    # ════════════════════════════════════
    # 20. PERMISSION ESCALATION ALERT
    # ════════════════════════════════════
    new_dangerous = [r for r in after.roles if r not in before.roles and
                     (r.permissions.administrator or r.permissions.ban_members or
                      r.permissions.kick_members or r.permissions.manage_guild)]
    if new_dangerous:
        log_ch = discord.utils.find(lambda c: "سجل" in c.name or "log" in c.name.lower(), after.guild.text_channels)
        if log_ch:
            e = discord.Embed(title="⚠️ تصعيد صلاحيات مشبوه!",
                description=f"{after.mention} حصل على رتبة خطيرة: **{', '.join(r.name for r in new_dangerous)}**",
                color=0xFF8C00, timestamp=datetime.now(timezone.utc))
            await log_ch.send(embed=e)

    # ════════════════════════════════════
    # 21. NICKNAME SPAM DETECTION
    # ════════════════════════════════════
    if before.nick != after.nick:
        gid = str(after.guild.id)
        now = datetime.now(timezone.utc).timestamp()
        nick_tracker.setdefault(gid, {}).setdefault(str(after.id), [])
        nick_tracker[gid][str(after.id)] = [t for t in nick_tracker[gid][str(after.id)] if now - t < 60]
        nick_tracker[gid][str(after.id)].append(now)
        if len(nick_tracker[gid][str(after.id)]) >= 5:
            try: await after.edit(nick=before.nick or after.name, reason="تغيير نيك سبام")
            except: pass
            await punish(after.guild, after, "timeout", 10, "تغيير نيك سبام")
            nick_tracker[gid][str(after.id)] = []
        await log_action(after.guild, "✏️ تغيير نيك", bot.user, after, f"{before.nick} → {after.nick}")

# ════════════════════════════════════
# 22. VOICE CHANNEL FLOOD
# ════════════════════════════════════
@bot.event
async def on_voice_state_update(member, before, after):
    if member.bot: return
    gid = str(member.guild.id)
    now = datetime.now(timezone.utc).timestamp()
    if after.channel and before.channel != after.channel:
        voice_tracker.setdefault(gid, {}).setdefault(str(member.id), [])
        voice_tracker[gid][str(member.id)] = [t for t in voice_tracker[gid][str(member.id)] if now - t < 30]
        voice_tracker[gid][str(member.id)].append(now)
        if len(voice_tracker[gid][str(member.id)]) >= 6:
            await punish(member.guild, member, "timeout", 10, "تنقل سريع بين الغرف الصوتية")
            voice_tracker[gid][str(member.id)] = []
    if after.channel:
        await log_action(member.guild, "🎙️ دخل صوتي", bot.user, member, after.channel.name)
    elif before.channel:
        await log_action(member.guild, "🔇 خرج صوتي", bot.user, member, before.channel.name)

# ════════════════════════════════════
# 23. REACTION SPAM
# ════════════════════════════════════
@bot.event
async def on_reaction_add(reaction, user):
    if user.bot or not reaction.message.guild: return
    gid = str(reaction.message.guild.id)
    uid = str(user.id)
    now = datetime.now(timezone.utc).timestamp()
    reaction_tracker.setdefault(gid, {}).setdefault(uid, [])
    reaction_tracker[gid][uid] = [t for t in reaction_tracker[gid][uid] if now - t < 5]
    reaction_tracker[gid][uid].append(now)
    if len(reaction_tracker[gid][uid]) > 10:
        try: await reaction.message.clear_reactions()
        except: pass
        await punish(reaction.message.guild, user, "timeout", 5, "reaction سبام")
        reaction_tracker[gid][uid] = []

# ════════════════════════════════════
# 24. THREAD FLOOD
# ════════════════════════════════════
@bot.event
async def on_thread_create(thread):
    if not thread.guild: return
    gid    = str(thread.guild.id)
    owner  = thread.owner
    if not owner or owner.bot: return
    now = datetime.now(timezone.utc).timestamp()
    thread_tracker.setdefault(gid, {}).setdefault(str(owner.id), [])
    thread_tracker[gid][str(owner.id)] = [t for t in thread_tracker[gid][str(owner.id)] if now - t < 30]
    thread_tracker[gid][str(owner.id)].append(now)
    if len(thread_tracker[gid][str(owner.id)]) >= 4:
        try: await thread.delete()
        except: pass
        await punish(thread.guild, owner, "timeout", 15, "thread flood")
        thread_tracker[gid][str(owner.id)] = []

# ════════════════════════════════════
# 25. MASS KICK DETECTION
# ════════════════════════════════════
@bot.event
async def on_audit_log_entry_create(entry):
    if not entry.guild: return
    gid  = str(entry.guild.id)
    now  = datetime.now(timezone.utc).timestamp()

    # Mass Kick
    if entry.action == discord.AuditLogAction.kick:
        # الإدارة العليا والمالك ما يتراقبون
        if entry.user and is_immune(entry.user): return
        kick_tracker.setdefault(gid, [])
        kick_tracker[gid] = [t for t in kick_tracker[gid] if now - t < 10]
        kick_tracker[gid].append(now)
        if len(kick_tracker[gid]) >= 4:
            kick_tracker[gid] = []
            log_ch = discord.utils.find(lambda c: "سجل" in c.name or "log" in c.name.lower(), entry.guild.text_channels)
            if log_ch:
                e = discord.Embed(title="🚨 Mass Kick!", description=f"**{entry.user}** يكيك أعضاء بكثرة!\nتحقق فوراً.", color=0xFF0000, timestamp=datetime.now(timezone.utc))
                await log_ch.send(embed=e)

    # Dangerous permissions added to role
    if entry.action == discord.AuditLogAction.role_update:
        try:
            after_perms = entry.after.permissions
            if after_perms and (after_perms.administrator or after_perms.ban_members):
                log_ch = discord.utils.find(lambda c: "سجل" in c.name or "log" in c.name.lower(), entry.guild.text_channels)
                if log_ch:
                    e = discord.Embed(title="⚠️ رتبة حصلت على صلاحيات خطيرة!",
                        description=f"**{entry.user}** عدّل رتبة وأضاف صلاحيات admin/ban!",
                        color=0xFF8C00, timestamp=datetime.now(timezone.utc))
                    await log_ch.send(embed=e)
        except: pass

    # Webhook creation
    if entry.action == discord.AuditLogAction.webhook_create:
        log_ch = discord.utils.find(lambda c: "سجل" in c.name or "log" in c.name.lower(), entry.guild.text_channels)
        if log_ch:
            e = discord.Embed(title="🕷️ ويبهوك جديد مشبوه!",
                description=f"**{entry.user}** أنشأ ويبهوك — تحقق إذا كان مصرّح!",
                color=0xFFA500, timestamp=datetime.now(timezone.utc))
            await log_ch.send(embed=e)

# ══════════════════════════════════════════════════════════════
#  VERIFY VIEW — زر التحقق (global persistent)
# ══════════════════════════════════════════════════════════════
class VerifyView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label="✅ تحقق من هويتي", style=discord.ButtonStyle.success, custom_id="verify_btn_global")
    async def verify(self2, inter: discord.Interaction, btn: discord.ui.Button):
        # رد فوري أولاً — يمنع timeout
        await inter.response.defer(ephemeral=True, thinking=False)
        mr = discord.utils.find(
            lambda ro: "عضو" in ro.name or "member" in ro.name.lower() or "verified" in ro.name.lower(),
            inter.guild.roles
        )
        if not mr:
            return await inter.followup.send("❌ رتبة العضو ما موجودة! تواصل مع الإدارة.", ephemeral=True)
        if mr in inter.user.roles:
            return await inter.followup.send("✅ أنت موثّق بالفعل!", ephemeral=True)
        await inter.user.add_roles(mr, reason="تحقق تلقائي")
        await inter.followup.send(
            f"🎉 تم التحقق! مرحباً {inter.user.mention} في **{inter.guild.name}** ✅", ephemeral=True)
        await log_action(inter.guild, "✅ تحقق", bot.user, inter.user, "تحقق بنجاح")


# ══════════════════════════════════════════════════════════════
#  TICKET VIEWS — زر التذكرة
# ══════════════════════════════════════════════════════════════
class TicketButton(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)

    @discord.ui.button(label="🎫 افتح تذكرة", style=discord.ButtonStyle.primary, custom_id="open_ticket")
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        gid   = str(guild.id)
        name  = f"🎫│{interaction.user.name[:15].lower().replace(' ','-')}"

        # فحص مشدد: بحث بأي شانيل مرتبط بهذا اليوزر في تكيتس db أو باسمه
        if gid in tickets_db:
            for cid, tdata in tickets_db[gid].items():
                if tdata.get("user_id") == str(interaction.user.id) and tdata.get("status") == "open":
                    existing_ch = guild.get_channel(int(cid))
                    if existing_ch:
                        return await interaction.response.send_message(
                            f"❌ عندك تذكرة مفتوحة بالفعل: {existing_ch.mention}", ephemeral=True)
                    else:
                        # الشانيل محذوف، نظف الـ db
                        tickets_db[gid][cid]["status"] = "closed"
                        save("tickets.json", tickets_db)

        existing = discord.utils.get(guild.text_channels, name=name)
        if existing:
            return await interaction.response.send_message(f"❌ عندك تذكرة مفتوحة: {existing.mention}", ephemeral=True)

        admin_r = discord.utils.get(guild.roles, name="⚡ الإدارة العليا")
        mod_r   = discord.utils.get(guild.roles, name="👮 المشرف")
        sup_r   = discord.utils.get(guild.roles, name="📋 المساعد")

        ow = {
            guild.default_role:   discord.PermissionOverwrite(view_channel=False),
            interaction.user:     discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
        }
        for r in [admin_r, mod_r, sup_r]:
            if r: ow[r] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

        # حط التذكرة في كاتيغوري الإدارة لو موجود
        cat = discord.utils.get(guild.categories, name="🎫 ┃ التَّذَاكِر")
        ch  = await guild.create_text_channel(name, category=cat, overwrites=ow, topic=f"تذكرة {interaction.user}")

        if gid not in tickets_db: tickets_db[gid] = {}
        tickets_db[gid][str(ch.id)] = {
            "user_id": str(interaction.user.id), "opened": datetime.now(timezone.utc).isoformat(), "status": "open"
        }
        save("tickets.json", tickets_db)

        e = discord.Embed(title="🎫 تذكرة دعم",
            description=f"أهلاً {interaction.user.mention}!\nسيرد عليك فريق الدعم قريباً 🕐\n\n**للإغلاق:** اضغط الزر أدناه",
            color=discord.Color.blue(), timestamp=datetime.now(timezone.utc))
        e.set_footer(text=guild.name)
        await ch.send(embed=e, view=CloseTicketView())
        await interaction.response.send_message(f"✅ تذكرتك: {ch.mention}", ephemeral=True)
        await log_action(guild, "🎫 فتح تذكرة", interaction.user, ch, "")


class CloseTicketView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)

    @discord.ui.button(label="🔒 إغلاق التذكرة", style=discord.ButtonStyle.danger, custom_id="close_ticket")
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        gid, cid = str(interaction.guild.id), str(interaction.channel.id)
        if gid in tickets_db and cid in tickets_db[gid]:
            tickets_db[gid][cid]["status"] = "closed"
            save("tickets.json", tickets_db)
        await interaction.response.send_message("🔒 جارٍ إغلاق التذكرة...")
        await asyncio.sleep(5)
        await interaction.channel.delete(reason=f"إغلاق بواسطة {interaction.user}")

# ══════════════════════════════════════════════════════════════
#  /build_server
# ══════════════════════════════════════════════════════════════
@tree.command(name="build_server", description="🏗️ ابني السيرفر كامل من الصفر")
@app_commands.checks.has_permissions(administrator=True)
async def build_server(interaction: discord.Interaction):
    if not await admin_check(interaction): return
    await interaction.response.defer(thinking=True)
    g = interaction.guild

    try:
        await g.edit(verification_level=discord.VerificationLevel.high,
                     explicit_content_filter=discord.ContentFilter.all_members)
    except: pass

    # ══ ROLES 70+ ══
    ROLES = [
        # إدارة عليا
        ("👑 المؤسس",           0xFFD700, True,  False),
        ("🔱 المالك",           0xFF4500, True,  False),
        ("⚡ الإدارة العليا",    0xFF0000, True,  False),
        ("🛡️ المدير",          0xFF6347, True,  True),
        ("🔨 كبير المشرفين",    0xFF8C00, True,  True),
        ("👮 المشرف",           0xFFA500, True,  True),
        ("🕵️ المود",           0xFFD27F, True,  True),
        ("📋 المساعد",          0xFFE599, True,  True),
        ("🎓 المدرب",           0xAED6F1, True,  True),
        ("🗣️ السفير",          0x82E0AA, True,  True),
        # بوتات
        ("🤖 بوت رسمي",         0x7289DA, True,  False),
        ("🤖 بوت موسيقى",       0x5865F2, False, False),
        ("🤖 بوت حماية",        0x2ECC71, False, False),
        # VIP
        ("💎 VIP+",             0xE040FB, True,  True),
        ("💎 VIP",              0x9B59B6, True,  True),
        ("🎖️ شريك",            0x00BCD4, True,  True),
        ("🎁 مانح نيترو",       0xFF73FA, True,  True),
        ("🎨 مبدع",             0xE91E63, True,  True),
        ("📹 يوتيوبر",          0xFF0000, True,  True),
        ("🎮 ستريمر",           0x6441A5, True,  True),
        ("📱 تيك توكر",         0x010101, True,  True),
        ("🎙️ بودكاستر",        0xF39C12, True,  True),
        ("✍️ كاتب",            0x1ABC9C, True,  True),
        # مستويات (تُمنح تلقائياً)
        ("☄️ إله السيرفر",     0xFF1744, True,  True),
        ("🏆 بطل الأبطال",     0xFFD600, True,  True),
        ("🌌 خارق",            0x00B0FF, True,  True),
        ("👑 أسطورة",           0xFFD700, True,  True),
        ("🔱 سيد",              0xAA00FF, True,  True),
        ("🌟 نجم",              0xFFC107, True,  True),
        ("⚡ قوي",              0xFFEA00, True,  True),
        ("💎 خبير",             0x00E5FF, True,  True),
        ("🦅 شامخ",            0x76FF03, True,  True),
        ("🏅 محترف",            0x4CAF50, True,  True),
        ("🧠 ذكي",              0xAB47BC, True,  True),
        ("💫 متقدم",            0x2196F3, True,  True),
        ("🎯 ملتزم",            0xEF5350, True,  True),
        ("🔥 متحمس",            0xFF5722, True,  True),
        ("💪 مجتهد",            0x26C6DA, True,  True),
        ("⭐ نشيط",             0xFFEB3B, True,  True),
        ("🐣 طالع",            0xA5D6A7, True,  True),
        ("🌱 مبتدئ",            0x8BC34A, True,  True),
        # أعضاء
        ("✅ عضو موثّق",        0x2ECC71, True,  False),
        ("👁️ زائر",            0x607D8B, False, False),
        # ألعاب
        ("🎮 قيمر",             0x3F51B5, False, True),
        ("🎯 CS2",              0xF44336, False, True),
        ("🏎️ Rocket League",   0x03A9F4, False, True),
        ("🌍 GTA / FiveM",      0x009688, False, True),
        ("🔫 Valorant",         0xFF4655, False, True),
        ("🏹 Fortnite",         0x00B0F4, False, True),
        ("⛏️ Minecraft",        0x4CAF50, False, True),
        ("🎭 Role Play",        0x9C27B0, False, True),
        ("🎲 لعب الطاولة",      0x795548, False, True),
        ("🃏 أنيمي",            0xD81B60, False, True),
        # اهتمامات
        ("💻 مبرمج",            0x607D8B, False, True),
        ("🎵 موسيقى",           0xE91E63, False, True),
        ("📸 فوتوغرافي",        0xFF9800, False, True),
        ("⚽ رياضة",            0x43A047, False, True),
        ("📚 قراءة",            0x795548, False, True),
        ("🍕 طعام",             0xFB8C00, False, True),
        ("✈️ سفر",              0x039BE5, False, True),
        ("🎬 أفلام",            0xE53935, False, True),
        ("🌿 طبيعة",            0x2E7D32, False, True),
        ("🤣 كوميديا",          0xFDD835, False, True),
        # عقوبات
        ("🔇 صامت",             0x9E9E9E, False, False),
        ("⚠️ تحت المراقبة",    0xFF9800, False, False),
        ("🚫 محظور جزئي",       0xF44336, False, False),
        # إضافية
        ("🌙 سهراني",           0x1A237E, False, True),
        ("☀️ صباحي",           0xF57F17, False, True),
        ("🏆 فائز بفعالية",    0xFFC107, False, True),
        ("🎉 عيد ميلاد",        0xFF80AB, False, True),
        ("🌐 متعدد اللغات",    0x00ACC1, False, True),
        ("🔔 إشعارات",          0xFF6F00, False, True),
        ("🤫 بدون إشعارات",    0x546E7A, False, True),
        ("💤 غائب",             0x78909C, False, False),
        ("🎪 منظم فعاليات",    0xF06292, False, True),
        ("🌈 صديق",             0xAB47BC, False, True),
    ]

    created = {}
    for name, color, hoist, mention in ROLES:
        ex = discord.utils.get(g.roles, name=name)
        if not ex:
            r = await g.create_role(name=name, color=discord.Color(color), hoist=hoist, mentionable=mention)
            created[name] = r
        else:
            created[name] = ex
        await asyncio.sleep(0.3)

    def R(n): return created.get(n)
    everyone = g.default_role
    admin_r  = R("⚡ الإدارة العليا")
    owner_r  = R("🔱 المالك")
    founder_r= R("👑 المؤسس")
    mod_r    = R("👮 المشرف")
    sup_r    = R("📋 المساعد")
    vip_r    = R("💎 VIP")
    vipp_r   = R("💎 VIP+")
    muted_r  = R("🔇 صامت")
    member_r = R("✅ عضو موثّق")

    # صلاحيات الصمت
    if muted_r:
        for ch in g.channels:
            try: await ch.set_permissions(muted_r, send_messages=False, speak=False, add_reactions=False)
            except: pass
            await asyncio.sleep(0.1)

    def ow(**kwargs):
        p = {}
        for k,v in kwargs.items():
            role = {"admin":admin_r,"owner":owner_r,"founder":founder_r,
                    "mod":mod_r,"sup":sup_r,"vip":vip_r,"vipp":vipp_r,
                    "member":member_r,"everyone":everyone}.get(k) or R(k)
            if role:
                o = discord.PermissionOverwrite()
                for perm,val in v.items(): setattr(o,perm,val)
                p[role] = o
        return p

    # ══ STRUCTURE — الكاتيغوريز والشانيلز ══
    struct = [

      # ───────────────────────────────────────
      ("🌐 ┃ هُوِيَّة السيرفر", [
        ("📢│الإعلانات",      "text",
         ow(everyone={"send_messages":False,"view_channel":True},
            admin={"send_messages":True})),
        ("📜│القوانين",       "text",
         ow(everyone={"send_messages":False,"view_channel":True})),
        ("🗺️│دليل-السيرفر", "text",
         ow(everyone={"send_messages":False,"view_channel":True})),
        ("🔄│التحديثات",      "text",
         ow(everyone={"send_messages":False,"view_channel":True},
            admin={"send_messages":True})),
        ("🤝│الشراكات",       "text",
         ow(everyone={"send_messages":False,"view_channel":True})),
        ("🏆│الإنجازات",      "text",
         ow(everyone={"send_messages":False,"view_channel":True})),
      ]),

      # ───────────────────────────────────────
      ("🚪 ┃ البَوَّابَة", [
        ("👋│الترحيب",        "text", ow(everyone={"send_messages":False,"view_channel":True})),
        ("✅│التحقق",         "text", {}),
        ("📩│افتح-تذكرة",    "text", ow(everyone={"send_messages":False,"view_channel":True})),
        ("📋│طلبات-الشراكة", "text", {}),
        ("🎖️│اختر-رتبتك",   "text", ow(everyone={"send_messages":False,"view_channel":True})),
      ]),

      # ───────────────────────────────────────
      ("💬 ┃ التَّفَاعُل الْعَام", [
        ("💬│عام",            "text", {}),
        ("🌍│إنجليزي",        "text", {}),
        ("😂│ميمز",           "text", {}),
        ("🖼️│صور-وفيديو",   "text", {}),
        ("💡│أفكار",          "text", {}),
        ("🗳️│استفتاءات",     "text",
         ow(everyone={"send_messages":False,"view_channel":True},
            admin={"send_messages":True})),
        ("🎉│فعاليات",        "text",
         ow(everyone={"send_messages":False,"view_channel":True},
            admin={"send_messages":True})),
        ("🤣│عشوائي",         "text", {}),
        ("📰│أخبار-وتقنية",  "text", {}),
        ("🤝│تعارف",          "text", {}),
        ("🎤│صوتي-1",         "voice", {}),
        ("🎤│صوتي-2",         "voice", {}),
        ("🎵│موسيقى-1",       "voice", {}),
        ("🎵│موسيقى-2",       "voice", {}),
        ("📺│سينما",          "stage", {}),
        ("☕│كافيه",           "voice", {}),
      ]),

      # ───────────────────────────────────────
      ("🎮 ┃ الْقَيْمِنْق", [
        ("🎮│قيمنق-عام",           "text", {}),
        ("🏆│إنجازات-وكليبات",     "text", {}),
        ("🔍│LFG-ابحث-فريق",      "text", {}),
        ("📊│إحصائيات-ولودر",      "text", {}),
        ("🎯│cs2",                 "text",
         ow(everyone={"view_channel":False},
            **{"🎯 CS2":{"view_channel":True}},
            admin={"view_channel":True})),
        ("🏎️│rocket-league",      "text",
         ow(everyone={"view_channel":False},
            **{"🏎️ Rocket League":{"view_channel":True}},
            admin={"view_channel":True})),
        ("🌍│gta-fivem",           "text",
         ow(everyone={"view_channel":False},
            **{"🌍 GTA / FiveM":{"view_channel":True}},
            admin={"view_channel":True})),
        ("🔫│valorant",            "text",
         ow(everyone={"view_channel":False},
            **{"🔫 Valorant":{"view_channel":True}},
            admin={"view_channel":True})),
        ("🏹│fortnite",            "text",
         ow(everyone={"view_channel":False},
            **{"🏹 Fortnite":{"view_channel":True}},
            admin={"view_channel":True})),
        ("⛏️│minecraft",           "text",
         ow(everyone={"view_channel":False},
            **{"⛏️ Minecraft":{"view_channel":True}},
            admin={"view_channel":True})),
        ("🎭│role-play",           "text",
         ow(everyone={"view_channel":False},
            **{"🎭 Role Play":{"view_channel":True}},
            admin={"view_channel":True})),
        ("🎮│قيم-1",               "voice", {}),
        ("🎮│قيم-2",               "voice", {}),
        ("🎮│قيم-3",               "voice", {}),
        ("🎮│قيم-4",               "voice", {}),
        ("🎮│قيم-5",               "voice", {}),
        ("🔴│بث-مباشر",            "stage", {}),
      ]),

      # ───────────────────────────────────────
      ("⭐ ┃ الْمُسْتَوَيَات", [
        ("📊│لوحة-الصدارة",   "text",
         ow(everyone={"send_messages":False,"view_channel":True})),
        ("🎯│أوامر-البوت",    "text", {}),
        ("🎁│المكافآت",       "text",
         ow(everyone={"send_messages":False,"view_channel":True})),
        ("🏆│الفائزون",       "text",
         ow(everyone={"send_messages":False,"view_channel":True})),
      ]),

      # ───────────────────────────────────────
      ("🎨 ┃ الإِبْدَاع", [
        ("🎨│فن-وتصميم",      "text", {}),
        ("📸│فوتوغرافي",      "text", {}),
        ("🎵│موسيقى-ومشاركة", "text", {}),
        ("✍️│كتابة-وشعر",    "text", {}),
        ("💻│برمجة-ومشاريع",  "text", {}),
        ("🎬│أفلام-ومسلسلات", "text", {}),
      ]),

      # ───────────────────────────────────────
      ("💎 ┃ VIP", [
        ("💎│vip-عام",         "text",
         ow(everyone={"view_channel":False},
            vip={"view_channel":True}, vipp={"view_channel":True},
            admin={"view_channel":True})),
        ("🎁│عروض-vip",        "text",
         ow(everyone={"view_channel":False},
            vip={"view_channel":True}, vipp={"view_channel":True},
            admin={"view_channel":True})),
        ("💬│vip+-تشات",       "text",
         ow(everyone={"view_channel":False},
            vipp={"view_channel":True}, admin={"view_channel":True})),
        ("💎│vip-صوتي",        "voice",
         ow(everyone={"view_channel":False},
            vip={"view_channel":True}, vipp={"view_channel":True},
            admin={"view_channel":True})),
        ("💎│vip+-صوتي",       "voice",
         ow(everyone={"view_channel":False},
            vipp={"view_channel":True}, admin={"view_channel":True})),
      ]),

      # ───────────────────────────────────────
      ("🎫 ┃ التَّذَاكِر", [
        ("📩│افتح-تذكرة-هنا", "text",
         ow(everyone={"send_messages":False,"view_channel":True})),
      ]),

      # ───────────────────────────────────────
      ("📊 ┃ الإِحْصَائِيَّات", [
        ("👥│الأعضاء",         "voice",
         ow(everyone={"connect":False,"view_channel":True})),
        ("🤖│البوتات",         "voice",
         ow(everyone={"connect":False,"view_channel":True})),
        ("🎮│الشانيلز",        "voice",
         ow(everyone={"connect":False,"view_channel":True})),
        ("🏆│الرتب",           "voice",
         ow(everyone={"connect":False,"view_channel":True})),
        ("📈│نشاط-اليوم",      "voice",
         ow(everyone={"connect":False,"view_channel":True})),
      ]),

      # ───────────────────────────────────────
      ("👑 ┃ الْمَالِك والْمُؤَسِّس", [
        ("👑│غرفة-المالك",     "text",
         ow(everyone={"view_channel":False},
            owner={"view_channel":True}, founder={"view_channel":True})),
        ("🔱│قرارات-الإدارة",  "text",
         ow(everyone={"view_channel":False},
            owner={"view_channel":True}, founder={"view_channel":True},
            admin={"view_channel":True})),
        ("💼│أرشيف-سري",       "text",
         ow(everyone={"view_channel":False},
            owner={"view_channel":True}, founder={"view_channel":True})),
        ("👑│صوتي-المالك",     "voice",
         ow(everyone={"view_channel":False},
            owner={"view_channel":True}, founder={"view_channel":True})),
      ]),

      # ───────────────────────────────────────
      ("🛡️ ┃ الإِدَارَة", [
        ("📋│سجل-الأكشنات",    "text",
         ow(everyone={"view_channel":False},
            admin={"view_channel":True}, mod={"view_channel":True})),
        ("🔨│أوامر-الإدارة",   "text",
         ow(everyone={"view_channel":False},
            admin={"view_channel":True}, mod={"view_channel":True})),
        ("📝│ملاحظات-الإدارة", "text",
         ow(everyone={"view_channel":False}, admin={"view_channel":True})),
        ("🔴│سجل-الحوادث",     "text",
         ow(everyone={"view_channel":False}, admin={"view_channel":True})),
        ("📊│إحصائيات-السيرفر","text",
         ow(everyone={"view_channel":False}, admin={"view_channel":True})),
        ("🛡️│إدارة-صوتي",     "voice",
         ow(everyone={"view_channel":False},
            admin={"view_channel":True}, mod={"view_channel":True})),
        ("👑│إدارة-عليا-صوتي", "voice",
         ow(everyone={"view_channel":False},
            admin={"view_channel":True}, owner={"view_channel":True})),
      ]),
    ]

    # ── build ──
    total_ch = 0
    for cat_name, channels in struct:
        cat = discord.utils.get(g.categories, name=cat_name)
        if not cat:
            cat = await g.create_category(cat_name)
        for ch_name, ch_type, overwrites in channels:
            if discord.utils.get(g.channels, name=ch_name): continue
            try:
                if ch_type   == "text":  await g.create_text_channel(ch_name, category=cat, overwrites=overwrites)
                elif ch_type == "voice": await g.create_voice_channel(ch_name, category=cat, overwrites=overwrites)
                elif ch_type == "stage": await g.create_stage_channel(ch_name, category=cat, topic=ch_name)
                total_ch += 1
            except Exception as e: print(f"خطأ {ch_name}: {e}")
            await asyncio.sleep(0.3)

    # ── إعداد البوت تلقائي ──
    gid = str(g.id)
    if gid not in settings_db: settings_db[gid] = {}
    s = settings_db[gid]

    log_ch    = discord.utils.get(g.text_channels, name="📋│سجل-الأكشنات")
    welcome_ch= discord.utils.get(g.text_channels, name="👋│الترحيب")
    ticket_ch = discord.utils.get(g.text_channels, name="📩│افتح-تذكرة-هنا")
    level_ch  = discord.utils.get(g.text_channels, name="📊│لوحة-الصدارة")
    rules_ch  = discord.utils.get(g.text_channels, name="📜│القوانين")
    guide_ch  = discord.utils.get(g.text_channels, name="🗺️│دليل-السيرفر")

    if log_ch:    s["log_channel"]     = str(log_ch.id)
    if welcome_ch:s["welcome_channel"] = str(welcome_ch.id)
    if ticket_ch: s["ticket_channel"]  = str(ticket_ch.id)
    if level_ch:  s["level_channel"]   = str(level_ch.id)
    if member_r:  s["auto_role"]       = str(member_r.id)
    s["anti_spam"]=True; s["anti_raid"]=True; s["anti_webhook"]=True
    s["anti_new_accounts"]=True; s["levels_enabled"]=True; s["raid_limit"]=4
    save("settings.json", settings_db)

    # ── إرسال القوانين تلقائي ──
    if rules_ch:
        try:
            e = discord.Embed(title="📜 قوانين السيرفر", color=0xFF4500,
                description=(
                    "**اقرأ القوانين بعناية — الجهل بها لا يعفي من العقوبة**\n​"
                ))
            rules = [
                ("1️⃣ الاحترام المتبادل","احترم جميع الأعضاء. المسبّة والإهانة والتنمر محظور تماماً."),
                ("2️⃣ ممنوع السبام","لا ترسل رسائل متكررة أو رموز تعبيرية كثيرة أو منشنات بلا سبب."),
                ("3️⃣ ممنوع الإعلان","لا تعلن عن سيرفرات أو قنوات أو مشاريع بدون إذن مسبق."),
                ("4️⃣ المحتوى المناسب","ممنوع نشر محتوى +18 أو عنف أو مواد مسيئة."),
                ("5️⃣ ممنوع الـ NSFW","أي محتوى جنسي أو مقرف = باند فوري بلا تحذير."),
                ("6️⃣ خصوصية الأعضاء","لا تنشر معلومات شخصية لأحد بدون إذنه."),
                ("7️⃣ اتبع توجيهات الإدارة","قرارات الإدارة نهائية. الجدال المفرط يؤدي للطرد."),
                ("8️⃣ لا للعنصرية","أي تمييز بسبب الجنس أو الدين أو القومية = باند فوري."),
                ("9️⃣ المقاطع الصوتية","ممنوع التشويش أو الضجيج المقصود في الغرف الصوتية."),
                ("🔟 الملفات والروابط","ممنوع مشاركة ملفات ضارة أو روابط مشبوهة أو احتيالية."),
            ]
            for name, val in rules:
                e.add_field(name=name, value=val, inline=False)
            e.set_footer(text=f"سيرفر {g.name} • الإدارة")
            await rules_ch.send(embed=e)
        except: pass

    # ── دليل السيرفر ──
    if guide_ch:
        try:
            e = discord.Embed(title="🗺️ دليل السيرفر الكامل", color=0x00BCD4,
                description=f"**مرحباً في {g.name}!** هنا تجد كل ما تحتاجه 👇\n​")
            guide = [
                ("🚪 كيف أبدأ؟","1. اقرأ القوانين في <#📜│القوانين>\n2. تحقق من هويتك في <#✅│التحقق>\n3. اختر اهتماماتك في <#🎖️│اختر-رتبتك>"),
                ("🏷️ الرتب","الرتب تُمنح تلقائياً بناءً على نشاطك. كل ما راسلت أكثر، كل ما رقيت مستوى!"),
                ("⭐ نظام المستويات","كل رسالة = XP. اكتب /rank لتشوف مستواك، و/leaderboard للصدارة."),
                ("🎫 الدعم والمساعدة","اضغط على زر التذكرة في قناة التذاكر وسيرد عليك فريق الدعم."),
                ("🎮 قنوات الألعاب","خذ رتبة لعبتك من قناة الرتب وسيظهر لك شانيل اللعبة تلقائياً!"),
                ("💎 VIP","VIP يحصل على قنوات خاصة ومزايا حصرية. تواصل مع الإدارة للاستفسار."),
                ("🛡️ الحماية","البوت يحمي السيرفر 24/7 من السبام والريد والويبهوك والحسابات الوهمية."),
            ]
            for name, val in guide:
                e.add_field(name=name, value=val, inline=False)
            await guide_ch.send(embed=e)
        except: pass

    # ── زر التذكرة ──
    if ticket_ch:
        try:
            e = discord.Embed(title="🎫 نظام التذاكر",
                description="هل تحتاج مساعدة؟ اضغط الزر أدناه لفتح تذكرة خاصة مع الإدارة 👇",
                color=discord.Color.blue())
            await ticket_ch.send(embed=e, view=TicketButton())
        except: pass

    # ── ترحيب ──
    if welcome_ch:
        try:
            e = discord.Embed(title=f"🎉 مرحباً في {g.name}!",
                description="السيرفر جاهز بالكامل!\nاقرأ القوانين واستمتع بوقتك 🌟",
                color=discord.Color.gold())
            await welcome_ch.send(embed=e)
        except: pass

    # ── إحصائيات صوتية ──
    await asyncio.sleep(1)
    bots    = sum(1 for m in g.members if m.bot)
    members = g.member_count - bots
    renames = {
        "👥│الأعضاء":  f"👥 الأعضاء: {members}",
        "🤖│البوتات":  f"🤖 البوتات: {bots}",
        "🎮│الشانيلز": f"🎮 الشانيلز: {len(g.channels)}",
        "🏆│الرتب":    f"🏆 الرتب: {len(g.roles)}",
        "📈│نشاط-اليوم":f"📈 نشيطين: {sum(1 for m in g.members if str(m.status) != 'offline')}",
    }
    for old_name, new_name in renames.items():
        ch = discord.utils.get(g.voice_channels, name=old_name)
        if ch:
            try: await ch.edit(name=new_name)
            except: pass
            await asyncio.sleep(0.5)

    # ── رد نهائي ──
    e = discord.Embed(title="🏗️ السيرفر جاهز بالكامل! 👑", color=discord.Color.gold(),
                      timestamp=datetime.now(timezone.utc))
    e.add_field(name="🏷️ الرتب",         value=f"{len(ROLES)}+ رتبة", inline=True)
    e.add_field(name="💬 الشانيلز",       value=f"{total_ch}+ شانيل", inline=True)
    e.add_field(name="🛡️ الحماية",       value="HIGH ✅", inline=True)
    e.add_field(name="✅ تم إعداده",      value="📜 القوانين\n🗺️ دليل السيرفر\n🎫 نظام تذاكر\n📊 إحصائيات صوتية\n👋 ترحيب تلقائي\n👑 غرفة المالك", inline=False)
    e.set_footer(text=f"بُني بواسطة {interaction.user}")
    await interaction.followup.send(embed=e)


# ══════════════════════════════════════════════
#  /fix_server — يصلح كل شي بدون ما يمسح
# ══════════════════════════════════════════════
def find_ch(guild, *keywords):
    """يبحث عن أي شانيل يحتوي على كلمة من الكلمات"""
    for kw in keywords:
        for ch in guild.text_channels:
            if kw in ch.name.lower():
                return ch
    return None


# ══════════════════════════════════════════════
#  STATS UPDATE TASK — يحدث الإحصائيات كل 10 دقائق
# ══════════════════════════════════════════════
@tasks.loop(minutes=10)
async def update_stats():
    for g in bot.guilds:
        bots    = sum(1 for m in g.members if m.bot)
        members = g.member_count - bots
        online  = sum(1 for m in g.members if str(m.status) != "offline")
        renames = {
            f"👥 الأعضاء:":    f"👥 الأعضاء: {members}",
            f"🤖 البوتات:":    f"🤖 البوتات: {bots}",
            f"🎮 الشانيلز:":   f"🎮 الشانيلز: {len(g.channels)}",
            f"🏆 الرتب:":      f"🏆 الرتب: {len(g.roles)}",
            f"📈 نشيطين:":     f"📈 نشيطين: {online}",
        }
        for ch in g.voice_channels:
            for prefix, new_name in renames.items():
                if ch.name.startswith(prefix.split(":")[0]):
                    try: await ch.edit(name=new_name)
                    except: pass
                    await asyncio.sleep(0.5)
                    break

# ══════════════════════════════════════════════
#  MODERATION
# ══════════════════════════════════════════════
@tree.command(name="ban", description="🔨 حظر عضو")
@app_commands.checks.has_permissions(ban_members=True)
async def ban(i, member: discord.Member, reason: str="لا يوجد سبب", delete_days: int=0):
    if not await admin_check(i): return
    if member.top_role >= i.user.top_role:
        return await i.response.send_message("❌ رتبته أعلى!", ephemeral=True)
    try: await member.send(f"🔨 حُظرت من **{i.guild.name}**\nالسبب: {reason}")
    except: pass
    await member.ban(reason=reason, delete_message_days=min(delete_days,7))
    await log_action(i.guild,"🔨 باند",i.user,member,reason)
    e = discord.Embed(title="🔨 باند", color=0xE74C3C)
    e.add_field(name="العضو",value=member.mention); e.add_field(name="السبب",value=reason)
    await i.response.send_message(embed=e)

@tree.command(name="unban", description="✅ رفع حظر")
@app_commands.checks.has_permissions(ban_members=True)
async def unban(i, user_id: str, reason: str="لا يوجد سبب"):
    try:
        u = await bot.fetch_user(int(user_id))
        await i.guild.unban(u, reason=reason)
        await log_action(i.guild,"✅ رفع باند",i.user,u,reason)
        await i.response.send_message(f"✅ رُفع حظر **{u}**")
    except: await i.response.send_message("❌ غير موجود أو ليس محظوراً", ephemeral=True)

@tree.command(name="kick", description="👟 طرد عضو")
@app_commands.checks.has_permissions(kick_members=True)
async def kick(i, member: discord.Member, reason: str="لا يوجد سبب"):
    if not await admin_check(i): return
    if member.top_role >= i.user.top_role:
        return await i.response.send_message("❌ رتبته أعلى!", ephemeral=True)
    try: await member.send(f"👟 طُردت من **{i.guild.name}**\nالسبب: {reason}")
    except: pass
    await member.kick(reason=reason)
    await log_action(i.guild,"👟 كيك",i.user,member,reason)
    await i.response.send_message(f"✅ طُرد {member.mention}")

@tree.command(name="timeout", description="⏱️ تايم اوت")
@app_commands.checks.has_permissions(moderate_members=True)
async def timeout_cmd(i, member: discord.Member, minutes: int, reason: str="لا يوجد سبب"):
    if not await admin_check(i): return
    if member.top_role >= i.user.top_role:
        return await i.response.send_message("❌ رتبته أعلى!", ephemeral=True)
    await member.timeout(timedelta(minutes=minutes), reason=reason)
    await log_action(i.guild,"⏱️ تايم اوت",i.user,member,f"{reason} | {minutes}د")
    await i.response.send_message(f"⏱️ {member.mention} تايم اوت {minutes}د")

@tree.command(name="untimeout", description="✅ رفع تايم اوت")
@app_commands.checks.has_permissions(moderate_members=True)
async def untimeout(i, member: discord.Member):
    await member.timeout(None)
    await i.response.send_message(f"✅ رُفع تايم اوت {member.mention}")

@tree.command(name="warn", description="⚠️ تحذير")
@app_commands.checks.has_permissions(moderate_members=True)
async def warn(i, member: discord.Member, reason: str="لا يوجد سبب"):
    gid,uid = str(i.guild.id),str(member.id)
    warns_db.setdefault(gid,{}).setdefault(uid,[])
    warns_db[gid][uid].append({"reason":reason,"mod":str(i.user),"ts":datetime.now(timezone.utc).isoformat()})
    save("warns.json",warns_db)
    n = len(warns_db[gid][uid])
    await log_action(i.guild,"⚠️ تحذير",i.user,member,reason)
    e = discord.Embed(title="⚠️ تحذير",color=0xF39C12)
    e.add_field(name="العضو",value=member.mention)
    e.add_field(name=f"تحذير #{n}",value=reason)
    if n==3: await member.timeout(timedelta(hours=1)); e.add_field(name="🤖",value="تايم اوت ساعة (3 تحذيرات)",inline=False)
    if n>=5: await member.ban(reason="5 تحذيرات"); e.add_field(name="🤖",value="باند تلقائي",inline=False)
    await i.response.send_message(embed=e)

@tree.command(name="warns", description="📋 عرض تحذيرات")
async def warns_cmd(i, member: discord.Member):
    gid,uid = str(i.guild.id),str(member.id)
    w = warns_db.get(gid,{}).get(uid,[])
    e = discord.Embed(title=f"⚠️ {member.display_name}",color=0xFFA500)
    e.description = "\n".join(f"**#{n+1}** {x['reason']} | {x['ts'][:10]}" for n,x in enumerate(w)) or "لا تحذيرات ✅"
    await i.response.send_message(embed=e)

@tree.command(name="clearwarns", description="🧹 مسح تحذيرات")
@app_commands.checks.has_permissions(administrator=True)
async def clearwarns(i, member: discord.Member):
    gid,uid = str(i.guild.id),str(member.id)
    if gid in warns_db and uid in warns_db[gid]: warns_db[gid][uid]=[]
    save("warns.json",warns_db)
    await i.response.send_message(f"✅ مُسحت تحذيرات {member.mention}")

@tree.command(name="purge", description="🗑️ حذف رسائل")
@app_commands.checks.has_permissions(manage_messages=True)
async def purge(i, amount: int, member: discord.Member=None):
    if not await admin_check(i): return
    await i.response.defer(ephemeral=True)
    check = (lambda m: m.author==member) if member else None
    deleted = await i.channel.purge(limit=amount if not member else amount*3, check=check)
    await log_action(i.guild,"🗑️ حذف رسائل",i.user,i.channel,f"{len(deleted)} رسالة")
    await i.followup.send(f"✅ حُذفت {len(deleted)} رسالة",ephemeral=True)

# ══════════════════════════════════════════════
#  ROLES
# ══════════════════════════════════════════════
@tree.command(name="role_add", description="➕ إعطاء رتبة")
@app_commands.checks.has_permissions(manage_roles=True)
async def role_add(i, member: discord.Member, role: discord.Role, reason: str=""):
    if role >= i.user.top_role: return await i.response.send_message("❌ الرتبة أعلى!", ephemeral=True)
    await member.add_roles(role, reason=reason)
    await log_action(i.guild,"➕ رتبة",i.user,member,role.name)
    await i.response.send_message(f"✅ {member.mention} ← {role.mention}")

@tree.command(name="role_remove", description="➖ سحب رتبة")
@app_commands.checks.has_permissions(manage_roles=True)
async def role_remove(i, member: discord.Member, role: discord.Role):
    await member.remove_roles(role)
    await log_action(i.guild,"➖ رتبة سُحبت",i.user,member,role.name)
    await i.response.send_message(f"✅ سُحبت {role.mention} من {member.mention}")

@tree.command(name="role_create", description="✨ إنشاء رتبة")
@app_commands.checks.has_permissions(manage_roles=True)
async def role_create(i, name: str, color: str="ffffff", hoist: bool=False, mentionable: bool=False):
    try:
        r = await i.guild.create_role(name=name, color=discord.Color(int(color.strip("#"),16)), hoist=hoist, mentionable=mentionable)
        await i.response.send_message(f"✅ {r.mention}")
    except: await i.response.send_message("❌ لون غير صالح",ephemeral=True)

@tree.command(name="role_delete", description="🗑️ حذف رتبة")
@app_commands.checks.has_permissions(manage_roles=True)
async def role_delete(i, role: discord.Role):
    n=role.name; await role.delete()
    await i.response.send_message(f"✅ حُذفت **{n}**")

@tree.command(name="roles", description="🏷️ قائمة الرتب")
async def roles_list(i):
    roles = sorted([r for r in i.guild.roles if r.name!="@everyone"],key=lambda r:r.position,reverse=True)
    e = discord.Embed(title="🏷️ الرتب",color=0x9B59B6)
    e.description = "\n".join(f"{r.mention} `{len(r.members)}`" for r in roles[:25])
    await i.response.send_message(embed=e)

# ══════════════════════════════════════════════
#  CHANNELS
# ══════════════════════════════════════════════
@tree.command(name="channel_create", description="✨ إنشاء شانيل")
@app_commands.checks.has_permissions(manage_channels=True)
async def channel_create(i, name: str, type: str="text", category: discord.CategoryChannel=None):
    g=i.guild
    if   type=="text":     ch=await g.create_text_channel(name,category=category)
    elif type=="voice":    ch=await g.create_voice_channel(name,category=category)
    elif type=="stage":    ch=await g.create_stage_channel(name,category=category,topic=name)
    elif type=="category": ch=await g.create_category(name)
    else: return await i.response.send_message("❌ text/voice/stage/category",ephemeral=True)
    await i.response.send_message(f"✅ {getattr(ch,'mention',name)}")

@tree.command(name="channel_delete", description="🗑️ حذف شانيل")
@app_commands.checks.has_permissions(manage_channels=True)
async def channel_delete(i, channel: discord.TextChannel):
    n=channel.name; await channel.delete()
    await i.response.send_message(f"✅ حُذف **{n}**")

@tree.command(name="channel_lock", description="🔒 قفل شانيل")
@app_commands.checks.has_permissions(manage_channels=True)
async def channel_lock(i, channel: discord.TextChannel=None):
    ch=channel or i.channel
    ow=ch.overwrites_for(i.guild.default_role); ow.send_messages=False
    await ch.set_permissions(i.guild.default_role,overwrite=ow)
    await i.response.send_message(f"🔒 {ch.mention}")

@tree.command(name="channel_unlock", description="🔓 فتح شانيل")
@app_commands.checks.has_permissions(manage_channels=True)
async def channel_unlock(i, channel: discord.TextChannel=None):
    ch=channel or i.channel
    ow=ch.overwrites_for(i.guild.default_role); ow.send_messages=True
    await ch.set_permissions(i.guild.default_role,overwrite=ow)
    await i.response.send_message(f"🔓 {ch.mention}")

# ══════════════════════════════════════════════
#  TICKET
# ══════════════════════════════════════════════
@tree.command(name="ticket_close", description="🔒 إغلاق تذكرة")
async def ticket_close(i):
    gid,cid = str(i.guild.id),str(i.channel.id)
    if gid not in tickets_db or cid not in tickets_db.get(gid,{}):
        return await i.response.send_message("❌ هذا ليس شانيل تذكرة!",ephemeral=True)
    tickets_db[gid][cid]["status"]="closed"; save("tickets.json",tickets_db)
    await i.response.send_message("🔒 جارٍ الإغلاق...")
    await asyncio.sleep(5)
    await i.channel.delete(reason=f"إغلاق بواسطة {i.user}")

# ══════════════════════════════════════════════
#  LEVELS
# ══════════════════════════════════════════════
@tree.command(name="rank", description="📊 مستواك")
async def rank(i, member: discord.Member=None):
    m=member or i.user
    gid,uid=str(i.guild.id),str(m.id)
    xp=levels_db.get(gid,{}).get(uid,0)
    lvl,cur=get_level(xp); need=xp_for_level(lvl+1)
    filled=int((cur/need)*20)
    bar="█"*filled+"░"*(20-filled)
    e=discord.Embed(title=f"📊 {m.display_name}",color=0x7289DA)
    e.set_thumbnail(url=m.display_avatar.url)
    e.add_field(name="🏆 مستوى",value=str(lvl),inline=True)
    e.add_field(name="⭐ XP",value=str(xp),inline=True)
    e.add_field(name="📈 للتالي",value=f"{cur}/{need}",inline=True)
    e.add_field(name="📊 تقدم",value=f"`{bar}` {int(cur/need*100)}%",inline=False)
    await i.response.send_message(embed=e)

@tree.command(name="leaderboard", description="🏆 الصدارة")
async def leaderboard(i):
    gid=str(i.guild.id)
    data=sorted(levels_db.get(gid,{}).items(),key=lambda x:x[1],reverse=True)[:10]
    medals=["🥇","🥈","🥉"]+["🏅"]*7
    e=discord.Embed(title="🏆 لوحة الصدارة",color=0xFFD700)
    for n,(uid,xp) in enumerate(data):
        m=i.guild.get_member(int(uid))
        nm=m.display_name if m else f"ID:{uid}"
        lvl,_=get_level(xp)
        e.add_field(name=f"{medals[n]} #{n+1} {nm}",value=f"مستوى {lvl} | {xp} XP",inline=False)
    await i.response.send_message(embed=e)

@tree.command(name="give_xp", description="⭐ إعطاء XP")
@app_commands.checks.has_permissions(administrator=True)
async def give_xp(i, member: discord.Member, amount: int):
    if not await admin_check(i): return
    gid,uid=str(i.guild.id),str(member.id)
    if gid not in levels_db: levels_db[gid]={}
    if uid not in levels_db[gid]: levels_db[gid][uid]=0
    old=levels_db[gid][uid]; levels_db[gid][uid]+=amount
    save("levels.json",levels_db)
    await check_levelup(i.guild,member,old,levels_db[gid][uid])
    await i.response.send_message(f"✅ {member.mention} +{amount} XP")

# ══════════════════════════════════════════════
#  INFO
# ══════════════════════════════════════════════
@tree.command(name="userinfo", description="👤 معلومات عضو")
async def userinfo(i, member: discord.Member=None):
    m=member or i.user
    gid,uid=str(i.guild.id),str(m.id)
    xp=levels_db.get(gid,{}).get(uid,0); lvl,_=get_level(xp)
    warns=len(warns_db.get(gid,{}).get(uid,[]))
    e=discord.Embed(title=f"👤 {m}",color=m.color or discord.Color.blurple())
    e.set_thumbnail(url=m.display_avatar.url)
    e.add_field(name="🆔 ID",        value=f"`{m.id}`",inline=True)
    e.add_field(name="🏆 مستوى",     value=str(lvl),inline=True)
    e.add_field(name="⚠️ تحذيرات",  value=str(warns),inline=True)
    e.add_field(name="📅 ديسكورد",   value=f"<t:{int(m.created_at.timestamp())}:R>",inline=True)
    e.add_field(name="📅 السيرفر",   value=f"<t:{int(m.joined_at.timestamp())}:R>",inline=True)
    e.add_field(name="🏷️ أعلى رتبة",value=m.top_role.mention,inline=True)
    if m.is_timed_out():
        e.add_field(name="⏱️ تايم اوت",value=f"<t:{int(m.timed_out_until.timestamp())}:R>",inline=False)
    roles=[r.mention for r in m.roles if r.name!="@everyone"][:15]
    if roles: e.add_field(name=f"🏷️ الرتب ({len(roles)})",value=" ".join(roles),inline=False)
    await i.response.send_message(embed=e)

@tree.command(name="serverinfo", description="🏠 معلومات السيرفر")
async def serverinfo(i):
    g=i.guild
    online=sum(1 for m in g.members if str(m.status)!="offline")
    bots=sum(1 for m in g.members if m.bot)
    e=discord.Embed(title=f"🏠 {g.name}",color=0x7289DA)
    if g.icon: e.set_thumbnail(url=g.icon.url)
    if g.banner: e.set_image(url=g.banner.url)
    e.add_field(name="👑 الأونر",     value=g.owner.mention,inline=True)
    e.add_field(name="👥 الأعضاء",   value=f"{g.member_count-bots}",inline=True)
    e.add_field(name="🤖 البوتات",   value=str(bots),inline=True)
    e.add_field(name="📢 الشانيلز",  value=str(len(g.channels)),inline=True)
    e.add_field(name="🏷️ الرتب",    value=str(len(g.roles)),inline=True)
    e.add_field(name="🟢 نشيطين",    value=str(online),inline=True)
    e.add_field(name="😀 إيموجيز",   value=str(len(g.emojis)),inline=True)
    e.add_field(name="🛡️ حماية",    value=str(g.verification_level).split(".")[-1].upper(),inline=True)
    e.add_field(name="📅 تأسّس",     value=f"<t:{int(g.created_at.timestamp())}:F>",inline=False)
    await i.response.send_message(embed=e)

@tree.command(name="logs", description="📋 آخر الأكشنات")
@app_commands.checks.has_permissions(administrator=True)
async def view_logs(i):
    gid=str(i.guild.id); data=logs_db.get(gid,[])
    if not data: return await i.response.send_message("لا يوجد لوجات",ephemeral=True)
    e=discord.Embed(title="📋 آخر 10 أكشنات",color=0xFFA500)
    for x in data[-10:][::-1]:
        e.add_field(name=x["action"],
            value=f"**هدف:** {x['target']}\n**مشرف:** {x['moderator']}\n**وقت:** {x['ts'][:19].replace('T',' ')}",
            inline=False)
    await i.response.send_message(embed=e,ephemeral=True)

@tree.command(name="setup", description="⚙️ إعداد البوت")
@app_commands.checks.has_permissions(administrator=True)
async def setup(i, log_channel: discord.TextChannel=None, welcome_channel: discord.TextChannel=None,
                auto_role: discord.Role=None, mod_role: discord.Role=None):
    if not await admin_check(i): return
    gid=str(i.guild.id)
    if gid not in settings_db: settings_db[gid]={}
    if log_channel:     settings_db[gid]["log_channel"]    =str(log_channel.id)
    if welcome_channel: settings_db[gid]["welcome_channel"]=str(welcome_channel.id)
    if auto_role:       settings_db[gid]["auto_role"]      =str(auto_role.id)
    if mod_role:        settings_db[gid]["mod_role"]       =str(mod_role.id)
    save("settings.json",settings_db)
    e=discord.Embed(title="✅ إعداد",color=0x2ECC71)
    if log_channel:     e.add_field(name="📋 لوج",   value=log_channel.mention,    inline=True)
    if welcome_channel: e.add_field(name="👋 ترحيب", value=welcome_channel.mention, inline=True)
    if auto_role:       e.add_field(name="🏷️ رتبة", value=auto_role.mention,       inline=True)
    await i.response.send_message(embed=e)

@tree.command(name="protection", description="🛡️ إعدادات الحماية")
@app_commands.checks.has_permissions(administrator=True)
async def protection(i, anti_spam: bool=None, anti_raid: bool=None,
                     anti_webhook: bool=None, anti_links: bool=None, anti_new_accounts: bool=None):
    if not await admin_check(i): return
    gid=str(i.guild.id)
    if gid not in settings_db: settings_db[gid]={}
    changes=[]
    for k,v,l in [("anti_spam",anti_spam,"سبام"),("anti_raid",anti_raid,"ريد"),
                  ("anti_webhook",anti_webhook,"ويبهوك"),("anti_links",anti_links,"روابط"),
                  ("anti_new_accounts",anti_new_accounts,"حسابات جديدة")]:
        if v is not None:
            settings_db[gid][k]=v
            changes.append(f"{'✅' if v else '❌'} {l}: {'مفعّل' if v else 'معطّل'}")
    save("settings.json",settings_db)
    e=discord.Embed(title="🛡️ الحماية",description="\n".join(changes) or "لا تغييرات",color=0x3498DB)
    await i.response.send_message(embed=e)


# ══════════════════════════════════════════════
#  ANTI-NUKE + LOCKDOWN COMMANDS
# ══════════════════════════════════════════════

@tree.command(name="lockdown", description="🔒 قفّل كل شانيلات السيرفر فوراً")
@app_commands.checks.has_permissions(administrator=True)
async def lockdown_cmd(i: discord.Interaction, reason: str = "أمر يدوي من الإدارة"):
    if not await admin_check(i): return
    await i.response.defer(ephemeral=True)
    await lockdown_guild(i.guild, reason)
    await i.followup.send(f"🔒 تم قفل السيرفر — السبب: {reason}", ephemeral=True)


@tree.command(name="unlock_server", description="🔓 ارفع قفل السيرفر")
@app_commands.checks.has_permissions(administrator=True)
async def unlock_cmd(i: discord.Interaction):
    await i.response.defer(ephemeral=True)
    await unlock_guild(i.guild)
    await i.followup.send("🔓 السيرفر مفتوح ✅", ephemeral=True)


@tree.command(name="whitelist_add", description="🛡️ أضف عضو للقائمة البيضاء (محصّن من الحماية)")
@app_commands.checks.has_permissions(administrator=True)
async def whitelist_add(i: discord.Interaction, member: discord.Member):
    if not await admin_check(i): return
    OWNER_IDS.add(member.id)
    await i.response.send_message(f"✅ {member.mention} محصّن من جميع أنظمة الحماية", ephemeral=True)
    await log_action(i.guild, "🛡️ Whitelist", bot.user, member, f"أضافه {i.user}")


@tree.command(name="whitelist_remove", description="❌ أزل عضو من القائمة البيضاء")
@app_commands.checks.has_permissions(administrator=True)
async def whitelist_remove(i: discord.Interaction, member: discord.Member):
    if not await admin_check(i): return
    OWNER_IDS.discard(member.id)
    await i.response.send_message(f"❌ {member.mention} أُزيل من القائمة البيضاء", ephemeral=True)


@tree.command(name="nuke_scan", description="🔍 فحص السيرفر عن أي تهديدات حالية")
@app_commands.checks.has_permissions(administrator=True)
async def nuke_scan(i: discord.Interaction):
    if not await admin_check(i): return
    await i.response.defer(thinking=True)
    g    = i.guild
    rpt  = []
    now  = datetime.now(timezone.utc)

    # فحص الأعضاء الجدد
    new_members = [m for m in g.members if (now - m.joined_at.replace(tzinfo=timezone.utc)).days < 1 and not m.bot]
    rpt.append(f"🆕 أعضاء دخلوا اليوم: **{len(new_members)}**")

    # أعضاء بحسابات قديمة جداً + ما عندهم أي نشاط = selfbot احتمال
    suspicious = [m for m in g.members if not m.bot and len(m.roles) == 1
                  and (now - m.joined_at.replace(tzinfo=timezone.utc)).days > 7]
    rpt.append(f"👻 أعضاء بدون رتبة (محتمل selfbot): **{len(suspicious)}**")

    # ويبهوكات في السيرفر
    total_wh = 0
    for ch in g.text_channels:
        try:
            whs = await ch.webhooks()
            total_wh += len(whs)
        except: pass
    rpt.append(f"🕷️ ويبهوكات في السيرفر: **{total_wh}** {'⚠️ راجعها!' if total_wh > 3 else '✅'}")

    # أعضاء بصلاحيات أدمن
    admins = [m for m in g.members if not m.bot and m.guild_permissions.administrator]
    rpt.append(f"👑 أعضاء بصلاحية أدمن: **{len(admins)}** {'⚠️ كثير!' if len(admins) > 5 else '✅'}")

    # حالة اللوك داون
    gid = str(g.id)
    rpt.append(f"🔒 حالة اللوك داون: {'🔴 مقفّل' if lockdown_mode.get(gid) else '🟢 مفتوح'}")

    # whitelist
    rpt.append(f"🛡️ القائمة البيضاء: **{len(OWNER_IDS)}** عضو")

    e = discord.Embed(title="🔍 Nuke Scan — تقرير التهديدات",
        description="\n".join(rpt), color=0x9B59B6,
        timestamp=datetime.now(timezone.utc))
    e.set_footer(text=f"فحص بواسطة {i.user}")
    await i.followup.send(embed=e)


@tree.command(name="purge_webhooks", description="🕷️ احذف كل الويبهوكات من السيرفر")
@app_commands.checks.has_permissions(administrator=True)
async def purge_webhooks(i: discord.Interaction):
    if not await admin_check(i): return
    await i.response.defer(thinking=True)
    deleted = 0
    for ch in i.guild.text_channels:
        try:
            for wh in await ch.webhooks():
                await wh.delete(reason="أمر purge_webhooks")
                deleted += 1
        except: pass
    await i.followup.send(f"🕷️ تم حذف **{deleted}** ويبهوك من السيرفر ✅")
    await log_action(i.guild, "🕷️ Purge Webhooks", bot.user, i.user, f"حُذف {deleted} ويبهوك")


@tree.command(name="anti_nuke_status", description="📊 شوف حالة كل أنظمة الحماية")
@app_commands.checks.has_permissions(administrator=True)
async def anti_nuke_status(i: discord.Interaction):
    if not await admin_check(i): return
    gid = str(i.guild.id)
    s   = settings_db.get(gid, {})
    systems = [
        ("🚫 Anti Spam",           s.get("anti_spam", True)),
        ("🛡️ Anti Raid",          s.get("anti_raid", True)),
        ("🕷️ Anti Webhook",       s.get("anti_webhook", True)),
        ("🔗 Anti Links",          s.get("anti_links", False)),
        ("📨 Anti Invites",        s.get("anti_invites", True)),
        ("👶 Anti New Accounts",   s.get("anti_new_accounts", True)),
        ("🤐 Anti Bad Words",      s.get("anti_badwords", True)),
        ("🎭 Anti Anonymous",      True),
        ("☠️ Anti Token Grabber",  True),
        ("☣️ Anti Dangerous Files",True),
        ("💥 Mass Ban Detection",  True),
        ("💣 Channel Nuke Detect", True),
        ("🔥 Role Nuke Detect",    True),
        ("⚠️ Permission Escalation Alert", True),
        ("🔒 Lockdown Ready",      True),
        ("👻 Coordinated Raid Detect", True),
    ]
    desc = "\n".join(f"{'✅' if v else '❌'} {name}" for name, v in systems)
    e = discord.Embed(title="📊 Anti-Nuke Status", description=desc,
        color=0x2ECC71 if all(v for _,v in systems) else 0xFF8C00,
        timestamp=datetime.now(timezone.utc))
    e.add_field(name="🛡️ القائمة البيضاء", value=f"{len(OWNER_IDS)} عضو محصّن", inline=True)
    e.add_field(name="🔒 اللوك داون", value="مفعّل 🔴" if lockdown_mode.get(gid) else "معطّل 🟢", inline=True)
    await i.response.send_message(embed=e)

# ══════════════════════════════════════════════
#  AUTO FIX — يفحص كل شي ويصلح تلقائياً
# ══════════════════════════════════════════════

# helper: امسح رسائل شانيل
async def clear_channel(ch):
    """امسح الشانيل بسرعة — bulk أولاً"""
    try:
        msgs = [m async for m in ch.history(limit=100)]
        if not msgs:
            return
        # bulk_delete يمسح حتى 100 رسالة بـ call واحد (أسرع بكثير)
        try:
            await ch.delete_messages(msgs)
        except discord.errors.HTTPException:
            # رسائل أقدم من 14 يوم ما تنمسح bulk → امسح اللي نقدر
            for m in msgs:
                try:
                    await m.delete()
                except:
                    pass
    except:
        pass

# helper: بحث مرن
def fch(guild, *kws):
    for kw in kws:
        for ch in guild.text_channels:
            if kw in ch.name.lower().replace("│","").replace("|",""):
                return ch
    return None

@tree.command(name="auto_fix", description="🤖 يفحص السيرفر كامل ويصلح كل شي تلقائياً")
@app_commands.checks.has_permissions(administrator=True)
async def auto_fix(interaction: discord.Interaction):
    if not await admin_check(interaction): return
    await interaction.response.defer(thinking=True)
    g   = interaction.guild
    gid = str(g.id)
    settings_db.setdefault(gid, {})
    s   = settings_db[gid]
    report = []

    # ══ 1. ابحث عن الشانيلز الحيوية ══
    rules_ch  = fch(g, "قوانين", "rules")
    guide_ch  = fch(g, "دليل", "guide")
    ticket_ch = fch(g, "تذكرة", "ticket")
    verify_ch = fch(g, "تحقق", "verify")
    welcome_ch= fch(g, "ترحيب", "welcome")
    log_ch    = fch(g, "سجل-الاكشنات", "سجل", "log-channel", "logs", "log")
    level_ch  = fch(g, "صدارة", "لوحة", "leaderboard", "levels")
    role_ch   = fch(g, "اختر-رتبتك", "الرتب", "roles-pick", "choose-role")

    # ══ 2. حفظ الـ IDs في settings ══
    for key, ch in [
        ("log_channel",     log_ch),
        ("welcome_channel", welcome_ch),
        ("ticket_channel",  ticket_ch),
        ("level_channel",   level_ch),
    ]:
        if ch: s[key] = str(ch.id)
    s.update({
        "anti_spam": True, "anti_raid": True,
        "anti_webhook": True, "anti_new_accounts": True,
        "levels_enabled": True, "raid_limit": 4
    })
    # auto_role → أول رتبة عضو
    for rname in ["✅ عضو موثّق", "عضو موثّق", "عضو", "member"]:
        r = discord.utils.find(lambda ro: rname in ro.name, g.roles)
        if r: s["auto_role"] = str(r.id); break
    save("settings.json", settings_db)

    # ══ 3. افحص كل شانيل وصلّح لو فاضي أو غلط ══

    # ─ القوانين ─
    if rules_ch:
        await clear_channel(rules_ch)
        e = discord.Embed(title="📜 قوانين السيرفر",
            description="**اقرأ القوانين بعناية — الجهل بها لا يعفي من العقوبة**\n​",
            color=0xFF4500)
        for nm, vl in [
            ("1️⃣ الاحترام المتبادل",    "احترم جميع الأعضاء. المسبّة والإهانة والتنمر محظور تماماً."),
            ("2️⃣ ممنوع السبام",          "لا ترسل رسائل متكررة أو رموز تعبيرية كثيرة أو منشنات بلا سبب."),
            ("3️⃣ ممنوع الإعلان",         "لا تعلن عن سيرفرات أو قنوات أو مشاريع بدون إذن مسبق."),
            ("4️⃣ المحتوى المناسب",       "ممنوع نشر محتوى +18 أو عنف أو مواد مسيئة."),
            ("5️⃣ ممنوع الـ NSFW",        "أي محتوى جنسي أو مقرف = باند فوري بلا تحذير."),
            ("6️⃣ خصوصية الأعضاء",       "لا تنشر معلومات شخصية لأحد بدون إذنه."),
            ("7️⃣ اتبع توجيهات الإدارة", "قرارات الإدارة نهائية. الجدال المفرط يؤدي للطرد."),
            ("8️⃣ لا للعنصرية",           "أي تمييز بسبب الجنس أو الدين أو القومية = باند فوري."),
            ("9️⃣ المقاطع الصوتية",       "ممنوع التشويش أو الضجيج المقصود في الغرف الصوتية."),
            ("🔟 الملفات والروابط",       "ممنوع مشاركة ملفات ضارة أو روابط مشبوهة أو احتيالية."),
        ]: e.add_field(name=nm, value=vl, inline=False)
        e.set_footer(text=f"سيرفر {g.name} • الإدارة")
        await rules_ch.send(embed=e)
        report.append(f"📜 القوانين — ✅ نُشرت")
    else:
        report.append("⚠️ ما لقيت شانيل القوانين")

    # ─ دليل السيرفر ─
    if guide_ch:
        await clear_channel(guide_ch)
        e = discord.Embed(title="🗺️ دليل السيرفر الكامل",
            description=f"**مرحباً في {g.name}!** هنا تجد كل ما تحتاجه 👇\n​",
            color=0x00BCD4)
        for nm, vl in [
            ("🚪 كيف أبدأ؟",        "١. اقرأ القوانين 📜\n٢. تحقق في شانيل التحقق ✅\n٣. اختر اهتماماتك من شانيل الرتب 🎖️"),
            ("🏷️ الرتب",           "الرتب تُمنح تلقائياً بناءً على نشاطك. كل ما راسلت أكثر، كل ما رقيت مستوى!"),
            ("⭐ نظام المستويات",   "كل رسالة = XP. /rank لمستواك، /leaderboard للصدارة."),
            ("🎫 الدعم",            "اضغط زر التذكرة في شانيل التذاكر وسيرد عليك فريق الدعم."),
            ("🎮 قنوات الألعاب",   "خذ رتبة لعبتك وسيظهر شانيلها تلقائياً!"),
            ("💎 VIP",              "VIP = قنوات خاصة + مزايا حصرية. تواصل مع الإدارة."),
            ("🛡️ الحماية",        "البوت يحمي 24/7 من السبام والريد والويبهوك."),
            ("🎙️ الأوامر",         "`/rank` ◈ `/leaderboard` ◈ `/userinfo` ◈ `/serverinfo`"),
        ]: e.add_field(name=nm, value=vl, inline=False)
        e.set_footer(text=f"{g.name} • دليل الأعضاء")
        await guide_ch.send(embed=e)
        report.append(f"🗺️ الدليل — ✅ نُشر")
    else:
        report.append("⚠️ ما لقيت شانيل الدليل")

    # ─ التذاكر ─ (امسح وأعد مباشرة)
    if ticket_ch:
        await clear_channel(ticket_ch)
        e = discord.Embed(title="🎫 نظام التذاكر",
            description=(
                "**هل تحتاج مساعدة؟**\n\n"
                "اضغط الزر أدناه لفتح تذكرة خاصة مع فريق الدعم 👇\n\n"
                "⏱️ سيرد عليك فريق الدعم في أقرب وقت\n"
                "🔒 التذكرة خاصة بينك وبين الإدارة فقط\n"
                "📌 يمكنك فتح تذكرة واحدة فقط في نفس الوقت"
            ), color=0x5865F2)
        e.set_footer(text=f"{g.name} • نظام التذاكر")
        await ticket_ch.send(embed=e, view=TicketButton())
        s["ticket_channel"] = str(ticket_ch.id)
        save("settings.json", settings_db)
        report.append(f"🎫 التذاكر — ✅ زر واحد نظيف")
    else:
        report.append("⚠️ ما لقيت شانيل التذاكر")

    # ─ التحقق ─ (امسح وأعد مباشرة)
    if verify_ch:
        await clear_channel(verify_ch)
        e = discord.Embed(title="✅ التحقق من الهوية",
            description=(
                f"**مرحباً بك في {g.name}!** 🎉\n\n"
                "لتفعيل حسابك والوصول لجميع القنوات:\n\n"
                "📌 اقرأ القوانين أولاً\n"
                "✅ ثم اضغط الزر أدناه للتحقق\n\n"
                "⚠️ **بالضغط على الزر أنت توافق على جميع قوانين السيرفر**"
            ), color=0x2ECC71)
        e.set_footer(text=f"{g.name} • نظام التحقق")
        await verify_ch.send(embed=e, view=VerifyView())
        report.append(f"✅ التحقق — ✅ زر التحقق نُشر")
    else:
        report.append("⚠️ ما لقيت شانيل التحقق")

    # ─ الترحيب ─
    if welcome_ch:
        s["welcome_channel"] = str(welcome_ch.id)
        save("settings.json", settings_db)
        report.append(f"✅ الترحيب — شانيل {welcome_ch.mention} مُعدّ (يظهر لما أحد يدخل)")
    else:
        report.append("⚠️ ما لقيت شانيل الترحيب")

    # ─ السجل ─
    if log_ch:
        s["log_channel"] = str(log_ch.id)
        save("settings.json", settings_db)
        # اختبار: بعث embed تجريبي
        e = discord.Embed(title="📋 السجل مفعّل ✅",
            description="كل الأكشنات ستظهر هنا بشكل مرتب 🗂️",
            color=0xFFA500, timestamp=datetime.now(timezone.utc))
        e.add_field(name="🤖 البوت", value=g.me.mention, inline=True)
        e.add_field(name="📅 وقت الفحص", value=f"<t:{int(datetime.now(timezone.utc).timestamp())}:F>", inline=True)
        await log_ch.send(embed=e)
        report.append(f"📋 السجل — مُفعّل في {log_ch.mention}")
    else:
        report.append("⚠️ ما لقيت شانيل السجل")

    # ─ فحص التذاكر المفتوحة الوهمية (شانيل محذوف بس مسجّل) ─
    cleaned = 0
    if gid in tickets_db:
        for cid in list(tickets_db[gid].keys()):
            if tickets_db[gid][cid].get("status") == "open":
                if not g.get_channel(int(cid)):
                    tickets_db[gid][cid]["status"] = "closed"
                    cleaned += 1
        save("tickets.json", tickets_db)
    if cleaned:
        report.append(f"🧹 نظّفت {cleaned} تذكرة وهمية من السجل")

    # ─ فحص الإحصائيات الصوتية ─
    bots   = sum(1 for m in g.members if m.bot)
    humans = g.member_count - bots
    online = len(g.voice_channels and [m for vc in g.voice_channels for m in vc.members] or [])
    stat_map = {
        "الأعضاء": f"👥 الأعضاء: {humans}",
        "البوتات": f"🤖 البوتات: {bots}",
        "الشانيلز": f"🎮 الشانيلز: {len(g.channels)}",
        "الرتب":   f"🏆 الرتب: {len(g.roles)}",
        "نشيطين":  f"📈 في الصوت: {online}",
    }
    stat_fixed = 0
    for vc in g.voice_channels:
        for kw, new_name in stat_map.items():
            if kw in vc.name and vc.name != new_name:
                try: await vc.edit(name=new_name); stat_fixed += 1
                except: pass
                await asyncio.sleep(0.5)
                break
    if stat_fixed:
        report.append(f"📊 الإحصائيات — حُدّثت {stat_fixed} شانيل صوتي")
    else:
        report.append(f"✅ الإحصائيات — محدّثة")

    # ─ فحص إعدادات الحماية ─
    report.append("🛡️ الحماية — anti-spam/raid/webhook/new-accounts مفعّلة")

    # ══ رد نهائي ══
    desc = "\n".join(report)
    e = discord.Embed(
        title="🤖 Auto Fix — تقرير كامل",
        description=desc,
        color=discord.Color.green(),
        timestamp=datetime.now(timezone.utc)
    )
    e.set_footer(text=f"فحص بواسطة {interaction.user} • {g.name}")
    await interaction.followup.send(embed=e)


# ══════════════════════════════════════════════
#  POST CONTENT — أوامر نشر المحتوى اليدوي
# ══════════════════════════════════════════════

@tree.command(name="post_rules", description="📜 انشر القوانين في أي شانيل")
@app_commands.checks.has_permissions(administrator=True)
async def post_rules(i: discord.Interaction, channel: discord.TextChannel):
    if not await admin_check(i): return
    await i.response.defer(ephemeral=True)
    # مسح الرسائل القديمة
    try:
        msgs = [m async for m in channel.history(limit=50)]
        if msgs:
            try: await channel.delete_messages(msgs)
            except:
                for m in msgs:
                    try: await m.delete(); await asyncio.sleep(0.3)
                    except: pass
    except: pass

    e = discord.Embed(
        title="📜 قوانين السيرفر",
        description="**اقرأ القوانين بعناية — الجهل بها لا يعفي من العقوبة**\n​",
        color=0xFF4500
    )
    rules_list = [
        ("1️⃣ الاحترام المتبادل",   "احترم جميع الأعضاء. المسبّة والإهانة والتنمر محظور تماماً."),
        ("2️⃣ ممنوع السبام",         "لا ترسل رسائل متكررة أو رموز تعبيرية كثيرة أو منشنات بلا سبب."),
        ("3️⃣ ممنوع الإعلان",        "لا تعلن عن سيرفرات أو قنوات أو مشاريع بدون إذن مسبق."),
        ("4️⃣ المحتوى المناسب",      "ممنوع نشر محتوى +18 أو عنف أو مواد مسيئة."),
        ("5️⃣ ممنوع الـ NSFW",       "أي محتوى جنسي أو مقرف = باند فوري بلا تحذير."),
        ("6️⃣ خصوصية الأعضاء",      "لا تنشر معلومات شخصية لأحد بدون إذنه."),
        ("7️⃣ اتبع توجيهات الإدارة","قرارات الإدارة نهائية. الجدال المفرط يؤدي للطرد."),
        ("8️⃣ لا للعنصرية",          "أي تمييز بسبب الجنس أو الدين أو القومية = باند فوري."),
        ("9️⃣ المقاطع الصوتية",      "ممنوع التشويش أو الضجيج المقصود في الغرف الصوتية."),
        ("🔟 الملفات والروابط",      "ممنوع مشاركة ملفات ضارة أو روابط مشبوهة أو احتيالية."),
    ]
    for name, val in rules_list:
        e.add_field(name=name, value=val, inline=False)
    e.set_footer(text=f"سيرفر {i.guild.name} • الإدارة")
    await channel.send(embed=e)
    await i.followup.send(f"✅ القوانين نُشرت في {channel.mention}", ephemeral=True)


@tree.command(name="post_guide", description="🗺️ انشر دليل السيرفر في أي شانيل")
@app_commands.checks.has_permissions(administrator=True)
async def post_guide(i: discord.Interaction, channel: discord.TextChannel):
    if not await admin_check(i): return
    await i.response.defer(ephemeral=True)
    try:
        msgs = [m async for m in channel.history(limit=50)]
        if msgs:
            try: await channel.delete_messages(msgs)
            except:
                for m in msgs:
                    try: await m.delete(); await asyncio.sleep(0.3)
                    except: pass
    except: pass

    e = discord.Embed(
        title="🗺️ دليل السيرفر الكامل",
        description=f"**مرحباً في {i.guild.name}!** هنا تجد كل ما تحتاجه 👇\n​",
        color=0x00BCD4
    )
    guide_items = [
        ("🚪 كيف أبدأ؟",        "١. اقرأ القوانين 📜\n٢. تحقق من هويتك في شانيل التحقق ✅\n٣. اختر اهتماماتك من شانيل الرتب 🎖️"),
        ("🏷️ الرتب",           "الرتب تُمنح تلقائياً بناءً على نشاطك في السيرفر. كل ما راسلت أكثر، كل ما رقيت مستوى!"),
        ("⭐ نظام المستويات",   "كل رسالة = XP. اكتب /rank لتشوف مستواك الحالي، و/leaderboard لترى الصدارة."),
        ("🎫 الدعم والمساعدة", "اضغط على زر التذكرة في قناة التذاكر وسيرد عليك فريق الدعم قريباً."),
        ("🎮 قنوات الألعاب",   "خذ رتبة لعبتك من شانيل اختر رتبتك وسيظهر لك شانيل اللعبة تلقائياً!"),
        ("💎 VIP",              "VIP يحصل على قنوات خاصة ومزايا حصرية. تواصل مع الإدارة للاستفسار."),
        ("🛡️ الحماية",        "البوت يحمي السيرفر 24/7 من السبام والريد والويبهوك والحسابات الوهمية."),
        ("🎙️ الأوامر",         "`/rank` ◈ `/leaderboard` ◈ `/userinfo` ◈ `/serverinfo` ◈ `/warns`"),
    ]
    for name, val in guide_items:
        e.add_field(name=name, value=val, inline=False)
    e.set_footer(text=f"{i.guild.name} • دليل الأعضاء")
    await channel.send(embed=e)
    await i.followup.send(f"✅ الدليل نُشر في {channel.mention}", ephemeral=True)


@tree.command(name="post_ticket", description="🎫 انشر زر التذكرة في أي شانيل")
@app_commands.checks.has_permissions(administrator=True)
async def post_ticket(i: discord.Interaction, channel: discord.TextChannel):
    if not await admin_check(i): return
    await i.response.defer(ephemeral=True)
    # مسح كل الرسائل القديمة (يحل مشكلة التذاكر المكررة)
    try:
        msgs = [m async for m in channel.history(limit=100)]
        if msgs:
            try: await channel.delete_messages(msgs)
            except:
                for m in msgs:
                    try: await m.delete(); await asyncio.sleep(0.3)
                    except: pass
    except: pass

    gid = str(i.guild.id)
    settings_db.setdefault(gid, {})["ticket_channel"] = str(channel.id)
    save("settings.json", settings_db)

    e = discord.Embed(
        title="🎫 نظام التذاكر",
        description=(
            "**هل تحتاج مساعدة؟**\n\n"
            "اضغط الزر أدناه لفتح تذكرة خاصة مع فريق الدعم 👇\n\n"
            "⏱️ سيرد عليك فريق الدعم في أقرب وقت\n"
            "🔒 التذكرة خاصة بينك وبين الإدارة فقط\n"
            "📌 يمكنك فتح تذكرة واحدة فقط في نفس الوقت"
        ),
        color=0x5865F2
    )
    e.set_footer(text=f"{i.guild.name} • نظام التذاكر")
    await channel.send(embed=e, view=TicketButton())
    await i.followup.send(f"✅ زر التذكرة نُشر في {channel.mention}", ephemeral=True)


@tree.command(name="post_verify", description="✅ انشر زر التحقق في أي شانيل")
@app_commands.checks.has_permissions(administrator=True)
async def post_verify(i: discord.Interaction, channel: discord.TextChannel):
    if not await admin_check(i): return
    await i.response.defer(ephemeral=True)
    try:
        msgs = [m async for m in channel.history(limit=50)]
        if msgs:
            try: await channel.delete_messages(msgs)
            except:
                for m in msgs:
                    try: await m.delete(); await asyncio.sleep(0.3)
                    except: pass
    except: pass

    # VerifyView معرّفة globally أعلى الملف

    e = discord.Embed(
        title="✅ التحقق من الهوية",
        description=(
            f"**مرحباً بك في {i.guild.name}!** 🎉\n\n"
            "لتفعيل حسابك والوصول لجميع القنوات:\n\n"
            "📌 اقرأ القوانين أولاً\n"
            "✅ ثم اضغط الزر أدناه للتحقق\n\n"
            "⚠️ **بالضغط على الزر أنت توافق على جميع قوانين السيرفر**"
        ),
        color=0x2ECC71
    )
    e.set_footer(text=f"{i.guild.name} • نظام التحقق")
    await channel.send(embed=e, view=VerifyView())
    await i.followup.send(f"✅ زر التحقق نُشر في {channel.mention}", ephemeral=True)


@tree.command(name="set_welcome", description="👋 اضبط شانيل الترحيب")
@app_commands.checks.has_permissions(administrator=True)
async def set_welcome(i: discord.Interaction, channel: discord.TextChannel):
    if not await admin_check(i): return
    gid = str(i.guild.id)
    settings_db.setdefault(gid, {})["welcome_channel"] = str(channel.id)
    save("settings.json", settings_db)
    # اختبار: ابعث رسالة ترحيب تجريبية
    e = discord.Embed(
        title=f"👋 أهلاً مثال!",
        description=f"مرحباً في **{i.guild.name}** 🎉\nأنت العضو رقم **{i.guild.member_count}**\nاقرأ القوانين وتمتع! 🌟",
        color=discord.Color.green(),
        timestamp=datetime.now(timezone.utc)
    )
    e.set_thumbnail(url=i.user.display_avatar.url)
    e.set_footer(text="هذه رسالة تجريبية — الرسائل الحقيقية ستظهر لما يدخل أعضاء جدد")
    await channel.send(embed=e)
    await i.response.send_message(f"✅ شانيل الترحيب ضُبط على {channel.mention}\n"
                                   f"**ملاحظة:** بعثت رسالة تجريبية للمعاينة", ephemeral=True)


@tree.command(name="set_log", description="📋 اضبط شانيل السجل")
@app_commands.checks.has_permissions(administrator=True)
async def set_log(i: discord.Interaction, channel: discord.TextChannel):
    if not await admin_check(i): return
    gid = str(i.guild.id)
    settings_db.setdefault(gid, {})["log_channel"] = str(channel.id)
    save("settings.json", settings_db)
    # اختبار
    e = discord.Embed(
        title="📋 تسجيل مفعّل",
        description=f"السجل مُعدّ على هذا الشانيل ✅\nكل الأكشنات ستظهر هنا بشكل مرتب",
        color=0xFFA500,
        timestamp=datetime.now(timezone.utc)
    )
    e.add_field(name="👮 المشرف", value=i.user.mention, inline=True)
    e.add_field(name="📅 التاريخ", value=f"<t:{int(datetime.now(timezone.utc).timestamp())}:F>", inline=True)
    await channel.send(embed=e)
    await i.response.send_message(f"✅ شانيل السجل ضُبط على {channel.mention}", ephemeral=True)


@tree.command(name="set_auto_role", description="🏷️ اضبط الرتبة التلقائية للأعضاء الجدد")
@app_commands.checks.has_permissions(administrator=True)
async def set_auto_role(i: discord.Interaction, role: discord.Role):
    if not await admin_check(i): return
    gid = str(i.guild.id)
    settings_db.setdefault(gid, {})["auto_role"] = str(role.id)
    save("settings.json", settings_db)
    await i.response.send_message(f"✅ الرتبة التلقائية: {role.mention}\nكل عضو جديد سيحصلها تلقائياً", ephemeral=False)


# ══════════════════════════════════════════════
#  ON READY
# ══════════════════════════════════════════════
@bot.event
async def on_ready():
    bot.add_view(TicketButton())
    bot.add_view(CloseTicketView())
    bot.add_view(VerifyView())
    # sync global أولاً
    try:
        synced = await tree.sync()
        print(f"✅ Synced {len(synced)} commands globally")
    except Exception as e:
        print(f"❌ Sync error: {e}")
    # guild sync فوري لكل سيرفر — يجبر Discord يحدث الأوامر فوراً
    for guild in bot.guilds:
        try:
            tree.copy_global_to(guild=guild)
            await tree.sync(guild=guild)
            print(f"⚡ Guild sync: {guild.name}")
        except Exception as e:
            print(f"⚠️ Guild sync failed {guild.name}: {e}")
    update_stats.start()
    print(f"🚀 {bot.user} | {len(bot.guilds)} سيرفر")
    await bot.change_presence(activity=discord.Activity(
        type=discord.ActivityType.watching, name="🛡️ حماية السيرفر"))

@tree.error
async def on_error(i, error):
    if isinstance(error, app_commands.MissingPermissions):
        await i.response.send_message("❌ ما عندك صلاحية!",ephemeral=True)
    elif isinstance(error, app_commands.BotMissingPermissions):
        await i.response.send_message("❌ البوت ما عنده صلاحية!",ephemeral=True)
    else:
        try: await i.response.send_message(f"❌ {error}",ephemeral=True)
        except: pass

bot.run(TOKEN)
