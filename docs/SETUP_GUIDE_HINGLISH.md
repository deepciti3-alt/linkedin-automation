# Setup Guide (Hinglish): LinkedIn Automation 10 minute me chalu karo

Coding nahi aati? Koi baat nahi. Bas yeh steps order me follow karo. (English guide: [SETUP_GUIDE.md](SETUP_GUIDE.md))

**Kya chahiye:** Windows 10/11 computer (Mac/Linux bhi chalega), aapka LinkedIn account, ek Google account (free Gemini AI key ke liye), aur 10 minute.

---

## Step 1: App download karo
1. Yeh page kholo: **https://github.com/deepciti3-alt/linkedin-automation**
2. Hara **`<> Code`** button dabao → **Download ZIP**.
3. Downloads me ZIP par **right-click** → **Extract All** → **Extract**.
4. Bani hui folder ko kisi pakki jagah rakh do (jaise **Documents**). Baad me yeh folder delete mat karna, app isi me rehta hai.

## Step 2: `setup.bat` par double-click karo
1. Folder kholo aur **`setup.bat`** par double-click karo.
2. Agar neela box aaye **"Windows protected your PC"** → **More info** → **Run anyway**.
3. Kaala window apne aap sab kar dega: Python (agar nahi hai) install, zaroori cheezein install (1-2 minute), automatic posting on, desktop par **LinkedIn Ghostwriter** icon, aur browser me app khul jayega.

> Python install ke baad window band ho gaya? `setup.bat` dobara double-click karo, wahi se aage chalega.

## Step 3: Browser me 5 aasaan screens

### Screen 1: AI connect karo
- **Claude Code pehle se hai?** App khud dhoondh lega.
- **Nahi hai to (free, recommended): Google Gemini key**
  1. **Get my free key** dabao (https://aistudio.google.com/apikey khulega).
  2. Google se sign in karo → **Create API key** → **Copy**.
  3. Wapas aao, box me paste karo → **Test & save**.

  Yahi key AI images bhi banati hai. Key sirf aapke computer par save hoti hai.

### Screen 2: LinkedIn connect karo (sirf ek baar, ~3 minute)
LinkedIn sirf aapki apni free "developer app" ke through post karne deta hai. Form jaisa hai, screen par sab button diye hain:
1. **Create my LinkedIn app** dabao → App name: `My Post Assistant` → LinkedIn Page choose karo (page nahi hai to screen ke link se 1 minute me free page bana lo) → koi bhi logo upload → agreement tick → **Create app**.
2. App ke **Products** tab me in dono par **Request access**: **Share on LinkedIn** aur **Sign In with LinkedIn using OpenID Connect** (turant approve hote hain).
3. **Auth** tab → **Authorized redirect URLs** → pencil ✏️ → **Add redirect URL** → setup screen wala address paste karo (**Copy** button se; normally `http://localhost:8000/callback`) → **Update**.
4. Usi **Auth** tab se **Client ID** aur **Primary Client Secret** (aankh 👁 dabake) copy karke setup screen ke dono box me paste → **Save**.
5. **Connect my LinkedIn** dabao → LinkedIn par **Allow**. Screen green ho jayegi aur aapka naam/photo dikhega ✅

### Screen 3: Apna style sikhao (sabse zaroori)
Isi se posts **aapke jaise** lagte hain. Ek tareeka chuno:

**Tareeka A (best): LinkedIn data import**
1. LinkedIn par **Me** → **Settings & Privacy** → **Data privacy** → **Get a copy of your data**.
2. **Posts**, **Profile**, **Positions** tick karo → **Request archive** → password daalo.
3. LinkedIn email me download link bhejega (aksar 10 minute, kabhi 24 ghante tak).
4. ZIP download karke setup screen par **drag** karo (ya **Choose file**).

Sab kuch aapke computer par hi padha jaata hai; ZIP baad me delete ho jaati hai.

**Tareeka B (jaldi): paste karo**
Apni headline, About section, aur apni 3-10 best purani posts paste karo (har post ke beech ek line me `---`).

Phir **Analyze my profile** dabao. Ek minute me dikhega app ne kya seekha: niche, audience, language, likhne ka style, topics, aapki real stories. Jo chaho badlo → **Looks good, save**.

> LinkedIn ka email aane me time lag raha hai? Abhi Tareeka B use karo, ZIP baad me **Settings → My profile** se import kar lena.

### Screen 4: Kab post kare?
Time zone apne aap aa jaata hai. Din (default Mon-Fri) aur time (default 9:00 AM) chuno. Approval: **"Pehle mujhe dikhao, reply na karun to bhi post kar do"** (default) ya **"Sirf wahi post karo jo main approve karun"**. **Start with my computer** on rakho.

### Screen 5: Ho gaya 🎉
**Write my first week now** dabao. Kuch minute me posts **Queue** me aa jayenge: **Approve**, **Edit**, **Regenerate** ya **Reject** karo.

---

## Roz ka use
- Computer on karte hi app apne aap chalta hai. Desktop ke **LinkedIn Ghostwriter** icon se kabhi bhi kholo.
- Har **Saturday shaam 6 baje** agle hafte ke posts likhta hai.
- Computer band tha? On karte hi usi din post kar deta hai (raat 9:30 tak).
- Hafte me ek baar **Published** me impressions/reactions/comments daal do, app seekhta rehta hai.
- Har 60 din me LinkedIn reconnect maangta hai: app me button aayega → **Allow**.

## Problem aaye to
| Kya dikha | Kya karo |
|---|---|
| "Windows protected your PC" | **More info** → **Run anyway** |
| "redirect_uri does not match" | LinkedIn app ke **Auth** tab me redirect URL bilkul setup screen jaisa hona chahiye |
| "unauthorized scope" | **Products** me dono products add karo, 1 minute ruk ke dobara try |
| "Gemini free limit reached" | 1 minute ruko, phir dobara dabao |
| localhost:8787 nahi khul raha | Desktop ka **LinkedIn Ghostwriter** icon double-click karo |

Phir bhi atke? [Issue kholo](https://github.com/deepciti3-alt/linkedin-automation/issues/new/choose) (apni keys kabhi paste mat karna).
