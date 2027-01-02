# The Loyd app for Android

A window onto **your own** Loyd (`deploy/standalone`). It asks for your address once and has
nothing of hihilabs built in: no account, no tracking. It asks for internet, and, only if you
allow them, your calendar and notifications (the **Phone** button). Reminders, alarms and habits
ring on the phone itself, set up to a week ahead, so they go off with your server unreachable.
Android shows an app only your next clock alarm, not the list. Loyd's events go into a calendar
of their own called Loyd; your other calendars are only read.
A home screen widget (0.5) shows the next thing, one task, the next reminder and today's habits;
tap a habit to tick it off, offline too.
0.36: **A room that is open keeps itself up to date.** New notes, changes and people show up within a few
seconds while you look at the room, without closing the keyboard or losing your place or half-typed
words. Someone who uses your invite is let in by itself while Rooms is open on this phone (about 15
minutes otherwise), and on a friend's phone the room opens by itself once they are in. Nothing is asked
of any Loyd while the app is in the background, apart from the sync every 15 minutes.
0.35: **Add a Loyd lists them for you.** The page was an address box and a code box. Now it shows the
Loyds it can find: yours, each added with one tap, then friends' and others', each with Ask. The Loyds
the phone is already on do the looking (each asks the Tailscale on its own computer which machines are
yours or shared with you), so there is nothing to type for a Loyd that is switched on. Asking sends
your name and nothing else; its owner sees "asks to connect" on their phone, under People and codes,
or in their window, and says yes or no. After a yes its rooms sit beside yours, and they can add you
to rooms once you have compared codes. Typing an address is still there under Not listed, with a code
box whose hint fits the screen.
0.34: **See which kind of room you are in.** A strip at the top of every page of a room says
"Private room, only you are in it" or "Shared room, you and Dexter", and stays put while the page
scrolls. Private is your main colour with dots, shared is your second colour with stripes, so they
read apart by texture as well as colour (the Loyd window shows the same strips, plus a plain green
one for a solo project). The Rooms list groups rooms the same way, Private then Shared, with the
texture on each card's edge.
Settings says which Loyd app this is ("Loyd app 0.32") under its title, from the next build on.
0.33: **A room's terminal, from the Rooms screen.** Every room has a Terminal tab. It lists the
terminals shown in the room: tap one to watch it, or to type in the sandbox its owner opened for you
(the whole screen, with Esc, Tab, Ctrl and arrow keys above the keyboard). For a room of your own it
also says where the terminal on your computer stands, Not connected, Off or On, with the next step
as a button: Turn it on, Open the terminal, Open a sandbox for a friend, Take it back.
0.32: **Edit and Inspect in rooms.** **Edit** on a note you wrote puts it back in the box at the
bottom; Save changes it for everyone, in the same place with its replies, marked "edited". It works
with no signal, like writing does. Your own hot links can be renamed or pointed somewhere else from
the Links tab. **Inspect** on a link or a file opens it inside the room first: a link shows its site,
the whole address, whether it is secure and any tracking tag on it (with Open without the tag); a
file is opened and checked on the phone, a picture is shown, words are shown, and anything else says
what it is. **Ask Loyd to look** on that page sends that one link or file to your own Loyd, which
says in a few sentences what it is; Post it in the room adds that as a reply. Nothing else leaves the
room, and a room on a friend's Loyd still asks only your own Loyd.
0.31: **Invite a friend who has their own Tailscale.** Invite by text first asks how they reach your
Loyd. Someone with a Tailscale of their own, or none yet, gets two steps, the Tailscale one first: a
link that adds your Loyd's machine to their Tailscale while they stay on their own account. When your
Loyd holds a Tailscale key (set up once in the Loyd window) it makes that link itself, one per invite,
and Open invites says when they have accepted it. With no link at all the app says why the room link
wouldn't open for them, and makes no invite.
0.29: **Rooms on every Loyd, not only the first.** With rooms on more than one Loyd, a new room asks
where it lives, with a button for each Loyd and your own one first, and People and codes lists the
people on each Loyd, so someone who is only on your second Loyd can be checked from there. On the
Phone screen, Update now is called **Sync now**: it sends the phone's calendar and numbers to your
Loyd, and never updated the app.
0.28: **Rooms you can read at a glance.** The list is cards in two groups, Yours and Shared with you,
each with its own colour on the edge (amber when a room can't open until you compare codes). A card
shows the room's name, then tags for who it is from, which Loyd holds it and whether it is a
project's room, a count of new notes, and who wrote last. Search sits at the top and narrows the
rooms as you type; New room is the one filled button. Inside a room, Talk, Links, Files and People
are tabs, each note is a card, and the box to write in stays at the bottom with Send and + File.
Back goes from a tab to the talk, then to the list. Same theme colours as the window.
0.27: **A room on your second Loyd opens.** With rooms on more than one Loyd, a tap on a room that
lives on any but the first said "That room isn't there any more", from the list, from a project's
front page and from a notification. Each room now opens on the Loyd that holds it.
0.26: **Keep as a note.** Share text or a link from any app, or jot from the tile or the New idea
shortcut, and pick Keep as a note: it lands in the window's Notes as a note in no project, which only
you see and Loyd doesn't read. Offline, it waits on the phone (sealed in the app's vault) and goes the
next time you open the app with your Loyd in reach, as ideas do.
0.25: **My Hi Hi is called Loyd now**: the app's name under its icon, its screens, the widget and
the calendar it writes (the same calendar, renamed in place, so no events move). It updates over
0.24 like any other release: same package, same key, nothing to reinstall. Hi Hi stays the name of
hihilabs.xyz. The calendar's account, which some calendar apps show as a heading, is still
"My Hi Hi": changing it would make a new calendar.
0.24: **hihilabs.xyz on the home screen and the lock screen.** With the phone connected to the other
place (Settings, Other place), the widget gains a line for it: its next event, and how many alerts
and messages wait there; tap it to open that place. Its lock-screen cards come too: a Loyd timeline
at work shows as a quiet card with its progress, and one stopped on you as one alert. The cards
match what the place sends on each sync, so a finished one goes away by itself, and the locked
screen shows only the short public line. The phone now tells the place what it runs
("myhihi-0.24 (24)"), so its Phones page can name it.
0.23: **Locked boards are called Rooms now**, in the bottom bar and on every screen, the same word
the Loyd window uses. Nothing else changes: the same rooms, keys and recovery code. Friends can
also join your rooms from a browser now, with no app (an email or texted invite from the window
or the phone), and you let them in the same way.
0.22: **files and buttons in a room.** Add a file (up to 25 MB) from the phone's picker: it is sealed
on the phone in 192 KB pieces with a key of its own, which travels inside a sealed note, so the Loyd
keeps only locked pieces. Save file opens it, checks every piece and the whole against its hash, and
saves it where you pick. Files has the list. Hot links and buttons gains Add a button: Call, Directions
or Text, with a number or address. Tapping one opens the phone's own dialer, maps or messages, which
ask before anything goes out. Older apps show buttons and files as plain notes. (0.21 is the Settings
screen, from another change.)
Also in 0.22: **Settings in three parts, and more from hihilabs.xyz.** The Settings button (bottom right)
opens This phone (calendar, notifications, health, screen time), Your Loyd (address, updating by
itself, and whether Claude and OpenCode answer there, read from the window's `/api/me`; they are
signed in on that computer, never through the phone) and Other place (connected or not, with
Connect and Disconnect). Once the other place is connected, its calendar (`/device/api/events`, a
week back to 60 days ahead) also shows in the phone's calendar app as a read-only calendar named
after it, refreshed on each sync and left out of what the phone sends your Loyd; Share offers
**Send to hihilabs.xyz** (`/device/api/share`), whose page finishes it in the place's window.
Disconnecting removes that calendar.

0.20: **invite someone to a room by text.** On a board you made, People, Invite by text makes a link
that works once, for a week, and opens the phone's share sheet. Add your Loyd's Tailscale share link
once (Tailscale admin page, Machines, your Loyd, Share, a reusable link) and the text carries both:
first join my Loyd with Tailscale, then open this. The friend's browser shows Open in the Loyd app (or Get the
Loyd app), their app asks only for a name, makes keys and sends a proof bound to the link's secret;
your phone checks that proof on its next sync and lets them in, shown as "checked by your invite".
The server keeps only a hash of the pairing part, never the secret. Self-hosted only: nothing goes
through hihilabs.xyz.
0.19: **the app's own screens in your theme.** Locked boards, rooms, sharing and New idea take the
colours of the theme picked in the window (Theme button), and follow it as it changes, Match included.
In a room, who wrote reads in the accent (you in the second one), when in grey, links in the link
colour, Delete in red, and Send stands out. Until the window has said, they follow the phone's light
or dark. The colours are in `Look.java`; keep them in step with the theme blocks in `gui/app.css`.
Also in 0.19: **alerts from hihilabs.xyz.** On the other place's Phones page (Settings, Devices), opened inside
Loyd, **Connect this phone** hands the app a device token (it never shows on a page). From then
on each sync also asks that place for its waiting alerts (`/device/api/alerts`) and shows them as
notifications; a tap opens the page in its window, and Done / In an hour work as in the hihilabs app.
No push service: an alert arrives within about a quarter of an hour. The token is kept encrypted and
goes only to that place; removing the place (long press) forgets it. A pairing link from a browser
asks first. Needs hihi.labs with Loyd app pairing (hihi.labs Forge PR 11). The bottom bar is now
Locked boards, the other place ("Back to phone" while it shows), and Settings.

0.17: **locked boards on more than one Loyd.** Boards you have on one Loyd (say a trial copy) stay
when you add another (your own, or a friend's): Locked boards, then *Add a Loyd*, or *Add my own
Loyd*. You are one person on all of them, with the same keys and recovery code, so a code a friend
checked once holds everywhere. Make a room does this for you when your boards are elsewhere: one tap,
and the window hands the app a one-time code when your Loyd has no Tailscale sign-in. The board
list says which Loyd each board is on once there is more than one. The window's phone code now adds
its Loyd's boards beside any you have, instead of leaving them out.

0.16: **updates by itself, a second place, and the phone's light or dark.** When your Loyd serves a
newer Loyd, the app installs it in the background after a sync (so only when the phone reaches
your Loyd, over Tailscale or at home) and never while one of its screens is open; a quiet
notification says it updated. It needs Android's "Install unknown apps" switch on for Loyd once
(the update offer or the Phone screen opens it). Android 12 and later let an app that updates itself
skip the tap; when Android still wants one, a notification asks. Android checks the new file is
signed with the same key, and the app checks it is Loyd at the offered version. The Phone
screen has a switch to turn it off. The bottom bar has a third button for **another place**, such as
hihilabs.xyz: its own window beside your Loyd's, kept as it was when you switch; you sign in there
yourself, links to other sites open in the browser, and a long press removes it (and its sign-in).
The window now follows the phone's light or dark mode, so the window's "Match this device" theme works.

0.15: **new in a room, and updates from your Loyd.** With the quarter-hourly sync the app checks your
locked boards and rooms; when friends wrote, a quiet notification names the board and how many new
notes (never what they say), and a tap opens it. Your Loyd tells the app which Loyd it serves
(`gui/my-hihi-<version>.apk`); when that is newer, the app offers it once (Update opens it in the
browser, Later skips that version). No push service: nothing reaches the phone except through your
own Loyd and board server.

0.14 (in the same build): **your Loyd as the phone's calendar and reminder app.** "Add to calendar" in any app, Android's
"Create a reminder" (from the assistant or another app), and invites (`.ics`) opened or shared from
mail all offer Loyd. It shows what it read (what, when on this phone's clock, how long, where) to
change, then *Put it on my calendar* (Loyd's `add_event`, so it shows in the Loyd calendar) or
*Remind me then* (`set_reminder`, rings this phone). Nothing goes before a tap; while your Loyd can't
be reached it waits on the phone. Only the first event of an invite is read; repeats and guests are left out.
0.13: **the hihilabs app's basics.** The window fills the screen (swipe from an edge for the bars;
Android 11 and later). Long-press the icon for **New idea**, **What next**, **Reminders** and **Locked
boards**; a **New idea** quick-settings tile jots a thought from anywhere (kept on the phone until your
Loyd has it, or sent to a person or a board). In the window, file pickers work (*Restore from a
file*), **Export** asks where to save the file on the phone (needs a Loyd from this release), a
newer Loyd app from your Loyd downloads through the browser, and if Android ends the page to free
memory the window comes back instead of going blank.
0.12: **a locked board reads as a room.** Hot links sit as big buttons at the top (pin a link
from the talk, or add one under *Hot links*); below them the talk, with **Reply** on every note and
replies shown under the note they answer. A pasted link opens with a tap. Notes carry a `kind`
inside the sealed part (`"pin"` for a hot link; none means talk), so the board server still sees
nothing, and older apps show a hot link as a plain note with its link.
**Project rooms:** a project's front page has *Make a room* (in the app): a new locked board on your
own Loyd, tied to that project. After that the page shows how many notes and people it has and
*Open the room*; the room's board has *Open the project*. Your Loyd keeps only which board is
which project's room. Files, buttons and reading rooms in the desktop window come next.

0.10: **one scan links the app.** The phone code in your Loyd window (the Phone button) opens
Loyd when the camera reads it: after a yes it points the app at that Loyd, signs in and
pairs locked boards (unless they are already on another server). Without the app the page
offers the browser instead.

0.8: **Change address** on the Phone screen points the app at another Loyd (such as the one on
your own computer) without clearing the app's storage. The phone then sends the new one
everything on its next sync.

The weekly report (0.7, the My week project): each sync also sends the phone's battery, storage,
Android version, security update date and time since restart. With **Screen time** (Usage access; on Android 13+ a sideloaded app first needs App info, three dots,
**Allow restricted settings**, and the button says so)
it adds screen-on minutes and the three most used apps; with **Allow health data** (Android 14+,
Health Connect, read only) daily totals of steps, sleep, resting heart rate and workouts for the
last eight days, every two hours. On Monday morning the report rings once. Health Connect opens
`HealthWhyActivity` as the app's privacy page; it has to exist before Health Connect lets the app ask.

**Locked boards on your own Loyd** (0.6): Locked boards, then *Use my own Loyd*. Your Loyd is the
board server, and it still can't read the notes. To pair without a code, put your Loyd behind
`tailscale serve` and set `LOYD_TAILSCALE_SIGNIN=on`; Tailscale tells it who you are. The first
Tailscale login to pair is the owner. Let friends in with `LOYD_TAILSCALE_USERS=you@x,friend@y`.
Without Tailscale: Ideas, then *Pair a phone*, in the window gives a one-time code.

Also: share text or a link into it from any app, and **locked boards** (`LOCKED_BOARDS.md` in hihi.labs
`apps/ideas/` is the contract): notes sealed on the phone that the board server cannot read.
`check/Check.java` runs that code off the phone against a throwaway board server.
`Check live` is a room open on two phones while a friend is let in.

## On your server

```bash
git clone https://github.com/hihilabs/loyd.git && cd loyd/deploy/standalone && ./up.sh
tailscale serve --bg --https=8443 http://127.0.0.1:8849     # pick a free port
docker compose exec gui python gui.py code                  # one-time sign-in code
```

## On your phone

Install the APK, turn Tailscale on, enter `your-server.your-tailnet.ts.net:8443`, type the code.
To change the address later: clear the app's storage in Android settings, or it offers it
when the old one can't be reached.

## Build

```bash
docker run --rm -v $PWD:/src -v hihi-gradle:/root/.gradle -v <keys>:/keys:ro \
  hihi-android-build:sdk36 ./gradlew --no-daemon assembleRelease
```

The image and the signing recipe are in hihi.labs `android/README.md`.
