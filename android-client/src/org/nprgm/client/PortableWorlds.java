package org.nprgm.client;

import android.content.Context;
import android.net.Uri;
import android.util.AtomicFile;
import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.StandardCopyOption;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;
import java.util.UUID;
import org.json.JSONObject;

final class PortableWorlds {
    private PortableWorlds() {}

    static synchronized PyObject module(Context context, String name) {
        if (!Python.isStarted()) Python.start(new AndroidPlatform(context.getApplicationContext()));
        return Python.getInstance().getModule(name);
    }

    static JSONObject call(Context context, String method, Object... args) throws Exception {
        return new JSONObject(module(context, "portable_mobile").callAttr(method, args).toString());
    }

    static String error(Throwable error) {
        String message = String.valueOf(error.getMessage());
        if (message.contains("SQLITE_FULL") || message.contains("No space left") || message.contains("ENOSPC"))
            return "Освободи место для сохранения кампании.";
        if (message.contains("no such module: fts5") || message.contains("no such function: json_extract"))
            return "База телефона не смогла запустить поиск. Код local_database.";
        if (message.contains("campaign title") || message.contains("hero name") || message.contains("campaign premise")
            || message.contains("start location")) return "Проверь название, имя героя и вводные кампании.";
        if (message.contains("backup_engine_checksum") || message.contains("engine_missing"))
            return "Встроенный движок не прошёл проверку. Код local_engine.";
        if (error instanceof LinkageError || message.contains("ImportError") || message.contains("ModuleNotFoundError"))
            return "Не удалось запустить встроенный модуль. Код local_runtime.";
        return "Кампания не открылась. Код local_campaign.";
    }

    private static AtomicFile pendingInput(File root) {
        return new AtomicFile(new File(root, "pending-input.json"));
    }

    static String pending(File root) throws Exception {
        AtomicFile file = pendingInput(root);
        if (!file.getBaseFile().isFile()) return "";
        try (FileInputStream in = file.openRead()) {
            return new JSONObject(new String(Campaign.read(in, 65_536), StandardCharsets.UTF_8)).getString("text");
        }
    }

    static void holdInput(File root, String text) throws Exception {
        if (text.isEmpty()) { clearInput(root); return; }
        byte[] bytes = new JSONObject().put("text", text).toString().getBytes(StandardCharsets.UTF_8);
        AtomicFile file = pendingInput(root);
        FileOutputStream out = file.startWrite();
        try { out.write(bytes); file.finishWrite(out); }
        catch (IOException e) { file.failWrite(out); throw e; }
    }

    static void clearInput(File root) { pendingInput(root).delete(); }

    static File root(Context context, String id) throws IOException {
        if (id == null || !id.matches("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"))
            throw new IOException("campaign_id");
        return new File(new File(context.getNoBackupFilesDir(), "worlds"), id);
    }

    static synchronized boolean deleteCampaign(Context context, EngineChoice kind, String id) throws IOException {
        Path base=context.getNoBackupFilesDir().getCanonicalFile().toPath();
        Path directory=(kind==EngineChoice.LOCAL?root(context,id):kind.root(context)).toPath();
        Path parent=directory.getParent().toRealPath();
        Path expected=kind==EngineChoice.LOCAL?base.resolve("worlds"):base;
        if(!expected.equals(parent) || !Files.isDirectory(directory,LinkOption.NOFOLLOW_LINKS))
            throw new IOException("campaign_missing");
        Path removed=expected.resolve(".deleted-"+UUID.randomUUID());
        Files.move(directory,removed,StandardCopyOption.ATOMIC_MOVE);
        return cleanTree(removed);
    }

    static synchronized void cleanDeleted(Context context) {
        File base=context.getNoBackupFilesDir();
        for(File dir:new File[]{base,new File(base,"worlds")}) {
            if(!Files.isDirectory(dir.toPath(),LinkOption.NOFOLLOW_LINKS)) continue;
            File[] removed=dir.listFiles(file->file.getName().matches("\\.deleted-[a-f0-9-]{36}"));
            if(removed!=null) for(File file:removed) cleanTree(file.toPath());
        }
    }

    private static boolean cleanTree(Path removed) {
        try {
            Files.walkFileTree(removed,new SimpleFileVisitor<Path>() {
                @Override public FileVisitResult visitFile(Path file,BasicFileAttributes attributes) throws IOException {
                    Files.delete(file);
                    return FileVisitResult.CONTINUE;
                }

                @Override public FileVisitResult postVisitDirectory(Path directory,IOException failure) throws IOException {
                    if(failure!=null) throw failure;
                    Files.delete(directory);
                    return FileVisitResult.CONTINUE;
                }
            });
            return true;
        } catch(IOException e) {
            return false;
        }
    }

    static List<JSONObject> list(Context context) {
        File[] children = new File(context.getNoBackupFilesDir(), "worlds").listFiles(File::isDirectory);
        List<JSONObject> campaigns = new ArrayList<>();
        if (children == null) return campaigns;
        Arrays.sort(children, Comparator.comparingLong((File file) -> new File(file, "campaign.sqlite").lastModified()).reversed());
        for (File child : children) {
            try {
                File directory = root(context, child.getName());
                if (!new File(directory, "campaign.sqlite").isFile()) continue;
                try (InputStream input = new FileInputStream(new File(directory, "campaign.json"));
                     ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                    transfer(input, output, 8192);
                    JSONObject item = new JSONObject(new String(output.toByteArray(), StandardCharsets.UTF_8));
                    if (child.getName().equals(item.optString("id"))) campaigns.add(item);
                }
            } catch (Exception ignored) {
                // An unfinished import does not prevent opening other campaigns.
            }
        }
        return campaigns;
    }

    static File engineAsset(Context context) throws IOException {
        File archive = new File(context.getCacheDir(), "npr-engine.zip");
        try (InputStream source = context.getAssets().open("npr-engine.zip");
             FileOutputStream target = new FileOutputStream(archive)) {
            transfer(source, target, 12L * 1024 * 1024);
        }
        return archive;
    }

    static void copyDocument(Context context, Uri uri, File file, long maximum) throws IOException {
        try (InputStream input = context.getContentResolver().openInputStream(uri);
             FileOutputStream output = new FileOutputStream(file)) {
            if (input == null) throw new IOException("backup_open");
            transfer(input, output, maximum);
        }
    }

    static void transfer(InputStream input, OutputStream output, long maximum) throws IOException {
        byte[] buffer = new byte[65536];
        long total = 0;
        for (int count; (count = input.read(buffer)) != -1;) {
            total += count;
            if (total > maximum) throw new IOException("archive_limit");
            output.write(buffer, 0, count);
        }
    }
}
