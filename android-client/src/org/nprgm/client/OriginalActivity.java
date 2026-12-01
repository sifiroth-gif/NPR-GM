package org.nprgm.client;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.AssetFileDescriptor;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.PopupMenu;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import com.chaquo.python.PyObject;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashSet;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

/** Main play surface for a locally installed, original campaign. */
public final class OriginalActivity extends Activity {
    private static final int EXPORT = 204, RESTORE = 205, MEMORY_MODEL = 206, PICK_GM = 207, PICK_GM_AND_SEND = 208;
    private static final int BG = MainActivity.BG, INK = MainActivity.INK, GOLD = MainActivity.GOLD, MUTED = MainActivity.MUTED;
    private static final int SURFACE = 0xff1d262b, EDGE = 0xff39494d;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private EngineChoice engine;
    private File root, snapshots;
    private SharedPreferences settings;
    private ScrollView scroll;
    private LinearLayout feed, composer, setup;
    private TextView titleView, meta, gm, player, feedback, draftView, modelLabel;
    private EditText action;
    private Button menu, importButton, restoreButton, memory, index, models, send, accept, decline, cancel, search, memoryButton;
    private ProgressBar busyView;
    private JSONObject current;
    private Draft draft;
    private boolean inputRestored, submitAfterSelection;
    private volatile boolean gone, generating, cancelled;

    private static final class Draft {
        final String cursor, player, json, opened, prose;
        Draft(String cursor, String player, String json, String opened, String prose) {
            this.cursor=cursor; this.player=player; this.json=json; this.opened=opened; this.prose=prose;
        }
    }

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        String choice=getIntent().getStringExtra("campaign");
        engine="LOCAL".equals(choice)?EngineChoice.LOCAL:"BLEACH".equals(choice)?EngineChoice.BLEACH:EngineChoice.SHIKI;
        try {
            root=isLocal()?PortableWorlds.root(this,getIntent().getStringExtra("local_id")):engine.root(this);
        } catch (IOException e) {
            finish();
            return;
        }
        snapshots=engine.snapshots(this);
        settings=MainActivity.campaignPreferences(this);
        createScreen();
        if(saved!=null) { action.setText(saved.getString("input","")); inputRestored=true; }
        Uri imported=saved==null?getIntent().getData():null;
        if(imported!=null && !isLocal()) confirmRestore(imported);
        else if(isLocal() || engine.installed(this)) reload();
        else refresh();
    }

    private boolean isLocal() { return engine==EngineChoice.LOCAL; }

    @Override protected void onResume() {
        super.onResume();
        if(action==null) return;
        if(isLocal() && current!=null && draft==null && !MainActivity.BUSY.get()) reload();
        else refresh();
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        if(action!=null) state.putString("input", action.getText().toString());
    }

    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }

    private LinearLayout column() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        return box;
    }

    private GradientDrawable surface(int color, int radius, int stroke) {
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(color);
        bg.setCornerRadius(dp(radius));
        if (stroke != 0) bg.setStroke(dp(1), stroke);
        return bg;
    }

    private TextView text(LinearLayout parent, String value, int size, int color) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setPadding(0, dp(4), 0, dp(5));
        parent.addView(view);
        return view;
    }

    private Button button(LinearLayout parent, String caption, Runnable click) {
        Button button = new Button(this);
        button.setAllCaps(false);
        button.setText(caption);
        button.setOnClickListener(v -> click.run());
        parent.addView(button);
        return button;
    }

    private void createScreen() {
        LinearLayout shell = column();
        shell.setBackgroundColor(BG);
        int pad = dp(15);
        shell.setPadding(pad, pad, pad, pad);
        shell.setOnApplyWindowInsetsListener((view, insets) -> {
            if (android.os.Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                android.graphics.Insets ime = insets.getInsets(WindowInsets.Type.ime());
                view.setPadding(pad + bars.left, pad + bars.top, pad + bars.right, pad + Math.max(bars.bottom, ime.bottom));
            } else {
                view.setPadding(pad, pad + insets.getSystemWindowInsetTop(), pad, pad + insets.getSystemWindowInsetBottom());
            }
            return WindowInsets.CONSUMED;
        });
        LinearLayout toolbar = new LinearLayout(this);
        toolbar.setGravity(Gravity.CENTER_VERTICAL);
        Button back = button(toolbar, "‹", this::onBackPressed);
        back.setContentDescription("К списку кампаний");
        back.setMinimumWidth(dp(46)); back.setMinWidth(dp(46));
        back.setLayoutParams(new LinearLayout.LayoutParams(dp(46), dp(48)));
        LinearLayout heading = column();
        heading.setPadding(dp(9), 0, 0, 0);
        toolbar.addView(heading, new LinearLayout.LayoutParams(0, -2, 1));
        titleView = text(heading, engine.title, 22, INK);
        titleView.setTypeface(Typeface.create("serif", Typeface.NORMAL));
        meta = text(heading, isLocal()?"Локальное сохранение":"Подключение кампании", 12, MUTED);
        menu = button(toolbar, "⋮", this::showMenu);
        menu.setContentDescription("Меню кампании");
        menu.setMinimumWidth(dp(46)); menu.setMinWidth(dp(46));
        menu.setLayoutParams(new LinearLayout.LayoutParams(dp(46), dp(48)));
        shell.addView(toolbar);

        scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        shell.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        feed = column();
        feed.setPadding(0, dp(12), 0, dp(8));
        scroll.addView(feed);
        setup = column();
        setup.setPadding(dp(16), dp(16), dp(16), dp(12));
        setup.setBackground(surface(SURFACE, 16, EDGE));
        feed.addView(setup);
        text(setup, isLocal()?"Открытие кампании":"Подключи кампанию", 20, GOLD);
        if(!isLocal()) text(setup, engine == EngineChoice.SHIKI ? "Загрузи исходники NPR и действующее сохранение Шики с GitHub."
              : "Для загрузки закрытой кампании потребуется токен GitHub с правом чтения Bleach-RPG-.", 15, INK);
        importButton = isLocal()?button(setup,"Повторить открытие",this::reload)
            :button(setup, "Загрузить с GitHub", this::importCampaign);
        restoreButton = button(setup, "Восстановить из файла", this::pickBackup);
        player = text(feed, "", 15, MUTED);
        gm = text(feed, "", 18, INK);
        gm.setPadding(dp(10), dp(15), dp(10), dp(20));
        gm.setTypeface(Typeface.create("serif", Typeface.NORMAL));
        gm.setLineSpacing(dp(4), 1f);
        gm.setTextIsSelectable(true);
        draftView = text(feed, "", 18, INK);
        draftView.setPadding(dp(14), dp(14), dp(14), dp(17));
        draftView.setBackground(surface(SURFACE, 16, EDGE));
        draftView.setTypeface(Typeface.create("serif", Typeface.NORMAL));
        draftView.setLineSpacing(dp(4), 1f);
        draftView.setTextIsSelectable(true);

        feedback = text(shell, "", 13, MUTED);
        feedback.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        busyView = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        busyView.setIndeterminate(true);
        shell.addView(busyView, new LinearLayout.LayoutParams(-1, dp(4)));
        composer = column();
        shell.addView(composer);
        modelLabel = text(composer, "", 13, MUTED);
        models = button(composer, "Выбрать ведущего", this::chooseModel);
        memory = button(composer, "Установить поиск по смыслу", this::memoryModelDialog);
        index = button(composer, "Подготовить поиск по всей истории", this::buildIndex);
        action = new EditText(this);
        action.setTextColor(INK);
        action.setHintTextColor(MUTED);
        action.setHint("Действие или реплика");
        action.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        action.setMinLines(2);
        action.setMaxLines(5);
        action.setPadding(dp(12), dp(9), dp(12), dp(9));
        action.setBackground(surface(SURFACE, 13, EDGE));
        composer.addView(action);
        send = button(composer, "Отправить ведущему", this::generate);
        action.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence value, int start, int count, int after) { }
            @Override public void onTextChanged(CharSequence value, int start, int before, int count) { updateSendLabel(); }
            @Override public void afterTextChanged(Editable value) { }
        });
        cancel = button(composer, "Остановить генерацию", () -> {
            cancelled=true;
            try { LocalQwen.cancel(); } catch (LinkageError ignored) { }
            cancel.setEnabled(false);
        });
        accept = button(composer, "Принять ход", this::save);
        decline = button(composer, "Отклонить", this::discardDraft);
        LinearLayout reading=new LinearLayout(this);
        composer.addView(reading);
        search=button(reading,"Поиск по истории",this::searchDialog);
        search.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
        memoryButton=button(reading,"Память",this::openMemory);
        memoryButton.setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
        setContentView(shell);
        shell.requestApplyInsets();
    }

    private void refresh() {
        boolean idle = !MainActivity.BUSY.get();
        boolean ready = current != null;
        boolean reviewing = draft != null;
        boolean hasMemory = ready && current.optBoolean("semantic_files");
        String model = GmModel.label(this,settings);
        setup.setVisibility(ready ? View.GONE : View.VISIBLE);
        restoreButton.setVisibility(isLocal()?View.GONE:View.VISIBLE);
        composer.setVisibility(ready ? View.VISIBLE : View.GONE);
        gm.setVisibility(ready ? View.VISIBLE : View.GONE);
        player.setVisibility(ready && player.length()>0 ? View.VISIBLE : View.GONE);
        draftView.setVisibility(reviewing ? View.VISIBLE : View.GONE);
        busyView.setVisibility(idle ? View.GONE : View.VISIBLE);
        cancel.setVisibility(generating ? View.VISIBLE : View.GONE);
        accept.setVisibility(reviewing ? View.VISIBLE : View.GONE);
        decline.setVisibility(reviewing ? View.VISIBLE : View.GONE);
        action.setVisibility(reviewing ? View.GONE : View.VISIBLE);
        updateSendLabel();
        send.setVisibility(reviewing ? View.GONE : View.VISIBLE);
        memory.setVisibility(!isLocal() && !hasMemory && !reviewing ? View.VISIBLE : View.GONE);
        index.setVisibility(engine == EngineChoice.BLEACH && hasMemory && !reviewing && ready && !current.optBoolean("semantic_index") ? View.VISIBLE : View.GONE);
        models.setVisibility(model.isEmpty() && !reviewing ? View.VISIBLE : View.GONE);
        modelLabel.setText(model.isEmpty() ? "" : "Ведущий · " + model);
        modelLabel.setVisibility(model.isEmpty() ? View.GONE : View.VISIBLE);
        search.setVisibility(reviewing ? View.GONE : View.VISIBLE);
        memoryButton.setVisibility(isLocal()&&!reviewing?View.VISIBLE:View.GONE);
        for (View view : new View[]{importButton, restoreButton, memory, index, models, send, accept, decline, search, memoryButton, action, menu}) view.setEnabled(idle);
    }

    private void updateSendLabel() {
        boolean opening = isLocal() && current!=null && current.optInt("local_turns")==0 && action.length()==0;
        send.setText(opening ? "Начать игру" : "Отправить ведущему");
    }

    private PyObject module(String name) {
        return PortableWorlds.module(this,name);
    }

    private JSONObject call(String name, Object... args) throws Exception {
        return new JSONObject(module(engine.module).callAttr(name, args).toString());
    }

    private void render(JSONObject data) {
        current=data;
        String at=data.optString("at").replace('T', ' ');
        if(isLocal()) {
            titleView.setText(data.optString("title",engine.title));
            if(at.startsWith("0001-01-01 ")) at=at.substring(11);
            if(!inputRestored) {
                if(action.length()==0) action.setText(data.optString("held_input"));
                inputRestored=true;
            }
            JSONObject saved=data.optJSONObject("pending_draft");
            if(saved!=null && draft==null){
                draft=new Draft(saved.optString("cursor"),saved.optString("player"),saved.optString("ticket"),"[]",saved.optString("scene"));
                action.setText(draft.player);
                draftView.setText("Черновик хода\n\n"+draft.prose);
            }
        }
        meta.setText((at.isEmpty()?"":at+" · ") + data.optString("cursor"));
        gm.setText(data.optString("last_reply"));
        player.setText(data.optString("last_player"));
        scroll.post(() -> scroll.scrollTo(0, 0));
    }

    private void work(String message, Work work, Consumer<JSONObject> finish) {
        if (!MainActivity.BUSY.compareAndSet(false, true)) return;
        feedback.setText(message);
        refresh();
        worker.execute(() -> {
            JSONObject result = null;
            String failure = "";
            try {
                result = work.run();
            } catch (Exception | LinkageError e) {
                failure = messageFor(e);
            } finally {
                MainActivity.BUSY.set(false);
                generating = false;
            }
            JSONObject data = result;
            String error = failure;
            runOnUiThread(() -> {
                if (gone) return;
                feedback.setText(error);
                if (data != null) finish.accept(data);
                refresh();
                submitIfReady();
            });
        });
    }

    private interface Work { JSONObject run() throws Exception; }

    private String messageFor(Throwable e) {
        String message = e.getMessage();
        if (message == null) message = "";
        if (cancelled || message.contains("cancelled")) return "Генерация остановлена.";
        if (message.contains("semantic_install_required") || message.contains("semantic_model_missing")) return "Требуется установка модели памяти.";
        if (message.contains("github_http_401") || message.contains("github_http_403") || message.contains("github_http_404")) return "GitHub отклонил запрос. Проверь доступ к репозиторию и срок действия токена.";
        if (message.contains("context_budget") || message.contains("tokenize_failed") || message.contains("source_prompt_budget")) return "Контекст ведущего заполнен. Выбери больший размер в меню кампании.";
        if (message.contains("model_load_failed") || message.contains("model_not_seekable") || message.contains("model_missing") || message.contains("model_slice")
            || message.contains("model_open_failed") || message.contains("unsupported_model") || message.contains("chat_template"))
            return "Ведущий не загрузился. Выбери совместимый файл GGUF на устройстве. Заявка сохранена.";
        if (message.contains("stale_candidate")) return "Сохранение обновилось. Открой кампанию заново.";
        if (message.contains("cursor_not_folded")) return "На GitHub ещё обрабатывается последний ход. Повтори загрузку после свёртки.";
        if (message.contains("disk_space") || message.contains("ENOSPC")) return "Недостаточно места для операции.";
        if (message.contains("bleach_pending_publication") || message.contains("bleach_pending_rng")) return "На GitHub есть незавершённое сохранение Bleach. Заверши его перед импортом.";
        if (message.contains("bleach_retry_pending")) return "Есть прерванная запись мира. Открой кампанию заново для восстановления.";
        if (message.contains("backup_checksum")) return "Контрольные суммы резервной копии не совпали.";
        if (message.contains("invalid_redirect")) return "GitHub вернул неподдерживаемый адрес загрузки.";
        if (message.contains("draft_rejected") || message.contains("incomplete_output") || message.contains("source_round_limit")
            || message.contains("native_empty")) return "Ведущий не подготовил подходящий ход. Заявка сохранена в поле ввода.";
        if (isLocal() && (e instanceof LinkageError || message.contains("no such module") || message.contains("ImportError")
            || message.contains("engine_missing"))) return PortableWorlds.error(e);
        java.util.regex.Matcher m=java.util.regex.Pattern.compile("(?:ValueError: |IOException: )([a-z_0-9]{1,60})(?:$|\\n)").matcher(message);
        String code = m.find() ? m.group(1) : message.matches("[a-z_0-9]{1,60}") ? message : e.getClass().getSimpleName();
        return "Операция прервана · " + code;
    }

    private String rootPath() { return root.getAbsolutePath(); }

    private void reload() {
        work("Открытие сохранения…", () -> {
            JSONObject state=call(engine == EngineChoice.BLEACH ? "resume" : "status", rootPath());
            if(isLocal()) state.put("held_input",PortableWorlds.pending(root));
            return state;
        }, this::render);
    }

    private void token(Consumer<String> job) {
        if (engine == EngineChoice.SHIKI) {job.accept("");return;}
        EditText token = new EditText(this);
        token.setSingleLine(true);
        token.setHint("Токен GitHub");
        token.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        new AlertDialog.Builder(this).setTitle("Доступ к Bleach-RPG-")
            .setMessage("Укажи токен с разрешением Contents: read для Bleach-RPG-. Он используется только для этого запроса.")
            .setView(token).setNegativeButton("Отмена",null).setPositiveButton("Загрузить",(d,w)->{
                String value = token.getText().toString().trim();token.setText("");
                if (value.isEmpty()) feedback.setText("Для закрытого репозитория нужен токен GitHub.");
                else job.accept(value);
            }).show();
    }

    private void importCampaign() {
        if (engine.installed(this)) {reload();return;}
        cancelled=false;
        if (new File(snapshots,"current.json").isFile()) {
            work("Проверка сохранённого снимка…", () -> call("init", rootPath(), snapshots.getAbsolutePath()), this::render);
            return;
        }
        token(value -> downloadSnapshot(value));
    }

    private void downloadSnapshot(String token) {
        work("Загрузка исходников и сохранения с GitHub…", () -> {
            Snapshot.sync(engine, snapshots, token);
            runOnUiThread(() -> {if(!gone) feedback.setText("Проверка истории и сохранения…");});
            return call("init", rootPath(), snapshots.getAbsolutePath());
        }, this::render);
    }

    private void chooseModel() {
        chooseModel(PICK_GM);
    }

    private void chooseModel(int request) {
        startActivityForResult(new Intent(this, MainActivity.class).putExtra(MainActivity.PICK_GM,true), request);
    }

    private void submitIfReady() {
        if(submitAfterSelection && current!=null && draft==null && !MainActivity.BUSY.get()) {
            submitAfterSelection=false;
            generate();
        }
    }

    private void installMemory() {
        cancelled=false;
        work("Загрузка E5 для поиска по смыслу…", () -> {
            try { return call("install_semantic", rootPath()); }
            finally {SemanticEncoder.release();}
        }, this::render);
    }

    private void buildIndex() {
        cancelled=false;
        work("Подготовка индекса Bleach. При повторном запуске используются готовые части.", () -> {
            try { return call("build_index", rootPath()); }
            finally {SemanticEncoder.release();}
        }, this::render);
    }

    private void generate() {
        String input=action.getText().toString().trim();
        String model=GmModel.selected(this,settings);
        if ((input.isEmpty() && !(isLocal() && current!=null && current.optInt("local_turns")==0)) || input.length()>8000) {feedback.setText("Введи заявку до 8000 знаков.");return;}
        if (MainActivity.BUSY.get()) return;
        cancelled=false;
        if (model.isEmpty() || (engine == EngineChoice.SHIKI && !current.optBoolean("semantic_files"))) {
            Runnable next=model.isEmpty()?()->chooseModel(PICK_GM_AND_SEND):this::memoryModelDialog;
            if(!isLocal()) {next.run();return;}
            work("Сохранение заявки…",()->{PortableWorlds.holdInput(root,input);return new JSONObject();},value->next.run());
            return;
        }
        generating=true;
        work("Ведущий готовит ход…", () -> {
            if(isLocal()) PortableWorlds.holdInput(root,input);
            LocalQwen.load();
            LocalQwen.resetCancellation();
            try {return generateDraft(model,input);}
            finally {SemanticEncoder.release();}
        }, value -> {
            draft=new Draft(value.optString("cursor"),input,value.optString("candidate"),value.optString("opened"),value.optString("scene"));
            draftView.setText("Черновик хода\n\n"+draft.prose);
            int omitted=value.optInt("unconfirmed_notes");
            if(omitted>0) feedback.setText("Заметки без точной цитаты пропущены ("+omitted+"). Текст сцены сохранится в хронике после принятия.");
            scroll.post(() -> scroll.fullScroll(View.FOCUS_DOWN));
        });
    }

    private JSONObject generateDraft(String model,String input) throws Exception {
        boolean compact=isLocal() && GmModel.BUILT_IN.equals(model);
        JSONObject packet=compact?call("prepare",rootPath(),input,true):call("prepare",rootPath(),input);
        boolean opening=compact && packet.optBoolean("opening");
        int firstBudget=opening?768:compact?1024:2048;
        int repairBudget=opening?1024:2048;
        int format=opening?LocalQwen.PORTABLE_OPENING:isLocal()?LocalQwen.PORTABLE_TURN:LocalQwen.GENERIC_JSON;
        float temperature=compact?0.65f:0.25f;
        String cursor=packet.getString("cursor"), user=packet.getString("user"), system=packet.getString("system");
        LinkedHashSet<String> opened=new LinkedHashSet<>();
        JSONArray initial=packet.getJSONArray("opened");
        for(int i=0;i<initial.length();i++) opened.add(initial.getString(i));
        int rounds=0, recalls=0;
        boolean repaired=false;
        byte[] instructions=Campaign.clean(system).getBytes(StandardCharsets.UTF_8);
        byte[] sceneRetry=Campaign.clean(packet.optString("scene_retry")).getBytes(StandardCharsets.UTF_8);
        byte[] sceneContext=Campaign.clean(user).getBytes(StandardCharsets.UTF_8);
        int window=campaignWindow();
        int[] cpu=LocalQwen.threads(this,settings.getInt("threads",4));
        SemanticEncoder.release();
        try (AssetFileDescriptor descriptor=GmModel.open(this,model)) {
            for(int step=0;step<5;step++) {
                if(cancelled) throw new IOException("cancelled");
                String raw;
                JSONObject candidate;
                try {
                    boolean proseOnly=repaired && rounds==0 && sceneRetry.length>0;
                    int budget=proseOnly?768:repaired?repairBudget:firstBudget;
                    byte[] answer=LocalQwen.generateStructured(descriptor.getParcelFileDescriptor().getFd(),descriptor.getStartOffset(),
                        descriptor.getDeclaredLength(),proseOnly?sceneRetry:instructions,
                        proseOnly?sceneContext:Campaign.clean(user).getBytes(StandardCharsets.UTF_8),budget,window,cpu[0],cpu[1],
                        temperature,proseOnly?LocalQwen.PORTABLE_OPENING:format);
                    if(answer==null) throw new IOException("native_empty");
                    raw=MainActivity.sanitizeReply(new String(answer,StandardCharsets.UTF_8));
                    candidate=new JSONObject(raw);
                } catch (JSONException | IOException | RuntimeException e) {
                    if(!(e instanceof JSONException) && !"incomplete_output".equals(e.getMessage())
                        && !"empty_generation".equals(e.getMessage()) && !"native_empty".equals(e.getMessage())) throw e;
                    if(repaired || step==4) throw new IOException("incomplete_output",e);
                    repaired=true;
                    user+="\nВерни один завершённый JSON. Сократи сцену, сохрани заявку и подтверждённые факты.";
                    if(compact) user+="\nДостаточно одного-двух абзацев. Опусти пустые поля и заверши объект.";
                    continue;
                }
                JSONArray requests=candidate.optJSONArray("requests");
                if(isLocal() && requests!=null && requests.length()==0) {
                    candidate.remove("requests");
                    raw=candidate.toString();
                }
                if(candidate.has("requests")) {
                    if(++rounds>3) throw new IOException("source_round_limit");
                    JSONObject sources=call("resolve_requests",rootPath(),cursor,raw,recalls);
                    recalls=sources.getInt("recalls");
                    JSONArray grants=sources.getJSONArray("opened");
                    for(int i=0;i<grants.length();i++) opened.add(grants.getString(i));
                    if(opened.size()>16) throw new IOException("opened_sources");
                    user+="\nЗапрос: "+raw+"\nЛокальные источники:\n"+sources.getJSONArray("responses");
                    SemanticEncoder.release();
                } else {
                    String grants=new JSONArray(opened).toString();
                    JSONObject review=call("inspect",rootPath(),cursor,input,raw,grants);
                    if(review.optBoolean("ok")) return review.put("cursor",cursor).put("candidate",review.optString("ticket",raw)).put("opened",grants);
                    if(repaired || step==4) throw new IOException("draft_rejected");
                    repaired=true;
                    user+="\nИсправь ошибки исходной проверки. Заявка и источники прежние. Верни исправленный JSON.\n"
                          +review.optJSONArray("feedback");
                    if(isLocal()) user+="\nИсправь только указанные ошибки в ответе ниже и сохрани формат итогового ответа.\n"+raw;
                }
                if(user.getBytes(StandardCharsets.UTF_8).length>131072) throw new IOException("source_prompt_budget");
            }
        }
        throw new IOException("draft_rejected");
    }

    private void save() {
        if (draft==null) return;
        Draft accepted=draft;
        cancelled=false;
        work("Сохранение проверенного хода…", () -> {
            try {
                JSONObject result=call("commit",rootPath(),accepted.cursor,accepted.player,accepted.json,accepted.opened);
                if(isLocal()) PortableWorlds.clearInput(root);
                return result;
            }
            finally {SemanticEncoder.release();}
        }, value -> {draft=null;action.setText("");render(value);});
    }

    private void showMenu() {
        PopupMenu options=new PopupMenu(this,menu);
        if (current!=null) {
            options.getMenu().add("Поиск по смыслу").setOnMenuItemClickListener(i->{memoryModelDialog();return true;});
            if(isLocal()){
                options.getMenu().add("Новая сессия").setOnMenuItemClickListener(i->{startSession();return true;});
                if(current.optBoolean("semantic_files")) options.getMenu().add("Обновить поисковый индекс")
                    .setOnMenuItemClickListener(i->{buildIndex();return true;});
            }
            options.getMenu().add("Хроника").setOnMenuItemClickListener(i->{history();return true;});
            options.getMenu().add("Сохранить резервную копию").setOnMenuItemClickListener(i->{pickExport();return true;});
        } else if (new File(snapshots,"current.json").isFile() && !engine.installed(this)) {
            options.getMenu().add("Загрузить свежий снимок").setOnMenuItemClickListener(i->{token(this::downloadSnapshot);return true;});
        }
        if(!isLocal()) options.getMenu().add("Восстановить из файла").setOnMenuItemClickListener(i->{pickBackup();return true;});
        options.getMenu().add("Сменить ведущего").setOnMenuItemClickListener(i->{chooseModel();return true;});
        options.getMenu().add("Размер контекста").setOnMenuItemClickListener(i->{contextDialog();return true;});
        options.show();
    }

    private void contextDialog() {
        int[] contexts={8192,16384,32768,65536};
        int currentWindow=campaignWindow();
        new AlertDialog.Builder(this).setTitle("Контекст ведущего")
            .setSingleChoiceItems(new String[]{"8 192 токена","16 384 токена","32 768 токенов","65 536 токенов"},
                java.util.Arrays.binarySearch(contexts,currentWindow),
                (dialog,index)->{settings.edit().putInt("campaign_context",contexts[index]).apply();dialog.dismiss();})
            .setNegativeButton("Отмена",null).show();
    }

    private int campaignWindow() {
        int normal=isLocal()?(GmModel.BUILT_IN.equals(GmModel.selected(this,settings))?8192:16384):32768;
        return settings.getInt("campaign_context",normal);
    }

    private void searchDialog() {
        EditText input=new EditText(this);
        input.setSingleLine(true);input.setHint("Персонаж, место или событие");
        new AlertDialog.Builder(this).setTitle("Поиск по истории").setView(input).setNegativeButton("Отмена",null)
            .setPositiveButton("Найти",(d,w)->{
                String query=input.getText().toString().trim();
                if(query.isEmpty()) return;
                cancelled=false;
                work("Поиск в истории…",()->{
                    try{return call("search",rootPath(),query);}
                    finally{SemanticEncoder.release();}
                }, result->showHits(result.has("mode")?"Поиск · "+result.optString("mode"):"Поиск по истории",result));
            }).show();
    }

    private void history() {
        cancelled=false;
        if(isLocal()){localHistory(0);return;}
        work("Чтение хроники…",()->call("history",rootPath()),result->showHits("Последние ходы",result));
    }

    private void localHistory(int page) {
        work("Чтение хроники…",()->call("history",rootPath(),page),result->showHits("Хроника",result));
    }

    private void showHits(String title, JSONObject result) {
        JSONArray hits=result.optJSONArray("hits");
        if(hits==null || hits.length()==0) {feedback.setText("Совпадений в доступной истории нет.");return;}
        ScrollView view=new ScrollView(this);
        LinearLayout content=column();content.setPadding(dp(20),dp(8),dp(20),dp(14));view.addView(content);
        for(int index=0;index<hits.length();index++) {
            int i=result.has("mode")||result.has("page")?index:hits.length()-1-index;
            JSONObject row=hits.optJSONObject(i);
            if(row==null) continue;
            text(content,row.optString("source")+(row.optBoolean("superseded")?" · есть позднейшая версия":""),12,GOLD);
            text(content,row.optString("text"),15,INK).setTextIsSelectable(true);
            if(isLocal() && row.has("ref")) {
                String reference=row.optString("ref");
                button(content,"Открыть источник",()->work("Чтение источника…",()->call("source_view",rootPath(),reference),
                    value->showHits("Источник",value)));
            }
        }
        AlertDialog.Builder dialog=new AlertDialog.Builder(this).setTitle(title).setView(view).setPositiveButton("Закрыть",null);
        if(result.has("page")) {
            int page=result.optInt("page");
            if(page>0) dialog.setNeutralButton("Новее",(d,w)->localHistory(page-1));
            if(result.optBoolean("more")) dialog.setNegativeButton("Старше",(d,w)->localHistory(page+1));
        }
        dialog.show();
    }

    private void pickExport() {
        Intent intent=new Intent(Intent.ACTION_CREATE_DOCUMENT).setType("application/zip").addCategory(Intent.CATEGORY_OPENABLE);
        intent.putExtra(Intent.EXTRA_TITLE,isLocal()?"NPR-GM-campaign.zip":"NPR-GM-"+engine.name()+".zip");
        startActivityForResult(intent,EXPORT);
    }

    private void confirmRestore(Uri uri) {
        if(!engine.installed(this)){restoreFrom(uri,"");return;}
        new AlertDialog.Builder(this).setTitle("Восстановить сохранение?")
            .setMessage("Выбранная копия станет текущим сохранением кампании.")
            .setNegativeButton("Отмена",(d,w)->reload()).setOnCancelListener(d->reload())
            .setPositiveButton("Восстановить",(d,w)->restoreFrom(uri,"")).show();
    }

    private void discardDraft() {
        if(draft==null) return;
        if(!isLocal()){draft=null;feedback.setText("");refresh();return;}
        Draft old=draft;
        work("Отклонение черновика…",()->call("discard",rootPath(),old.cursor),value->{draft=null;render(value);});
    }

    private void startSession() {
        if(draft!=null){feedback.setText("Сначала прими или отклони черновик.");return;}
        work("Открытие новой сессии…",()->call("new_session",rootPath()),this::render);
    }

    private void openMemory() {
        if(draft!=null){feedback.setText("Сначала прими или отклони черновик.");return;}
        startActivity(new Intent(this,MemoryActivity.class).putExtra("local_id",root.getName()));
    }

    private void memoryModelDialog() {
        new AlertDialog.Builder(this).setTitle("Поиск по смыслу")
            .setMessage("Для E5 нужно 487 МБ. Для установки из файла выбери ZIP с model.onnx и tokenizer.json.")
            .setPositiveButton("Скачать E5",(d,w)->installMemory())
            .setNeutralButton("Выбрать ZIP",(d,w)->startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
                .setType("application/zip").addCategory(Intent.CATEGORY_OPENABLE),MEMORY_MODEL))
            .setNegativeButton("Отмена",null).show();
    }

    private void loadMemoryArchive(Uri uri) {
        work("Проверка локальной модели памяти…",()->{
            File zip=new File(getCacheDir(),"e5-"+UUID.randomUUID()+".zip");
            try {
                PortableWorlds.copyDocument(this,uri,zip,600L*1024*1024);
                module("npr_mobile").callAttr("import_memory",rootPath(),zip.getAbsolutePath());
                return call("install_semantic",rootPath());
            } finally {zip.delete();SemanticEncoder.release();}
        },this::render);
    }

    private void pickBackup() {
        if(draft!=null) {feedback.setText("Сначала прими или отклони черновик.");return;}
        Runnable pick=()->startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("application/zip").addCategory(Intent.CATEGORY_OPENABLE),RESTORE);
        if (!engine.installed(this)) pick.run();
        else new AlertDialog.Builder(this).setTitle("Восстановление кампании")
            .setMessage("Резервная копия станет текущим сохранением. При необходимости сначала экспортируй текущий прогресс.")
            .setNegativeButton("Отмена",null).setPositiveButton("Выбрать копию",(d,w)->pick.run()).show();
    }

    @Override protected void onActivityResult(int request,int result,Intent data) {
        super.onActivityResult(request,result,data);
        if(request==PICK_GM || request==PICK_GM_AND_SEND) {
            refresh();
            submitAfterSelection=result==RESULT_OK && request==PICK_GM_AND_SEND;
            submitIfReady();
            return;
        }
        if(result!=RESULT_OK || data==null || data.getData()==null) return;
        Uri uri=data.getData();
        cancelled=false;
        if(request==EXPORT) work("Создание резервной копии…",()->exportTo(uri),v->feedback.setText("Резервная копия сохранена."));
        if(request==RESTORE) restoreFrom(uri,"");
        if(request==MEMORY_MODEL) loadMemoryArchive(uri);
    }

    private JSONObject exportTo(Uri uri) throws Exception {
        File file=new File(getCacheDir(),"export-"+UUID.randomUUID()+".zip");
        try {
            module(engine.module).callAttr("export_state",rootPath(),file.getAbsolutePath());
            try(InputStream in=new FileInputStream(file);OutputStream out=getContentResolver().openOutputStream(uri,"w")) {
                if(out==null) throw new IOException("export_open");
                transfer(in,out,4L*1024*1024*1024);
            }
            return new JSONObject();
        } finally {file.delete();}
    }

    private void restoreFrom(Uri uri,String token) {
        work("Проверка резервной копии…",()->{
            File file=new File(getCacheDir(),"restore-"+UUID.randomUUID()+".zip");
            File code=new File(getCacheDir(),"restore-code-"+UUID.randomUUID()+".zip");
            try {
                try(InputStream in=getContentResolver().openInputStream(uri);FileOutputStream out=new FileOutputStream(file)) {
                    if(in==null) throw new IOException("backup_open");
                    transfer(in,out,4L*1024*1024*1024);
                }
                PyObject info=module("mobile_storage").callAttr("backup_metadata",file.getAbsolutePath());
                String format=info.get("format").toString();
                boolean formatMatches=engine==EngineChoice.SHIKI?format.startsWith("npr-mobile-original/")
                    :format.equals("bleach-mobile-original/1");
                if(!formatMatches) throw new IOException("backup_campaign");
                String revision=info.get("code_revision").toString();
                File pointer=new File(root,"current.json");
                boolean reuse=pointer.isFile() && revision.equals(Snapshot.json(readLocal(pointer)).optString("code_revision"));
                boolean pinned=module("mobile_engine").get("CODE_FINGERPRINTS").containsKey(revision);
                if(!reuse && !pinned && engine==EngineChoice.BLEACH && token.isEmpty()) return new JSONObject().put("needs_token",true);
                if(!reuse && !pinned) Snapshot.restoreCode(engine,revision,token,code);
                return call("restore_state",rootPath(),file.getAbsolutePath(),reuse||pinned?"":code.getAbsolutePath(),true);
            } finally {file.delete();code.delete();}
        }, value->{
            if(value.optBoolean("needs_token")){token(key->restoreFrom(uri,key));return;}
            draft=null;action.setText("");render(value);feedback.setText("Сохранение восстановлено.");
        });
    }

    private static byte[] readLocal(File file) throws IOException {
        try(FileInputStream in=new FileInputStream(file);java.io.ByteArrayOutputStream out=new java.io.ByteArrayOutputStream()) {
            transfer(in,out,1024*1024);return out.toByteArray();
        }
    }

    private static void transfer(InputStream in,OutputStream out,long max) throws IOException {
        byte[] buffer=new byte[65536];int size;long count=0;
        while((size=in.read(buffer))!=-1) {
            count+=size;
            if(count>max) throw new IOException("archive_limit");
            out.write(buffer,0,size);
        }
    }

    @Override public void onBackPressed() {
        if(MainActivity.BUSY.get()) return;
        if(draft==null || isLocal()){super.onBackPressed();return;}
        new AlertDialog.Builder(this).setTitle("Выйти из кампании?").setMessage("Черновик хода будет отброшен.")
            .setNegativeButton("Остаться",null).setPositiveButton("Выйти",(d,w)->finish()).show();
    }

    @Override protected void onDestroy() {
        gone=true;
        if(generating){cancelled=true;LocalQwen.cancel();}
        worker.shutdown();
        super.onDestroy();
    }
}
