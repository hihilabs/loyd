package xyz.hihilabs.own;

import java.time.Duration;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.HashMap;
import java.util.Map;

/**
 * The first event in an invite (.ics, RFC 5545), read just far enough to put it on your own calendar:
 * what, when on this phone's clock, how long, where. Repeats, guests and alarms are left out.
 */
final class Ics {
    String title = "", location = "", notes = "";
    LocalDateTime start;                                // on this phone's clock
    long minutes = 60;
    boolean allDay;

    private static final DateTimeFormatter DAY = DateTimeFormatter.ofPattern("yyyyMMdd"),
            STAMP = DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmmss");

    /** null when there is no event with a start in it. */
    static Ics parse(String text) {
        if (text == null) return null;
        String unfolded = text.replace("\r\n", "\n").replace("\r", "\n").replaceAll("\n[ \t]", "");
        Ics e = null;
        int inner = 0;
        for (String line : unfolded.split("\n")) {
            if (line.equalsIgnoreCase("BEGIN:VEVENT")) {
                if (e != null) break;                       // only the first event
                e = new Ics();
                continue;
            }
            if (e == null) continue;
            if (line.equalsIgnoreCase("END:VEVENT")) break;
            String upper = line.toUpperCase();
            if (upper.startsWith("BEGIN:")) inner++;        // an alarm inside the event: skip its lines
            else if (upper.startsWith("END:") && inner > 0) inner--;
            else if (inner == 0) e.read(line);
        }
        if (e == null || e.start == null) return null;
        long mins = e.end != null ? Duration.between(e.start, e.end).toMinutes() : e.length != null ? e.length.toMinutes() : 60;
        e.minutes = e.allDay ? 24 * 60 : Math.max(5, Math.min(mins <= 0 ? 60 : mins, 24 * 60));
        return e;
    }

    private LocalDateTime end;
    private Duration length;

    /** One line of the event (after folding). */
    private void read(String line) {
        int colon = colon(line);
        if (colon < 0) return;
        String head = line.substring(0, colon), value = line.substring(colon + 1);
        String[] parts = head.split(";");
        String name = parts[0].toUpperCase();
        Map<String, String> params = new HashMap<>();
        for (int i = 1; i < parts.length; i++) {
            int eq = parts[i].indexOf('=');
            if (eq > 0) params.put(parts[i].substring(0, eq).toUpperCase(),
                    parts[i].substring(eq + 1).replace("\"", ""));
        }
        switch (name) {
            case "SUMMARY": if (title.isEmpty()) title = unescape(value); break;
            case "LOCATION": if (location.isEmpty()) location = unescape(value); break;
            case "DESCRIPTION": if (notes.isEmpty()) notes = unescape(value); break;
            case "DTSTART":
                if (start == null) {
                    allDay = "DATE".equalsIgnoreCase(params.get("VALUE")) || value.trim().length() == 8;
                    start = when(value, params.get("TZID"));
                }
                break;
            case "DTEND": if (end == null) end = when(value, params.get("TZID")); break;
            case "DURATION":
                try {
                    length = Duration.parse(value.trim());
                } catch (RuntimeException ignored) {
                    // weeks and other shapes: keep the default length
                }
                break;
            default:
        }
    }

    /** The colon that ends the name and parameters; a quoted parameter may hold one of its own. */
    private static int colon(String line) {
        boolean quoted = false;
        for (int i = 0; i < line.length(); i++) {
            char c = line.charAt(i);
            if (c == '"') quoted = !quoted;
            else if (c == ':' && !quoted) return i;
        }
        return -1;
    }

    static LocalDateTime when(String value, String zone) {
        String v = value.trim();
        try {
            if (v.length() == 8) return LocalDate.parse(v, DAY).atTime(9, 0);
            boolean utc = v.endsWith("Z") || v.endsWith("z");
            LocalDateTime t = LocalDateTime.parse(utc ? v.substring(0, v.length() - 1) : v, STAMP);
            ZoneId from = utc ? ZoneOffset.UTC : zone(zone);
            return t.atZone(from).withZoneSameInstant(ZoneId.systemDefault()).toLocalDateTime();
        } catch (RuntimeException e) {
            return null;
        }
    }

    private static ZoneId zone(String id) {
        if (id == null) return ZoneId.systemDefault();     // "floating": the phone's own clock
        try {
            return ZoneId.of(id);
        } catch (RuntimeException e) {
            return ZoneId.systemDefault();                 // Outlook's own names ("Pacific Standard Time")
        }
    }

    static String unescape(String v) {
        StringBuilder out = new StringBuilder();
        for (int i = 0; i < v.length(); i++) {
            char c = v.charAt(i);
            if (c == '\\' && i + 1 < v.length()) {
                char n = v.charAt(++i);
                out.append(n == 'n' || n == 'N' ? '\n' : n);
            } else out.append(c);
        }
        return out.toString().trim();
    }
}
