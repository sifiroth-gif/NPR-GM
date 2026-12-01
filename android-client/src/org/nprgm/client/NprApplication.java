package org.nprgm.client;

import android.app.Application;

public final class NprApplication extends Application {
    @Override public void onTrimMemory(int level) {
        super.onTrimMemory(level);
        if (level>=TRIM_MEMORY_UI_HIDDEN || level==TRIM_MEMORY_RUNNING_CRITICAL) LocalQwen.releaseInBackground();
    }
}
