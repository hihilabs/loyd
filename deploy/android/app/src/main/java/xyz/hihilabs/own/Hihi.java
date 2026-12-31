package xyz.hihilabs.own;

import android.app.Activity;
import android.app.Application;
import android.os.Bundle;

/** The app's process: counts its screens that are showing, so an update never closes one under you. */
public class Hihi extends Application {
    static volatile int showing;

    @Override
    public void onCreate() {
        super.onCreate();
        registerActivityLifecycleCallbacks(new ActivityLifecycleCallbacks() {
            @Override public void onActivityResumed(Activity a) { showing++; }
            @Override public void onActivityPaused(Activity a) { showing = Math.max(0, showing - 1); }
            @Override public void onActivityCreated(Activity a, Bundle b) { }
            @Override public void onActivityStarted(Activity a) { }
            @Override public void onActivityStopped(Activity a) { }
            @Override public void onActivitySaveInstanceState(Activity a, Bundle b) { }
            @Override public void onActivityDestroyed(Activity a) { }
        });
    }
}
