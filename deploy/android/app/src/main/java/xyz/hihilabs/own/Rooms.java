package xyz.hihilabs.own;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;

import java.io.IOException;
import java.util.Map;

/**
 * "New in a room": when friends write on a locked board or a project's room, the phone says so, once
 * per new note, and a tap opens that board. Checked with the quarter-hourly sync, straight from the
 * board server; no push service is involved. The notification shows only the board's name and a
 * count, never what was written.
 */
final class Rooms {
    private static final String CHANNEL = "rooms";

    /** Call from any thread; then runs when done, whatever happened. */
    static void check(Context context, Runnable then) {
        Context c = context.getApplicationContext();
        App.quietly(() -> {
            try {
                for (Locked l : App.all(c)) {                    // every Hi Hi the phone has boards on
                    if (!l.ready()) continue;
                    try {
                        l.sync();
                    } catch (IOException offline) {
                        continue;
                    }
                    Map<String, Integer> unseen = l.unseen();
                    if (unseen.isEmpty()) continue;
                    Map<String, String> names = new java.util.HashMap<>();
                    for (Locked.Board b : l.boards()) names.put(b.id, b.name);
                    for (Map.Entry<String, Integer> e : unseen.entrySet()) {
                        int n = e.getValue();
                        if (n <= l.told(e.getKey())) continue;
                        show(c, e.getKey(), names.getOrDefault(e.getKey(), "A locked board"), n);
                        l.told(e.getKey(), n);
                    }
                }
                return null;
            } finally {
                if (then != null) then.run();
            }
        });
    }

    private static void show(Context c, String board, String name, int n) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(CHANNEL, "New in a room", NotificationManager.IMPORTANCE_DEFAULT));
        Intent open = new Intent(c, BoardsActivity.class).putExtra(BoardsActivity.ROOM, board)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        nm.notify("room:" + board, 3, new Notification.Builder(c, CHANNEL)
                .setSmallIcon(R.drawable.stat)
                .setContentTitle(name)
                .setContentText(n == 1 ? "1 new note" : n + " new notes")
                .setNumber(n)
                .setCategory(Notification.CATEGORY_MESSAGE)
                .setOnlyAlertOnce(true)
                .setContentIntent(PendingIntent.getActivity(c, board.hashCode(), open,
                        PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT))
                .setAutoCancel(true)
                .build());
    }

    static void clear(Context c, String board) {
        c.getSystemService(NotificationManager.class).cancel("room:" + board, 3);
    }
}
