package xyz.hihilabs.own;

import android.app.DatePickerDialog;
import android.app.TimePickerDialog;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.provider.CalendarContract;
import android.text.InputType;
import android.widget.EditText;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;

/**
 * "Add to calendar" and "Create a reminder" from any app, and invites (.ics) opened or shared from
 * mail: put it on your own Hi Hi, as an event on your calendar or as a reminder that rings this phone.
 * Nothing is sent until a button is tapped; while your Hi Hi can't be reached it waits on the phone.
 */
public class AddActivity extends Screen {
    static final String CREATE_REMINDER = "android.intent.action.CREATE_REMINDER";   // Android 14's "Create a reminder"
    private static final DateTimeFormatter WHEN = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm");
    private static final int MOST = 256 * 1024;          // an invite is a few KB

    private EditText title, when, minutes, place;
    private String notes = "";

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        Intent in = getIntent();
        boolean reminder = CREATE_REMINDER.equals(in.getAction());
        String what = "", where = "";
        LocalDateTime at = null;
        long length = 60;
        Ics invite = invite(in);
        if (invite != null) {
            what = invite.title;
            where = invite.location;
            notes = invite.notes;
            at = invite.start;
            length = invite.minutes;
            if (invite.allDay) notes = ("All day. " + notes).trim();
        } else if (reminder) {
            what = first(in.getStringExtra(Intent.EXTRA_TITLE), in.getStringExtra(Intent.EXTRA_TEXT));
            at = time(in.getLongExtra("android.intent.extra.TIME", -1));
        } else if (Intent.ACTION_INSERT.equals(in.getAction()) || Intent.ACTION_EDIT.equals(in.getAction())) {
            what = first(in.getStringExtra(CalendarContract.Events.TITLE), "");
            where = first(in.getStringExtra(CalendarContract.Events.EVENT_LOCATION), "");
            notes = first(in.getStringExtra(CalendarContract.Events.DESCRIPTION), "");
            at = time(in.getLongExtra(CalendarContract.EXTRA_EVENT_BEGIN_TIME, -1));
            long end = in.getLongExtra(CalendarContract.EXTRA_EVENT_END_TIME, -1);
            long begin = in.getLongExtra(CalendarContract.EXTRA_EVENT_BEGIN_TIME, -1);
            if (in.getBooleanExtra(CalendarContract.EXTRA_EVENT_ALL_DAY, false)) {
                length = 24 * 60;
                if (at != null) at = at.toLocalDate().atTime(9, 0);
                notes = ("All day. " + notes).trim();
            } else if (begin > 0 && end > begin) length = Math.max(5, Math.min((end - begin) / 60000, 24 * 60));
        } else if (looksLikeInvite(in)) {
            Toast.makeText(this, "Couldn't find an event in that invite.", Toast.LENGTH_LONG).show();
            finish();
            return;
        }
        if (at == null) at = LocalDateTime.now().plusHours(1).withMinute(0).withSecond(0).withNano(0);
        show(reminder, what, at, length, where);
    }

    private void show(boolean reminder, String what, LocalDateTime at, long length, String where) {
        page(reminder ? "Add a reminder" : "Add to your Hi Hi");
        if (Own.address(this) == null) {
            say("Set My Hi Hi up with your own Hi Hi first.", 15);
            button("Open My Hi Hi", () -> {
                startActivity(new Intent(this, MainActivity.class));
                finish();
            });
            return;
        }
        title = field("What", InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        title.setText(what);
        when = field("When: 2027-01-05 14:30", InputType.TYPE_CLASS_DATETIME);
        when.setText(at.format(WHEN));
        actions("Pick a day", (Runnable) this::pickDay, "Pick a time", (Runnable) this::pickTime);
        minutes = field("Minutes long", 0);
        minutes.setInputType(InputType.TYPE_CLASS_NUMBER);
        minutes.setText(String.valueOf(length));
        place = field("Where", InputType.TYPE_TEXT_FLAG_CAP_WORDS);
        place.setText(where);
        if (!notes.isEmpty()) say(notes, 13).setMaxLines(6);
        Runnable event = () -> send(false), ring = () -> send(true);
        if (reminder) {
            button("Remind me then", ring);
            button("Put it on my calendar", event);
        } else {
            button("Put it on my calendar", event);
            button("Remind me then instead", ring);
        }
        say("It goes to your own Hi Hi, nowhere else. Calendar events show on this phone in the calendar called My Hi Hi.", 13);
    }

    private LocalDateTime typed() {
        try {
            return LocalDateTime.parse(when.getText().toString().trim(), WHEN);
        } catch (DateTimeParseException e) {
            return null;
        }
    }

    private void pickDay() {
        LocalDateTime t = typed() != null ? typed() : LocalDateTime.now();
        new DatePickerDialog(this, (v, y, m, d) -> when.setText(t.withYear(y).withMonth(m + 1).withDayOfMonth(d).format(WHEN)),
                t.getYear(), t.getMonthValue() - 1, t.getDayOfMonth()).show();
    }

    private void pickTime() {
        LocalDateTime t = typed() != null ? typed() : LocalDateTime.now();
        new TimePickerDialog(this, (v, h, m) -> when.setText(t.withHour(h).withMinute(m).format(WHEN)),
                t.getHour(), t.getMinute(), android.text.format.DateFormat.is24HourFormat(this)).show();
    }

    private void send(boolean ring) {
        String what = title.getText().toString().trim();
        LocalDateTime at = typed();
        if (what.isEmpty()) {
            title.setError("Give it a name.");
            return;
        }
        if (at == null) {
            when.setError("Like 2027-01-05 14:30");
            return;
        }
        long length;
        try {
            length = Math.max(5, Math.min(Long.parseLong(minutes.getText().toString().trim()), 24 * 60));
        } catch (NumberFormatException e) {
            length = 60;
        }
        long mins = length;
        String where = place.getText().toString().trim();
        App.run(this, () -> {
            JSONObject args = new JSONObject().put("when", at.format(WHEN));
            if (ring) {
                String words = where.isEmpty() ? what : what + " (" + where + ")";
                return Own.call(this, "set_reminder", args.put("text", words).put("kind", "reminder"),
                        "Reminder set for " + at.format(WHEN));
            }
            args.put("title", what).put("minutes", mins);
            if (!where.isEmpty()) args.put("location", where);
            if (!notes.isEmpty()) args.put("notes", notes);
            return Own.call(this, "add_event", args, "On your calendar: " + at.format(WHEN));
        }, said -> {
            Toast.makeText(this, said, Toast.LENGTH_LONG).show();
            if (!said.startsWith("Not added")) finish();
        });
    }

    private static String first(String a, String b) {
        return a != null && !a.trim().isEmpty() ? a.trim() : b == null ? "" : b.trim();
    }

    private static LocalDateTime time(long millis) {
        return millis <= 0 ? null : LocalDateTime.ofInstant(Instant.ofEpochMilli(millis), ZoneId.systemDefault());
    }

    private static boolean looksLikeInvite(Intent in) {
        String type = in.getType();
        return type != null && (type.contains("calendar") || type.contains("ics"));
    }

    /** An invite opened (VIEW) or shared (SEND, as a file or as text). */
    private Ics invite(Intent in) {
        String text = null;
        try {
            Uri file = Intent.ACTION_VIEW.equals(in.getAction()) ? in.getData()
                    : in.getParcelableExtra(Intent.EXTRA_STREAM);
            if (file != null) text = read(file);
            else if (Intent.ACTION_SEND.equals(in.getAction())) {
                CharSequence shared = in.getCharSequenceExtra(Intent.EXTRA_TEXT);
                text = shared == null ? null : shared.toString();
            }
        } catch (Exception e) {
            return null;
        }
        return text != null && text.contains("BEGIN:VEVENT") ? Ics.parse(text) : null;
    }

    private String read(Uri file) throws Exception {
        try (InputStream raw = getContentResolver().openInputStream(file)) {
            if (raw == null) return null;
            ByteArrayOutputStream all = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            for (int n; (n = raw.read(buf)) > 0; ) {
                all.write(buf, 0, n);
                if (all.size() > MOST) return null;
            }
            return all.toString(StandardCharsets.UTF_8.name());
        }
    }
}
