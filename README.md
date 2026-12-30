# Reliquary

<img src="art/reliquary.png" width="128" alt="">

**English** | [Русский](README.ru.md)

Reliquary saves your likes, bookmarks and favourites into an encrypted vault on your
PC with one click, and shows them in its own gallery. Supported sites: X/Twitter,
Pixiv, Bluesky, DeviantArt, Tumblr, Instagram, TikTok, YouTube (through yt-dlp),
ArtStation (likes), Danbooru (favourites), Pinterest (saved pins), and paid
subscriptions: Pixiv Fanbox, Fantia, Patreon and Fansly (only what your own
subscription opens; at the moment Fanbox doesn't give paid posts to programs, only their
covers). Each site can have several accounts, and you can also download
whole authors. You log in on the site's own page in an app window, so you get your own
bookmarks and likes, private ones included; the password goes to the site only. (Bluesky,
ArtStation and Danbooru have a small form instead. A cookie can also be pasted by hand.)

## Downloads

For Windows 10 and 11, 64-bit. Python isn't needed.

| | File | SHA-256 |
|---|---|---|
| **Installer** | [Reliquary-1.0.0-setup.exe](https://github.com/Nari-x/reliquary/releases/download/v1.0.0/Reliquary-1.0.0-setup.exe) | `dbd9d84d7cda59bdf5458c8bb8580d62cb5eb9ded2913051fe0353993facde33` |
| **Portable** | [Reliquary-1.0.0-portable.zip](https://github.com/Nari-x/reliquary/releases/download/v1.0.0/Reliquary-1.0.0-portable.zip) | `098cfbc11603e03faf5f9717c5f11bcd8274a6d656b6ced791088baec5fe0882` |

The installer asks for no administrator rights. The portable version is unpacked and run, from a
USB stick too: its vaults stay in the program's own folder. What is new in each version is on the
[releases page](https://github.com/Nari-x/reliquary/releases).

At the first start Windows may say «Windows protected your PC»: the program has no paid
certificate, and Windows doesn't know it yet. «More info» → «Run anyway».

GitHub builds the files from this very code. To check one:
`gh attestation verify <file> --repo Nari-x/reliquary`.

## What it does

Many accounts can also save **your own posts**: «My posts», «My works» on Pixiv and
ArtStation, «My gallery» on DeviantArt, «My blog» on Tumblr, «My pins».

What to take from a site (likes, bookmarks, your own posts; images, videos, GIFs) is
chosen with tiles on the «Download» tab, for all of its accounts at once. If one of them
needs something else, there is «Set separately». A site you don't need for now is switched
off right beside its name. The tab has two looks: the sites on the left, or a list that
opens up.

For **YouTube** the same tab sets the quality: up to 1080p to begin with, or 480p, 720p,
1440p, or the best there is, with about how much ten minutes take next to it. Ordinary
videos and Shorts are switched on separately. Besides the liked videos you can choose the
account's **playlists**: some to come along with every download, any other just once, by the
button beside it. Each goes into a collection of the same name. Somebody else's public
playlist downloads by its link, without a login. The login is only needed for your own
lists: the videos themselves are taken without it and with pauses, one in 12 seconds at
most, because YouTube shuts out whoever downloads a lot. Private, 18+ and members-only
videos can't be had this way.

The gallery also takes **your own notes** (the pencil button): headings, lists, things to
tick off, links and pictures from the vault. A note sits as a tile among the pictures, goes
into collections, gets tags and turns up in search.

Any file can have a few words of its own too, and a picture can have **marks**: press the pin
beside the note, click on a spot and write what is there. In a video the pin marks the moment
it is at. All of it is gathered in one place, «Notes» in the gallery's column, and encrypted
just like the files.

The «Download» tab also has:
- **From the computer**: your own pictures and videos (jpg, png, webp, avif, bmp,
  gif, mp4, mov, m4v, webm) are encrypted into the vault; each folder becomes a
  collection, the same file is never added twice, and the originals can be deleted
  once they are safely in the vault. Files and folders can be dropped onto the window.
- **By links**: links to single posts; the whole post is downloaded, no like needed.
  Besides the sites above this takes any of the hundreds of sites gallery-dl knows
  (imgur, kemono, e621, Wikimedia Commons, a direct link to a picture…): such files go
  under «Other sites» and keep the site's own name, author, text and link where the
  site gives them. A profile link of such a site works in «Whole authors» too: the
  first run takes everything, later runs only what is new.
- While you paste, the box says what each link is (an author's profile, a single
  post, a file, not supported); «Check» goes as far as the first file and shows in
  the log what would be saved. Authors can be added several at once, renamed,
  downloaded one by one, and show when they last ran and how many files they have;
  in the gallery, «Follow the author» adds the author you are looking at.

Safety and comfort:
- **Collections**: a tree to the left of the pictures; «Art / Cats» lies inside «Art».
  The three dots hold rename, save as an archive, merge into another and delete. One
  more click on the «Gallery» tab hides the column and gives its room to the pictures.
- **A background of your own**: any picture or video from the gallery, or a picture from the
  computer, in place of the ink (Settings → Background); a slider sets how much of it shows. A
  video plays without sound and stands still while another window is open. The words on it are
  white with a dark outline, and a switch puts panels behind them if that is hard to read. The
  background lies inside the vault like every file, so the password screen doesn't have it.
- **Trash**: deleted files stay for 30 days («Trash» in the gallery)
  and can be brought back until then.
- **Vault check**: reads every file and preview to the end and shows what is
  damaged; a good copy is taken from the backup, previews are rebuilt. The backup
  can be checked the same way.
- **Backup and restore**: a mirror of the vault on another drive; «Restore from a
  backup» on the password screen brings the vault back from it (its password needed).
- **Re-encryption**: on a password change every file can be encrypted again with a
  new key, so the old password with an old copy of `vault.json` opens nothing.
- **Lock with Windows**: Win+L or sleep locks the vault too (after a running
  download or backup ends).
- **Login check**: «Check login» on an account goes as far as the first file without
  downloading anything; an account whose login the site refused is marked as expired.
- **Space**: the «History» tab shows what each site, file type and the biggest
  authors take; the gallery can be sorted by size and by video length.
- **Two looks of the gallery**: an even grid of squares, or whole pictures in rows, nothing
  cropped. The slider (or Ctrl and the mouse wheel) makes the tiles bigger or smaller; big
  ones get a sharper preview.
- **Search that suggests**: start typing, and the tags and authors of the files shown
  appear under the field, with how many files each has. A picked tag goes into the search
  as `#tag`: that very tag is found, not words like it. Several can be combined.
- **Duplicates**: pictures that came twice (from other posts, from other sites, in a smaller
  size) are found by themselves. The best one stays, the others go to the trash with one
  button, and their star, collections, tags and notes go over to it. Pictures that are only
  alike (other colours, a signature, another face) are shown side by side: you decide.
- **Gone from the site**: after a full pass, files the site no longer lists (the
  author deleted the post or the account, or the like was taken back) are marked;
  the «Gone from the site» filter shows them. A pass that lists far less than the
  vault holds marks nothing.
- **As archive**: a collection or the chosen files as one .zip with `info.json` and
  `info.csv` (author, link, tags, notes and marks).
- **Keys**: `?` shows every shortcut.

The interface is in English or Russian (Settings → «Look»). The Nunito font (SIL Open
Font License) is bundled in `reliquary/ui/static`.

There can be several vaults (`vault/` and `vaults/<random name>/`), each with its own
password, files, accounts and settings. The password screen does not list them: the
password decides which one opens.

Vaults live in `%LOCALAPPDATA%\Reliquary` (the path is in Settings → «About»). For a
portable copy, put a file named `portable` next to the program (`Reliquary.exe` or
`run.py`): the vaults then stay beside it. Another folder for one run: `python run.py --vault <folder>`.

## Running from the code

```
pip install -r requirements.txt
python run.py            # or double-click Reliquary.bat
```

`ffmpeg` is needed in PATH: it makes video previews, ugoira → mp4 and the .gif export.

To check that everything works: `python tests/smoke.py` (temporary folders, no internet).

The exact versions of all libraries with their checksums are in `requirements.lock`:
`python -m pip install --require-hashes -r requirements.lock` installs exactly what the
program was tested with (Windows). For development:

```
python tools/dev_server.py   # a sample vault with pictures in the browser; your real one is not touched
python tools/deps.py audit   # known vulnerabilities in the installed libraries (OSV)
python tools/deps.py lock    # rebuild requirements.lock
python tools/i18n_check.py   # interface strings without an English translation
python tools/tidy.py         # is the code in order: misspelt and unused names, files grown too long
gh run download -n ffmpeg -D build/ffmpeg     # our small ffmpeg, built on GitHub by tools/ffmpeg/build.sh
python tools/build.py                         # dist/Reliquary/Reliquary.exe, needs no Python; checks itself
gh workflow run build                         # installer, portable .zip, sources, SHA-256: built and tried on GitHub
python tools/bench_big.py    # how a vault of 100 000 files behaves
python tools/bench_page.py   # memory and smoothness of the gallery when scrolled (opens a window)
python tools/quiet.py        # does the window's engine go online by itself? ("quiet" is right)
```

## Privacy

Reliquary collects nothing and sends nothing anywhere: no statistics, no ads, no
crash reports. It only connects to the sites you have added. You can check this
yourself: Settings → «Connections» lists every address the program connected to during
this run and whose it is (for example, `pbs.twimg.com` is X's pictures). The log is
kept in memory only (`reliquary/netlog.py`), and it begins anew when another vault is
opened, so it doesn't tell which sites the first one uses.

Two more addresses, and only when you press their buttons in Settings → «About»: GitHub
(«Check for updates») and PyPI («Update downloaders»). An update is installed only if it is
signed with the author's key, which is kept on the author's computer and not on GitHub
(`reliquary/update.py`, `tools/sign.py`).

The program's window and the login windows are drawn by the engine built into Windows
(WebView2). Left alone, it goes online without asking: to Microsoft (SmartScreen address
checks, settings, updates of its parts), and sometimes to the DNS servers of Cloudflare or
Google, to see whether they answer. All of that is switched off at start; `python
tools/quiet.py` checks it. And only a small proxy inside the program
(`reliquary/webproxy.py`) lets it out, only while a login window is open: Microsoft's
addresses are blocked, the rest shows up in the same log and goes through the proxy from
the settings, just like the downloads. Other programs can't use this small proxy: it has a
password, a new one at every start. A `socks5://` proxy is stored as `socks5h://`, so
site names are resolved by the proxy and not by your provider's DNS.

One thing is beyond the program: WebView2 is a part of Windows, so Windows updates it and
collects diagnostics about it by its own rules
([Microsoft's page on this](https://learn.microsoft.com/microsoft-edge/webview2/concepts/data-privacy)).

From a login window the program takes only the finished login: that one site's login
cookie (for YouTube and TikTok all of the site's cookies, because one of them isn't enough
there; for Fansly the token its page keeps), plus the name of the account. It does not look
at the password. Everything the pages stored is wiped before a login and after it
(`reliquary/logins.py`, `reliquary/login_window.py`). A page in such a window can't reach
the other programs on this computer.

The addresses of pictures and videos come from other people's sites, so the program doesn't
follow them to this computer or into the home network (a router, a network drive), not even
when a site redirects it there.

## Encryption

- The password goes through scrypt into a key that seals a random 256-bit master key (`vault/vault.json`).
- Every file is a separate AES-256-GCM blob in 1 MB chunks (`vault/blobs/xx/<random name>.lv`).
  The disk holds no author names, links or file types.
- The file list, tags, post texts and account logins are in `index.lv` / `settings.lv`, encrypted too.
- YouTube videos: yt-dlp only finds the streams; ffmpeg joins picture and sound into a stream that
  goes straight into the cipher. YouTube cookies reach yt-dlp from memory, never as a file.
- Downloads go from the network straight into the cipher; ugoira and previews are built in memory,
  ffmpeg reads videos from the app's local server. No plain copies appear on disk (except a manual «Export»).
- gallery-dl's token cache stays in memory; nothing is written to `%APPDATA%\gallery-dl`.
- The app window: a local server on 127.0.0.1 only, with a random token for every run, answers
  marked `no-store` so decrypted pictures never reach the browser cache. ffmpeg doesn't get the
  token, only the address of one video, good while it is being processed. The page runs only the
  app's own scripts (`script-src 'self'`).

The password cannot be recovered. A vault folder can be backed up or moved as it is: without
the password it is useless.

## Syncing

- The first run of each source and file type walks the whole history.
- After that only the new items on top are taken; 40 saved files in a row stop the walk.
- What you deleted in the gallery (in the trash or erased) is never downloaded again.
- The «Full check» switch walks the whole history again to fetch anything missed.

## From the author

I make Reliquary in my spare time and share it for free, as it is, without any warranty.
Questions and bug reports are welcome under
[Issues](https://github.com/Nari-x/reliquary/issues); I answer when I can.

## License

GPL-2.0-or-later (the text is in `LICENSE`): the program uses gallery-dl, which is GPL-2.0.
The Nunito font is under the SIL Open Font License (`reliquary/ui/static/nunito-OFL.txt`).
