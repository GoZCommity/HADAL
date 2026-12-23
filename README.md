<img src="ui/icon.png" width="96" alt="">

# Bluejay

233 tools in one Windows app: instant game clips, screen recording, video, audio, pictures, PDFs, your phone, text, colour and a few games. Chain any of them into a **recipe** and run it with one click, or let a **watched folder** run it on every new file.

Bluejay was called HADAL until version 1.1.0. If you have HADAL, just press **Update and restart**.

![The Bluejay home screen](docs/home.png)

## Install

1. Download **Bluejay-Setup.exe** from the [latest release](https://github.com/GoZCommity/HADAL/releases/latest).
2. Run it. It installs for you only, so it doesn't ask for an administrator password.
3. If Settings shows **Get FFmpeg**, click it. Video, audio and recording tools need it.

Windows may show "Windows protected your PC" because the installer isn't signed. Choose **More info**, then **Run anyway**.

Bluejay needs Windows 10 (1809) or 11, 64-bit.

## Updates

Bluejay looks for new releases by itself and shows **Update ready** in the sidebar. One click downloads the installer, checks it against the SHA-256 GitHub publishes, installs it and reopens the app. Your settings and files are kept. You can turn the check off in Settings.

## What goes online

Most tools work entirely on your PC. These use the internet: downloads (yt-dlp), translation (MyMemory), currency (Frankfurter), weather (Open-Meteo), DNS and speed test (Cloudflare), ping, site check and the update check (GitHub). The phone tools open a private link on your own Wi-Fi, and only while you have them turned on.

## Shortcuts

| Keys | What they do |
| --- | --- |
| Ctrl+Shift+F9 | Save a clip |
| Ctrl+Shift+F10 | Start or stop recording |
| Ctrl+Shift+F11 | Screenshot an area |
| Ctrl+Shift+F12 | Grab text from the screen |
| Ctrl+Shift+F8 | Start or stop the auto clicker |
| Ctrl+Shift+Space | Open Bluejay |
| Ctrl+K | Find a tool |

Change the ones that work everywhere in Settings. Soundboard sounds can have their own shortcuts too.

## Build it yourself

Needs Python 3.13 and [Inno Setup 6](https://jrsoftware.org/isinfo.php).

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python main.py                 # run it
.venv\Scripts\pyinstaller bluejay.spec         # dist\Bluejay\Bluejay.exe
ISCC /DVersion=1.0.0 installer.iss           # Output\Bluejay-Setup.exe
```

## Ship an update

```powershell
python release.py 1.1.0 "What's new in this version"
```

That builds the app on your PC, tests it, makes the installer, pushes the code and publishes the release. Everyone's Bluejay then offers the update. It needs Python 3.13, Inno Setup 6 and the [GitHub CLI](https://cli.github.com), signed in.
