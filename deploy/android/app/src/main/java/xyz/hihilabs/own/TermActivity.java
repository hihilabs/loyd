package xyz.hihilabs.own;

import android.app.Activity;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

/**
 * One terminal shown in a room, on the whole screen: watched, or typed in when it is the sandbox the
 * room's owner opened for you. The page (roomterm.html) comes from the Loyd that holds the room and
 * draws it with the same code as the window. It gets this room's sign-in for that Loyd through the
 * LoydRoom bridge, never in the address, and the view goes nowhere but that one page.
 */
public class TermActivity extends Activity {
    static final String BOARD = "board", ID = "id";
    private WebView web;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        String board = getIntent().getStringExtra(BOARD), id = getIntent().getStringExtra(ID);
        Look look = Look.of(this);
        getWindow().setStatusBarColor(look.bg);
        getWindow().setNavigationBarColor(look.bg);
        getWindow().getDecorView().setSystemUiVisibility(look.dark ? 0
                : View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        FrameLayout root = new FrameLayout(this);
        root.setFitsSystemWindows(true);
        root.setBackgroundColor(look.bg);
        setContentView(root);
        if (board == null || id == null) {
            finish();
            return;
        }
        App.run(this, () -> {
            Locked l = App.holding(this, board);
            return new String[]{l.server(), l.token()};
        }, got -> show(root, got[0], got[1], board, id, look.id), this::finish);
    }

    /** What the page may ask for: this room's sign-in on the Loyd the page came from, and which terminal. */
    private final class Room {
        private final String token, board, id, theme;

        Room(String token, String board, String id, String theme) {
            this.token = token;
            this.board = board;
            this.id = id;
            this.theme = theme;
        }

        @JavascriptInterface
        public String token() { return token; }

        @JavascriptInterface
        public String board() { return board; }

        @JavascriptInterface
        public String id() { return id; }

        @JavascriptInterface
        public String theme() { return theme; }

        @JavascriptInterface
        public void close() { runOnUiThread(TermActivity.this::finish); }
    }

    /** Only the terminal page and what it loads from the same Loyd; https only. */
    static boolean allowed(Uri to, Uri home) {
        return to != null && "https".equals(to.getScheme()) && "https".equals(home.getScheme())
                && home.getHost() != null && home.getHost().equals(to.getHost()) && home.getPort() == to.getPort();
    }

    private void show(FrameLayout root, String server, String token, String board, String id, String theme) {
        Uri home = Uri.parse(server);
        if (token == null || token.isEmpty() || !allowed(home, home)) {
            finish();
            return;
        }
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(false);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setSupportMultipleWindows(false);
        web.setBackgroundColor(Look.of(this).bg);
        web.addJavascriptInterface(new Room(token, board, id, theme), "LoydRoom");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return true;                                // the page has no links to follow
            }

            @Override
            public android.webkit.WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                // Anything that isn't the room's own Loyd gets nothing: the sign-in stays where it belongs.
                return allowed(request.getUrl(), home) ? null
                        : new android.webkit.WebResourceResponse("text/plain", "utf-8", 403, "Not from here",
                        new java.util.HashMap<>(), new java.io.ByteArrayInputStream(new byte[0]));
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                finish();
                return true;
            }
        });
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        web.loadUrl(server + "roomterm.html");
    }

    @Override
    protected void onDestroy() {
        if (web != null) {
            web.removeJavascriptInterface("LoydRoom");
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
