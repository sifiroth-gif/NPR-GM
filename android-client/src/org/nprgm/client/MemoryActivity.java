package org.nprgm.client;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.text.InputFilter;
import android.text.InputType;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.io.File;
import java.io.IOException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONArray;
import org.json.JSONObject;

/** Edits versioned player-known memory and persistent directions for this campaign. */
public final class MemoryActivity extends Activity {
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private File root;
    private LinearLayout rows;
    private ScrollView scroll;
    private TextView status;
    private Button add;
    private int revision;
    private int page;
    private boolean facts;
    private volatile boolean closed;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        try {
            root=PortableWorlds.root(this,getIntent().getStringExtra("local_id"));
        } catch (IOException e) {
            finish();
            return;
        }
        LinearLayout shell=column();
        shell.setBackgroundColor(MainActivity.BG);
        int pad=dp(16);
        shell.setPadding(pad,pad,pad,pad);
        shell.setOnApplyWindowInsetsListener((view,insets)->{
            if(android.os.Build.VERSION.SDK_INT>=30){
                android.graphics.Insets bars=insets.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout());
                view.setPadding(pad+bars.left,pad+bars.top,pad+bars.right,pad+bars.bottom);
            }
            return WindowInsets.CONSUMED;
        });
        button(shell,"‹  К кампании",this::finish);
        text(shell,"Память кампании",24,MainActivity.GOLD);
        LinearLayout tabs=new LinearLayout(this);shell.addView(tabs);
        button(tabs,"Карточки",()->switchTab(false)).setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
        button(tabs,"Факты мира",()->switchTab(true)).setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
        add=button(shell,"Добавить запись",()->edit(null));
        status=text(shell,"",14,MainActivity.MUTED);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        scroll=new ScrollView(this);
        rows=column();scroll.addView(rows);
        shell.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        setContentView(shell);shell.requestApplyInsets();
        refresh();
    }

    private int dp(int size) {return Math.round(size*getResources().getDisplayMetrics().density);}

    private LinearLayout column() {
        LinearLayout view=new LinearLayout(this);view.setOrientation(LinearLayout.VERTICAL);return view;
    }

    private TextView text(LinearLayout parent,String value,int size,int color) {
        TextView view=new TextView(this);view.setText(value);view.setTextColor(color);view.setTextSize(size);
        view.setPadding(0,dp(5),0,dp(5));parent.addView(view);return view;
    }

    private Button button(LinearLayout parent,String label,Runnable click) {
        Button view=new Button(this);view.setAllCaps(false);view.setText(label);view.setOnClickListener(v->click.run());
        parent.addView(view);return view;
    }

    private String path() {return root.getAbsolutePath();}

    private void switchTab(boolean next) {
        if(MainActivity.BUSY.get())return;
        facts=next;page=0;add.setVisibility(facts?View.GONE:View.VISIBLE);refresh();
    }

    private void refresh() {
        run("Чтение памяти…",this::loadPage,this::render);
    }

    private JSONObject loadPage() throws Exception {
        return facts?PortableWorlds.call(this,"facts_view",path(),"","",page)
            :PortableWorlds.call(this,"memory_view",path(),"",page);
    }

    private void changePage(int offset) {
        if(MainActivity.BUSY.get())return;
        page+=offset;
        refresh();
    }

    private void render(JSONObject document) {
        revision=document.optInt("revision");
        JSONArray data=document.optJSONArray("rows");
        rows.removeAllViews();
        scroll.scrollTo(0,0);
        if(data==null||data.length()==0){
            if(page>0){changePage(-1);return;}
            text(rows,facts?"Здесь появятся открытые факты мира.":"Здесь появятся сюжетные записи и твои указания ведущему.",16,MainActivity.MUTED);
            return;
        }
        for(int i=0;i<data.length();i++){
            JSONObject row=data.optJSONObject(i);
            if(row==null) continue;
            LinearLayout card=column();
            card.setPadding(dp(13),dp(10),dp(13),dp(9));
            android.graphics.drawable.GradientDrawable surface=new android.graphics.drawable.GradientDrawable();
            surface.setColor(0xff1d262b);surface.setCornerRadius(dp(14));surface.setStroke(dp(1),0xff39494d);
            card.setBackground(surface);
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.setMargins(0,0,0,dp(12));rows.addView(card,lp);
            String heading=facts?row.optString("subject")+" · "+row.optString("key"):
                "guidance".equals(row.optString("subject"))?"Указание ведущему":row.optString("key");
            text(card,heading,13,MainActivity.GOLD);
            text(card,row.optString("text"),16,MainActivity.INK).setTextIsSelectable(true);
            LinearLayout actions=new LinearLayout(this);card.addView(actions);
            button(actions,"Изменить",()->{if(facts)editFact(row);else edit(row);}).setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
            button(actions,"Версии",()->versions(row,0)).setLayoutParams(new LinearLayout.LayoutParams(0,-2,1));
        }
        if(page>0)button(rows,"Предыдущая страница",()->changePage(-1));
        if(document.optBoolean("more"))button(rows,"Следующая страница",()->changePage(1));
    }

    private EditText field(LinearLayout parent,String hint,String value,int max,int lines) {
        EditText edit=new EditText(this);
        edit.setHint(hint);edit.setText(value);edit.setMinLines(lines);edit.setMaxLines(lines+3);
        edit.setFilters(new InputFilter[]{new InputFilter.LengthFilter(max)});
        edit.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_CAP_SENTENCES|
            (lines>1?InputType.TYPE_TEXT_FLAG_MULTI_LINE:0));
        parent.addView(edit);return edit;
    }

    private void edit(JSONObject record) {
        if(MainActivity.BUSY.get())return;
        ScrollView scroll=new ScrollView(this);LinearLayout box=column();
        box.setPadding(dp(22),dp(8),dp(22),dp(6));scroll.addView(box);
        String[] parts=record==null?new String[]{"",""}:record.optString("text").split("\\n",2);
        String title=parts.length==2?parts[0]:record.optString("key");
        String body=parts.length==2?parts[1]:parts[0];
        EditText name=field(box,"Название",title,120,1);
        EditText edit=field(box,"Факт, поправка или пожелание",body,2700,4);
        CheckBox guide=new CheckBox(this);guide.setText("Постоянное указание ведущему");
        guide.setChecked(record!=null && "guidance".equals(record.optString("subject")));
        guide.setEnabled(record==null);box.addView(guide);
        AlertDialog.Builder builder=new AlertDialog.Builder(this).setTitle(record==null?"Новая запись":"Новая версия записи")
            .setView(scroll).setPositiveButton("Сохранить",null).setNegativeButton("Отмена",null);
        if(record!=null) builder.setNeutralButton("Отозвать",(d,w)->retract(record));
        AlertDialog dialog=builder.create();
        dialog.setOnShowListener(d->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            String nameValue=name.getText().toString().trim(),value=edit.getText().toString().trim();
            if(nameValue.isEmpty()){name.setError("Введи название");return;}
            if(value.isEmpty()){edit.setError("Введи текст записи");return;}
            dialog.dismiss();save(record,nameValue,value,guide.isChecked(),false);
        }));
        dialog.show();
    }

    private void editFact(JSONObject record) {
        if(MainActivity.BUSY.get())return;
        LinearLayout box=column();box.setPadding(dp(22),dp(8),dp(22),dp(6));
        EditText value=field(box,"Значение факта",record.optString("text"),2700,4);
        AlertDialog dialog=new AlertDialog.Builder(this).setTitle("Уточнить факт мира").setView(box)
            .setNegativeButton("Отмена",null).setPositiveButton("Сохранить",null)
            .setNeutralButton("Отозвать",(d,w)->new AlertDialog.Builder(this).setTitle("Отозвать факт?")
                .setMessage("Факт выйдет из действующего состояния. Его источник останется в журнале.")
                .setNegativeButton("Отмена",null).setPositiveButton("Отозвать",(x,y)->saveFact(record,"",true)).show()).create();
        dialog.setOnShowListener(d->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            String raw=value.getText().toString().trim();
            if(raw.isEmpty()){value.setError("Введи значение");return;}
            dialog.dismiss();saveFact(record,raw,false);
        }));
        dialog.show();
    }

    private void saveFact(JSONObject row,String value,boolean retract) {
        int expected=revision;
        run("Запись поправки…",()->{
            PortableWorlds.call(this,"revise_fact",path(),expected,row.optString("subject"),
                row.optString("key"),row.optString("source_event"),value,retract);
            return loadPage();
        },this::render);
    }

    private void retract(JSONObject record) {
        new AlertDialog.Builder(this).setTitle("Отозвать запись?")
            .setMessage("Запись выйдет из действующей памяти. Её версии останутся в истории.")
            .setNegativeButton("Отмена",null).setPositiveButton("Отозвать",(d,w)->save(record,"","",false,true)).show();
    }

    private void save(JSONObject record,String title,String body,boolean guide,boolean retract) {
        String key=record==null?"":record.optString("key"),source=record==null?"":record.optString("source_event");
        int expected=revision;
        run("Сохранение памяти…",()->{
            PortableWorlds.call(this,"revise_note",path(),expected,key,source,title,body,guide,retract);
            return loadPage();
        },this::render);
    }

    private void versions(JSONObject record,int historyPage) {
        run("Чтение версий…",()->facts?PortableWorlds.call(this,"facts_view",path(),record.optString("subject"),record.optString("key"),historyPage)
            :PortableWorlds.call(this,"memory_view",path(),record.optString("key"),historyPage),value->{
            JSONArray entries=value.optJSONArray("rows");
            ScrollView scroll=new ScrollView(this);LinearLayout box=column();box.setPadding(dp(22),dp(8),dp(22),dp(10));scroll.addView(box);
            if(entries!=null)for(int i=0;i<entries.length();i++){
                JSONObject row=entries.optJSONObject(i);
                if(row==null)continue;
                String kind=historyPage==0 && i==0?"Последняя версия":"Предыдущая версия";
                if("retracted".equals(row.optString("status")))kind="Отозвана";
                text(box,kind+" · Сессия "+row.optInt("session"),12,MainActivity.GOLD);
                text(box,row.optString("text"),16,MainActivity.INK).setTextIsSelectable(true);
            }
            AlertDialog dialog=new AlertDialog.Builder(this).setTitle("Версии записи").setView(scroll).setPositiveButton("Закрыть",null).create();
            if(historyPage>0)button(box,"Предыдущая страница",()->{dialog.dismiss();versions(record,historyPage-1);});
            if(value.optBoolean("more"))button(box,"Следующая страница",()->{dialog.dismiss();versions(record,historyPage+1);});
            dialog.show();
        });
    }

    private interface Load {JSONObject call() throws Exception;}

    private void run(String message,Load task,java.util.function.Consumer<JSONObject> render) {
        if(!MainActivity.BUSY.compareAndSet(false,true))return;
        status.setText(message);add.setEnabled(false);
        worker.execute(()->{
            JSONObject output=null;
            String error="";
            try{output=task.call();}
            catch(Exception|LinkageError failure){
                String detail=failure.getMessage();
                error=detail!=null && (detail.contains("memory_revision") || detail.contains("stale_candidate"))
                    ?"Запись обновилась. Открой память заново."
                    :"Не удалось применить изменение. Проверь текст и состояние кампании.";
            }finally{MainActivity.BUSY.set(false);}
            JSONObject shown=output;String result=error;
            runOnUiThread(()->{
                if(closed)return;
                add.setEnabled(true);status.setText(result);
                if(shown!=null)render.accept(shown);
            });
        });
    }

    @Override protected void onDestroy(){closed=true;worker.shutdown();super.onDestroy();}
}
