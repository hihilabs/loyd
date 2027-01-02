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

/**
 * Settings, in three parts: this phone (what it shares with your Loyd, with the buttons to allow
 * it), your Loyd (its address, updates, and whether Claude and OpenCode are there to help), and
 * the other place kept in the app (hihilabs.xyz: connected for alerts and its calendar, or not).
 */
public class PhoneActivity extends Activity {
    private TextView state, helpers, other;
    private LinearLayout otherButtons;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        box.setPadding(pad, pad, pad, pad);
        box.addView(line(R.string.settings, 24));
        String mine = Updater.mine(this);                   // which Loyd app this is, so nobody has to dig for it
        if (mine != null) box.addView(plain(getString(R.string.app_version, mine), 14));
        box.addView(head(R.string.part_phone));
        box.addView(line(R.string.phone_help, 14));
        box.addView(button(R.string.phone_allow, this::allow));
        box.addView(line(R.string.week_help, 14));
        if (Health.possible()) box.addView(button(R.string.health_allow, this::health));
        box.addView(button(R.string.screen_allow, this::screen));
        box.addView(button(R.string.phone_now, this::now));
        state = new TextView(this);
        box.addView(state);

        box.addView(head(R.string.part_hihi));
        String home = Own.address(this);
        box.addView(plain(home == null ? getString(R.string.no_hihi) : Uri.parse(home).getHost(), 14));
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
        box.addView(line(R.string.helpers_help, 14));
        helpers = plain(getString(R.string.helpers_asking), 14);
        box.addView(helpers);

        box.addView(head(R.string.part_other));
        other = plain("", 14);
        box.addView(other);
        otherButtons = new LinearLayout(this);
        otherButtons.setOrientation(LinearLayout.VERTICAL);
        box.addView(otherButtons);

        android.widget.ScrollView scroll = new android.widget.ScrollView(this);
        scroll.addView(box);
        setContentView(scroll);
    }

    private TextView head(int res) {
        TextView t = line(res, 18);
        t.setPadding(0, (int) (20 * getResources().getDisplayMetrics().density), 0, 0);
        t.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        return t;
    }

    private TextView plain(String text, int size) {
        TextView t = new TextView(this);
        t.setText(text);
        t.setTextSize(size);
        return t;
    }

    /** Claude and OpenCode: whether your Loyd has them, as its window says. Signing them in stays on that computer. */
    private void askHelpers() {
        String home = Own.address(this);
        if (home == null) {
            helpers.setText(R.string.no_hihi);
            return;
        }
        App.run(this, () -> {
            java.util.Map<String, String> h = new java.util.HashMap<>();
            h.put("X-Hihi", "1");
            String cookie = android.webkit.CookieManager.getInstance().getCookie(home);
            if (cookie != null) h.put("Cookie", cookie);
            try {
                Locked.Reply r = Wire.send("GET", home + "api/me", h, null);
                if (r.status == 401) return getString(R.string.helpers_signin);
                if (r.status != 200) return getString(R.string.helpers_unknown);
                org.json.JSONObject me = new org.json.JSONObject(r.body);
                if (me.optBoolean("hosted")) return getString(R.string.helpers_hosted);
                if (!me.optBoolean("operator")) return getString(R.string.helpers_owner);
                org.json.JSONArray list = me.optJSONArray("helpers");
                StringBuilder names = new StringBuilder();
                for (int i = 0; list != null && i < list.length(); i++)
                    names.append(names.length() == 0 ? "" : ", ").append(list.getJSONObject(i).optString("name"));
                return names.length() == 0 ? getString(R.string.helpers_none) : getString(R.string.helpers_ready, names);
            } catch (java.io.IOException offline) {
                return getString(R.string.helpers_unknown);
            }
        }, helpers::setText);
    }

    /** The other place: connected to this phone for its alerts and calendar, or how to connect it. */
    private void showOther() {
        otherButtons.removeAllViews();
        String place = getSharedPreferences("MainActivity", MODE_PRIVATE).getString("place2", null);
        String linked = Site.host(this);
        if (place == null) {
            other.setText(R.string.other_none);
            return;
        }
        String host = Uri.parse(place).getHost();
        if (linked != null) {
            boolean lost = Phone.prefs(this).getBoolean("site_unpaired", false);
            other.setText(getString(lost ? R.string.other_lost : R.string.other_on, linked));
            if (lost) otherButtons.addView(plainButton(getString(R.string.other_connect, host), () -> connect(place)));
            otherButtons.addView(plainButton(getString(R.string.other_off, linked), () -> new AlertDialog.Builder(this)
                    .setMessage(getString(R.string.other_off_sure, linked))
                    .setPositiveButton(R.string.other_off_yes, (d, w) -> App.run(this, () -> {
                        Site.forget(this);
                        return null;
                    }, x -> showOther()))
                    .setNegativeButton(android.R.string.cancel, null).show()));
        } else {
            other.setText(getString(R.string.other_off_now, host));
            otherButtons.addView(plainButton(getString(R.string.other_connect, host), () -> connect(place)));
        }
    }

    private Button plainButton(String text, Runnable then) {
        Button b = new Button(this);
        b.setText(text);
        b.setAllCaps(false);
        b.setOnClickListener(v -> then.run());
        return b;
    }

    /** Opens the place's Phones page in its window, where Connect this phone hands the app a token. */
    private void connect(String place) {
        startActivity(new Intent(this, MainActivity.class).putExtra(MainActivity.PLACE_PAGE, place + "device/")
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP));
        finish();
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
     * settings for it in App info. Every friend who sideloads Loyd meets this, so say how first.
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

    /** Point the app at another Loyd, such as the one on your own computer. */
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
        askHelpers();
        showOther();
    }
}
