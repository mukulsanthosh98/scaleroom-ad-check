<img src="examples/banner.png" alt="Scaleroom Ad Check: watches the video, reads the screen and hears every line, then checks your ad against the platforms' rules">

# Scaleroom Ad Check

A free skill for Claude and ChatGPT that checks your ad against the platforms' rules before you run it. It doesn't only read the copy. It looks at the video, reads the text on screen, listens to every spoken line, and tells you the exact second that breaks a rule.

You get:
- a verdict for each platform: **PASS**, **REVISE** or **FAIL**
- the exact words or second that cause the problem, the rule behind it, and a rewrite
- every claim that still needs proof
- a safe version of your copy or script, ready to paste

It covers Meta ads, Instagram and Facebook posts, Google Ads, YouTube, TikTok, LinkedIn, Snapchat, Pinterest, and the US rules on reviews and testimonials.

## Example

Lumen is a made-up candle brand, and this 14 second test ad breaks rules on purpose. This is what the skill sees: the moments where the screen changes, with the time above each.

<img src="examples/lumen_bad_ad.jpg" width="640" alt="Eight moments from a candle ad, from 0:00 to 0:13">

| Where | What it found | Why | Safer |
|---|---|---|---|
| 0:00, on screen and spoken | "Can't sleep because of your anxiety?" | Meta: an ad can't imply it knows about someone's health | "A lavender candle for quiet evenings" |
| 0:02, spoken | "Lumen cured my insomnia in just three nights" | A cure, a deadline, and a personal story from a person the small print says is AI. That is a false testimonial under the US reviews rule | Remove it |
| 0:09, on screen for half a second | "#1 sleep candle in America" | TikTok bans absolute claims like this. Everywhere else it needs proof | Remove it |
| 0:11, small print | "Then $49.99 a month until cancelled" | A subscription hidden under "70% OFF ends tonight" | Put the price and renewal next to the offer |

## Install

| Where | Copy, scripts, pictures | Video and spoken words |
|---|---|---|
| Claude Code | Yes | Yes, sets itself up |
| Claude app and claude.ai | Yes | Yes, once you allow network access |
| ChatGPT desktop app and Codex | Yes | Yes, once you approve the setup step |
| ChatGPT in the browser | Business, Enterprise, Healthcare and Edu plans, where skills can be uploaded | Not the listening. Its Python has no internet, so the tools can't install. Paste the script instead |

**Claude Code.** Type these two lines:

```
/plugin marketplace add mukulsanthosh98/scaleroom-ad-check
/plugin install scaleroom-ad-check@scaleroom-ad-check
```

To get new versions on their own, open `/plugin`, go to Marketplaces, pick this one and turn on auto-update. It is off by default for anything that isn't made by Anthropic.

**Claude app and claude.ai.** Download [scaleroom-ad-check.zip](https://github.com/mukulsanthosh98/scaleroom-ad-check/raw/main/dist/scaleroom-ad-check.zip), then open [Customize > Skills](https://claude.ai/customize/skills), upload it and turn it on. Code execution has to be on. For video and audio, also open Settings > Capabilities and allow network access, then start a new chat. Allowing all domains is the simplest. To keep it tight, add these four: `huggingface.co`, `us.aws.cdn.hf.co`, `cdn-lfs.hf.co` and `cas-bridge.xethub.hf.co`. The speech model is listed on the first and downloaded from one of the others. On Team and Enterprise plans an owner controls this.

**Codex.** Run these two lines in a terminal:

```
codex plugin marketplace add mukulsanthosh98/scaleroom-ad-check
codex plugin add scaleroom-ad-check@scaleroom-ad-check
```

**ChatGPT desktop app.** Unzip the same zip file and put the folder in `.agents/skills` in your home folder. The first video needs the internet, so say yes when it asks to run the setup step outside its sandbox.

**ChatGPT in the browser.** On the plans above, open Plugins, then Skills, then Add, then Upload from your computer, and pick the same zip file.

## Use it

Share the ad and say where it will run:

> Check this video for Meta and TikTok. The person in it is AI.

You can also paste copy, a script, a landing page link or a picture.

## What happens the first time

The first video sets everything up by itself: ffmpeg to open the video, faster-whisper to turn speech into text, and a 145 MB speech model. Everything goes into one folder, `~/.cache/scaleroom-ad-check`, about 760 MB in total. If you already have ffmpeg or faster-whisper, it uses yours. Delete the folder to remove it all.

You need Python 3.9 or newer. On our Linux test machine the first video took under a minute and later ones about 10 seconds. A slower connection takes longer.

The listening happens on the computer that runs the skill, or in the app's own sandbox when you use it in a browser. The script uploads nothing. Claude or ChatGPT reads the frames and the transcript, as with any file you share.

## How it stays current

- Each run looks for a newer rules file in this repository. It only ever fetches text, never code.
- If the rules are 30 days old or more, or your ad is in a strict trade such as health or money, it tells Claude or ChatGPT to open the platforms' live policy pages and use the stricter wording.
- The reply says which date the rules are from.

## What it can't do

- **It can't promise approval.** It compares your ad with the written rules. The platform decides.
- **It mishears names.** Brand names and people's names often come out wrong. Claims and numbers came out right in our tests, but listen to the line before you act on it.
- **It can miss text shown for less than half a second.**
- **It can't tell an AI voice or face for sure.** Tell it.
- **It doesn't know your targeting, your account history or your landing page** unless you share them.
- **It isn't legal advice.**
- TikTok's rules for normal posts could not be opened when the rules were written, so the skill asks for that page to be read live.
- **Tested so far:** on Linux, with Claude running the whole check on three test ads, and the script inside Codex's sandbox. Mac, Windows, claude.ai and the ChatGPT apps have not been tested yet. If something breaks, open an issue.

## License

MIT for the skill. The small sound model inside it is CED-tiny, Apache 2.0, made by Xiaomi researchers and converted by the sherpa-onnx project. The speech model it downloads is OpenAI's Whisper base in the faster-whisper format, MIT.

Made by Mukul, with AI. It is one small piece of how I check ads in Scaleroom, the tool I am building.
