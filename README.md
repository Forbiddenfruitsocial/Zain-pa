# Zain's PA

Zain's PA (personal assistant): a read-only Google Classroom connector for Claude.
Zain chats with Claude, and Claude can see his classes, due dates, missing work, instructions, materials and grades. It can't change anything in Classroom.

**Tools:** `whats_due`, `list_classes`, `class_info`, `list_assignments`, `get_assignment`, `list_announcements`, `list_materials`, `grades`, `classroom_how_to`
**Prompts:** `hey_pa`, `plan_my_week`

---

## 1. Google Cloud setup (one time, about 10 min, done by a parent)

1. Go to https://console.cloud.google.com and create a project, for example "Zain PA".
2. **APIs & Services → Library**: enable **Google Classroom API**.
3. **APIs & Services → OAuth consent screen** (Google Auth Platform):
   - User type **External**. App name: "Zain PA".
   - **Audience → Test users**: add Zain's **school** email.
4. **Clients → Create client → Desktop app**. Download the JSON.
5. Save it as `~/.zain-pa/client_secret.json` (Windows: `C:\Users\<you>\.zain-pa\client_secret.json`).

> Note: while the app is in "Testing", Google sign-ins expire after about 7 days. Re-run `zain-pa login` when Claude says the sign-in expired. To avoid this, click **Publish app**. Zain will then see an "unverified app" warning once, which is fine for personal use.

## 2. School admin approval (likely needed)

School Google accounts, especially for students under 18, often block third-party apps. If sign-in fails with "access blocked" or "admin_policy_enforced", send this to the school IT admin:

> Please allow a read-only app for my child's Classroom account.
> Admin console → Security → Access and data control → API controls → Manage Third-Party App Access → Configure new app → OAuth App Name or Client ID: `<paste the client ID from step 1.4>` → Access: **Trusted** (or "Specific Google data").
> Scopes it uses (all read-only): classroom.courses.readonly, classroom.coursework.me.readonly, classroom.courseworkmaterials.readonly, classroom.announcements.readonly, classroom.topics.readonly, classroom.rosters.readonly.

## 3. Install on Zain's computer

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then from this folder:

```bash
uv tool install .
```

```bash
zain-pa login
```

This opens a browser. Sign in with Zain's **school** account and allow access. Then check that it works:

```bash
zain-pa check
```

## 4. Connect to Claude Desktop

Print the config:

```bash
zain-pa config
```

In Claude Desktop: **Settings → Developer → Edit Config**. Merge the printed `mcpServers` entry into `claude_desktop_config.json`, save, and restart Claude.

(Claude Code instead: `claude mcp add zain-pa -- zain-pa serve`)

## 5. Give Zain his PA

In Claude: **Projects → New project** "PA". Paste the text from `PERSONA.md` into the project instructions. Zain starts every chat in that project.

Try:
- "What do I have due this week?"
- "Explain my Fractions worksheet in simple steps."
- "How do I turn in a Google Doc?"
- "Make me a plan for this weekend."
- "Help me write a message to my teacher asking for more time."

---

## Behavior defaults (edit `src/zain_pa/guide.py`)
- Guides, doesn't do the homework for him. It explains, asks questions and checks drafts.
- Short replies, one step at a time, encouraging tone.
- Read-only: it tells Zain where to click and never acts for him.

## Dev
```bash
uv venv && uv pip install -e . pytest && .venv/bin/pytest -q
```
