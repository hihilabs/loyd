package xyz.hihilabs.own;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;

/** Keeps the calendar, what is set, the rooms and the app itself fresh, about every quarter of an hour. */
public class SyncJob extends JobService {
    static void plan(Context c) {
        JobScheduler jobs = c.getSystemService(JobScheduler.class);
        if (jobs.getPendingJob(1) != null) return;
        jobs.schedule(new JobInfo.Builder(1, new ComponentName(c, SyncJob.class))
                .setPeriodic(15 * 60 * 1000L)
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true)
                .build());
    }

    @Override
    public boolean onStartJob(JobParameters params) {
        Phone.syncSoon(this, () -> Rooms.check(this, () -> {
            Site.alerts(this);                              // the other place's alerts (hihilabs.xyz)
            Site.events(this);                              // and its calendar
            Updater.maybe(this);                            // a newer My Hi Hi on your Hi Hi, if it may
            jobFinished(params, false);
        }));
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) { return true; }
}
