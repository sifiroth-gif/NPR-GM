package org.nprgm.client;

import android.content.Context;
import java.io.File;

/** A maintained engine, with a separate local save and immutable source archive. */
enum EngineChoice {
    SHIKI("Мугами Шики", "NPR", "game-state/shiki", "npr_mobile", "original-shiki"),
    BLEACH("Bleach · Арата", "Bleach-RPG-", "game-state", "bleach_mobile", "original-bleach"),
    LOCAL("Кампания", "", "", "portable_mobile", "worlds");

    final String title, repository, branch, module, directory;

    EngineChoice(String title, String repository, String branch, String module, String directory) {
        this.title = title;
        this.repository = repository;
        this.branch = branch;
        this.module = module;
        this.directory = directory;
    }

    String api() { return "https://api.github.com/repos/sifiroth-gif/" + repository; }
    File root(Context context) { return new File(context.getNoBackupFilesDir(), directory); }
    File snapshots(Context context) {
        return new File(context.getNoBackupFilesDir(), this == SHIKI ? "snapshots" : "snapshots-bleach");
    }
    boolean installed(Context context) { return new File(root(context), "current.json").isFile(); }
}
