# Instagram Graph API Setup Guide (Beginner-Friendly)

This guide connects [`scripts/ig_insights.py`](scripts/ig_insights.py) to **your own Instagram Professional account** using Meta's official **Instagram API with Instagram Login** (no Facebook Page required for basic insights).

> **Security rule:** Never paste your password, App Secret, or access token into chat. Only save them in your local `.env` file (which is already in `.gitignore`).

---

## Step 1 — Switch Instagram to a Creator or Business Account (2 min)

On your phone in the Instagram app:
1. Open **Profile** → **≡ (Menu)** → **Settings and privacy**.
2. Tap **Account type and tools** → **Switch to professional account**.
3. Pick **Creator** (recommended for Reel creators) or **Business**, choose your category, and finish.
4. Keep the account **Public** so API discovery features work smoothly.

*(Free, reversible anytime, and doesn't delete any posts or followers.)*

---

## Step 2 — Create a Free Meta Developer App (5 min)

1. Go to [developers.facebook.com](https://developers.facebook.com/) and log in with a Facebook account (create one if you don't have one).
2. Click **My Apps** (top right) → **Create App**.
3. Give it a name like `Reel Content Analyzer` and enter your email.
4. For the use case / app type:
   - Choose **Other** → **Business** (or select **Manage messaging & content on Instagram** if shown in the new wizard).
5. Click **Create app**.

---

## Step 3 — Add the Instagram API & Get Your Token (5 min)

1. In your new App Dashboard, look at the left sidebar for **Instagram** → **API setup with Instagram business login** (if you don't see it, click **Add Product** → **Instagram** → **Set up**).
2. Under **Generate access tokens**, click **Add account**.
3. Log in with your **Instagram Creator/Business account** and approve the permissions requested (make sure `instagram_business_basic` and `instagram_business_manage_insights` are enabled).
4. If prompted to add a tester role first, go to **App roles** → **Roles** → add your Instagram handle under **Instagram Testers**, then open Instagram on the web/app (**Settings → Website permissions → Apps and websites → Tester invites**) and click **Accept**.
5. Back in **API setup with Instagram business login**, click **Generate token** next to your account.
6. Copy that token! *(Tokens generated in this dashboard are typically already long-lived or 1-hour short-lived — Step 5 below lets you extend it to 60 days if needed.)*

---

## Step 4 — Save Your Token Locally (1 min)

1. In `Reel Project`, copy `.env.example` to `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Open `.env` in Notepad or VS Code and paste your token:
   ```env
   IG_ACCESS_TOKEN=IGAA...your_token_here...
   IG_USER_ID=
   IG_APP_SECRET=
   IG_API_BASE=https://graph.instagram.com/v22.0
   ```
3. Save `.env`. (It is ignored by git.)

---

## Step 5 — Test the Script!

Run these in PowerShell inside `Reel Project`:

```powershell
# 1. Confirm your account connects
.\.venv\Scripts\python.exe scripts\ig_insights.py profile

# 2. Pull your recent Reels & posts with Views, Reach, Likes, Saves, Shares
.\.venv\Scripts\python.exe scripts\ig_insights.py posts --limit 25

# 3. Check public posts of any Creator/Business account in your niche
.\.venv\Scripts\python.exe scripts\ig_insights.py competitor creator_handle --limit 15
```

All results are saved into `work/` (`ig_profile.json`, `ig_my_posts.json`, `ig_competitor_<handle>.json`).
Once you run step 2 or 3, just tell me: **"analyze my Instagram data in work/ and give me my next 10 Reel ideas"**!

---

## Step 6 — Keep Your Token Alive (Every ~60 Days)

- If your token expires in 1 hour, grab your **Instagram App Secret** from *App Dashboard → Instagram → API setup* (or *App Settings → Basic*), paste it into `IG_APP_SECRET=` in `.env`, and run:
  ```powershell
  .\.venv\Scripts\python.exe scripts\ig_insights.py exchange
  ```
  Replace `IG_ACCESS_TOKEN` in `.env` with the new 60-day token it prints.
- Before those 60 days end (and at least 24 hours after creating it), run:
  ```powershell
  .\.venv\Scripts\python.exe scripts\ig_insights.py refresh
  ```
  and paste the refreshed token back into `.env`.

---

## Common Errors & Fixes

| Error | Fix |
| --- | --- |
| `Invalid OAuth access token` | Re-generate a token in Step 3 and update `.env` (no quotes or extra spaces). |
| `Missing permissions` / empty insights | Make sure your account is **Creator or Business**, not Personal, and that `instagram_business_manage_insights` was approved. |
| `competitor` returns error | The target handle must be a **public Creator or Business** account (personal/private accounts aren't exposed by Meta). |
| `views` shows `0` for very old posts | Meta deprecated `impressions`/`plays` in April 2025; `views` is the current standard metric for Reels and posts. |
