# Setup Guide: LinkedIn Automation in 10 minutes (no coding)

This guide is written for **everyone**, even if you have never used GitHub or a terminal.
Follow the steps in order. Each step tells you exactly what to click.

**What you need**
- A Windows 10/11 computer (Mac and Linux also work, see [Mac / Linux](#mac--linux)).
- Your LinkedIn account.
- A Google account (for the free Gemini AI key).
- About 10 minutes.

---

## Step 1: Download the app

1. Open the project page: **https://github.com/deepciti3-alt/linkedin-automation**
2. Click the green **`<> Code`** button.
3. Click **Download ZIP**.
4. Open your **Downloads** folder, **right-click** the ZIP file and choose **Extract All** → **Extract**.
5. Move the extracted folder somewhere you will keep it, for example **Documents**.
   (Don't run it from inside the ZIP, and don't delete the folder later: the app lives there.)

## Step 2: Double-click `setup.bat`

1. Open the folder and **double-click `setup.bat`**.
2. If Windows shows a blue box **"Windows protected your PC"**: click **More info** → **Run anyway**.
   (This appears for every new file downloaded from the internet. The script is plain text; you can open it in Notepad to see what it does.)
3. A black window opens and does everything by itself:
   - installs Python if your computer doesn't have it,
   - installs the parts the app needs (about 1-2 minutes),
   - turns on automatic posting and adds a **LinkedIn Ghostwriter** icon to your desktop,
   - opens the app in your browser.

> Python install asked you to restart the window? Just double-click `setup.bat` again. It continues where it stopped.

## Step 3: Follow the setup screens in your browser

The app opens at **http://localhost:8787** with 5 simple screens.

### Screen 1: Connect your AI writer

The app needs an AI to write. Choose one:

- **Already use Claude Code?** It finds it automatically. Nothing to do.
- **Otherwise (recommended, free): a Google Gemini key**
  1. Click **Get my free key** (opens https://aistudio.google.com/apikey).
  2. Sign in with your Google account.
  3. Click **Create API key** and then **Copy**.
  4. Come back, paste it in the box, click **Test & save**.

  The same key also makes your AI images. It is saved only on your computer.

### Screen 2: Connect LinkedIn (one time, about 3 minutes)

LinkedIn only allows apps to post for you through **your own free "developer app"**. It sounds technical, but it's just a form. The screen guides you; here is the same in words:

1. Click **Create my LinkedIn app** (opens https://www.linkedin.com/developers/apps/new).
   - **App name**: `My Post Assistant` (any name works)
   - **LinkedIn Page**: pick your company page. No page? Click the link on the setup screen to create a basic free page in 1 minute (just a name is enough), then come back.
   - **App logo**: upload any square picture (your photo or logo).
   - Tick the **legal agreement** box → **Create app**.
2. In your new app, open the **Products** tab and click **Request access** on:
   - **Share on LinkedIn**
   - **Sign In with LinkedIn using OpenID Connect**

   (Both are approved instantly.)
3. Open the **Auth** tab. Under **Authorized redirect URLs for your app**, click the pencil ✏️ → **Add redirect URL** and paste the address shown on the setup screen (use its **Copy** button; normally `http://localhost:8000/callback`) → **Update**.
4. On the same **Auth** tab, copy the **Client ID** and the **Primary Client Secret** (click the eye 👁 to show it) into the two boxes on the setup screen → **Save**.
5. Click **Connect my LinkedIn**. A LinkedIn page opens → click **Allow**.
   The setup screen turns green and shows your name and photo. ✅

### Screen 3: Teach it your style (very important)

This is how the posts end up sounding like **you**. Pick one way:

**Way A (best): import your LinkedIn data**
1. On LinkedIn, click your photo **Me** → **Settings & Privacy** → **Data privacy** → **Get a copy of your data**.
2. Choose **"Want something in particular?"** and tick **Posts**, **Profile** and **Positions** (or choose the full archive).
3. Click **Request archive** and enter your password.
4. LinkedIn emails you a download link (often within 10 minutes, sometimes up to 24 hours).
5. Download the ZIP and **drag it onto the setup screen** (or click **Choose file**).

Everything is read on your own computer. Only the text it needs is kept; the ZIP is deleted afterwards.

**Way B (quick): paste**
Paste your headline, your About section and 3-10 of your best past posts (put a line with `---` between posts).

Then click **Analyze my profile**. In a minute you'll see what it learned: your niche, audience, language, voice, your topics and your real stories. **Change anything you like** and click **Looks good, save**.

> Waiting for the LinkedIn email? Use Way B now and import the ZIP later from **Settings → My profile**.

### Screen 4: When should it post?

- Your **time zone** is filled in automatically.
- Pick the **days** (default Monday to Friday) and the **time** for each day (default 9:00 AM).
- Choose how approvals work:
  - **Show me first, post anyway if I don't reply** (default), or
  - **Only post what I approve**.
- Keep **Start with my computer** on.

### Screen 5: All set 🎉

Click **Write my first week now**. In a few minutes your posts appear in the **Queue**. Read them, then click **Approve**, **Edit**, **Regenerate** or **Reject**.

---

## Everyday use

- The app **starts by itself** when you turn on your computer. Open it any time with the **LinkedIn Ghostwriter** icon on your desktop.
- Every **Saturday at 6 PM** it writes next week's posts. You get a notification.
- Posts go out at your times. Computer was off? It posts when you turn it back on (same day, until 9:30 PM).
- Once a week, open **Published** and type in your impressions, reactions and comments. It learns what your audience likes.
- Every 60 days LinkedIn asks you to reconnect. The app shows a button for it: one click → **Allow**.

## Mac / Linux

1. Install Python 3.10 or newer (Mac: https://www.python.org/downloads/ ; Linux: usually already installed).
2. Download the ZIP (Step 1) or run `git clone https://github.com/deepciti3-alt/linkedin-automation.git`.
3. Open **Terminal** in the folder and run: `bash setup.sh`
4. Follow the same setup screens (Step 3).

On Mac/Linux, posting happens while the app is running. Start it any time with `bash setup.sh` or `.venv/bin/python main.py open`.

---

## Problems? Quick fixes

| What you see | What to do |
|---|---|
| "Windows protected your PC" | Click **More info** → **Run anyway**. |
| `setup.bat` closes immediately | Right-click inside the folder → **Open in Terminal** → type `setup.bat` and press Enter to read the message. |
| LinkedIn says **"redirect_uri does not match"** | In your LinkedIn app → **Auth** tab, the redirect URL must be exactly the one shown on the setup screen (no extra `/` or space). |
| LinkedIn says **"unauthorized scope"** | In your LinkedIn app → **Products**, add **Share on LinkedIn** and **Sign In with LinkedIn using OpenID Connect**, wait 1 minute, try again. |
| "Gemini free limit reached" | The free tier has a per-minute limit. Wait a minute and click again. |
| Page http://localhost:8787 doesn't open | Double-click the **LinkedIn Ghostwriter** desktop icon (it restarts the app). |
| A post didn't go out | Open the app → **Activity** to see why, or run `python main.py doctor`. |

Still stuck? [Open an issue](https://github.com/deepciti3-alt/linkedin-automation/issues/new/choose) and describe what you see (never paste your keys).

## Uninstall

1. In the app: **Settings → Start with my computer → Off** (or run `python main.py remove-schedule`).
2. Delete the folder and the desktop icon.
3. Optional: delete your LinkedIn developer app at https://www.linkedin.com/developers/apps.
