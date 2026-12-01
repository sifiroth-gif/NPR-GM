package org.nprgm.client;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.res.AssetFileDescriptor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

final class GmModel {
    static final String BUILT_IN = "embedded:gm";
    private static volatile String builtInName;

    private GmModel() {}

    static String builtInName(Context context) {
        String name = builtInName;
        if (name != null) return name;
        try (InputStream input = context.getAssets().open("gm/name.txt")) {
            name = new String(Campaign.read(input, 256), StandardCharsets.UTF_8).trim();
        } catch (IOException e) {
            name = "";
        }
        builtInName = name;
        return name;
    }

    static String selected(Context context, SharedPreferences settings) {
        String custom = settings.getString("uri", "");
        return custom.isEmpty() && !builtInName(context).isEmpty() ? BUILT_IN : custom;
    }

    static String label(Context context, SharedPreferences settings) {
        return BUILT_IN.equals(selected(context,settings)) ? builtInName(context) : settings.getString("name", "");
    }

    static AssetFileDescriptor open(Context context, String selection) throws IOException {
        if (BUILT_IN.equals(selection)) return context.getAssets().openFd("gm/model.gguf");
        Uri uri = Uri.parse(selection);
        ParcelFileDescriptor fd = null;
        if ("content".equals(uri.getScheme())) {
            fd = context.getContentResolver().openFileDescriptor(uri,"r");
        } else if ("file".equals(uri.getScheme()) && uri.getPath()!=null) {
            File path = new File(uri.getPath()).getCanonicalFile();
            File models = new File(context.getNoBackupFilesDir(),"models").getCanonicalFile();
            if (models.equals(path.getParentFile()) && path.getName().endsWith(".gguf") && path.isFile())
                fd = ParcelFileDescriptor.open(path,ParcelFileDescriptor.MODE_READ_ONLY);
        }
        if (fd==null) throw new IOException("model_missing");
        return new AssetFileDescriptor(fd, 0, AssetFileDescriptor.UNKNOWN_LENGTH);
    }
}
