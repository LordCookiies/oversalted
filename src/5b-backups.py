# --------------------------------------------------------------------------- the backup list with buttons, and download links
# The list is the same for both games; each gives a BackupSource. "Download" uploads the backup to a file-sharing site
# (Gofile; when that fails Litterbox, then temp.sh) and answers with the link. No accounts or keys are needed.

SHARE_PIECE = 1024 * 1024


class BackupSource:
    """What the list needs to know about a game's backups."""

    def __init__(self, title, items, pieces, delete, busy, note):
        self.title = title         # shown on top
        self.items = items         # async (fresh) -> [{"name", "time", "size", "keep", "extra"}], newest first
        self.pieces = pieces       # (item) -> async iterator of (number, bytes)
        self.delete = delete       # async (item): raises RuntimeError with the reason
        self.busy = busy           # () -> text while something else uses the backups, or ""
        self.note = note           # small text at the bottom
        self.sharing = None        # name of the backup that is being uploaded


def share_sites():
    """[(name, how long the file stays, biggest size, url, form fields, name of the file field, link from the answer)]"""
    def gofile(text):
        d = json.loads(text)
        if d.get("status") != "ok":
            raise ValueError(str(d.get("status"))[:100])
        return d["data"]["downloadPage"]
    return [
        ("Gofile", "Gofile deletes it when nobody downloads it for a while", None,
         "https://upload.gofile.io/uploadfile", {}, "file", gofile),
        ("Litterbox", "the link works for 3 days", 1000 ** 3,
         "https://litterbox.catbox.moe/resources/internals/api.php",
         {"reqtype": "fileupload", "time": "72h"}, "fileToUpload", str.strip),
        ("temp.sh", "the link works for 3 days", 2 * 1000 ** 3, "https://temp.sh/upload", {}, "file", str.strip),
    ]


async def share_file(name, size, pieces, progress=None, sites=None):
    """Upload a file that comes in pieces. pieces() starts it from the beginning.
    -> (link, site, how long it stays); RuntimeError when no site took it."""
    import aiohttp
    problems = []
    for site, stays, most, url, fields, field, link_of in sites or share_sites():
        if most and size > most:
            problems.append("%s: the backup is too big for it" % site)
            continue
        edge = "----backup%s" % os.urandom(12).hex()
        head = "".join('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (edge, k, v)
                       for k, v in fields.items())
        head += ('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\n'
                 'Content-Type: application/octet-stream\r\n\r\n' % (edge, field, name))
        head, tail = head.encode(), ("\r\n--%s--\r\n" % edge).encode()
        broken = []

        async def body():
            yield head
            sent = 0
            source = pieces()
            try:
                async for _, data in source:
                    sent += len(data)
                    yield data
                    if progress:
                        await progress(site, sent)
                if sent != size:
                    raise RuntimeError("the backup file ended early")
            except Exception as ex:
                broken.append(ex)          # our side, not the site's: another site won't help
                raise
            finally:
                await source.aclose()
            yield tail
        try:
            limits = aiohttp.ClientTimeout(total=6 * 3600, connect=30, sock_read=600)
            async with aiohttp.ClientSession(timeout=limits, headers={"User-Agent": "backup-bot"}) as http:
                async with http.post(url, data=body(), headers={
                        "Content-Type": "multipart/form-data; boundary=" + edge,
                        "Content-Length": str(len(head) + size + len(tail))}) as r:
                    text = (await r.content.read(65536)).decode(errors="replace")
                    if r.status != 200:
                        raise ValueError("it answered %d" % r.status)
                    link = link_of(text)
                    if not re.fullmatch(r"https://[\w.-]+/[\w./?=&%~+-]+", link):
                        raise ValueError("it gave no link")
                    return link, site, stays
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, KeyError, TypeError, RuntimeError) as ex:
            if broken:
                raise RuntimeError("Couldn't read the backup: %s" % (broken[0] or type(broken[0]).__name__))
            log.warning("Uploading %s to %s failed: %r", name, site, ex)
            problems.append("%s: %s" % (site, str(ex)[:150] or type(ex).__name__))
    raise RuntimeError("No upload site took the file.\n" + "\n".join("• " + p for p in problems))


async def send_backup_list(bot, inter, source, by):
    """Answer a command (already deferred, only the user sees it) with the list."""
    ui, PER_PAGE = discord.ui, 5
    may_download, may_delete = bot.is_home_admin(inter.user), bot.is_owner(inter.user)

    class Press(ui.Button):
        def __init__(self, do, **look):
            super().__init__(**look)
            self.do = do

        async def callback(self, inter):
            await self.do(inter)

    class Screen(ui.LayoutView):
        def __init__(self, colour, *parts):
            super().__init__(timeout=840)          # Discord lets us change the message for 15 minutes
            self.add_item(ui.Container(*parts, accent_colour=colour))
            self.last = None

        async def interaction_check(self, inter):
            self.last = inter
            return True

        async def on_timeout(self):
            for x in self.walk_children():
                if isinstance(x, ui.Button):
                    x.disabled = True
            try:
                await (self.last or first).edit_original_response(view=self)
            except discord.HTTPException:
                pass
    first = inter

    async def exists(b):
        return any(x["name"] == b["name"] for x in await source.items(True))

    def line(b):
        return "%s**%s** · %s ago · %s%s\n-# %s" % (
            "\U0001F4CC " if b["keep"] else "", time.strftime("%d %b %Y, %H:%M", time.localtime(b["time"])),
            ago(time.time() - b["time"]), human_size(b["size"]), " · " + b["extra"] if b["extra"] else "", b["name"])

    async def list_screen(page=0, fresh=True, said=""):
        items = await source.items(fresh)
        pages = max(1, -(-len(items) // PER_PAGE))
        page = min(max(page, 0), pages - 1)
        parts = [ui.TextDisplay("## \U0001F4BE %s\n%s%s" % (source.title, said + "\n" if said else "", (
            "**%d** backups · **%s** in total" % (len(items), human_size(sum(b["size"] for b in items)))
            if items else "No backups yet.")))]
        for b in items[page * PER_PAGE:(page + 1) * PER_PAGE]:
            parts += [ui.Separator(), ui.TextDisplay(line(b))]
            buttons = []
            if may_download:
                buttons.append(Press(lambda i, b=b: download(i, b), label="Get download link", emoji="⬇",
                                     style=discord.ButtonStyle.primary))
            if may_delete:
                buttons.append(Press(lambda i, b=b: ask_delete(i, b, page), label="Delete", emoji="\U0001F5D1",
                                     style=discord.ButtonStyle.danger))
            if buttons:
                parts.append(ui.ActionRow(*buttons))
        parts.append(ui.Separator())
        if pages > 1:
            parts.append(ui.ActionRow(
                Press(lambda i: turn(i, page - 1), label="Newer", emoji="◀", disabled=page == 0),
                Press(lambda i: turn(i, page), label="Page %d of %d" % (page + 1, pages), disabled=True),
                Press(lambda i: turn(i, page + 1), label="Older", emoji="▶", disabled=page == pages - 1)))
        parts.append(ui.TextDisplay("-# \U0001F4CC = kept forever · %s" % source.note))
        return Screen(discord.Colour(TEAL), *parts)

    async def turn(inter, page):
        await inter.response.edit_message(view=await list_screen(page, fresh=False))

    async def ask_delete(inter, b, page):
        async def yes(inter):
            await inter.response.defer()
            busy = source.busy()
            if source.sharing == b["name"]:
                said = "⚠ This backup is being uploaded right now. Delete it when that's done."
            elif busy:
                said = "⚠ Not deleted: %s Try again in a moment." % busy
            elif not await exists(b):
                said = "That backup was already gone."
            else:
                try:
                    await source.delete(b)
                    log.info("Backup %s deleted %s", b["name"], by(inter))
                    said = "\U0001F5D1 Deleted `%s`." % b["name"]
                except Exception as ex:
                    log.warning("Could not delete backup %s", b["name"], exc_info=True)
                    said = "⚠ Not deleted: %s" % (str(ex)[:300] or type(ex).__name__)
            await inter.edit_original_response(view=await list_screen(page, said=said))
        left = len(await source.items(False)) - 1
        await inter.response.edit_message(view=Screen(discord.Colour(RED), ui.TextDisplay(
            "## \U0001F5D1 Delete this backup?\n%s\n\n%s%sThis can't be undone." % (
                line(b), "\U0001F4CC It's marked to be **kept forever**.\n" if b["keep"] else "",
                "⚠ It's your **only** backup.\n" if left <= 0 else "")), ui.ActionRow(
            Press(yes, label="Delete it", emoji="\U0001F5D1", style=discord.ButtonStyle.danger),
            Press(lambda i: turn(i, page), label="Back"))))

    async def download(inter, b):
        if source.sharing:
            await inter.response.send_message(embed=info_embed("Wait a moment", "`%s` is still being uploaded." % (
                source.sharing)), ephemeral=True)
            return
        source.sharing, shown = b["name"], [time.monotonic()]
        try:
            await inter.response.send_message(embed=embed("⬆ Uploading the backup…", "`%s` · %s" % (
                b["name"], human_size(b["size"])), ORANGE), ephemeral=True)

            async def progress(site, sent):
                if time.monotonic() - shown[0] < 8:
                    return
                shown[0] = time.monotonic()
                try:
                    await inter.edit_original_response(embed=embed("⬆ Uploading the backup…", (
                        "`%s`\n**%d%%** of %s · to %s") % (b["name"], 100 * sent / max(b["size"], 1),
                                                           human_size(b["size"]), site), ORANGE))
                except discord.HTTPException:
                    pass                           # after 15 minutes: the link comes as a private message
            try:
                if not await exists(b):
                    raise RuntimeError("That backup no longer exists. Open the list again.")
                link, site, stays = await share_file(b["name"], b["size"], lambda: source.pieces(b), progress)
                log.info("Backup %s uploaded to %s %s", b["name"], site, by(inter))
                e = embed("⬇ Your backup is ready to download", (
                    "**%s**\n\n`%s` · %s\nOn %s: %s.\n\n⚠ Anyone with this link can download the world.") % (
                    link, b["name"], human_size(b["size"]), site, stays), GREEN)
            except Exception as ex:
                log.warning("Backup download link failed", exc_info=True)
                e = err_embed((str(ex) or type(ex).__name__)[:1500],
                              "Couldn't make a download link")
        finally:
            source.sharing = None
        for send in (inter.edit_original_response, inter.user.send):
            try:
                await send(embed=e)
                return
            except discord.HTTPException:
                continue
        log.warning("Could not tell %s about the download link", inter.user.id)

    await inter.followup.send(view=await list_screen(), ephemeral=True)
