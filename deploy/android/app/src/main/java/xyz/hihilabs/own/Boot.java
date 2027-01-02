package xyz.hihilabs.own;

import android.app.Activity;
import android.os.Build;

import java.time.Duration;
import java.time.Instant;

/**
 * The boot intro. Android 12 and later draw the Loyd logo letter by letter while the app starts
 * (drawable/boot, set in values-v31/themes.xml). Left alone, Android takes it away at the app's first
 * frame, often half drawn: this keeps it up until the drawing ends, then fades it out. Older Androids
 * have no such screen and start as before.
 */
final class Boot {
    private static final long LONGEST = 1200;              // never hold the app back longer than this, in ms

    private Boot() { }

    static void intro(Activity a) {
        if (Build.VERSION.SDK_INT < 31) return;
        a.getSplashScreen().setOnExitAnimationListener(view -> {
            long left = 0;
            Instant start = view.getIconAnimationStart();
            Duration all = view.getIconAnimationDuration();
            if (start != null && all != null) left = all.minus(Duration.between(start, Instant.now())).toMillis();
            left = Math.max(0, Math.min(left, LONGEST));
            view.animate().alpha(0f).setStartDelay(left).setDuration(220).withEndAction(view::remove).start();
        });
    }
}
