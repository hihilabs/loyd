package xyz.hihilabs.own;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.util.Base64;
import android.view.Gravity;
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
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.OutputStream;
import java.util.Arrays;
import java.util.List;
import java.util.regex.Pattern;

/** A window onto the person's own Hi Hi: ask for its address once, then show it. Nothing of ours is built in. */
public class MainActivity extends Activity {
    private static final String KEY = "address";
    static final String CHANGE = "change";              // PhoneActivity's "Change address"
    // Coming back from Locked boards: a room was made for a project, or a project is to be opened.
    static final String ROOM_MADE = "room_made", OPEN = "open_project", PLACE = "place", ID = "id", NAME = "name";
    private WebView web;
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
        if (place != null && id != null && web != null) {
            if (in.getStringExtra(ROOM_MADE) != null) call("roomMade", place, id, in.getStringExtra(ROOM_MADE), name);
            else if (in.getBooleanExtra(OPEN, false)) call("openProject", place, id, name);
        }
        String v = view(in);
        if (v != null) {
            if (web != null && loaded) openView(v);
            else pendingView = v;
        }
        link(in);
    }

    private static final Pattern CODE = Pattern.compile("[A-Za-z0-9-]{8,24}");

    /**
     * myhihi://link?u=https://…/&c=<sign-in code>&b=<boards code>: the desktop window's phone code,
     * scanned with the camera. Nothing changes before the person says yes: a link can come from anywhere.
     */
    private void link(Intent in) {
        Uri to = in == null ? null : in.getData();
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
        if (boards == null) return;
        App.run(this, () -> {
            Locked l = App.locked(this);
            // Boards already on another server stay there: moving them is a choice in Locked boards.
            if (l.paired() && !address.equals(l.server())) return getString(R.string.link_boards_elsewhere);
            l.pair(address, boards, Build.MODEL);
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
     * Your Hi Hi serves a newer My Hi Hi (learned on the last sync): offer it once per version.
     * Update opens the file in the phone's browser, which downloads it; Android asks before installing.
     */
    private void offerUpdate(String address) {
        android.content.SharedPreferences p = Phone.prefs(this);
        String mine;
        try {
            mine = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Exception e) {
            return;
        }
        org.json.JSONObject offer;
        try {
            offer = new org.json.JSONObject(p.getString("app_offer", ""));
        } catch (org.json.JSONException e) {
            return;
        }
        String version = offer.optString("version"), file = offer.optString("file");
        if (mine == null || version.isEmpty() || !file.matches("my-hihi-[0-9.]+\\.apk") || compare(version, mine) <= 0
                || version.equals(p.getString("app_declined", ""))) return;
        new AlertDialog.Builder(this).setTitle("My Hi Hi " + version + " is ready")
                .setMessage("Your Hi Hi has a newer My Hi Hi. You have " + mine + ".\n\nUpdate opens it in your browser; "
                        + "open the download when it finishes and tap Update. Everything in the app stays.")
                .setPositiveButton("Update", (d, w) -> {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(address + file)));
                    } catch (ActivityNotFoundException ignored) {
                        // no browser on the phone
                    }
                })
                .setNegativeButton("Later", (d, w) -> p.edit().putString("app_declined", version).apply())
                .show();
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
        // A WebChromeClient so the page's "are you sure?" boxes show, and its file pickers (Restore from a file).
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (files != null) files.onReceiveValue(null);
                files = callback;
                Intent pick = params.createIntent();
                if (pick.getType() == null || !pick.getType().contains("/")) pick.setType("*/*");
                if (params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                try {
                    startActivityForResult(pick, FILES);
                    return true;
                } catch (ActivityNotFoundException e) {
                    files = null;
                    return false;
                }
            }
        });
        web.setDownloadListener((url, agent, disposition, mime, length) -> {
            if (url.startsWith("blob:")) {
                web.evaluateJavascript(fetchBlob(url), null);
                return;
            }
            // A file from your Hi Hi, such as a newer My Hi Hi: the phone's browser downloads it.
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
        frame.addView(web, new LinearLayout.LayoutParams(-1, 0, 1));
        LinearLayout bar = new LinearLayout(this);
        for (Button b : new Button[]{button(R.string.boards, this::boards),
                button(R.string.phone, () -> startActivity(new Intent(this, PhoneActivity.class)))}) {
            b.setAllCaps(false);
            bar.addView(b, new LinearLayout.LayoutParams(0, -2, 1));
        }
        frame.addView(bar, new LinearLayout.LayoutParams(-1, -2));
        setContentView(frame);
        web.loadUrl(address);
    }

    // Back walks the page's history first.
    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }
}
