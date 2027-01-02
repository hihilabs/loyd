package xyz.hihilabs.own;

import android.animation.ValueAnimator;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.text.InputType;
import android.util.Base64;
import android.view.Gravity;
import android.view.View;
import android.view.ViewTreeObserver;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.JavascriptInterface;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.OutputStream;
import java.util.Arrays;
import java.util.List;
import java.util.regex.Pattern;

/** A window onto the person's own Loyd: ask for its address once, then show it. Nothing of ours is built in. */
public class MainActivity extends Activity {
    private static final String KEY = "address";
    static final String CHANGE = "change";              // PhoneActivity's "Change address"
    // Coming back from Locked boards: a room was made for a project, or a project is to be opened.
    static final String ROOM_MADE = "room_made", OPEN = "open_project", TERMINAL = "open_terminal", PLACE = "place", ID = "id", NAME = "name";
    // Locked boards asks the window for a one-time code to add your own Loyd; what to reopen after.
    static final String PAIR_BOARDS = "pair_boards";
    private String[] afterPair;
    private WebView web;                                // your own Loyd
    // Another place in the app, such as hihilabs.xyz: its own window beside your Loyd's, kept while
    // you switch. Added by the person; nothing of it is built in.
    private static final String PLACE2 = "place2";
    static final String PLACE_PAGE = "place_page";      // an alert from the other place: open that page there
    private WebView site;
    private boolean onSite;
    private boolean homeDown;                           // your Loyd failed while the other place showed
    private FrameLayout stage;
    private Button placeButton;
    private boolean loaded;                             // the window's page has finished loading
    private String pendingView;                         // a long-press shortcut's part of the window, once loaded
    private ValueCallback<Uri[]> files;                 // the page is waiting for picked files
    private byte[] saving;                              // a file from the page, waiting for a place to go
    private static final int FILES = 31, SAVE = 32;
    // myhihi://open?view=…: the app's long-press shortcuts. Each names a button in the window, or Locked boards.
    private static final List<String> VIEWS = Arrays.asList("today", "reminders", "ideas", "memory");

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        pendingView = view(getIntent());
        String address = getPreferences(MODE_PRIVATE).getString(KEY, null);
        if (address == null) ask(""); else show(address);
        link(getIntent());
        placePage(getIntent());
        paired(getIntent());
        holdIntro(state);
    }

    /** Android 12+ shows the boot intro (res/drawable/splash) until the first frame; that comes
     *  before the logo has finished writing itself, so a launch from the app grid waits for the
     *  eye to open (0.9 s from the start). Not on a link, a shortcut or a turned screen, and not
     *  when the phone has animations off. */
    private void holdIntro(Bundle state) {
        Intent i = getIntent();
        if (Build.VERSION.SDK_INT < 31 || state != null || !ValueAnimator.areAnimatorsEnabled()
                || i == null || !Intent.ACTION_MAIN.equals(i.getAction()) || !i.hasCategory(Intent.CATEGORY_LAUNCHER)) return;
        final long until = SystemClock.uptimeMillis() + 900;
        final View content = findViewById(android.R.id.content);
        content.getViewTreeObserver().addOnPreDrawListener(new ViewTreeObserver.OnPreDrawListener() {
            @Override
            public boolean onPreDraw() {
                if (SystemClock.uptimeMillis() < until) return false;     // Android asks again next frame
                content.getViewTreeObserver().removeOnPreDrawListener(this);
                return true;
            }
        });
    }

    /** The window on the whole screen, like the hihilabs app: a swipe from an edge shows the bars for a moment. */
    private void wholeScreen() {
        if (Build.VERSION.SDK_INT < 30) return;             // older Androids keep the bars: the keyboard misbehaves without them
        WindowInsetsController bars = getWindow().getInsetsController();
        if (bars == null) return;
        bars.hide(WindowInsets.Type.statusBars() | WindowInsets.Type.navigationBars());
        bars.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
    }

    @Override
    public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused) wholeScreen();
    }

    /** Which part of the window a shortcut asked for; Locked boards opens right away. Once per intent. */
    private String view(Intent in) {
        Uri to = in == null ? null : in.getData();
        if (to == null || !"myhihi".equals(to.getScheme()) || !"open".equals(to.getHost())) return null;
        in.setData(null);
        String v = to.getQueryParameter("view");
        if ("boards".equals(v)) {
            boards();
            return null;
        }
        return VIEWS.contains(v) ? v : null;
    }

    /** Presses the window's own button for that part once the page shows it (after signing in). */
    private void openView(String v) {
        web.evaluateJavascript("(function(n){var t=0;(function go(){var b=document.getElementById('show-'+n);"
                + "if(b&&!b.hidden){b.click();return;}if(++t<40)setTimeout(go,250);})();})("
                + org.json.JSONObject.quote(v) + ")", null);
    }

    @Override
    protected void onNewIntent(Intent in) {
        super.onNewIntent(in);
        if (in.getBooleanExtra(CHANGE, false)) ask(getPreferences(MODE_PRIVATE).getString(KEY, ""));
        String place = in.getStringExtra(PLACE), id = in.getStringExtra(ID), name = in.getStringExtra(NAME);
        if (in.getBooleanExtra(PAIR_BOARDS, false) && web != null) {
            afterPair = new String[]{place, id, name};
            call("boardsCode");
        } else if (place != null && id != null && web != null) {
            if (in.getStringExtra(ROOM_MADE) != null) call("roomMade", place, id, in.getStringExtra(ROOM_MADE), name);
            else if (in.getBooleanExtra(TERMINAL, false)) call("openTerminal", place, id, name);
            else if (in.getBooleanExtra(OPEN, false)) call("openProject", place, id, name);
        }
        String v = view(in);
        if (v != null) {
            switchTo(false);
            if (web != null && loaded) openView(v);
            else pendingView = v;
        }
        link(in);
        placePage(in);
        paired(in);
    }

    /** A tap on an alert from the other place: that page, in its window. Only its own pages. */
    private void placePage(Intent in) {
        String page = in == null ? null : in.getStringExtra(PLACE_PAGE);
        if (page == null) return;
        in.removeExtra(PLACE_PAGE);
        String other = place2();
        if (other == null || !page.startsWith(other) || web == null) return;
        switchTo(true);
        if (site != null) site.loadUrl(page);
    }

    /**
     * myhihi://pair?token=… opened from outside the app (a browser that handled the site's Connect).
     * A link can come from anywhere, so it asks first, and it only ever pairs with the other place
     * kept in the app (or hihilabs.xyz when there is none yet).
     */
    private void paired(Intent in) {
        Uri to = in == null ? null : in.getData();
        String token = Site.token(to);
        if (token == null) return;
        in.setData(null);
        String base = place2() == null ? Site.DEFAULT : place2();
        new AlertDialog.Builder(this).setTitle("Connect to " + host(base) + "?")
                .setMessage("Its alerts then come to this phone, fetched from " + host(base) + " on each sync. "
                        + "Only say yes if you just pressed Connect this phone there.")
                .setPositiveButton("Connect", (d, w) -> connect(base, token))
                .setNegativeButton("Cancel", null).show();
    }

    private void connect(String base, String token) {
        App.run(this, () -> {
            Site.pair(this, base, token);
            Site.everything(this);
            return null;
        }, ok -> Toast.makeText(this, "Connected. Alerts from " + host(base) + " come to this phone.", Toast.LENGTH_LONG).show());
    }

    private static final Pattern CODE = Pattern.compile("[A-Za-z0-9-]{8,24}");

    /**
     * myhihi://link?u=https://…/&c=<sign-in code>&b=<boards code>: the desktop window's phone code,
     * scanned with the camera. Nothing changes before the person says yes: a link can come from anywhere.
     */
    private void link(Intent in) {
        Uri to = in == null ? null : in.getData();
        if (to != null && "myhihi".equals(to.getScheme()) && "join".equals(to.getHost())) {
            in.setData(null);
            joinLink(to);
            return;
        }
        if (to == null || !"myhihi".equals(to.getScheme()) || !"link".equals(to.getHost())) return;
        in.setData(null);                                   // once, not again on the next rotation
        String u = to.getQueryParameter("u"), c = to.getQueryParameter("c"), b = to.getQueryParameter("b");
        String address = u == null ? null : clean(u);
        if (address == null || c == null || !CODE.matcher(c).matches() || (b != null && !CODE.matcher(b).matches())) {
            Toast.makeText(this, R.string.link_bad, Toast.LENGTH_LONG).show();
            return;
        }
        String host = Uri.parse(address).getEncodedAuthority();
        new AlertDialog.Builder(this).setTitle(R.string.link_title)
                .setMessage(getString(b != null ? R.string.link_ask_boards : R.string.link_ask, host))
                .setNegativeButton(R.string.link_no, null)
                .setPositiveButton(R.string.link_yes, (d, w) -> linked(address, c, b)).show();
    }

    private void linked(String address, String code, String boards) {
        String was = getPreferences(MODE_PRIVATE).getString(KEY, null);
        getPreferences(MODE_PRIVATE).edit().putString(KEY, address).apply();
        if (was != null && !was.equals(address)) Phone.forgetServer(this);
        show(address + "#c=" + Uri.encode(code));           // the page signs in with it, once
        switchTo(false);
        if (boards == null) return;
        App.run(this, () -> {
            App.join(this, address, boards, Build.MODEL);      // boards on other Loyds stay beside these
            return getString(R.string.link_boards_done);
        }, said -> Toast.makeText(this, said, Toast.LENGTH_LONG).show());
    }

    /** Calls one of the window's own functions; every value goes in as a quoted string. */
    private void call(String fn, String... values) {
        StringBuilder js = new StringBuilder("window.").append(fn).append(" && window.").append(fn).append("(");
        for (int i = 0; i < values.length; i++)
            js.append(i == 0 ? "" : ",").append(org.json.JSONObject.quote(values[i] == null ? "" : values[i]));
        web.evaluateJavascript(js.append(")").toString(), null);
    }

    private static final Pattern UUID_RE = Pattern.compile("[0-9a-f-]{36}"), SECRET = Pattern.compile("[A-Za-z0-9_-]{43}"),
            FINGERPRINT = Pattern.compile("[0-9a-f]{64}");

    /**
     * myhihi://join?u=<Loyd>&j=<invite>&k=<secret>&f=<inviter's fingerprint>: a texted invite, from the join
     * page. Locked boards asks for a name first; nothing is sent before that.
     */
    private void joinLink(Uri to) {
        String u = to.getQueryParameter("u"), j = to.getQueryParameter("j"), k = to.getQueryParameter("k"),
                f = to.getQueryParameter("f");
        String server = u == null ? null : clean(u);
        if (server == null || j == null || k == null || f == null || !UUID_RE.matcher(j).matches()
                || !SECRET.matcher(k).matches() || !FINGERPRINT.matcher(f).matches()) {
            Toast.makeText(this, "That invite link is broken. Ask for a new one.", Toast.LENGTH_LONG).show();
            return;
        }
        startActivity(new Intent(this, BoardsActivity.class).putExtra(BoardsActivity.JOIN_SERVER, server)
                .putExtra(BoardsActivity.JOIN_ID, j).putExtra(BoardsActivity.JOIN_SECRET, k).putExtra(BoardsActivity.JOIN_FP, f));
    }

    /** myhihi://boards?code=…: the window's one-time code, fetched because Locked boards asked for it. */
    private void pairBoards(String home, String code) {
        String[] then = afterPair;
        afterPair = null;
        if (then == null || code == null || !CODE.matcher(code).matches()) return;   // only when the app asked
        App.run(this, () -> {
            App.join(this, home, code, Build.MODEL);
            return true;
        }, ok -> {
            Intent back = new Intent(this, BoardsActivity.class);
            if (then[0] != null && then[1] != null) back.putExtra(BoardsActivity.NEW_ROOM, true)
                    .putExtra(PLACE, then[0]).putExtra(ID, then[1]).putExtra(NAME, then[2]);
            startActivity(back);
        });
    }

    /** myhihi://room?b=<board> opens a project's room; ?new=1 makes one. Both name the project. */
    private void room(Uri to) {
        Intent go = new Intent(this, BoardsActivity.class)
                .putExtra(BoardsActivity.ROOM, to.getQueryParameter("b"))
                .putExtra(BoardsActivity.NEW_ROOM, "1".equals(to.getQueryParameter("new")))
                .putExtra(PLACE, to.getQueryParameter("place")).putExtra(ID, to.getQueryParameter("id"))
                .putExtra(NAME, to.getQueryParameter("name"));
        startActivity(go);
    }

    /** "host:port" or a full address -> "https://host:port/", or null. Plain http is refused. */
    static String clean(String typed) {
        String s = typed.trim();
        if (s.isEmpty() || s.contains(" ")) return null;
        if (!s.contains("://")) s = "https://" + s;
        Uri u = Uri.parse(s);
        if (!"https".equalsIgnoreCase(u.getScheme()) || u.getHost() == null || u.getHost().isEmpty()
                || u.getUserInfo() != null) return null;
        return "https://" + u.getEncodedAuthority() + "/";
    }

    private static boolean same(Uri a, Uri b) {
        return "https".equals(a.getScheme()) && a.getEncodedAuthority() != null
                && a.getEncodedAuthority().equalsIgnoreCase(b.getEncodedAuthority());
    }

    private LinearLayout column() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER_VERTICAL);
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        box.setPadding(pad, pad, pad, pad);
        return box;
    }

    private TextView text(int res, int size) {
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

    private void ask(String current) {
        drop();
        LinearLayout box = column();
        EditText field = new EditText(this);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        field.setHint(R.string.hint);
        field.setText(current);
        box.addView(text(R.string.ask, 22));
        box.addView(text(R.string.help, 14));
        box.addView(field);
        box.addView(button(R.string.open, () -> {
            String address = clean(field.getText().toString());
            if (address == null) {
                field.setError(getString(R.string.bad));
                return;
            }
            String was = getPreferences(MODE_PRIVATE).getString(KEY, null);
            getPreferences(MODE_PRIVATE).edit().putString(KEY, address).apply();
            if (was != null && !was.equals(address)) Phone.forgetServer(this);
            show(address);
        }));
        box.addView(button(R.string.boards, this::boards));
        setContentView(box);
    }

    private void boards() { startActivity(new Intent(this, BoardsActivity.class)); }

    /** myhihi://share?idea=… or ?all=…: the window's Share buttons. The app asks where it goes. */
    private void share(Uri to) {
        Intent in = new Intent(this, ShareActivity.class);
        for (String k : new String[]{ShareActivity.IDEA, ShareActivity.ALL}) {
            String v = to.getQueryParameter(k);
            if (v != null) in.putExtra(k, v);
        }
        startActivity(in);
    }

    /** "1.10" > "1.9": numbers compared one by one. */
    static int compare(String a, String b) {
        String[] x = a.split("\\."), y = b.split("\\.");
        for (int i = 0; i < Math.max(x.length, y.length); i++) {
            int p = i < x.length ? number(x[i]) : 0, q = i < y.length ? number(y[i]) : 0;
            if (p != q) return Integer.compare(p, q);
        }
        return 0;
    }

    private static int number(String s) {
        try {
            return Integer.parseInt(s.trim());
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    /**
     * Your Loyd serves a newer Loyd app (learned on the last sync): offer it once per version. Update
     * installs it here (Updater); the first time, Android's "Install unknown apps" switch for this app
     * has to be turned on, and from then on later versions can arrive by themselves. The browser stays
     * as the way round.
     */
    private void offerUpdate(String address) {
        android.content.SharedPreferences p = Phone.prefs(this);
        org.json.JSONObject offer = Updater.offer(this);
        if (offer == null) return;
        String version = offer.optString("version"), file = offer.optString("file");
        if (version.equals(p.getString("app_declined", ""))) return;
        boolean allowed = Updater.allowed(this);
        new AlertDialog.Builder(this).setTitle("Loyd " + version + " is ready")
                .setMessage("Your Loyd has a newer Loyd app. You have " + Updater.mine(this) + ". Everything in the app stays."
                        + (allowed ? "" : "\n\nTo update here, Android needs this app's \"Install unknown apps\" switch on, "
                        + "once. Update opens it: turn it on and come back. After that, new versions can install "
                        + "by themselves (you can turn that off on the Phone screen)."))
                .setPositiveButton("Update", (d, w) -> {
                    if (!allowed) {
                        try {
                            startActivity(Updater.allowScreen(this));
                        } catch (ActivityNotFoundException e) {
                            browser(address + file);
                        }
                        return;
                    }
                    Toast.makeText(this, "Getting Loyd " + version + "...", Toast.LENGTH_SHORT).show();
                    App.run(this, () -> {
                        try {
                            Updater.install(this, address, offer);
                            return null;                    // Android takes it from here
                        } catch (Exception e) {
                            return "Couldn't update from your Loyd" + (e.getMessage() == null ? "." : ": " + e.getMessage())
                                    + " Try again, or use Browser.";
                        }
                    }, problem -> {
                        if (problem != null) Toast.makeText(this, problem, Toast.LENGTH_LONG).show();
                    });
                })
                .setNeutralButton("Browser", (d, w) -> browser(address + file))
                .setNegativeButton("Later", (d, w) -> p.edit().putString("app_declined", version).apply())
                .show();
    }

    private void browser(String address) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(address)));
        } catch (ActivityNotFoundException ignored) {
            // no browser on the phone
        }
    }


    @Override
    protected void onResume() {
        super.onResume();
        SyncJob.plan(this);
        String home = getPreferences(MODE_PRIVATE).getString(KEY, null);
        if (web != null && home != null) offerUpdate(home);
        if (web != null) {
            App.run(this, () -> Own.flush(this), left -> { });
            Phone.syncSoon(this, null);
        }
    }

    private void failed(String address) {
        if (onSite && site != null) {                       // you're on the other place: tell, don't take it away
            homeDown = true;
            return;
        }
        drop();
        LinearLayout box = column();
        box.addView(text(R.string.failed, 18));
        TextView where = new TextView(this);
        where.setText(address);
        where.setTextColor(Color.GRAY);
        box.addView(where);
        box.addView(button(R.string.retry, () -> show(address)));
        box.addView(button(R.string.change, () -> ask(address)));
        box.addView(button(R.string.boards, this::boards));
        String other = place2();
        if (other != null) {
            Button open = new Button(this);
            open.setText("Open " + host(other));
            open.setAllCaps(false);
            open.setOnClickListener(v -> {                  // the other place doesn't need your Loyd
                onSite = true;
                show(address);
            });
            box.addView(open);
        }
        setContentView(box);
    }

    private void drop() {
        if (web != null) {
            web.destroy();
            web = null;
        }
        loaded = false;
    }

    /**
     * The window's Export makes its file inside the page (a blob: link), which a WebView can't download
     * by itself. The page hands the bytes over here and the person picks where the file goes.
     */
    public class Saver {
        @JavascriptInterface
        public void save(String name, String mime, String base64) {
            runOnUiThread(() -> saveAs(name, mime, base64));
        }

        @JavascriptInterface
        public void failed() {
            runOnUiThread(() -> Toast.makeText(MainActivity.this, R.string.save_failed, Toast.LENGTH_LONG).show());
        }
    }

    /** The window says which theme is on, so locked boards and rooms draw in the same colours. */
    public class LookKeeper {
        @JavascriptInterface
        public void set(String choice) {
            Look.keep(MainActivity.this, choice == null ? "" : choice);
        }
    }

    private void saveAs(String name, String mime, String base64) {
        try {
            saving = Base64.decode(base64 == null ? "" : base64, Base64.DEFAULT);
        } catch (IllegalArgumentException e) {
            saving = null;
        }
        if (saving == null || saving.length == 0) {
            Toast.makeText(this, R.string.save_failed, Toast.LENGTH_LONG).show();
            return;
        }
        String title = name == null ? "" : name.replaceAll("[/\\\\:*?\"<>|]", "_").trim();
        Intent pick = new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType(mime == null || !mime.contains("/") ? "application/octet-stream" : mime)
                .putExtra(Intent.EXTRA_TITLE, title.isEmpty() ? "download" : title);
        try {
            startActivityForResult(pick, SAVE);
        } catch (ActivityNotFoundException e) {
            saving = null;
            Toast.makeText(this, R.string.save_failed, Toast.LENGTH_LONG).show();
        }
    }

    /** A blob: download: read it in the page and hand it to Saver, under the name the page gave its link. */
    private static String fetchBlob(String url) {
        return "(function(u){var a=document.querySelector('a[download][href=\"'+u+'\"]');"
                + "var n=(a&&a.download)||'download';fetch(u).then(function(r){return r.blob();}).then(function(b){"
                + "var f=new FileReader();f.onload=function(){MyHiHiSave.save(n,b.type,String(f.result).split(',')[1]||'');};"
                + "f.onerror=function(){MyHiHiSave.failed();};f.readAsDataURL(b);}).catch(function(){MyHiHiSave.failed();});})("
                + org.json.JSONObject.quote(url) + ")";
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request == FILES) {
            if (files != null) files.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data));
            files = null;
        } else if (request == SAVE) {
            byte[] bytes = saving;
            saving = null;
            Uri to = data == null ? null : data.getData();
            if (result != RESULT_OK || to == null || bytes == null) return;
            App.run(this, () -> {
                try (OutputStream out = getContentResolver().openOutputStream(to)) {
                    if (out == null) throw new java.io.IOException("no file");
                    out.write(bytes);
                }
                return getString(R.string.saved);
            }, said -> Toast.makeText(this, said, Toast.LENGTH_LONG).show());
        }
    }

    /** A page's file picker (Restore from a file, an upload on the other place). */
    private boolean choose(ValueCallback<Uri[]> callback, WebChromeClient.FileChooserParams params) {
        if (files != null) files.onReceiveValue(null);
        files = callback;
        Intent pick = params.createIntent();
        if (pick.getType() == null || !pick.getType().contains("/")) pick.setType("*/*");
        if (params.getMode() == WebChromeClient.FileChooserParams.MODE_OPEN_MULTIPLE)
            pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        try {
            startActivityForResult(pick, FILES);
            return true;
        } catch (ActivityNotFoundException e) {
            files = null;
            return false;
        }
    }

    // ---- another place (hihilabs.xyz, or any https site the person adds)
    private String place2() { return getPreferences(MODE_PRIVATE).getString(PLACE2, null); }

    private static String host(String address) { return Uri.parse(address).getHost(); }

    private void placeTapped() {
        if (place2() == null) addPlace();
        else switchTo(!onSite);
    }

    private void addPlace() {
        EditText field = new EditText(this);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        field.setHint("hihilabs.xyz");
        new AlertDialog.Builder(this).setTitle("Another place")
                .setMessage("A second site to keep inside Loyd, such as hihilabs.xyz. You sign in there yourself, "
                        + "and the switch at the bottom moves between it and your own Loyd. Your Loyd isn't told.")
                .setView(field)
                .setPositiveButton("Add", (d, w) -> {
                    String typed = field.getText().toString().trim();
                    String address = clean(typed.isEmpty() ? "hihilabs.xyz" : typed);
                    String own = getPreferences(MODE_PRIVATE).getString(KEY, "");
                    if (address == null || address.equals(own)) {
                        Toast.makeText(this, "That needs to be an https address other than your own Loyd.", Toast.LENGTH_LONG).show();
                        return;
                    }
                    getPreferences(MODE_PRIVATE).edit().putString(PLACE2, address).apply();
                    switchTo(true);
                })
                .setNegativeButton("Cancel", null).show();
    }

    /** Long-press on the switch: take the other place out of the app, and its sign-in with it. */
    private void placeMenu() {
        String other = place2();
        if (other == null) {
            addPlace();
            return;
        }
        new AlertDialog.Builder(this).setTitle(host(other))
                .setItems(new String[]{"Open " + host(other), "Remove " + host(other) + " from Loyd"}, (d, which) -> {
                    if (which == 0) switchTo(true);
                    else new AlertDialog.Builder(this)
                            .setMessage("Remove " + host(other) + "? Its window closes and this app forgets its sign-in. "
                                    + "Nothing changes on the site.")
                            .setPositiveButton("Remove", (d2, w2) -> removePlace(other))
                            .setNegativeButton("Cancel", null).show();
                }).show();
    }

    private void removePlace(String address) {
        switchTo(false);
        if (site != null) {
            if (stage != null) stage.removeView(site);
            site.destroy();
            site = null;
        }
        android.webkit.CookieManager jar = android.webkit.CookieManager.getInstance();
        String cookies = jar.getCookie(address);
        if (cookies != null) for (String one : cookies.split(";")) {
            String name = one.split("=", 2)[0].trim();
            if (name.isEmpty()) continue;
            jar.setCookie(address, name + "=; Max-Age=0; Path=/");
            jar.setCookie(address, name + "=; Max-Age=0; Path=/; Domain=" + host(address));
        }
        jar.flush();
        App.quietly(() -> {                                 // and its alerts stop
            Site.forget(this);
            return null;
        });
        getPreferences(MODE_PRIVATE).edit().remove(PLACE2).apply();
        switchTo(false);
    }

    /** Shows the other place (true) or your own Loyd (false); both windows stay as they were. */
    private void switchTo(boolean other) {
        String address = place2();
        if (!other && homeDown) {                           // back to your Loyd, which didn't load: try again
            homeDown = false;
            onSite = false;
            String home = getPreferences(MODE_PRIVATE).getString(KEY, null);
            if (home != null) {
                show(home);
                return;
            }
        }
        onSite = other && address != null && stage != null;
        if (onSite && site == null) makeSite(address);
        if (web != null) web.setVisibility(onSite ? View.GONE : View.VISIBLE);
        if (site != null) site.setVisibility(onSite ? View.VISIBLE : View.GONE);
        if (placeButton != null)
            placeButton.setText(address == null ? "+ Place" : onSite ? getString(R.string.back_to_phone) : host(address));
    }

    private void makeSite(String address) {
        Uri there = Uri.parse(address);
        site = new WebView(this);
        WebSettings s = site.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setUserAgentString(s.getUserAgentString() + " MyHiHi");
        site.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                return choose(callback, params);
            }
        });
        site.setDownloadListener((url, agent, disposition, mime, length) -> {
            if (!url.startsWith("https://")) return;        // the site's own in-page files aren't handed over
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
            } catch (ActivityNotFoundException ignored) {
                // nothing on the phone opens it
            }
        });
        site.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri to = request.getUrl();
                String token = Site.token(to);              // Connect this phone, pressed in this window
                if (token != null) {
                    connect(address, token);
                    return true;
                }
                if (same(to, there)) return false;
                String scheme = to.getScheme();             // anywhere else opens in the browser
                if ("https".equals(scheme) || "http".equals(scheme) || "mailto".equals(scheme)) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, to));
                    } catch (ActivityNotFoundException ignored) {
                        // nothing on the phone opens it
                    }
                }
                return true;                                // intent: links are for other apps
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame() && view == site)
                    Toast.makeText(MainActivity.this, "Couldn't reach " + there.getHost() + ". Pull down or switch back and try again.",
                            Toast.LENGTH_LONG).show();
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                view.post(() -> {
                    if (view != site) return;
                    if (stage != null) stage.removeView(site);
                    site.destroy();
                    site = null;
                    if (onSite) switchTo(true);
                });
                return true;
            }
        });
        stage.addView(site, new FrameLayout.LayoutParams(-1, -1));
        site.loadUrl(address);
    }

    private void show(String address) {
        drop();
        Uri home = Uri.parse(address);
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setUserAgentString(s.getUserAgentString() + " MyHiHi");    // the window offers app sharing
        web.addJavascriptInterface(new Saver(), "MyHiHiSave");
        web.addJavascriptInterface(new LookKeeper(), "MyHiHiLook");   // the theme picked in the window, for the app's own screens
        // A WebChromeClient so the page's "are you sure?" boxes show, and its file pickers (Restore from a file).
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                return choose(callback, params);
            }
        });
        web.setDownloadListener((url, agent, disposition, mime, length) -> {
            if (url.startsWith("blob:")) {
                web.evaluateJavascript(fetchBlob(url), null);
                return;
            }
            // A file from your Loyd, such as a newer Loyd app: the phone's browser downloads it.
            if (url.startsWith("https://")) {
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                } catch (ActivityNotFoundException ignored) {
                    // nothing on the phone opens it
                }
            }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri to = request.getUrl();
                if (same(to, home)) return false;
                if ("myhihi".equals(to.getScheme()) && "share".equals(to.getHost())) {
                    share(to);
                    return true;
                }
                if ("myhihi".equals(to.getScheme()) && "join".equals(to.getHost())) {
                    joinLink(to);
                    return true;
                }
                if ("myhihi".equals(to.getScheme()) && "boards".equals(to.getHost())) {
                    pairBoards(home.toString(), to.getQueryParameter("code"));
                    return true;
                }
                if ("myhihi".equals(to.getScheme()) && "room".equals(to.getHost())) {
                    room(to);
                    return true;
                }
                if ("myhihi".equals(to.getScheme()) && "phone".equals(to.getHost())) {
                    startActivity(new Intent(MainActivity.this, PhoneActivity.class));
                    return true;
                }
                if ("myhihi".equals(to.getScheme()) && "sync".equals(to.getHost())) {
                    Phone.syncSoon(MainActivity.this, null);
                    return true;
                }
                String scheme = to.getScheme();             // a link elsewhere opens in the browser
                if ("https".equals(scheme) || "http".equals(scheme) || "mailto".equals(scheme)) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, to));
                    } catch (ActivityNotFoundException ignored) {
                        // nothing on the phone opens it
                    }
                }
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) view.post(() -> { if (view == web) failed(address); });
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (view != web || !same(Uri.parse(url), home)) return;
                loaded = true;
                if (pendingView != null) {
                    openView(pendingView);
                    pendingView = null;
                }
            }

            // Android may end the page's process to free memory: open a fresh window rather than close the app.
            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                if (view == web) view.post(() -> { if (view == web) show(address); });
                else view.destroy();
                return true;
            }
        });
        LinearLayout frame = new LinearLayout(this);
        frame.setOrientation(LinearLayout.VERTICAL);
        frame.setFitsSystemWindows(true);
        stage = new FrameLayout(this);
        stage.addView(web, new FrameLayout.LayoutParams(-1, -1));
        if (site != null) {                                 // the other place's window, as it was
            if (site.getParent() != null) ((android.view.ViewGroup) site.getParent()).removeView(site);
            stage.addView(site, new FrameLayout.LayoutParams(-1, -1));
        }
        frame.addView(stage, new LinearLayout.LayoutParams(-1, 0, 1));
        LinearLayout bar = new LinearLayout(this);
        placeButton = new Button(this);
        placeButton.setOnClickListener(v -> placeTapped());
        placeButton.setOnLongClickListener(v -> {
            placeMenu();
            return true;
        });
        // Locked boards | the other place, or "Back to phone" while it shows | Settings (the phone's own)
        for (Button b : new Button[]{button(R.string.boards, this::boards), placeButton,
                button(R.string.settings, () -> startActivity(new Intent(this, PhoneActivity.class)))}) {
            b.setAllCaps(false);
            bar.addView(b, new LinearLayout.LayoutParams(0, -2, 1));
        }
        frame.addView(bar, new LinearLayout.LayoutParams(-1, -2));
        setContentView(frame);
        switchTo(onSite);
        web.loadUrl(address);
    }

    // Back walks the page's history first.
    @Override
    public void onBackPressed() {
        WebView now = onSite && site != null ? site : web;
        if (now != null && now.canGoBack()) now.goBack();
        else if (onSite) switchTo(false);                  // back from the other place lands on your Loyd
        else super.onBackPressed();
    }
}
