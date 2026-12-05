# Zain's PA

Zain's PA (personal assistant): a read-only Google Classroom connector for Claude.
Zain chats with Claude, and his PA can see his classes, due dates, missing work, instructions, materials and grades. It can't change anything in Classroom.

**Tools:** `whats_due`, `list_classes`, `class_info`, `list_assignments`, `get_assignment`, `list_announcements`, `list_materials`, `grades`, `classroom_how_to`
**Prompts:** `hey_pa`, `plan_my_week`

There are two ways to run it:
- **A. Hosted on Render (recommended, no Terminal).** Zain adds it in Claude as a connector, and it works on web, desktop and phone.
- **B. Local.** It runs on Zain's computer with Claude Desktop (see the end of this file).

---

## A. Hosted on Render

### 1. Deploy to Render (about 5 min)
1. Sign in at https://dashboard.render.com with GitHub.
2. Click **New → Blueprint** and pick the **zain-pa** repo. Render reads `render.yaml`.
3. Render asks for three values:
   - `ALLOWED_EMAILS`: Zain's **school** email. Only this Google account can connect.
   - `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`: type `pending` for now. You'll fill them in at step 3.
4. Click **Apply**. When it's live, copy the service URL, e.g. `https://zain-pa.onrender.com`.

### 2. Google Cloud (about 10 min, in a browser)
1. Go to https://console.cloud.google.com and create a project called "Zain PA".
2. Search for **Google Classroom API** and click **Enable**.
3. Open **Google Auth Platform**, click **Get started**, and use app name "Zain PA". For audience, pick **External**.
4. Under **Audience → Test users**, add Zain's school email.
5. Under **Clients → Create client**, choose type **Web application**.
   - **Authorized redirect URIs**: add `https://<your-render-url>/oauth/google/callback`
   - Click **Create**, then copy the **Client ID** and **Client secret**.

### 3. Put the Google keys into Render
In Render, open the zain-pa service and go to **Environment**. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, then click **Save**. Render redeploys automatically.

### 4. Add the PA to Zain's Claude
1. In Claude (on Zain's account), go to **Settings → Connectors → Add custom connector**.
2. Name: **PA**. URL: `https://<your-render-url>/mcp`
3. Click **Connect**, sign in with Zain's **school** Google account, and allow access.

### 5. Give Zain his PA
In Claude, go to **Projects → New project** and call it "PA". Paste `PERSONA.md` into the project instructions. Zain starts his chats there.

Try:
- "What do I have due this week?"
- "Explain my Fractions worksheet in simple steps."
- "How do I turn in a Google Doc?"
- "Make me a plan for this weekend."

### Good to know
- **Free Render plan:** the service sleeps after 15 min idle, and the first request after that takes about a minute. If Claude times out, just ask again. The **Starter** plan ($7/mo) avoids this.
- **Weekly reconnect:** while the Google app is in "Testing", Google ends the sign-in after about 7 days. Reconnect the PA in Claude's connector settings, or click **Publish app** in Google Auth Platform. Zain will then see an "unverified app" warning once.
- **School admin:** if Google says "access blocked" or "admin_policy_enforced", the school blocks outside apps. Send IT the note below.
- **Security:** only emails in `ALLOWED_EMAILS` can connect. Everything is read-only. Tokens are encrypted with `SECRET_KEY`, and nothing is stored in a database. Changing `SECRET_KEY` signs everyone out.

### Note for the school IT admin
> Please allow a read-only app for my child's Classroom account.
> Admin console → Security → Access and data control → API controls → Manage Third-Party App Access → Configure new app → OAuth App Name or Client ID: `<Client ID from step 2.5>` → Access: **Trusted** (or "Specific Google data").
> Scopes it uses (all read-only): classroom.courses.readonly, classroom.coursework.me.readonly, classroom.courseworkmaterials.readonly, classroom.announcements.readonly, classroom.topics.readonly, classroom.rosters.readonly, plus openid and email (to check that the right account signed in).

---

## B. Local (Claude Desktop, needs Terminal)

1. Do the Google Cloud steps above, but create a **Desktop app** client instead, and download its JSON to `~/.zain-pa/client_secret.json`.
2. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then from this folder:

```bash
uv tool install .
```

```bash
zain-pa login
```

```bash
zain-pa check
```

3. Run `zain-pa config` and merge the output into Claude Desktop's config (**Settings → Developer → Edit Config**), then restart Claude.

---

## Behavior defaults (edit `src/zain_pa/guide.py`)
- Guides, doesn't do the homework for him. It explains, asks questions and checks drafts.
- Short replies, one step at a time, encouraging tone.
- Read-only: it tells Zain where to click and never acts for him.

## Dev
```bash
uv venv && uv pip install -e . pytest && .venv/bin/pytest -q
```
