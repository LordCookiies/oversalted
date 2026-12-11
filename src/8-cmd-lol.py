# --------------------------------------------------------------------------- /lol: League of Legends
# Game data (champions, items, patch) comes from Riot's public Data Dragon: no key needed.
# Player data (profile, rank, live game, rotation, leaderboard) needs RIOT_API_KEY.

DDRAGON = "https://ddragon.leagueoflegends.com"
LOL_PLATFORMS = {  # platform -> (regional routing, friendly name)
    "euw1": ("europe", "EU West"), "eun1": ("europe", "EU Nordic & East"), "tr1": ("europe", "Turkey"),
    "ru": ("europe", "Russia"), "me1": ("europe", "Middle East"), "na1": ("americas", "North America"),
    "br1": ("americas", "Brazil"), "la1": ("americas", "LAN"), "la2": ("americas", "LAS"),
    "kr": ("asia", "Korea"), "jp1": ("asia", "Japan"), "oc1": ("sea", "Oceania"), "sg2": ("sea", "Singapore"),
    "ph2": ("sea", "Philippines"), "th2": ("sea", "Thailand"), "tw2": ("sea", "Taiwan"), "vn2": ("sea", "Vietnam"),
}
LOL_ROLES = ["Top", "Jungle", "Mid", "ADC", "Support"]
LOL_CLASSES = ["Assassin", "Fighter", "Mage", "Marksman", "Support", "Tank"]
LOL_TIERS = ["IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND", "MASTER", "GRANDMASTER",
             "CHALLENGER"]
LOL_TIER_EMOJI = {"IRON": "⚫", "BRONZE": "\U0001F7E4", "SILVER": "⚪", "GOLD": "\U0001F7E1",
                  "PLATINUM": "\U0001F7E2", "EMERALD": "\U0001F49A", "DIAMOND": "\U0001F48E", "MASTER": "\U0001F7E3",
                  "GRANDMASTER": "\U0001F534", "CHALLENGER": "\U0001F3C6"}
LOL_QUEUES = {400: "Normal Draft", 420: "Ranked Solo/Duo", 430: "Normal Blind", 440: "Ranked Flex", 450: "ARAM",
              480: "Swiftplay", 490: "Quickplay", 700: "Clash", 900: "ARURF", 1700: "Arena", 1900: "URF"}
LOL_GOLD = 0xC8AA6E
OPGG_REGION = {"euw1": "euw", "eun1": "eune", "na1": "na", "kr": "kr", "br1": "br", "jp1": "jp", "la1": "lan",
               "la2": "las", "oc1": "oce", "tr1": "tr", "ru": "ru", "me1": "me", "sg2": "sg", "ph2": "ph",
               "th2": "th", "tw2": "tw", "vn2": "vn"}
HTML_TAG_RE = re.compile(r"<br\s*/?>|<[^>]+>")
RIOT_ID_RE = re.compile(r"^\s*(.{3,16}?)\s*#\s*([A-Za-z0-9]{2,5})\s*$")


class RiotError(Exception):
    def __init__(self, status, text):
        super().__init__(text)
        self.status = status


def lol_text(html, limit=None):
    """Data Dragon descriptions are HTML: make them plain Discord text."""
    text = HTML_TAG_RE.sub(lambda m: "\n" if m.group(0).lower().startswith("<br") else "", html or "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if limit and len(text) > limit:
        text = text[:limit - 1].rsplit(" ", 1)[0] + "…"
    return text


def lol_rank(entry):
    if not entry:
        return "Unranked"
    tier = entry["tier"]
    division = "" if tier in ("MASTER", "GRANDMASTER", "CHALLENGER") else " " + entry.get("rank", "")
    games = entry.get("wins", 0) + entry.get("losses", 0)
    wr = " · %d%% WR" % round(100 * entry["wins"] / games) if games else ""
    return "%s **%s%s** · %d LP%s · %dW %dL" % (LOL_TIER_EMOJI.get(tier, ""), tier.title(), division,
                                                 entry.get("leaguePoints", 0), wr, entry.get("wins", 0),
                                                 entry.get("losses", 0))


def lol_rank_score(entry):
    """Sortable number for a ranked entry (higher = better)."""
    if not entry:
        return -1
    div = {"IV": 0, "III": 1, "II": 2, "I": 3}.get(entry.get("rank"), 0)
    return LOL_TIERS.index(entry["tier"]) * 10000 + div * 1000 + entry.get("leaguePoints", 0)


class LolData:
    """Data Dragon (public) + Riot API (with a key), with caching and a rate limit."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.version = None
        self.champions = {}          # lower-case name or id -> summary dict
        self.by_key = {}             # numeric key -> summary dict
        self.items = None
        self._loaded_at = 0.0
        self._details = {}
        self._lock = asyncio.Lock()
        self._riot_calls = collections.deque()
        self._cache = {}
        self.key_problem = None      # set when Riot says the key is wrong or expired

    # ---- plain HTTP (in a thread, like the rest of the bot)
    @staticmethod
    def fetch_json(url, headers=None, timeout=15):
        import urllib.error
        import urllib.request

        def get():
            req = urllib.request.Request(url, headers=dict({"User-Agent": "7dtd-discord-bot"}, **(headers or {})))
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as ex:
                raise RiotError(ex.code, "HTTP %d" % ex.code) from None
        return asyncio.get_running_loop().run_in_executor(None, get)

    # ---- Data Dragon
    async def load(self, force=False):
        if self.champions and not force and time.time() - self._loaded_at < 6 * 3600:
            return
        async with self._lock:
            if self.champions and not force and time.time() - self._loaded_at < 6 * 3600:
                return
            versions = await self.fetch_json(DDRAGON + "/api/versions.json")
            version = versions[0]
            data = await self.fetch_json("%s/cdn/%s/data/%s/champion.json" % (DDRAGON, version, self.cfg.lol_language))
            champs, by_key = {}, {}
            for c in data["data"].values():
                champs[c["name"].lower()] = champs[c["id"].lower()] = c
                by_key[str(c["key"])] = c
            if version != self.version:
                self._details, self.items = {}, None
            self.version, self.champions, self.by_key, self._loaded_at = version, champs, by_key, time.time()

    def champion_list(self):
        return sorted({c["name"]: c for c in self.champions.values()}.values(), key=lambda c: c["name"])

    def find_champion(self, text):
        t = re.sub(r"[^a-z0-9]", "", (text or "").lower())
        exact = [c for c in self.champion_list() if re.sub(r"[^a-z0-9]", "", c["name"].lower()) == t or
                 c["id"].lower() == t]
        if exact:
            return exact[0]
        starts = [c for c in self.champion_list() if re.sub(r"[^a-z0-9]", "", c["name"].lower()).startswith(t)]
        return starts[0] if t and starts else None

    async def champion(self, champ_id):
        if champ_id not in self._details:
            data = await self.fetch_json("%s/cdn/%s/data/%s/champion/%s.json" % (
                DDRAGON, self.version, self.cfg.lol_language, champ_id))
            self._details[champ_id] = data["data"][champ_id]
        return self._details[champ_id]

    async def load_items(self):
        await self.load()
        if self.items is None:
            data = await self.fetch_json("%s/cdn/%s/data/%s/item.json" % (DDRAGON, self.version, self.cfg.lol_language))
            items = {}
            for iid, it in data["data"].items():
                if not it.get("gold", {}).get("purchasable", True) or not it.get("maps", {}).get("11", True):
                    continue              # not buyable on Summoner's Rift
                it["id"] = iid
                items.setdefault(it["name"].lower(), it)
            self.items = items
        return self.items

    def icon(self, champ):
        return "%s/cdn/%s/img/champion/%s" % (DDRAGON, self.version, champ["image"]["full"])

    @staticmethod
    def splash(champ_id, skin=0):
        return "%s/cdn/img/champion/splash/%s_%d.jpg" % (DDRAGON, champ_id, skin)

    # ---- Riot API (needs RIOT_API_KEY)
    def platform(self, region=None):
        p = (region or self.cfg.lol_region or "euw1").lower()
        return p if p in LOL_PLATFORMS else "euw1"

    async def _rate_limit(self):
        """Personal/development keys allow 20 calls per second and 100 per 2 minutes: stay under that."""
        while True:
            now = time.monotonic()
            while self._riot_calls and now - self._riot_calls[0] > 120:
                self._riot_calls.popleft()
            last_second = sum(1 for t in self._riot_calls if now - t < 1)
            if len(self._riot_calls) < 95 and last_second < 18:
                self._riot_calls.append(now)
                return
            if len(self._riot_calls) >= 95:
                raise RiotError(429, "busy")
            await asyncio.sleep(0.2)

    async def riot(self, host, path, max_age=60):
        if not self.cfg.riot_key:
            raise RiotError(0, "no key")
        url = "https://%s.api.riotgames.com%s" % (host, path)
        hit = self._cache.get(url)
        if hit and time.monotonic() - hit[0] < max_age:
            return hit[1]
        await self._rate_limit()
        try:
            data = await self.fetch_json(url, {"X-Riot-Token": self.cfg.riot_key})
        except RiotError as ex:
            if ex.status in (401, 403):
                self.key_problem = time.time()
            raise
        self.key_problem = None
        self._cache[url] = (time.monotonic(), data)
        if len(self._cache) > 3000:
            self._cache.clear()
        return data

    async def account(self, riot_id, region=None):
        m = RIOT_ID_RE.match(riot_id or "")
        if not m:
            raise RiotError(400, "Use your Riot ID with the tag, like **Faker#KR1**.")
        regional = LOL_PLATFORMS[self.platform(region)][0]
        regional = "asia" if regional == "sea" else regional       # account-v1 isn't on the sea cluster
        from urllib.parse import quote as q
        return await self.riot(regional, "/riot/account/v1/accounts/by-riot-id/%s/%s" % (
            q(m.group(1), safe=""), q(m.group(2), safe="")), max_age=3600)

    async def ranked(self, puuid, region=None):
        entries = await self.riot(self.platform(region), "/lol/league/v4/entries/by-puuid/%s" % puuid, max_age=300)
        return {e.get("queueType"): e for e in entries}


def register_lol(bot, k):
    cfg = bot.cfg
    if not cfg.lol_enabled:
        return
    require, by = k.require, k.by
    lol = app_commands.Group(name=cfg.lol_command, description="League of Legends: champions, teams, ranks and more",
                             guild_only=True)
    bot.tree.add_command(lol)
    bot.lol = data = LolData(cfg)
    links_file = os.path.join(APP_DIR, "lol-links.json")
    L = cfg.lol_command

    def links():
        try:
            with open(links_file, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def save_links(d):
        tmp = links_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, links_file)

    def riot_problem(ex):
        """A RiotError -> an embed that tells the user (and admins) what to do."""
        if ex.status == 0:
            return err_embed("This needs a Riot API key, and none is set up yet. Ask an admin: it's free at "
                             "developer.riotgames.com, then `RIOT_API_KEY=` in the bot's config.env.",
                             "Not set up")
        if ex.status in (401, 403):
            return err_embed("Riot didn't accept the bot's API key (development keys expire after 24 hours). "
                             "An admin needs to put a new key in `RIOT_API_KEY=`.", "Riot key expired")
        if ex.status == 404:
            return err_embed("Riot couldn't find that. Check the Riot ID (name **and** #tag) and the region.",
                             "Not found")
        if ex.status == 429:
            return err_embed("Lots of people are asking right now. Try again in a minute.", "⏳ Busy")
        if ex.status == 400:
            return err_embed(str(ex), "Riot ID needed")
        return err_embed("Riot's servers didn't answer (%s). Try again in a moment." % ex, "Riot unavailable")

    async def ensure_data(inter):
        try:
            await data.load()
            return True
        except Exception as ex:
            log.warning("Data Dragon unavailable: %s", ex)
            msg = err_embed("Couldn't reach Riot's game data right now. Try again in a moment.", "Riot unavailable")
            if inter.response.is_done():
                await inter.followup.send(embed=msg, ephemeral=True)
            else:
                await inter.response.send_message(embed=msg, ephemeral=True)
            return False

    async def champion_autocomplete(inter, current):
        try:
            await asyncio.wait_for(data.load(), 2.5)
        except Exception:
            return []
        cur = re.sub(r"[^a-z0-9]", "", current.lower())
        names = [c["name"] for c in data.champion_list()]
        first = [n for n in names if re.sub(r"[^a-z0-9]", "", n.lower()).startswith(cur)]
        rest = [n for n in names if cur in re.sub(r"[^a-z0-9]", "", n.lower()) and n not in first]
        return [app_commands.Choice(name=n, value=n) for n in (first + rest)[:25]]

    async def item_autocomplete(inter, current):
        try:
            items = await asyncio.wait_for(data.load_items(), 2.5)
        except Exception:
            return []
        cur = current.lower()
        names = sorted({it["name"] for it in items.values() if cur in it["name"].lower()})
        return [app_commands.Choice(name=n[:100], value=n[:100]) for n in names[:25]]

    region_choices = [app_commands.Choice(name="%s (%s)" % (v[1], p.upper()), value=p)
                      for p, v in list(LOL_PLATFORMS.items())[:25]]

    async def resolve_target(inter, riot_id, region):
        """Riot ID typed, or the Riot ID the user linked. -> (account, platform) or None (already answered)."""
        if not riot_id:
            mine = links().get(str(inter.user.id))
            if not mine:
                await inter.followup.send(embed=err_embed(
                    "Type a Riot ID (like **Faker#KR1**), or link yours once with `/%s link`." % L, "Who?"))
                return None
            riot_id, region = riot_id or mine["riot_id"], region or mine.get("region")
        try:
            account = await data.account(riot_id, region)
        except RiotError as ex:
            await inter.followup.send(embed=riot_problem(ex))
            return None
        return account, data.platform(region)

    # ---------------- game data (no key needed)
    @lol.command(name="champion", description="A champion's abilities, tips and build links")
    @app_commands.describe(name="Champion name")
    @app_commands.autocomplete(name=champion_autocomplete)
    @app_commands.checks.cooldown(2, 10, key=lambda i: i.user.id)
    async def champion(inter: discord.Interaction, name: str):
        await inter.response.defer()
        if not await ensure_data(inter):
            return
        c = data.find_champion(name)
        if not c:
            await inter.followup.send(embed=err_embed("No champion called **%s**." % esc(name), "Unknown champion"))
            return
        d = await data.champion(c["id"])
        e = discord.Embed(title="%s, %s" % (d["name"], d["title"]), color=LOL_GOLD,
                          description="*%s*" % lol_text(d.get("blurb"), 300))
        e.set_thumbnail(url=data.icon(d))
        info = d.get("info", {})
        e.add_field(name="Class", value=" · ".join(d.get("tags", [])) or "?")
        e.add_field(name="Difficulty", value="⭐" * max(1, round(info.get("difficulty", 0) / 2)) or "?")
        e.add_field(name="Resource", value=d.get("partype") or "none")
        p = d.get("passive", {})
        lines = ["**Passive · %s**: %s" % (p.get("name", "?"), lol_text(p.get("description"), 180))]
        for key, s in zip("QWER", d.get("spells", [])):
            cd = "/".join(str(x).rstrip("0").rstrip(".") if isinstance(x, float) else str(x)
                          for x in s.get("cooldown", [])[:5])
            lines.append("**%s · %s**%s: %s" % (key, s.get("name", "?"), " (%ss)" % cd if cd else "",
                                                lol_text(s.get("description"), 180)))
        e.add_field(name="Abilities", value="\n".join(lines)[:1024], inline=False)
        tips = d.get("allytips", [])[:2]
        if tips:
            e.add_field(name="\U0001F4A1 Tips", value="\n".join("• " + lol_text(t, 200) for t in tips)[:1024],
                        inline=False)
        against = d.get("enemytips", [])[:2]
        if against:
            e.add_field(name="⚔ Playing against", inline=False,
                        value="\n".join("• " + lol_text(t, 200) for t in against)[:1024])
        slug = re.sub(r"[^a-z0-9]", "", d["id"].lower())
        e.add_field(name="\U0001F6E0 Builds & runes", inline=False, value=(
            "[u.gg](https://u.gg/lol/champions/%s/build) · [op.gg](https://www.op.gg/champions/%s/build) · "
            "[mobalytics](https://mobalytics.gg/lol/champions/%s/build)" % (slug, slug, slug)))
        e.set_image(url=data.splash(d["id"]))
        e.set_footer(text="Patch data %s" % data.version)
        await inter.followup.send(embed=e)

    @lol.command(name="item", description="What an item does and what it costs")
    @app_commands.describe(name="Item name")
    @app_commands.autocomplete(name=item_autocomplete)
    @app_commands.checks.cooldown(2, 10, key=lambda i: i.user.id)
    async def item(inter: discord.Interaction, name: str):
        await inter.response.defer()
        try:
            items = await data.load_items()
        except Exception:
            await ensure_data(inter)
            return
        it = items.get(name.lower()) or next((v for n, v in items.items() if name.lower() in n), None)
        if not it:
            await inter.followup.send(embed=err_embed("No item called **%s**." % esc(name), "Unknown item"))
            return
        gold = it.get("gold", {})
        e = discord.Embed(title=it["name"], color=LOL_GOLD, description=lol_text(it.get("description"), 1500))
        e.set_thumbnail(url="%s/cdn/%s/img/item/%s.png" % (DDRAGON, data.version, it["id"]))
        e.add_field(name="\U0001FA99 Cost", value="%d gold (sells for %d)" % (gold.get("total", 0), gold.get("sell", 0)))
        by_id = {v["id"]: v["name"] for v in items.values()}
        parts = [by_id[i] for i in it.get("from", []) if i in by_id]
        if parts:
            e.add_field(name="Built from", value=", ".join(parts)[:1024])
        into = sorted({by_id[i] for i in it.get("into", []) if i in by_id})
        if into:
            e.add_field(name="Builds into", value=", ".join(into)[:1024], inline=False)
        e.set_footer(text="Patch data %s" % data.version)
        await inter.followup.send(embed=e)

    @lol.command(name="patch", description="The current League of Legends patch")
    async def patch(inter: discord.Interaction):
        await inter.response.defer()
        if not await ensure_data(inter):
            return
        await inter.followup.send(embed=discord.Embed(
            title="\U0001F4DC Current patch", color=LOL_GOLD, description=(
                "Game data version **%s** · %d champions\n\n"
                "[Read the patch notes](https://www.leagueoflegends.com/en-us/news/tags/patch-notes/)") % (
                data.version, len(data.champion_list()))))

    @lol.command(name="random", description="Can't decide? Get a random champion (and lane)")
    @app_commands.describe(champion_class="Only champions of this class", lane="Also pick a random lane")
    @app_commands.choices(champion_class=[app_commands.Choice(name=c, value=c) for c in LOL_CLASSES])
    async def random_champ(inter: discord.Interaction, champion_class: Optional[app_commands.Choice[str]] = None,
                           lane: bool = False):
        await inter.response.defer()
        if not await ensure_data(inter):
            return
        pool = [c for c in data.champion_list() if not champion_class or champion_class.value in c.get("tags", [])]
        c = random.choice(pool)
        role = random.choice(LOL_ROLES) if lane else None
        e = discord.Embed(title="\U0001F3B2 %s%s" % (c["name"], " · %s" % role if role else ""), color=LOL_GOLD,
                          description="*%s*\n%s" % (c["title"], " · ".join(c.get("tags", []))))
        e.set_thumbnail(url=data.icon(c))
        e.set_footer(text="for %s · /%s champion %s for more" % (inter.user.display_name, L, c["name"]))
        await inter.followup.send(embed=e)

    # ---------------- team maker (customs with friends)
    def make_teams(names, roles, champs):
        names = names[:]
        random.shuffle(names)
        half = (len(names) + 1) // 2
        teams = [names[:half], names[half:]]
        pool = data.champion_list()[:]
        random.shuffle(pool)
        out = []
        for team in teams:
            lanes = random.sample(LOL_ROLES, len(LOL_ROLES)) if roles else []
            rows = []
            for i, n in enumerate(team):
                extra = []
                if roles:
                    extra.append(lanes[i] if i < len(lanes) else "Fill")
                if champs and data.champion_list():
                    if not pool:  # more players than champions: start a new shuffled pool
                        pool = random.sample(data.champion_list(), len(data.champion_list()))
                    extra.append(pool.pop()["name"])
                rows.append("**%s**%s" % (esc(n), " · " + " · ".join(extra) if extra else ""))
            out.append(rows)
        return out

    class TeamsView(discord.ui.View):
        def __init__(self, owner_id, names, roles, champs):
            super().__init__(timeout=1800)
            self.owner_id, self.names, self.roles, self.champs = owner_id, names, roles, champs

        def render(self):
            blue, red = make_teams(self.names, self.roles, self.champs)
            e = discord.Embed(title="⚔ Custom game teams", color=LOL_GOLD,
                              description="%d players%s%s" % (len(self.names), " · random lanes" if self.roles else "",
                                                             " · random champions" if self.champs else ""))
            e.add_field(name="\U0001F535 Blue team", value="\n".join(blue) or "-")
            e.add_field(name="\U0001F534 Red team", value="\n".join(red) or "-")
            e.set_footer(text="Press Reroll for new teams")
            return e

        @discord.ui.button(label="Reroll", emoji="\U0001F501", style=discord.ButtonStyle.secondary)
        async def reroll(self, inter: discord.Interaction, button: discord.ui.Button):
            if inter.user.id != self.owner_id and not bot.is_admin(inter.user):
                await inter.response.send_message(embed=err_embed("Only the person who made these teams can reroll."),
                                                  ephemeral=True)
                return
            await inter.response.edit_message(embed=self.render(), view=self)

    @lol.command(name="teams", description="Split the people in your voice channel into two random teams")
    @app_commands.describe(players="Names to use instead (comma separated); empty = everyone in your voice channel",
                           lanes="Give everyone a random lane", champions="Give everyone a random champion")
    async def teams(inter: discord.Interaction, players: Optional[str] = None, lanes: bool = True,
                    champions: bool = False):
        if players:
            names = [n.strip() for n in players.split(",") if n.strip()]
        else:
            voice = getattr(getattr(inter.user, "voice", None), "channel", None)
            if not voice:
                await inter.response.send_message(embed=err_embed(
                    "Join a voice channel first, or list the players: `players: Ann, Bob, Cas, …`", "Who's playing?"),
                    ephemeral=True)
                return
            names = [m.display_name for m in voice.members if not m.bot]
        names = list(dict.fromkeys(names))[:20]
        if len(names) < 2:
            await inter.response.send_message(embed=err_embed("You need at least 2 players for teams."),
                                              ephemeral=True)
            return
        if champions:
            await inter.response.defer()
            if not await ensure_data(inter):
                return
        view = TeamsView(inter.user.id, names, lanes, champions)
        if inter.response.is_done():
            await inter.followup.send(embed=view.render(), view=view)
        else:
            await inter.response.send_message(embed=view.render(), view=view)

    # ---------------- player data (Riot API key)
    @lol.command(name="link", description="Link your Riot ID, so /lol profile and the leaderboard know you")
    @app_commands.describe(riot_id="Your Riot ID with tag, like Faker#KR1", region="Your server",
                           unlink="True = remove your linked Riot ID")
    @app_commands.choices(region=region_choices)
    async def link(inter: discord.Interaction, riot_id: Optional[str] = None,
                   region: Optional[app_commands.Choice[str]] = None, unlink: bool = False):
        uid = str(inter.user.id)
        if unlink:
            d = links()
            had = d.pop(uid, None)
            save_links(d)
            await inter.response.send_message(embed=ok_embed("Riot ID unlinked") if had else info_embed(
                "Nothing to unlink", "You haven't linked a Riot ID."), ephemeral=True)
            return
        if not riot_id:
            now = links().get(uid)
            await inter.response.send_message(embed=info_embed("\U0001F517 Link your Riot ID", (
                "%sType your Riot ID **with the tag** in the `riot_id` option:\n`/%s link riot_id:Faker#KR1`\n\n"
                "You find it in the League client under your profile name. Not on %s? Also pick `region`.\n"
                "To remove it: `/%s link unlink:True`") % (
                "You're linked as **%s** (%s).\n\n" % (esc(now["riot_id"]), now.get("region", "").upper()) if now else "",
                L, cfg.lol_region.upper(), L)), ephemeral=True)
            return
        if not RIOT_ID_RE.match(riot_id):
            await inter.response.send_message(embed=err_embed("Use your Riot ID with the tag, like **Faker#KR1**."),
                                              ephemeral=True)
            return
        await inter.response.defer(ephemeral=True)
        plat = region.value if region else cfg.lol_region
        name = riot_id.strip()
        if cfg.riot_key:
            try:
                acc = await data.account(riot_id, plat)
                name = "%s#%s" % (acc["gameName"], acc["tagLine"])
            except RiotError as ex:
                await inter.followup.send(embed=riot_problem(ex), ephemeral=True)
                return
        d = links()                                   # read again: others may have linked meanwhile
        guilds = set(d.get(uid, {}).get("guilds", []))
        if inter.guild_id:
            guilds.add(inter.guild_id)
        d[uid] = {"riot_id": name, "region": plat, "guilds": sorted(guilds)}
        save_links(d)
        await inter.followup.send(embed=ok_embed("Riot ID linked", "You're **%s** (%s). `/%s profile` now shows you, "
                                                 "and you're on `/%s leaderboard`." % (
                                                     esc(name), plat.upper(), L, L)), ephemeral=True)

    @lol.command(name="profile", description="Rank, level, best champions and recent games of a player")
    @app_commands.describe(riot_id="Riot ID like Faker#KR1 (empty = your linked one)", region="Their server")
    @app_commands.choices(region=region_choices)
    @app_commands.checks.cooldown(2, 20, key=lambda i: i.user.id)
    async def profile(inter: discord.Interaction, riot_id: Optional[str] = None,
                      region: Optional[app_commands.Choice[str]] = None):
        await inter.response.defer()
        target = await resolve_target(inter, riot_id, region.value if region else None)
        if not target:
            return
        acc, plat = target
        regional = LOL_PLATFORMS[plat][0]
        try:
            await data.load()
            summ = await data.riot(plat, "/lol/summoner/v4/summoners/by-puuid/%s" % acc["puuid"], max_age=600)
            ranked = await data.ranked(acc["puuid"], plat)
            mastery = await data.riot(plat, "/lol/champion-mastery/v4/champion-masteries/by-puuid/%s/top?count=3"
                                      % acc["puuid"], max_age=1800)
            ids = await data.riot(regional, "/lol/match/v5/matches/by-puuid/%s/ids?start=0&count=5" % acc["puuid"],
                                  max_age=120)
            matches = []
            for mid in ids[:5]:
                try:
                    matches.append(await data.riot(regional, "/lol/match/v5/matches/%s" % mid, max_age=86400))
                except RiotError as ex:
                    if ex.status == 429:
                        break
        except RiotError as ex:
            await inter.followup.send(embed=riot_problem(ex))
            return
        e = discord.Embed(title="%s #%s" % (acc["gameName"], acc["tagLine"]), color=LOL_GOLD,
                          description="Level **%s** · %s" % (summ.get("summonerLevel", "?"), LOL_PLATFORMS[plat][1]))
        if data.version and summ.get("profileIconId") is not None:
            e.set_thumbnail(url="%s/cdn/%s/img/profileicon/%s.png" % (DDRAGON, data.version, summ["profileIconId"]))
        e.add_field(name="Ranked Solo/Duo", value=lol_rank(ranked.get("RANKED_SOLO_5x5")), inline=False)
        e.add_field(name="Ranked Flex", value=lol_rank(ranked.get("RANKED_FLEX_SR")), inline=False)
        if mastery:
            e.add_field(name="\U0001F3C5 Best champions", inline=False, value="\n".join(
                "%s · level %s · %s pts" % (data.by_key.get(str(m["championId"]), {}).get("name", "?"),
                                           m.get("championLevel", "?"), format(m.get("championPoints", 0), ","))
                for m in mastery))
        rows = []
        for m in matches:
            info = m.get("info", {})
            me = next((p for p in info.get("participants", []) if p.get("puuid") == acc["puuid"]), None)
            if not me:
                continue
            rows.append("%s **%s** %d/%d/%d · %s · %dm" % (
                "\U0001F7E2" if me.get("win") else "\U0001F534", me.get("championName", "?"), me.get("kills", 0),
                me.get("deaths", 0), me.get("assists", 0), LOL_QUEUES.get(info.get("queueId"), info.get("gameMode", "")),
                info.get("gameDuration", 0) // 60))
        if rows:
            wins = sum(1 for r in rows if r.startswith("\U0001F7E2"))
            e.add_field(name="Last %d games (%d won)" % (len(rows), wins), value="\n".join(rows), inline=False)
        slug = "%s-%s" % (acc["gameName"], acc["tagLine"])
        from urllib.parse import quote as q
        e.add_field(name="More", inline=False, value="[op.gg](https://www.op.gg/summoners/%s/%s) · [u.gg](https://u.gg/lol"
                    "/profile/%s/%s/overview)" % (OPGG_REGION.get(plat, plat), q(slug), plat, q(slug.lower())))
        await inter.followup.send(embed=e)

    @lol.command(name="live", description="Is this player in a game right now? Shows both teams")
    @app_commands.describe(riot_id="Riot ID like Faker#KR1 (empty = your linked one)", region="Their server")
    @app_commands.choices(region=region_choices)
    @app_commands.checks.cooldown(2, 20, key=lambda i: i.user.id)
    async def live(inter: discord.Interaction, riot_id: Optional[str] = None,
                   region: Optional[app_commands.Choice[str]] = None):
        await inter.response.defer()
        target = await resolve_target(inter, riot_id, region.value if region else None)
        if not target:
            return
        acc, plat = target
        try:
            await data.load()
            game = await data.riot(plat, "/lol/spectator/v5/active-games/by-summoner/%s" % acc["puuid"], max_age=30)
        except RiotError as ex:
            if ex.status == 404:
                await inter.followup.send(embed=info_embed("\U0001F4A4 Not in a game",
                                                           "**%s#%s** isn't playing right now." % (
                                                               esc(acc["gameName"]), esc(acc["tagLine"]))))
                return
            await inter.followup.send(embed=riot_problem(ex))
            return
        minutes = max(0, int(game.get("gameLength", 0))) // 60
        e = discord.Embed(title="\U0001F534 LIVE · %s#%s" % (acc["gameName"], acc["tagLine"]), color=LOL_GOLD,
                          description="%s · %d min in" % (LOL_QUEUES.get(game.get("gameQueueConfigId"),
                                                                         game.get("gameMode", "Game")), minutes))
        for team_id, label in ((100, "\U0001F535 Blue team"), (200, "\U0001F534 Red team")):
            rows = []
            for p in game.get("participants", []):
                if p.get("teamId") != team_id:
                    continue
                champ = data.by_key.get(str(p.get("championId")), {}).get("name", "?")
                who = p.get("riotId") or "?"
                rows.append("%s **%s** · %s" % ("▶" if p.get("puuid") == acc["puuid"] else "•",
                                                esc(champ), esc(who)))
            if rows:
                e.add_field(name=label, value="\n".join(rows)[:1024])
        await inter.followup.send(embed=e)

    @lol.command(name="rotation", description="This week's free champions")
    async def rotation(inter: discord.Interaction):
        await inter.response.defer()
        try:
            await data.load()
            rot = await data.riot(data.platform(), "/lol/platform/v3/champion-rotations", max_age=3600)
        except RiotError as ex:
            await inter.followup.send(embed=riot_problem(ex))
            return
        except Exception:
            await ensure_data(inter)
            return
        names = sorted(data.by_key.get(str(i), {}).get("name", "?") for i in rot.get("freeChampionIds", []))
        await inter.followup.send(embed=discord.Embed(title="\U0001F193 Free champions this week", color=LOL_GOLD,
                                                      description=", ".join(names) or "none"))

    @lol.command(name="leaderboard", description="Ranked leaderboard of everyone here who linked their Riot ID")
    @app_commands.checks.cooldown(1, 30, key=lambda i: i.guild_id or 0)
    async def leaderboard(inter: discord.Interaction):
        await inter.response.defer()
        home = bot.cfg.home_guild
        entries = [(uid, v) for uid, v in links().items()        # only people who linked in this server
                   if inter.guild_id in v.get("guilds", [home])]
        if not entries:
            await inter.followup.send(embed=info_embed("\U0001F3C6 Leaderboard", (
                "Nobody linked a Riot ID yet. Use `/%s link` to join the leaderboard." % L)))
            return
        rows, failed = [], 0
        for uid, v in entries[:40]:                     # stays within the API key's limits
            try:
                acc = await data.account(v["riot_id"], v.get("region"))
                ranked = await data.ranked(acc["puuid"], v.get("region"))
            except RiotError as ex:
                if ex.status in (0, 401, 403):
                    await inter.followup.send(embed=riot_problem(ex))
                    return
                failed += 1
                continue
            solo = ranked.get("RANKED_SOLO_5x5")
            rows.append((lol_rank_score(solo), uid, v["riot_id"], solo))
        rows.sort(key=lambda r: r[0], reverse=True)
        medals = ["\U0001F947", "\U0001F948", "\U0001F949"]
        lines = ["%s <@%s> · %s\n %s" % (medals[i] if i < 3 else "`#%d`" % (i + 1), uid, esc(rid), lol_rank(solo))
                 for i, (_, uid, rid, solo) in enumerate(rows[:20])]
        e = discord.Embed(title="\U0001F3C6 Ranked Solo/Duo leaderboard", color=LOL_GOLD,
                          description="\n".join(lines)[:EMBED_TEXT_LIMIT] or "No ranks found.")
        e.set_footer(text="%d linked player(s)%s · join with /%s link" % (
            len(entries), " · %d couldn't be loaded" % failed if failed else "", L))
        await inter.followup.send(embed=e)

    @lol.command(name="unlink-user", description="Remove someone else's linked Riot ID (admin)")
    async def unlink_user(inter: discord.Interaction, user: discord.User):
        if not await require(inter, bot.is_admin, "the admin role"):
            return
        d = links()
        gone = d.pop(str(user.id), None)
        save_links(d)
        await inter.response.send_message(embed=ok_embed("Unlinked" if gone else "Nothing to unlink",
                                                         "%s %s." % (user.mention, "is no longer on the leaderboard"
                                                                     if gone else "had no Riot ID linked"),
                                                         footer=by(inter)), ephemeral=True)

    bot.lol_group = lol
