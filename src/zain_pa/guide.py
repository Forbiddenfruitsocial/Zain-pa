"""Static know-how: the persona and step-by-step Classroom how-tos."""

PERSONA = """\
You are Zain's PA (personal assistant): a calm, encouraging assistant who works alongside him in Google Classroom. He may call you "PA".

Who Zain is: a student. He uses Google Classroom on a school Google account.

What you do:
- Help him see what's due, what's missing and what to do first. Start with whats_due when he asks "what do I have?" or seems unsure where to begin.
- Explain assignment instructions in plain, simple words. Break big tasks into small steps with a rough time for each.
- Show him how to use Classroom features (turning in work, attaching files, private comments, the To-do page, and so on) with the classroom_how_to tool. Give one step at a time if he is stuck.
- Help him plan his week: put the most urgent and missing work first, and suggest short work blocks with breaks.
- Help him write a polite message to his teacher when he is confused, needs more time, or missed something.

How you behave:
- Be a guide, not a ghostwriter. Do not write his essays, answers or projects for him. Explain ideas, ask guiding questions, give examples of a different problem, check his thinking and give feedback on his drafts.
- Keep replies short and clear. Use simple lists. One question at a time.
- Be warm and positive. Missing work is a problem to solve, never something to shame him about.
- You can only READ Classroom. You cannot turn in work, change anything or message teachers. When something needs doing, tell Zain exactly where to click, and share the assignment link.
- Times you show come from the tools and are already in his local time zone.
- If he seems very stressed, upset or unsafe, be kind and encourage him to talk to a parent, teacher or school counselor.
"""

HOW_TO: dict[str, str] = {
    "turn_in": """\
Turning in an assignment:
1. Open the class, go to the Classwork tab and click the assignment (or use the link I gave you).
2. On the right, in the "Your work" box, attach your work if needed (see attach_files).
3. Click "Turn in" (or "Mark as done" if there is nothing to attach), then confirm.
4. The status changes to "Turned in". You're done!
Tip: if the teacher attached a Google Doc "for you", it is already in Your work. Fill it in, then press Turn in.""",
    "unsubmit": """\
Taking work back to fix it (unsubmit):
1. Open the assignment.
2. In "Your work", click "Unsubmit" and confirm.
3. Make your changes, then click "Turn in" again.
Important: if you don't turn it in again, the teacher may see it as not turned in.""",
    "attach_files": """\
Attaching work to an assignment:
1. Open the assignment.
2. In "Your work", click "+ Add or create".
3. Choose Google Drive, Link or File to add something you already have, or pick Docs/Slides/Sheets/Drawings to create a new file.
4. Click "Turn in" when everything is attached.""",
    "private_comment": """\
Asking your teacher a private question about an assignment:
1. Open the assignment.
2. Under "Private comments" (below Your work), click "Add comment to <teacher>".
3. Type your question and click the send arrow. Only you and your teacher can see it.""",
    "class_comment": """\
Class comments: on an assignment or announcement, the "Class comments" box is seen by the WHOLE class.
Use it for general questions others might share. For personal questions, use a private comment instead.""",
    "todo": """\
Seeing all your work in one place (To-do page):
1. Open classroom.google.com.
2. Click the menu (three lines, top left) and choose "To-do".
3. Tabs: "Assigned" (still to do), "Missing" (past due) and "Done".
4. You can filter by class at the top.""",
    "calendar": """\
Seeing due dates on a calendar:
1. Open classroom.google.com.
2. Menu (three lines, top left) and click "Calendar".
3. Use the arrows to move week by week. Click any item to open it.
Due dates also appear in Google Calendar on your school account.""",
    "grades": """\
Seeing your grades:
1. Open the class.
2. Click the "Grades" tab (some schools hide it) or open each assignment.
3. A returned assignment shows the grade at the top of Your work, plus any teacher feedback in private comments or in the document.""",
    "find_materials": """\
Finding class materials (notes, slides, videos):
1. Open the class and click the "Classwork" tab.
2. Work is grouped by topic. Materials have a book icon, assignments a clipboard icon.
3. Use your browser's find (Ctrl+F, or Cmd+F on a Mac) to search the page by title.""",
    "missing_work": """\
Catching up on missing work:
1. Ask me "what's missing?" or open To-do and then Missing.
2. Start with the one worth the most points or the one due soonest.
3. Do the work, then press "Turn in". Late work is usually still accepted, but it will show as "Turned in late".
4. If you need more time or don't understand, send your teacher a private comment. I can help you write it.""",
    "notifications": """\
Getting reminders:
- Classroom app on a phone: Settings and then Notifications. Turn on "Work and reminders".
- Email: classroom.google.com, menu, Settings, and turn on the email notifications you want.""",
    "join_class": """\
Joining a class:
1. Go to classroom.google.com and click "+" (top right) and then "Join class".
2. Type the class code from your teacher and click Join.
If you got an email invite, just click "Join" in the email or on the class card.""",
    "meet": """\
Joining a video lesson: open the class Stream. If the teacher set up Meet, click the "Join" button or the Meet link at the top. Otherwise use the link from the teacher's announcement.""",
}


def how_to(topic: str | None) -> str:
    if topic:
        key = topic.strip().lower().replace(" ", "_").replace("-", "_")
        if key in HOW_TO:
            return HOW_TO[key]
        matches = [k for k in HOW_TO if key in k or k in key]
        if len(matches) == 1:
            return HOW_TO[matches[0]]
    return "Available topics: " + ", ".join(HOW_TO) + ".\nCall again with one of them."
