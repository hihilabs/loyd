package xyz.hihilabs.own;

import android.app.Activity;
import android.app.AlertDialog;
import android.text.InputType;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** A plain scrolling column, built in code like the rest of this app. */
abstract class Screen extends Activity {
    protected LinearLayout column;

    int dp(int n) { return (int) (n * getResources().getDisplayMetrics().density); }

    void page(String title) {
        column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(dp(20), dp(20), dp(20), dp(20));
        ScrollView scroll = new ScrollView(this);
        scroll.setFitsSystemWindows(true);
        scroll.addView(column);
        setContentView(scroll);
        say(title, 22);
    }

    TextView say(CharSequence words, int size) {
        TextView t = new TextView(this);
        t.setText(words);
        t.setTextSize(size);
        t.setPadding(0, dp(6), 0, dp(6));
        column.addView(t);
        return t;
    }

    EditText field(String hint, int type) {
        EditText f = new EditText(this);
        f.setHint(hint);
        f.setInputType(InputType.TYPE_CLASS_TEXT | type);
        column.addView(f);
        return f;
    }

    Button button(String label, Runnable then) {
        Button b = new Button(this);
        b.setText(label);
        b.setAllCaps(false);
        b.setOnClickListener((View v) -> then.run());
        column.addView(b);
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
