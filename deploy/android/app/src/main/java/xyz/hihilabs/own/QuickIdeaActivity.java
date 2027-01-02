package xyz.hihilabs.own;

import android.content.Intent;
import android.os.Bundle;
import android.text.InputType;
import android.view.WindowManager;
import android.widget.EditText;
import android.widget.Toast;

/**
 * Jot a thought from the quick-settings tile or the app's long-press menu. "Keep in my ideas" and
 * "Keep as a note" go to your own Loyd (a note in no project, only yours), and wait on the phone while
 * it can't be reached; "Send" picks a person or a locked
 * board, the same as sharing from another app.
 */
public class QuickIdeaActivity extends Screen {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        page(getString(R.string.idea_title));
        if (Own.address(this) == null) {
            say(getString(R.string.idea_no_home), 15);
            button(getString(R.string.idea_open_app), () -> {
                startActivity(new Intent(this, MainActivity.class));
                finish();
            });
            return;
        }
        EditText words = field(getString(R.string.idea_hint),
                InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        words.setMinLines(3);
        words.requestFocus();
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_VISIBLE);
        button(getString(R.string.idea_keep), () -> {
            String thought = words.getText().toString().trim();
            if (thought.isEmpty()) {
                words.setError(getString(R.string.idea_empty));
                return;
            }
            App.run(this, () -> Own.add(this, "", thought, ""), said -> {
                Toast.makeText(this, said, Toast.LENGTH_LONG).show();
                finish();
            });
        });
        button(getString(R.string.idea_note), () -> {
            String text = words.getText().toString().trim();
            if (text.isEmpty()) {
                words.setError(getString(R.string.idea_empty));
                return;
            }
            App.run(this, () -> Own.note(this, "", text), said -> {
                Toast.makeText(this, said, Toast.LENGTH_LONG).show();
                finish();
            });
        });
        button(getString(R.string.idea_send), () -> {
            String thought = words.getText().toString().trim();
            if (thought.isEmpty()) {
                words.setError(getString(R.string.idea_empty));
                return;
            }
            startActivity(new Intent(this, ShareActivity.class).setAction(Intent.ACTION_SEND)
                    .setType("text/plain").putExtra(Intent.EXTRA_TEXT, thought));
            finish();
        });
    }
}
