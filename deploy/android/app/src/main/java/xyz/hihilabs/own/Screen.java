package xyz.hihilabs.own;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.text.InputType;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.text.style.StyleSpan;
import android.view.View;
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

    void page(String title) {
        look = Look.of(this);
        getWindow().setStatusBarColor(look.bg);
        getWindow().setNavigationBarColor(look.bg);
        getWindow().getDecorView().setSystemUiVisibility(look.dark ? 0
                : View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(dp(20), dp(20), dp(20), dp(20));
        ScrollView scroll = new ScrollView(this);
        scroll.setFitsSystemWindows(true);
        scroll.setBackgroundColor(look.bg);
        scroll.addView(column);
        setContentView(scroll);
        TextView t = say(title, 22);
        t.setTextColor(look.accent);
        t.setTypeface(Typeface.DEFAULT_BOLD);
    }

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

    void confirm(String question, String yes, Runnable then) {
        new AlertDialog.Builder(this).setMessage(question)
                .setPositiveButton(yes, (d, w) -> then.run()).setNegativeButton("Cancel", null).show();
    }

    /** 64 hex characters, in groups a person can read aloud. */
    static String grouped(String fingerprint) {
        return fingerprint.replaceAll("(.{4})", "$1 ").replaceAll("((?:.{5}){4})", "$1\n").trim();
    }
}
