# Jdtrix

Design, schedule and publish Facebook and Instagram posts from your own computer.

- **Your accounts.** Sign in with your own Facebook login. Access stays in your computer's password store.
- **Design studio.** Turn a headline and a few points into branded images and carousels, in four styles. It uses ready-made layouts.
- **Manual or AI.** Write everything yourself, or let a free AI model on your own computer write the first version.
- **Calendar.** See the month, and drag a post to another day.
- **Several brands.** Each has its own colours, logo, hashtags, posting time and accounts.
- **Careful publishing.** If the connection drops halfway, Jdtrix looks on the account before doing anything else, so posts don't go out twice.
- **Practice mode.** On from the start. Nothing goes online until you choose *Go live*.

No subscription, no Jdtrix server, no tracking.

![The Jdtrix overview](docs/overview.png)

## Start

You need [Python 3.11 or newer](https://www.python.org/downloads/).

| System | Do this |
|---|---|
| Windows | Double-click `start.bat` |
| macOS, Linux | Run `./start.sh` |

The first start downloads what Jdtrix needs and then opens http://127.0.0.1:8420. Choose **Explore with a sample brand** to look around without connecting anything. **Help** in the left menu explains setup, everyday use and common problems.

Posts go out only while the computer is on and Jdtrix is running.

## Connect Facebook and Instagram

Meta only allows publishing through a registered app. You create your own free one, once. Follow [docs/CONNECT.md](docs/CONNECT.md).

You need a Facebook Page. For Instagram you need a professional account linked to that Page.

## Optional: let AI write the first version

Choose **AI** at the top of a new post. It uses [Ollama](https://ollama.com/download), a free program that runs AI models on your computer, so there is no account, no fee, and your text stays with you. Jdtrix shows the setup steps. In short: install Ollama, then run `ollama pull llama3.2:3b` or pick any other model that writes text.

The AI writes the headline, slides, caption and hashtags; the images come from the design studio. Check what it writes, because AI models can make things up.

## What it can publish

| | Text | Image | Carousel | Video |
|---|---|---|---|---|
| Facebook Page | Yes | Yes | Up to 10 images | MP4 |
| Instagram | No | Yes | Up to 10 images | MP4, as a Reel |

Personal Facebook profiles, stories and other networks are not supported.

To publish an image on Instagram, Jdtrix first uploads it to your linked Facebook Page as an unpublished photo, because Instagram has to download it from a web address. The photo is not shown on the Page.

## Your data

Posts, images and settings are stored in `%LOCALAPPDATA%\Jdtrix` on Windows, `~/Library/Application Support/Jdtrix` on macOS and `~/.local/share/jdtrix` on Linux. Set `JDTRIX_HOME` to use another folder. **Settings → Download backup** saves everything except sign-ins. To restore, close Jdtrix and unpack the backup into that folder.

## Options

`start.bat --port 9000` uses another port; sign-in then uses 9001, so update the address in your Meta app. `--no-browser` starts without opening a page.

## Development

```
.venv/bin/python -m pip install -r requirements-dev.txt      # Windows: .venv\Scripts\python
.venv/bin/python -m pytest
```

The tests use a stand-in for Meta and never go online. The code is small: `store.py` (data and secrets), `meta.py` (Graph API), `engine.py` (publishing loop), `ai.py` (optional writing help), `design.py` (images), `api.py` (local API) and `web/` (interface, no build step).

## Licence

[MIT](LICENSE). The Inter font is under the [SIL Open Font License](jdtrix/assets/fonts/Inter-OFL.txt). Jdtrix is not affiliated with Meta.
