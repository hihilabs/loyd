package xyz.hihilabs.own;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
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

/** A window onto the person's own Hi Hi: ask for its address once, then show it. Nothing of ours is built in. */
public class MainActivity extends Activity {
    private static final String KEY = "address";
    static final String CHANGE = "change";              // PhoneActivity's "Change address"
    private WebView web;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        String address = getPreferences(MODE_PRIVATE).getString(KEY, null);
        if (address == null) ask(""); else show(address);
    }

    @Override
    protected void onNewIntent(Intent in) {
        super.onNewIntent(in);
        if (in.getBooleanExtra(CHANGE, false)) ask(getPreferences(MODE_PRIVATE).getString(KEY, ""));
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

    @Override
    protected void onResume() {
        super.onResume();
        SyncJob.plan(this);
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
        web.setWebChromeClient(new WebChromeClient());      // so the page's "are you sure?" boxes show
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri to = request.getUrl();
                if (same(to, home)) return false;
                if ("myhihi".equals(to.getScheme()) && "share".equals(to.getHost())) {
                    share(to);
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
