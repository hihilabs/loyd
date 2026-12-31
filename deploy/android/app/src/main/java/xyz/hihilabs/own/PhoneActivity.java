package xyz.hihilabs.own;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/** What the phone shares with your Hi Hi, in plain words, with the buttons to allow it. */
public class PhoneActivity extends Activity {
    private TextView state;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER_VERTICAL);
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        box.setPadding(pad, pad, pad, pad);
        box.addView(line(R.string.phone_title, 22));
        box.addView(line(R.string.phone_help, 14));
        box.addView(button(R.string.phone_allow, this::allow));
        box.addView(line(R.string.week_help, 14));
        if (Health.possible()) box.addView(button(R.string.health_allow, this::health));
        box.addView(button(R.string.screen_allow, this::screen));
        box.addView(button(R.string.phone_now, this::now));
        box.addView(button(R.string.change, this::change));
        android.widget.CheckBox auto = new android.widget.CheckBox(this);
        auto.setText(R.string.auto_update);
        auto.setChecked(Updater.on(this));
        auto.setOnCheckedChangeListener((v, on) -> {
            Updater.set(this, on);
            if (on && !Updater.allowed(this)) {
                android.widget.Toast.makeText(this, R.string.auto_update_allow, android.widget.Toast.LENGTH_LONG).show();
                try {
                    startActivity(Updater.allowScreen(this));
                } catch (android.content.ActivityNotFoundException ignored) {
                    // no such settings page on this phone
                }
            }
        });
        box.addView(auto);
        state = new TextView(this);
        box.addView(state);
        setContentView(box);
    }

    private TextView line(int res, int size) {
        TextView t = new TextView(this);
        t.setText(res);
        t.setTextSize(size);
        return t;
    }

    private Button button(int res, Runnable then) {
        Button b = new Button(this);
        b.setText(res);
        b.setOnClickListener(v -> then.run());
        return b;
    }

    private void allow() {
        if (Build.VERSION.SDK_INT >= 33) requestPermissions(new String[]{Manifest.permission.READ_CALENDAR,
                Manifest.permission.WRITE_CALENDAR, Manifest.permission.POST_NOTIFICATIONS}, 1);
        else requestPermissions(new String[]{Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR}, 1);
    }

    private void health() {
        requestPermissions(Health.asks(), 2);
    }

    /** Screen time is a switch in Android's settings, not a question an app can ask. */
    /**
     * Screen time. From Android 13 an app installed from a file (not a store) finds the Usage access
     * switch greyed out, "Controlled by Restricted Setting", until the person allows restricted
     * settings for it in App info. Every friend who sideloads My Hi Hi meets this, so say how first.
     */
    private void screen() {
        if (Build.VERSION.SDK_INT < 33 || Device.usageAllowed(this)) {
            usageAccess();
            return;
        }
        new AlertDialog.Builder(this)
                .setTitle(R.string.screen_steps_title)
                .setMessage(R.string.screen_steps)
                .setPositiveButton(R.string.screen_steps_usage, (d, w) -> usageAccess())
                .setNeutralButton(R.string.screen_steps_info, (d, w) -> appInfo())
                .show();
    }

    private void appInfo() {
        startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName())));
    }

    private void usageAccess() {
        Intent in = new Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS);
        if (Build.VERSION.SDK_INT >= 29) in.setData(Uri.parse("package:" + getPackageName()));
        try {
            startActivity(in);
        } catch (RuntimeException e) {
            startActivity(new Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS));    // a phone without the direct page
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] asked, int[] got) { now(); }

    /** Point the app at another Hi Hi, such as the one on your own computer. */
    private void change() {
        startActivity(new Intent(this, MainActivity.class).putExtra(MainActivity.CHANGE, true)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
        finish();
    }

    private void now() {
        state.setText(R.string.phone_working);
        Phone.fullSoon(this, () -> runOnUiThread(this::tell));
    }

    private void tell() {
        String calendar = getString(Phone.calendarAllowed(this) ? R.string.phone_cal_on : R.string.phone_cal_off);
        String health = getString(!Health.possible() ? R.string.health_old
                : Health.anyAllowed(this) ? R.string.health_on : R.string.health_off);
        String screen = getString(Device.usageAllowed(this) ? R.string.screen_on : R.string.screen_off);
        state.setText(calendar + "\n" + health + "\n" + screen + "\n" + Phone.prefs(this).getString("last", ""));
    }

    @Override
    protected void onResume() {
        super.onResume();
        tell();
    }
}
