<img src="ui/icon.png" width="88" alt="">

# Tanto

240 tools in one Windows app. Free, no account, no ads, no tracking.

![The Tanto home screen](docs/home.png)

- **Studio**: cut, reorder and join clips, then add titles, music and transitions.
- **Auto captions**: turns speech into subtitles, a captioned video or a transcript, on your own PC.
- **Find highlights**: listens to a long recording, picks out the big moments and joins them into a reel.
- **Beat cut**: give it clips and a song, and it cuts them together on the beat.
- **Mark up**: arrows, boxes, numbers, text and hidden parts on any picture or screenshot.
- **Clips and recording**: save the last few seconds of a game with a key, or record the screen with sound.
- **Live previews**: see an edit on your own video or picture before you make it, with a before and after slider.
- **Search that answers**: type "make my video smaller", "250 usd in eur" or "15% of 80".
- **Recipes**: chain tools together and run them with one click, or on every new file in a folder.
- **PDF pages**: see every page, drag to reorder, turn, remove, or bring in another PDF.
- **Your phone**: send files both ways, use it as a touchpad or speaker, or see your PC's screen on it.
- Plus audio, pictures, text, colour, everyday tools and a few games. Dark and light.

![Studio](docs/studio.png)

![Beat cut](docs/beatcut.png)

Tanto used to be called HADAL, then Bluejay. If you have either one, press **Update and restart**.

## Install

1. Download **Tanto-Setup.exe** from the [latest release](https://github.com/GoZCommity/HADAL/releases/latest).
2. Run it. It installs for you only, so it doesn't ask for an administrator password.
3. That's it. Setup puts Tanto on your desktop and in the Start menu. The first time it opens, it downloads FFmpeg (about 105 MB) by itself if your PC doesn't have it, because the video, audio and recording tools need it. You can turn that off in **Settings > Updates**.

Windows may show "Windows protected your PC" because the installer isn't signed. Choose **More info**, then **Run anyway**.

Tanto needs Windows 10 (1809) or 11, 64-bit.

## Updates

Tanto looks for new releases by itself and shows **Update ready** in the sidebar. One click downloads the installer, checks it against the SHA-256 GitHub publishes, installs it and reopens the app. Your settings and files are kept. You can turn the check off in **Settings > Updates**.

## What goes online

Most tools work entirely on your PC. These use the internet: downloads (yt-dlp), FFmpeg (GitHub, once), the speech model for Auto captions (Hugging Face, once), translation (MyMemory), currency (Frankfurter), weather (Open-Meteo), DNS and speed test (Cloudflare), ping, site check and the update check (GitHub). The phone tools open a private link on your own Wi-Fi, and only while you have them turned on.

## Shortcuts

| Keys | What they do |
| --- | --- |
| Ctrl+Shift+F9 | Save a clip |
| Ctrl+Shift+F10 | Start or stop recording |
| Ctrl+Shift+F11 | Screenshot an area |
| Ctrl+Shift+F12 | Grab text from the screen |
| Ctrl+Shift+F8 | Start or stop the auto clicker |
| Ctrl+Shift+Space | Open Tanto |
| Ctrl+K | Find a tool |

Change the ones that work everywhere in Settings. Soundboard sounds can have their own shortcuts too.

## Build it yourself

Needs Python 3.13 and [Inno Setup 6](https://jrsoftware.org/isinfo.php).

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py                 # run it
.venv\Scripts\pyinstaller tanto.spec         # dist\Tanto\Tanto.exe
ISCC /DVersion=2.1.1 installer.iss           # Output\Tanto-Setup.exe
```

## Ship an update

```powershell
python release.py 2.1.0 "What's new in this version"
```

That builds the app on your PC, tests it, makes the installer, pushes the code and publishes the release. Everyone's Tanto then offers the update. The release also carries copies named `Bluejay-Setup.exe` and `HADAL-Setup.exe`, because older versions look for those names. It needs Python 3.13, Inno Setup 6 and the [GitHub CLI](https://cli.github.com), signed in.

## Credits

Icons by [Phosphor](https://phosphoricons.com) (MIT). Headings in [Archivo](https://fonts.google.com/specimen/Archivo) (OFL). Video work by [FFmpeg](https://ffmpeg.org) and speech recognition by [whisper.cpp](https://github.com/ggml-org/whisper.cpp), both downloaded separately.
