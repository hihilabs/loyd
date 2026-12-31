package xyz.hihilabs.own;

import android.app.PendingIntent;
import android.content.Intent;
import android.os.Build;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

/** A quick-settings tile: New idea, from anywhere, without opening the window. */
public class IdeaTile extends TileService {
    @Override
    public void onStartListening() {
        Tile tile = getQsTile();
        if (tile == null) return;
        tile.setState(Tile.STATE_INACTIVE);
        tile.updateTile();
    }

    @Override
    public void onClick() {
        Intent go = new Intent(this, QuickIdeaActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        Runnable open = () -> open(go);
        if (isLocked()) unlockAndRun(open); else open.run();
    }

    @SuppressWarnings("deprecation")
    private void open(Intent go) {
        if (Build.VERSION.SDK_INT >= 34)                    // Android 14 wants a PendingIntent here
            startActivityAndCollapse(PendingIntent.getActivity(this, 0, go,
                    PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT));
        else startActivityAndCollapse(go);
    }
}
