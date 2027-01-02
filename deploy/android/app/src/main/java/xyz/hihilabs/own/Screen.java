package xyz.hihilabs.own;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.text.InputType;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.text.style.StyleSpan;
import android.text.TextUtils;
import android.text.style.ReplacementSpan;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** A plain scrolling column, built in code like the rest of this app, in the window's theme colours. */
abstract class Screen extends Activity {
    protected LinearLayout column;
    protected Look look;

    int dp(int n) { return (int) (n * getResources().getDisplayMetrics().density); }

    private LinearLayout header, dock, root;
    private ScrollView scroll;

    void page(String title) {
        look = Look.of(this);
        getWindow().setStatusBarColor(look.bg);
        getWindow().setNavigationBarColor(look.bg);
        getWindow().getDecorView().setSystemUiVisibility(look.dark ? 0
                : View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(dp(20), dp(20), dp(20), dp(20));
        scroll = new ScrollView(this);
        scroll.addView(column);
        // The page scrolls; what must stay in reach (the message bar) sits under it, above the keyboard.
        dock = new LinearLayout(this);
        dock.setOrientation(LinearLayout.VERTICAL);
        dock.setVisibility(View.GONE);
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setFitsSystemWindows(true);
        root.setBackgroundColor(look.bg);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        root.addView(dock, new LinearLayout.LayoutParams(-1, -2));
        setContentView(root);
        header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);
        column.addView(header);
        TextView t = text(header, title, 22, look.accent);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setPadding(0, dp(6), 0, dp(6));
        t.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
    }

    // ── where you are: a solo project, a private room or a shared room ────────────────────
    // binsky 2027-01-02: "I have a hard time seeing what level I'm on. Suggested texture difference or
    // slight color difference when in a private room vs shared room vs solo project". The same three
    // looks as the window (gui/app.css ".level"): each kind has a colour AND a texture, so it reads
    // without telling hues apart. Solo is the theme's green and plain, private its main colour with
    // dots, shared its second colour with stripes.
    static final int SOLO = 0, PRIVATE = 1, SHARED = 2;

    int levelColour(int kind) { return kind == SOLO ? look.good : kind == PRIVATE ? look.accent : look.accent2; }

    /** A fill with the kind's texture over it: nothing, dots or slanted stripes. */
    final class Texture extends android.graphics.drawable.Drawable {
        private final int kind, fill, ink;
        private final float step, size;
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

        Texture(int kind, int fill, int ink, float stepDp, float sizeDp) {
            this.kind = kind;
            this.fill = fill;
            this.ink = ink;
            float d = getResources().getDisplayMetrics().density;
            step = stepDp * d;
            size = sizeDp * d;
        }

        @Override public void draw(Canvas c) {
            android.graphics.Rect b = getBounds();
            c.save();
            c.clipRect(b);
            c.drawColor(fill);
            paint.setColor(ink);
            if (kind == PRIVATE) {
                paint.setStyle(Paint.Style.FILL);
                for (float y = b.top + step / 2; y < b.bottom; y += step)
                    for (float x = b.left + step / 2; x < b.right; x += step) c.drawCircle(x, y, size, paint);
            } else if (kind == SHARED) {
                paint.setStyle(Paint.Style.STROKE);
                paint.setStrokeWidth(size);
                float h = b.height();
                for (float x = b.left - h; x < b.right; x += step) c.drawLine(x, b.bottom, x + h, b.top, paint);
            }
            c.restore();
        }

        @Override public void setAlpha(int a) { }

        @Override public void setColorFilter(android.graphics.ColorFilter f) { }

        @Override public int getOpacity() { return android.graphics.PixelFormat.OPAQUE; }
    }

    /** The strip that says where you are. It sits above the page and stays put while the page scrolls. */
    View level(int kind, String label, String words) {
        int lv = levelColour(kind);
        root.setBackgroundColor(mix(lv, look.bg, 0.04f));              // a slight wash on the whole page
        LinearLayout band = new LinearLayout(this);
        band.setOrientation(LinearLayout.HORIZONTAL);
        band.setGravity(Gravity.CENTER_VERTICAL);
        band.setBackground(new Texture(kind, mix(lv, look.bg, 0.15f), mix(lv, look.bg, kind == SHARED ? 0.42f : 0.55f), 9, kind == SHARED ? 2 : 1.1f));
        View bar = new View(this);
        bar.setBackgroundColor(lv);
        band.addView(bar, new LinearLayout.LayoutParams(dp(6), -1));
        TextView name = text(band, label.toUpperCase(java.util.Locale.ROOT), 12, lv);
        name.setTypeface(Typeface.DEFAULT_BOLD);
        name.setLetterSpacing(0.08f);
        name.setBackground(round(look.bg, lv, 10));
        name.setPadding(dp(9), dp(2), dp(9), dp(2));
        LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(-2, -2);
        at.setMargins(dp(10), dp(8), dp(8), dp(8));
        name.setLayoutParams(at);
        TextView said = text(band, words, 14, look.text);
        said.setBackground(round(mix(look.bg, mix(lv, look.bg, 0.15f), 0.84f), 0, 6));
        said.setPadding(dp(6), dp(1), dp(6), dp(1));
        said.setMaxLines(1);
        said.setEllipsize(TextUtils.TruncateAt.END);
        LinearLayout.LayoutParams rest = new LinearLayout.LayoutParams(-2, -2);
        rest.setMargins(0, 0, dp(12), 0);
        said.setLayoutParams(rest);
        band.setContentDescription(label + ". " + words);
        View line = new View(this);
        line.setBackgroundColor(mix(lv, look.bg, 0.45f));
        root.addView(band, 0, new LinearLayout.LayoutParams(-1, -2));
        root.addView(line, 1, new LinearLayout.LayoutParams(-1, dp(1)));
        return band;
    }

    /** Gives a card's left edge the kind's colour and texture, wide enough for the texture to show. */
    void edge(LinearLayout card, int colour, int kind) {
        View bar = ((ViewGroup) card.getParent()).getChildAt(0);
        bar.setBackground(new Texture(kind, colour, look.bg, kind == SHARED ? 6 : 6, kind == SHARED ? 2 : 1.3f));
        bar.getLayoutParams().width = dp(13);
    }

    /** A small action beside the page's title (Refresh). */
    TextView corner(String label, Runnable then) {
        TextView t = link(header, label, look.accent2, then);
        t.setPadding(dp(12), dp(10), 0, dp(10));
        return t;
    }

    /** The way back, above the title: says where it goes. */
    TextView up(String label, Runnable then) {
        TextView t = link(null, "\u2039 " + label, look.accent2, then);
        t.setPadding(0, 0, dp(16), dp(6));
        column.addView(t, 0, new LinearLayout.LayoutParams(-2, -2));
        return t;
    }

    /** Words anywhere, in one colour. */
    TextView text(ViewGroup in, CharSequence words, int size, int colour) {
        TextView t = new TextView(this);
        t.setText(words);
        t.setTextSize(size);
        t.setTextColor(colour);
        t.setLinkTextColor(look.accent2);
        if (in != null) in.addView(t);
        return t;
    }

    /** Words that do something when tapped: bold, in a colour, no box. */
    TextView link(ViewGroup in, String label, int colour, Runnable then) {
        TextView t = text(in, label, 14, colour);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setPadding(0, dp(8), dp(18), dp(8));
        t.setOnClickListener((View v) -> then.run());
        return t;
    }

    /** One colour laid over another: a tint of an accent that still belongs to the theme. */
    static int mix(int colour, int under, float much) {
        int r = Math.round(((colour >> 16) & 255) * much + ((under >> 16) & 255) * (1 - much));
        int g = Math.round(((colour >> 8) & 255) * much + ((under >> 8) & 255) * (1 - much));
        int b = Math.round((colour & 255) * much + (under & 255) * (1 - much));
        return 0xFF000000 | r << 16 | g << 8 | b;
    }

    private GradientDrawable round(int fill, int edge, int radius) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(fill);
        d.setCornerRadius(dp(radius));
        if (edge != 0) d.setStroke(dp(1), edge);
        return d;
    }

    /** A group's name in the group's colour, with how many are in it. */
    TextView group(String words, int colour, int count) {
        SpannableStringBuilder line = new SpannableStringBuilder();
        tint(line, words.toUpperCase(java.util.Locale.ROOT), colour, true);
        if (count > 0) tint(line, "   " + count, look.faint, false);
        TextView t = text(column, line, 12, colour);
        t.setLetterSpacing(0.08f);
        t.setPadding(dp(2), dp(18), 0, dp(7));
        return t;
    }

    /** Something to know before reading on (waiting to send, waiting to be let in): amber, with an edge. */
    TextView notice(String words) {
        LinearLayout row = stripe(look.warn, mix(look.warn, look.bg, 0.12f), 0, 6);
        TextView t = text((ViewGroup) row.getChildAt(1), words, 13, look.warn);
        t.setPadding(0, dp(8), 0, dp(8));
        return t;
    }

    /** A box with a coloured edge on the left; what goes in it is added to its second child. */
    private LinearLayout stripe(int edge, int fill, int line, int radius) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setBackground(round(fill, line, radius));
        row.setClipToOutline(true);
        View bar = new View(this);
        bar.setBackgroundColor(edge);
        row.addView(bar, new LinearLayout.LayoutParams(dp(5), -1));    // kept when it has no colour, so words line up
        LinearLayout inside = new LinearLayout(this);
        inside.setOrientation(LinearLayout.VERTICAL);
        inside.setPadding(dp(12), dp(3), dp(12), dp(3));
        row.addView(inside, new LinearLayout.LayoutParams(0, -2, 1));
        LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(-1, -2);
        at.setMargins(0, dp(4), 0, dp(4));
        column.addView(row, at);
        return row;
    }

    /** A card: one thing in a list (a room, a message). The edge colour says what kind; 0 for no edge.
     * Returns the column inside it. */
    LinearLayout card(int edge, boolean raised, Runnable tap) {
        LinearLayout row = stripe(edge, raised ? look.raise : look.pane, look.line, 12);
        LinearLayout inside = (LinearLayout) row.getChildAt(1);
        inside.setPadding(dp(13), dp(11), dp(12), dp(10));
        if (tap != null) {
            row.setOnClickListener((View v) -> tap.run());
            row.setForeground(pressed());
        }
        return inside;
    }

    private android.graphics.drawable.Drawable pressed() {
        android.util.TypedValue v = new android.util.TypedValue();
        getTheme().resolveAttribute(android.R.attr.selectableItemBackground, v, true);
        return v.resourceId == 0 ? null : getDrawable(v.resourceId);
    }

    /** A card's top line: its name, and a filled count on the right when there is one ("3 new"). */
    TextView title(LinearLayout card, String name, String count) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.TOP);
        row.setBaselineAligned(false);          // or the count is pushed down to the name's baseline and cut off
        card.addView(row);
        TextView t = text(row, name, 16, look.text);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setLayoutParams(new LinearLayout.LayoutParams(0, -2, 1));
        if (count != null) {
            TextView n = text(row, count, 12, look.onAccent);
            n.setTypeface(Typeface.DEFAULT_BOLD);
            n.setBackground(round(look.accent, 0, 11));
            n.setPadding(dp(9), dp(3), dp(9), dp(3));
            LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(-2, -2);
            at.setMargins(dp(10), dp(1), 0, 0);
            n.setLayoutParams(at);
        }
        return t;
    }

    /** Small outlined tags on one line that wraps: pairs of words and colour. */
    TextView tags(ViewGroup in, Object... pairs) {
        SpannableStringBuilder line = new SpannableStringBuilder();
        for (int i = 0; i + 1 < pairs.length; i += 2) {
            if (pairs[i] == null) continue;
            int at = line.length();
            line.append((String) pairs[i]);
            line.setSpan(new Tag((int) pairs[i + 1]), at, line.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            line.append(" ");
        }
        TextView t = text(in, line, 12, look.soft);
        t.setLineSpacing(dp(7), 1);
        t.setPadding(0, dp(8), 0, dp(3));
        if (line.length() == 0) t.setVisibility(View.GONE);
        return t;
    }

    /** One tag: its words in a colour, inside a rounded outline of that colour, thinned. */
    private final class Tag extends ReplacementSpan {
        private final int colour;

        Tag(int colour) { this.colour = colour; }

        @Override
        public int getSize(Paint p, CharSequence text, int from, int to, Paint.FontMetricsInt fm) {
            return Math.round(p.measureText(text, from, to)) + dp(16) + dp(6);
        }

        @Override
        public void draw(Canvas c, CharSequence text, int from, int to, float x, int top, int y, int bottom, Paint p) {
            float wide = p.measureText(text, from, to) + dp(16);
            RectF box = new RectF(x + 1, y + p.ascent() - dp(3), x + wide, y + p.descent() + dp(3));
            int was = p.getColor();
            Paint.Style style = p.getStyle();
            p.setStyle(Paint.Style.FILL);
            p.setColor(look.pane);
            c.drawRoundRect(box, dp(10), dp(10), p);
            p.setStyle(Paint.Style.STROKE);
            p.setStrokeWidth(dp(1));
            p.setColor(colour == look.soft ? look.line : mix(colour, look.bg, 0.5f));
            c.drawRoundRect(box, dp(10), dp(10), p);
            p.setStyle(Paint.Style.FILL);
            p.setColor(colour);
            c.drawText(text, from, to, x + dp(8), y, p);
            p.setColor(was);
            p.setStyle(style);
        }
    }

    /** Tabs across the page: labels, which one is on, and what each does. Counts ride in the label. */
    LinearLayout tabs(String[] labels, int on, Runnable[] then) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        for (int i = 0; i < labels.length; i++) {
            final Runnable go = then[i];
            LinearLayout tab = new LinearLayout(this);
            tab.setOrientation(LinearLayout.VERTICAL);
            TextView t = text(tab, labels[i], 14, i == on ? look.accent : look.soft);
            t.setTypeface(Typeface.DEFAULT_BOLD);
            t.setGravity(Gravity.CENTER);
            t.setMaxLines(1);
            t.setEllipsize(TextUtils.TruncateAt.END);
            t.setPadding(0, dp(12), 0, dp(10));
            View bar = new View(this);
            bar.setBackgroundColor(i == on ? look.accent : 0);
            tab.addView(bar, new LinearLayout.LayoutParams(-1, dp(3)));
            if (i != on) tab.setOnClickListener((View v) -> go.run());
            row.addView(tab, new LinearLayout.LayoutParams(0, -2, 1));
        }
        LinearLayout.LayoutParams wide = new LinearLayout.LayoutParams(-1, -2);
        wide.setMargins(-dp(8), dp(6), -dp(8), 0);
        column.addView(row, wide);
        View under = new View(this);
        under.setBackgroundColor(look.line);
        LinearLayout.LayoutParams edge = new LinearLayout.LayoutParams(-1, dp(1));
        edge.setMargins(-dp(20), 0, -dp(20), dp(4));
        column.addView(under, edge);
        return row;
    }

    /** Buttons two to a row, outlined in the second accent: a room's hot links. */
    void tiles(java.util.List<String> labels, java.util.List<Runnable> then) {
        LinearLayout row = null;
        for (int i = 0; i < labels.size(); i++) {
            final Runnable go = then.get(i);
            if (i % 2 == 0) {
                row = new LinearLayout(this);
                row.setOrientation(LinearLayout.HORIZONTAL);
                column.addView(row);
            }
            TextView t = text(null, labels.get(i), 14, look.accent2);
            t.setTypeface(Typeface.DEFAULT_BOLD);
            t.setGravity(Gravity.CENTER);
            t.setMaxLines(2);
            t.setEllipsize(TextUtils.TruncateAt.END);
            t.setMinHeight(dp(46));
            t.setPadding(dp(8), dp(8), dp(8), dp(8));
            t.setBackground(round(mix(look.accent2, look.bg, 0.09f), mix(look.accent2, look.bg, 0.5f), 10));
            t.setOnClickListener((View v) -> go.run());
            LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(0, -1, 1);
            at.setMargins(i % 2 == 0 ? 0 : dp(4), dp(4), i % 2 == 0 ? dp(4) : 0, dp(4));
            row.addView(t, at);
        }
        if (labels.size() % 2 == 1) row.addView(new View(this), new LinearLayout.LayoutParams(0, 1, 1));
    }

    /** Two quiet buttons side by side, for what is needed now and then. */
    void quiet(String one, Runnable first, String two, Runnable second) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        column.addView(row);
        String[] labels = {one, two};
        Runnable[] then = {first, second};
        for (int i = 0; i < 2; i++) {
            final Runnable go = then[i];
            TextView t = text(null, labels[i], 14, look.soft);
            t.setGravity(Gravity.CENTER);
            t.setMinHeight(dp(44));
            t.setPadding(dp(6), dp(10), dp(6), dp(10));
            t.setBackground(round(0, look.line, 10));
            t.setOnClickListener((View v) -> go.run());
            LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(0, -1, 1);
            at.setMargins(i == 0 ? 0 : dp(4), dp(4), i == 0 ? dp(4) : 0, dp(4));
            row.addView(t, at);
        }
    }

    /** A rounded box to type in, on the page; for search. */
    EditText entry(ViewGroup in, String hint, int type) {
        EditText f = new EditText(this);
        f.setHint(hint);
        f.setInputType(InputType.TYPE_CLASS_TEXT | type);
        f.setTextSize(15);
        f.setTextColor(look.text);
        f.setHintTextColor(look.faint);
        f.setBackground(round(look.pane, look.line, 22));
        f.setPadding(dp(16), dp(11), dp(16), dp(11));
        if (in != null) in.addView(f);
        return f;
    }

    /** The bar that stays at the bottom of the page, above the keyboard: what is said above it (who is
     * being answered), a small button, a box to type in and the one filled button. */
    EditText bar(View above, String small, Runnable onSmall, String hint, String go, java.util.function.Consumer<String> then) {
        dock.removeAllViews();
        dock.setVisibility(View.VISIBLE);
        View edge = new View(this);
        edge.setBackgroundColor(look.line);
        dock.addView(edge, new LinearLayout.LayoutParams(-1, dp(1)));
        if (above != null) {
            above.setPadding(dp(16), dp(6), dp(16), 0);
            dock.addView(above);
        }
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.BOTTOM);
        row.setPadding(dp(12), dp(8), dp(12), dp(10));
        dock.addView(row);
        TextView plus = text(row, small, 14, look.accent2);
        plus.setTypeface(Typeface.DEFAULT_BOLD);
        plus.setGravity(Gravity.CENTER);
        plus.setBackground(round(look.pane, look.line, 22));
        plus.setPadding(dp(13), 0, dp(13), 0);
        plus.setMinHeight(dp(44));
        plus.setOnClickListener((View v) -> onSmall.run());
        EditText f = entry(null, hint, InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        f.setMaxLines(5);
        f.setMinHeight(dp(44));
        LinearLayout.LayoutParams wide = new LinearLayout.LayoutParams(0, -2, 1);
        wide.setMargins(dp(8), 0, dp(8), 0);
        row.addView(f, wide);
        TextView send = text(row, go, 14, look.onAccent);
        send.setTypeface(Typeface.DEFAULT_BOLD);
        send.setGravity(Gravity.CENTER);
        send.setBackground(round(look.accent, 0, 22));
        send.setPadding(dp(16), 0, dp(16), 0);
        send.setMinHeight(dp(44));
        send.setOnClickListener((View v) -> then.accept(f.getText().toString()));
        return f;
    }

    /** Start at the newest: a room opens where the talk ends. */
    void toEnd() {
        scroll.post(() -> scroll.scrollTo(0, column.getBottom()));
    }

    int scrolled() { return scroll.getScrollY(); }

    void scrollBack(int y) {
        scroll.post(() -> scroll.scrollTo(0, y));
    }

    /** Is the end of the page in view? Then what arrives next is followed; otherwise the reader is left where they are. */
    boolean atEnd() { return scroll.getScrollY() + scroll.getHeight() >= column.getBottom() - dp(48); }

    /** A section's name (Talk, Hot links): small, bold, in the second accent. */
    TextView head(String words) {
        TextView t = say(words, 14);
        t.setTextColor(look.accent2);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setPadding(0, dp(14), 0, dp(4));
        return t;
    }

    /** Words in one colour, for building a line of several (name in one, date in another). */
    SpannableStringBuilder tint(SpannableStringBuilder to, CharSequence words, int colour, boolean bold) {
        int at = to.length();
        to.append(words);
        to.setSpan(new ForegroundColorSpan(colour), at, to.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        if (bold) to.setSpan(new StyleSpan(Typeface.BOLD), at, to.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        return to;
    }

    private GradientDrawable box(int fill, int edge) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(fill);
        d.setCornerRadius(dp(6));
        d.setStroke(dp(1), edge);
        return d;
    }

    /** The one thing the screen is for (Send): filled with the main accent. */
    Button main(Button b) {
        b.setBackground(box(look.accent, look.accent));
        b.setTextColor(look.onAccent);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        return b;
    }

    TextView say(CharSequence words, int size) {
        TextView t = new TextView(this);
        t.setText(words);
        t.setTextSize(size);
        t.setTextColor(size >= 15 ? look.text : size >= 13 ? look.soft : look.faint);
        t.setLinkTextColor(look.accent2);
        t.setPadding(0, dp(6), 0, dp(6));
        column.addView(t);
        return t;
    }

    EditText field(String hint, int type) {
        EditText f = new EditText(this);
        f.setHint(hint);
        f.setInputType(InputType.TYPE_CLASS_TEXT | type);
        f.setTextColor(look.text);
        f.setHintTextColor(look.faint);
        f.setBackgroundTintList(ColorStateList.valueOf(look.accent2));
        column.addView(f);
        return f;
    }

    Button button(String label, Runnable then) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setBackground(box(look.raise, look.line));
        b.setTextColor(look.text);
        b.setOnClickListener((View v) -> then.run());
        LinearLayout.LayoutParams at = new LinearLayout.LayoutParams(-1, -2);
        at.setMargins(0, dp(4), 0, dp(4));
        column.addView(b, at);
        return b;
    }

    /** Small buttons side by side, for what can be done with one note. Pairs of label and action. */
    LinearLayout actions(Object... pairs) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        for (int i = 0; i + 1 < pairs.length; i += 2) {
            if (pairs[i] == null) continue;
            final Runnable then = (Runnable) pairs[i + 1];
            Button b = new Button(this, null, android.R.attr.borderlessButtonStyle);
            b.setText((String) pairs[i]);
            b.setAllCaps(false);
            b.setTextColor(((String) pairs[i]).startsWith("Delete") || ((String) pairs[i]).startsWith("Remove") ? look.bad : look.accent2);
            b.setOnClickListener((View v) -> then.run());
            row.addView(b);
        }
        column.addView(row);
        return row;
    }

    /** The same, small and inside a card: words to tap, side by side, on a second row when one is full.
     * Pairs of label and action. */
    LinearLayout links(ViewGroup in, Object... pairs) {
        LinearLayout rows = new LinearLayout(this);
        rows.setOrientation(LinearLayout.VERTICAL);
        LinearLayout row = null;
        int room = getResources().getDisplayMetrics().widthPixels - dp(96), used = 0;
        for (int i = 0; i + 1 < pairs.length; i += 2) {
            if (pairs[i] == null) continue;
            String label = (String) pairs[i];
            boolean away = label.startsWith("Delete") || label.startsWith("Remove") || label.startsWith("Take down");
            TextView t = link(null, label, away ? look.bad : look.accent2, (Runnable) pairs[i + 1]);
            int wide = Math.round(t.getPaint().measureText(label)) + dp(18);
            if (row == null || used + wide > room) {
                row = new LinearLayout(this);
                row.setOrientation(LinearLayout.HORIZONTAL);
                rows.addView(row);
                used = 0;
            }
            row.addView(t);
            used += wide;
        }
        if (rows.getChildCount() > 0) {
            in.addView(rows);
            in.setPadding(in.getPaddingLeft(), in.getPaddingTop(), in.getPaddingRight(), dp(3));
        }
        return rows;
    }

    void confirm(String question, String yes, Runnable then) {
        new AlertDialog.Builder(this).setMessage(question)
                .setPositiveButton(yes, (d, w) -> then.run()).setNegativeButton("Cancel", null).show();
    }

    /** 64 hex characters, in groups a person can read aloud. */
    static String grouped(String fingerprint) {
        return fingerprint.replaceAll("(.{4})", "$1 ").replaceAll("((?:.{5}){4})", "$1\n").trim();
    }
}
