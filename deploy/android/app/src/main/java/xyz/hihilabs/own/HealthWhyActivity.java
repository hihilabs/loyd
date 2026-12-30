package xyz.hihilabs.own;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/**
 * What My Hi Hi reads from Health Connect and why. Android opens this from Health Connect's own
 * screens ("privacy policy"), and an app has to have it before Health Connect lets it ask at all.
 */
public class HealthWhyActivity extends Activity {
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER_VERTICAL);
        int pad = (int) (24 * getResources().getDisplayMetrics().density);
        box.setPadding(pad, pad, pad, pad);
        TextView title = new TextView(this);
        title.setText(R.string.health_why_title);
        title.setTextSize(22);
        box.addView(title);
        TextView why = new TextView(this);
        why.setText(R.string.health_why);
        why.setTextSize(14);
        box.addView(why);
        Button open = new Button(this);
        open.setText(R.string.phone);
        open.setOnClickListener(v -> startActivity(new Intent(this, PhoneActivity.class)));
        box.addView(open);
        ScrollView scroll = new ScrollView(this);
        scroll.addView(box);
        setContentView(scroll);
    }
}
