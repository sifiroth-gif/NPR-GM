package org.nprgm.client;

import android.content.Context;
import android.os.Build;
import android.os.PowerManager;

final class LocalQwen {
    static final int GENERIC_JSON = 0, PORTABLE_TURN = 1, PORTABLE_OPENING = 2;
    private static volatile boolean loaded;

    static synchronized void load() {
        if (!loaded) {
            System.loadLibrary("npr_llama");
            loaded = true;
        }
    }

    static boolean pixelProfile() { return "Google".equalsIgnoreCase(Build.MANUFACTURER) && Build.MODEL.startsWith("Pixel 10 Pro"); }

    static int[] threads(Context context, int preferred) {
        int available = Math.max(2, Math.min(8, Runtime.getRuntime().availableProcessors()));
        int decode = Math.max(2, Math.min(available, preferred));
        PowerManager power = context.getSystemService(PowerManager.class);
        if (power!=null && (power.isPowerSaveMode() || (Build.VERSION.SDK_INT>=29 &&
                power.getCurrentThermalStatus()>=PowerManager.THERMAL_STATUS_SEVERE))) {
            return new int[]{Math.min(3,decode), Math.min(4,available)};
        }
        return new int[]{decode, pixelProfile()?Math.min(available,Math.max(decode,6)):decode};
    }

    static void releaseInBackground() {
        if (loaded) new Thread(LocalQwen::release,"gm-release").start();
    }

    static native byte[] generateChat(int fd,long offset,long length,byte[] system,byte[] user,int limit,int window,int threads,int batchThreads,float temperature);
    static native byte[] generateStructured(int fd,long offset,long length,byte[] system,byte[] user,int limit,int window,int threads,int batchThreads,float temperature,int format);
    static native void resetCancellation();
    static native void cancel();
    static native void release();
}
